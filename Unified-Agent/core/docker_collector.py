"""Collect live Docker logs and per-interval resource usage."""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from typing import Dict

import docker

logger = logging.getLogger(__name__)


class DockerCollector:
    def __init__(self, config: Dict):
        self.config = config
        self.client = None
        self._stop = asyncio.Event()

    def get_monitored_containers(self):
        """Run Docker connection and discovery on a worker thread."""
        if self.client is None:
            self.client = docker.from_env(timeout=10)
        patterns = self.config['docker']['monitor_networks']
        containers = []
        for container in self.client.containers.list():
            networks = container.attrs['NetworkSettings']['Networks']
            if any(fnmatchcase(net, pattern) for net in networks for pattern in patterns):
                containers.append(container)
        return containers

    def _event(self, container, kind):
        config = container.attrs.get('Config') or {}
        labels = config.get('Labels') or {}
        # Scenario-Gen sets STUDENT_ID. Splitting on "-" alone corrupts IDs
        # such as "class-a" and attributes events to the wrong student.
        student = labels.get('tu.student_id') or next(
            (env.partition('=')[2] for env in config.get('Env') or []
             if env.startswith('STUDENT_ID=')), None
        )
        name = container.name
        if student:
            service = name.removesuffix(f'-{student}')
        else:
            student = self.extract_student_id(name)
            service = self.extract_service_name(name)
        return {
            'type': kind,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'container_id': container.id[:12],
            'container_name': name,
            'student_id': student,
            'service': labels.get('tu.service') or service,
        }

    async def stream_logs(self, container, event_queue):
        """Keep blocking log followers out of the shared asyncio thread pool."""
        # Reconnecting should not score historical log lines a second time.
        stream = await asyncio.to_thread(container.logs, stream=True, follow=True, tail=0)
        loop = asyncio.get_running_loop()
        reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix='docker-log')
        try:
            lines = iter(stream)
            while not self._stop.is_set():
                line = await loop.run_in_executor(reader, next, lines, None)
                if line is None:
                    break
                # PostgreSQL JSONB also rejects embedded NUL characters.
                text = line.decode('utf-8', errors='replace').replace('\0', '�').strip()
                if text:
                    await event_queue.put({**self._event(container, 'log'), 'log': text})
        finally:
            # Close the SDK socket to release a pending read without blocking asyncio.
            reader.shutdown(wait=False, cancel_futures=True)
            if hasattr(stream, 'close'):
                await asyncio.to_thread(stream.close)

    async def stream_stats(self, container, event_queue):
        """Poll fresh samples instead of sleeping over a buffered stats stream."""
        interval = self.config['docker']['stats_interval']
        previous = {}
        while not self._stop.is_set():
            stats = await asyncio.to_thread(container.stats, stream=False)
            memory = stats.get('memory_stats') or {}
            usage, limit = memory.get('usage', 0), memory.get('limit', 0)
            sample = {
                'cpu_percent': round(self.calculate_cpu_percent(stats), 2),
                'memory_usage': usage,
                'memory_percent': round(usage / limit * 100, 2) if limit else 0,
            }
            # The detector compares transfers in a sample, while Docker returns
            # cumulative counters. Rebaseline on first observation or reset.
            for direction in ('rx_bytes', 'tx_bytes'):
                total = sum(net.get(direction, 0) for net in (stats.get('networks') or {}).values())
                sample[f'network_{direction}'] = max(0, total - previous.get(direction, total))
                previous[direction] = total
            await event_queue.put({**self._event(container, 'stats'), 'stats': sample})
            await asyncio.sleep(interval)

    def calculate_cpu_percent(self, stats: Dict) -> float:
        """Calculate CPU percentage from Docker stats"""
        try:
            cpu_delta = stats['cpu_stats']['cpu_usage']['total_usage'] - \
                       stats['precpu_stats']['cpu_usage']['total_usage']
            system_delta = stats['cpu_stats']['system_cpu_usage'] - \
                          stats['precpu_stats']['system_cpu_usage']
            
            if system_delta > 0 and cpu_delta > 0:
                cpu_count = stats['cpu_stats'].get('online_cpus', 1)
                return (cpu_delta / system_delta) * cpu_count * 100.0
        except (KeyError, ZeroDivisionError):
            pass
        
        return 0.0
    
    def extract_student_id(self, container_name: str) -> str:
        """Extract student ID from container name (format: service-studentid)"""
        parts = container_name.rsplit('-', 1)
        return parts[1] if len(parts) == 2 else "unknown"
    
    def extract_service_name(self, container_name: str) -> str:
        """Extract service name from container name"""
        parts = container_name.rsplit('-', 1)
        return parts[0] if len(parts) == 2 else container_name
    
    async def start_monitoring(self, event_queue):
        """Reconcile live streams with the currently running containers."""
        tasks = {}
        interval = self.config['docker'].get('discovery_interval', 5)
        try:
            while not self._stop.is_set():
                try:
                    containers = await asyncio.to_thread(self.get_monitored_containers)
                except docker.errors.DockerException:
                    logger.exception("Docker discovery failed, retrying")
                else:
                    wanted = {
                        (c.id, reader): c for c in containers
                        for reader in (self.stream_logs, self.stream_stats)
                    }
                    for key, task in list(tasks.items()):
                        if key not in wanted or task.done():
                            tasks.pop(key)
                            task.cancel()
                            result, = await asyncio.gather(task, return_exceptions=True)
                            if isinstance(result, Exception):
                                logger.error("Docker stream failed for %s: %s", key[0], result)
                    for key, container in wanted.items():
                        if key not in tasks:
                            _, reader = key
                            tasks[key] = asyncio.create_task(reader(container, event_queue))

                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
        finally:
            for task in tasks.values():
                task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)
            if self.client is not None:
                await asyncio.to_thread(self.client.close)

    def stop_monitoring(self):
        self._stop.set()

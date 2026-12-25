"""Regression tests using fake Docker streams. No daemon required."""

import asyncio
import json
from threading import Event, get_ident
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock

from core.docker_collector import DockerCollector
from core.event_queue import EventQueue


class CollectorTest(IsolatedAsyncioTestCase):
    def setUp(self):
        config = {
            'docker': {'monitor_networks': ['vlan-*'], 'stats_interval': 0.01,
                       'discovery_interval': 0.02},
            'queue': {'max_size': 1, 'batch_size': 10, 'flush_interval': 0.1},
        }
        self.collector = DockerCollector(config)
        self.collector.client = Mock()
        self.queue = EventQueue(config)
        self.container = Mock()
        self.container.name = 'web-api-class-a'
        self.container.id = 'a' * 64
        self.container.attrs = {
            'Config': {'Env': ['STUDENT_ID=class-a']},
            'NetworkSettings': {'Networks': {'vlan-101': {}, 'vlan-102': {}}},
        }

    async def test_glob_matches_once(self):
        other = Mock(attrs={'NetworkSettings': {'Networks': {'private-vlan-101': {}}}})
        self.collector.client.containers.list.return_value = [self.container, other]
        self.assertEqual(self.collector.get_monitored_containers(), [self.container])

    async def test_log_is_json_safe_and_attributed(self):
        self.container.logs.return_value = iter([b' ', b'ready\x00\xff\n'])
        await self.collector.stream_logs(self.container, self.queue)
        event = json.loads(json.dumps(await self.queue.get()))
        self.assertEqual(event['log'], 'ready��')
        self.assertEqual(event['student_id'], 'class-a')
        self.assertEqual(event['service'], 'web-api')
        self.container.logs.assert_called_once_with(stream=True, follow=True, tail=0)

    async def test_stats_count_new_traffic_only(self):
        self.container.stats.side_effect = [
            {'networks': {'eth0': {'tx_bytes': total}}} for total in [300, 315, 0]
        ]
        poll = asyncio.create_task(self.collector.stream_stats(self.container, self.queue))
        try:
            tx = [(await self.queue.get())['stats']['network_tx_bytes'] for _ in range(3)]
            self.assertEqual(tx, [0, 15, 0])
        finally:
            poll.cancel()
            await asyncio.gather(poll, return_exceptions=True)

    async def test_new_container_and_shutdown_during_idle_log_read(self):
        entered, closed = Event(), Event()
        reader_threads = []

        class SilentStream:
            def __iter__(self):
                return self

            def __next__(self):
                reader_threads.append(get_ident())
                entered.set()
                closed.wait(timeout=3)
                raise StopIteration

            def close(self):
                closed.set()

        containers = []
        self.collector.client.containers.list.side_effect = lambda: list(containers)
        self.container.logs.return_value = SilentStream()
        self.container.stats.return_value = {}
        run = asyncio.create_task(self.collector.start_monitoring(self.queue))
        try:
            await asyncio.sleep(0.05)
            containers.append(self.container)
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            self.assertEqual((await self.queue.get())['type'], 'stats')
            self.assertFalse(closed.is_set())
            self.assertNotIn(get_ident(), reader_threads)
        finally:
            self.collector.stop_monitoring()
            await asyncio.wait_for(run, timeout=1)
        self.assertTrue(closed.is_set())
        self.collector.client.close.assert_called_once()

    async def test_queue_blocks_without_dropping_and_tracks_cancellation(self):
        await self.queue.put({'id': 1})
        waiting = asyncio.create_task(self.queue.put({'id': 2}))
        await asyncio.sleep(0)
        self.assertFalse(waiting.done())
        waiting.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiting
        self.assertEqual(await self.queue.get_batch(), [{'id': 1}])
        self.assertEqual(self.queue.get_stats()['events_dropped'], 1)

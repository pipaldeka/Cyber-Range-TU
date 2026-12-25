from unittest.mock import Mock, patch
import asyncio
import json

from main import UnifiedAgent


def test_failed_write_and_untrusted_matches_do_not_score():
    async def run():
        with patch("main.Database") as database, patch("main.DockerCollector"):
            agent = UnifiedAgent()
        db = database.return_value
        event = {"timestamp": "2026-01-01T00:00:00Z", "type": "log", "container_name": "app",
                 "student_id": "test", "log": "example"}
        agent.detector.analyze_log = Mock(return_value=[
            dict(type="flag", event=event, flag="example"),
            dict(type="exploit", event=event, name="example", severity="LOW", points=100),
        ])
        try:
            db.insert_event.return_value = None
            await agent.process_single_event(event)
            db.insert_alert.assert_not_called()
            db.insert_event.return_value = 1
            await agent.process_single_event(event)
            db.insert_alert.assert_called_once()
            db.insert_flag.assert_not_called()
            db.insert_score.assert_not_called()
            json.dumps(db.insert_event.call_args.args[0])
        finally:
            await agent.stop()
            await agent.stop()
        db.close.assert_called_once()

    asyncio.run(run())

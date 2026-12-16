from pathlib import Path
import json
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from desktop_metrics import DesktopMetrics, historical_planner_usage, model_attempt


class DesktopMetricsTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.metrics = DesktopMetrics(lambda: self.now)

    def test_clarification_does_not_restart_or_finish_clock(self):
        self.metrics.start("desktop")
        self.now = 8
        self.metrics.waiting("desktop")
        self.assertEqual(self.metrics.timer(), ("00:08", "Desktop · Waiting"))
        self.now = 12
        self.metrics.start("desktop")
        self.now = 19
        self.metrics.finish("desktop")
        self.now = 23
        self.assertEqual(self.metrics.timer(), ("00:19", "Desktop · Finished"))

    def test_phone_and_desktop_timers_are_independent(self):
        self.metrics.start("desktop")
        self.metrics.waiting("desktop")
        self.now = 10
        self.metrics.start("phone")
        self.now = 12
        self.assertEqual(self.metrics.timer(), ("00:02", "Phone · Running"))
        self.metrics.finish("phone")
        self.assertEqual(self.metrics.timer(), ("00:12", "Desktop · Waiting"))
        self.metrics.finish("desktop", "Stopped")
        self.now = 30
        self.metrics.start("desktop", fresh=True)
        self.assertEqual(self.metrics.timer(), ("00:00", "Desktop · Running"))

    def test_model_attempts_use_provider_identity_and_actual_units(self):
        lines = (
            "[LLM] role=planner model=chatgpt latency_ms=52 status=timeout category=TIMEOUT",
            "[LLM] role=planner model=nvidia/nemotron latency_ms=60 http=200 category=NONE",
            "[VOICE] Speech synthesized by heygen/heygen-voice-1-turbo (HTTP 200).",
            "Cached yeah via heygen/heygen-voice-1-turbo (HTTP 200).",
        )
        for line in lines:
            self.metrics.record(model_attempt(line))
        self.assertEqual(self.metrics.rows(), [
            ("ChatGPT", "1 call", 1), ("Nemotron", "1 call", 0),
            ("HeyGen Voice 1 Turbo", "2 clips", 0),
        ])
        self.assertIsNone(model_attempt("[LLM_MODEL_FAILOVER] from=chatgpt to=nemotron"))

    def test_historical_average_uses_terminal_task_counts_and_deduplicates_archives(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for archive, name, records in (
                ("logs", "one", [(3, "NEEDS_USER"), (6, "COMPLETED")]),
                ("archive", "one", [(6, "COMPLETED")]),
                ("logs", "two", [(2, "FAILED")]),
                ("logs", "open", [(12, "NEEDS_USER")]),
            ):
                folder = root / archive / "sessions" / name
                folder.mkdir(parents=True)
                rows = (json.dumps({"type": "EFFICIENCY", "detail": {
                    "planner_calls": count, "outcome": outcome,
                }}) for count, outcome in records)
                (folder / "events.jsonl").write_text("\n".join(rows), encoding="utf-8")
            self.assertEqual(historical_planner_usage(root / "logs", root / "archive"), (4, 2))

    def test_planner_requests_stay_with_their_task_across_clarifications(self):
        self.metrics.start("desktop")
        self.metrics.planner_request("desktop")
        self.metrics.waiting("desktop")
        self.metrics.start("phone")
        self.metrics.planner_request("phone")
        self.metrics.finish("phone")
        self.metrics.start("desktop")
        self.metrics.planner_request("desktop")
        self.assertEqual(self.metrics.planner_count(), 2)
        self.metrics.finish("desktop")
        self.metrics.start("desktop")
        self.assertEqual(self.metrics.planner_count(), 0)


if __name__ == "__main__":
    unittest.main()

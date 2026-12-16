from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
import chatgpt_brain as brain


class JournalMemoryTest(unittest.TestCase):
    def test_goal_and_failure_survive_restart_and_changed_log_is_replaced(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            logs = root / "logs"
            path = logs / "sessions/older/events.jsonl"
            path.parent.mkdir(parents=True)
            def write(message):
                rows = [{"type": "SESSION_STARTED", "detail": {"goal": "Reconcile violet invoices"}},
                        {"type": "PARTIAL_ANSWER", "message": message}]
                path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            write("Missing April receipt")
            with closing(sqlite3.connect(root / "memory.db")) as db, db:
                brain.refresh(db, logs)
            with closing(sqlite3.connect(root / "memory.db")) as db, db:
                goal = "GOAL:\nFind the violet invoice\nCURRENT_READY_STEP: planning"
                self.assertIn("Missing April receipt", brain.recall(db, goal)[0]["excerpt"])
                self.assertFalse(brain.recall(db, goal, "sessions/older"))
                write("Receipt found and verified")
                brain.refresh(db, logs)
                items = brain.recall(db, goal)
                self.assertIn("Receipt found and verified", items[0]["excerpt"])
                self.assertNotIn("Missing April receipt", str(items))
                unrelated = brain.recall(db, "What did you tell me just now?")
                self.assertIn("Receipt found and verified", unrelated[0]["excerpt"])
                self.assertEqual(unrelated[0]["recency"], 1)
                path.unlink()
                brain.refresh(db, logs)
                self.assertFalse(brain.recall(db, goal))


if __name__ == "__main__":
    unittest.main()

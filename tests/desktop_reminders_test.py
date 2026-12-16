from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))
from reminders import Reminders


class ReminderTests(unittest.TestCase):
    def test_scheduling(self):
        now = datetime(2026, 12, 16, 14, 0).timestamp()
        with tempfile.TemporaryDirectory() as folder, patch("reminders.time.time", return_value=now):
            reminders = Reminders(Path(folder) / "test.db")
            reminders.profile = Path(folder)
            for command, minutes, phone, body in [
                ("remind me after 25 min", 25, False, None),
                ("call me in 25 minutes", 25, True, None),
                ("call me today at 3:20 pm", 80, True, None),
                ("Hey Nova, remind me to go to class in 2 hrs", 120, False, "go to class"),
                ("Call me tomorrow at 9 AM to remind me to leave", 1140, True, "leave"),
                ("Remind me in 5m to go to lunch", 5, False, "go to lunch"),
            ]:
                with self.subTest(command=command):
                    self.assertIn("Reminder saved", reminders.command(command))
                    with reminders.connect() as db:
                        row = db.execute("SELECT * FROM reminders ORDER BY id DESC LIMIT 1").fetchone()
                    db.close()
                    self.assertEqual(row["due"], now + minutes * 60)
                    self.assertEqual(row["phone"], "scheduled" if phone else None)
                    self.assertTrue(row["body"])
                    if body:
                        self.assertEqual(row["body"], body)
            self.assertIsNone(reminders.command("call me Sam"))
            self.assertIn("future", reminders.command("call me today at 1 pm"))
            self.assertFalse(reminders.poll())

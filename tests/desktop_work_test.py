"""Exercise the Tk work tools with runtime protocol events, without provider calls."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from quick_overlay import Overlay


class DesktopWorkTests(unittest.TestCase):
    def setUp(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        with (
            patch("quick_overlay.tk.Tk", return_value=root),
            patch("quick_overlay.WakeListener"),
            patch("quick_overlay.CompletionNotification"),
            patch("quick_overlay.threading.Thread"),
            patch("quick_overlay.subprocess.Popen") as process_factory,
            patch.object(Overlay, "hook_keyboard", lambda app: setattr(app, "hook", None)),
            patch.object(Overlay, "show"),
        ):
            self.app = Overlay("fixture")
        self.process = process_factory.return_value
        self.process.poll.return_value = None
        self.addCleanup(lambda: root.after_cancel(self.app.tick_timer))
        self.event("[OVERLAY_READY]", {"pause_event": "Local\\NovaFixturePause"})
        self.process.stdin.reset_mock()

    def widgets(self, parent=None):
        if parent is None:
            parent = self.app.root
        for widget in parent.winfo_children():
            if widget.winfo_manager():
                yield widget
                yield from self.widgets(widget)

    def button(self, label):
        matches = [widget for widget in self.widgets()
                   if isinstance(widget, (tk.Button, ttk.Button)) and widget.cget("text") == label]
        self.assertEqual(len(matches), 1, f"Expected one button labeled {label!r}")
        return matches[0]

    def visible_copy(self):
        text = []
        for widget in self.widgets():
            if isinstance(widget, tk.Text):
                text.append(widget.get("1.0", "end-1c"))
            elif "text" in widget.keys():
                text.append(str(widget.cget("text")))
        return "\n".join(text)

    def event(self, tag, value):
        self.app.read_line(f"{tag} {json.dumps(value)}\n")
        self.app.handle_event(*self.app.events.get_nowait())
        self.app.root.update_idletasks()

    def draft(self):
        path = self.scratch / "café recap.md"
        markdown = "# Café recap\n\n- Launches at 14:05.\n- Keep `exact` formatting.\n"
        self.event("[OVERLAY_RESULT]", {
            "outcome": "NEEDS_USER",
            "question": "Review the Markdown draft before saving.",
            "question_reason": "MARKDOWN_DRAFT_REVIEW",
            "draft_review": {
                "id": "review-17",
                "path": str(path),
                "markdown": markdown,
                "sources": [{"title": "Café schedule", "url": "https://fixture.test/schedule"}],
            },
        })
        return path, markdown

    def test_review_shows_exact_markdown_destination_and_sources_before_single_dispatch(self):
        path, markdown = self.draft()
        visible = self.visible_copy()
        self.assertIn(str(path), visible)
        self.assertIn(markdown, visible)
        self.assertIn("Café schedule", visible)
        self.assertFalse(path.exists())
        approve = self.button("Approve & save")
        approve.invoke()
        if approve.winfo_exists():
            approve.invoke()
        self.process.stdin.write.assert_called_once_with(":draft approve review-17\n")
        self.assertFalse(path.exists(), "The overlay must leave writes to the runtime")

    def test_decline_is_bound_to_the_review_without_creating_a_file(self):
        path, _ = self.draft()
        self.button("Decline").invoke()
        self.process.stdin.write.assert_called_once_with(":draft decline review-17\n")
        self.assertFalse(path.exists())

    def test_receipt_displays_action_and_verification_separately(self):
        self.event("[OVERLAY_RESULT]", {
            "outcome": "PARTIAL_SUCCESS",
            "answer": "The form was submitted, but its result is unconfirmed.",
            "receipt": {
                "outcome": "PARTIAL_SUCCESS",
                "assurance": "DISPATCH_CONFIRMED",
                "steps": [{"text": "Located the registration form."}],
                "effects": [{"step": "Submit registration", "source": "Brave DOM", "assurance": "DISPATCH_CONFIRMED"}],
                "targets": [{"label": "Registration form", "url": "https://fixture.test/register"}],
                "issue": "No confirmation was observed.",
                "recovery": "Check the registration status before trying again.",
            },
        })
        visible = self.visible_copy()
        self.assertIn("Located the registration form.", visible)
        self.assertIn("Submit registration", visible)
        self.assertIn("Brave DOM", visible)
        self.assertIn("Dispatched. Outcome unconfirmed.", visible)
        self.assertIn("No confirmation was observed.", visible)
        self.assertIn("Check the registration status before trying again.", visible)
        self.app.notification.show.assert_not_called()

    def test_verified_save_receipt_opens_the_reviewed_file(self):
        saved = self.scratch / "verified.md"
        saved.write_text("# Reviewed content\n", encoding="utf-8")
        self.event("[OVERLAY_RESULT]", {
            "outcome": "COMPLETED",
            "answer": "Saved and verified the Markdown draft.",
            "receipt": {
                "outcome": "COMPLETED",
                "assurance": "EXACT",
                "effects": [{"step": "Markdown save", "source": "File read-back", "assurance": "EXACT"}],
                "targets": [{"label": saved.name, "path": str(saved), "kind": "saved_draft"}],
            },
        })
        self.assertIn("Verified by Nova.", self.visible_copy())
        self.assertIn("File read-back", self.visible_copy())
        with patch("desktop_work.os.startfile") as open_file:
            self.button("Open file").invoke()
            open_file.assert_called_once_with(saved)

    def test_activity_pause_waits_for_runtime_ack_then_resumes_current_task(self):
        self.app.set_state("busy")
        self.event("[OVERLAY_ACTIVITY]", {
            "source": "desktop",
            "target": "Fixture facts — Brave",
            "verified": "Read the timetable heading",
        })
        self.button("Activity").invoke()
        visible = self.visible_copy()
        self.assertIn("Fixture facts", visible)
        self.assertIn("Read the timetable heading", visible)
        with (
            patch("quick_overlay.kernel.OpenEventW", return_value=74) as open_event,
            patch("quick_overlay.kernel.SetEvent", return_value=True) as signal,
            patch("quick_overlay.kernel.CloseHandle"),
        ):
            self.button("Pause").invoke()
            open_event.assert_called_once_with(2, False, "Local\\NovaFixturePause")
            signal.assert_called_once_with(74)
        self.process.stdin.write.assert_not_called()
        self.event("[OVERLAY_RESULT]", {
            "outcome": "NEEDS_USER",
            "question": "Paused. Continue when ready.",
            "question_reason": "USER_PAUSE",
        })
        self.button("Resume").invoke()
        self.process.stdin.write.assert_called_once_with("c\n")

    def test_takeover_hides_only_after_pause_acknowledgement(self):
        self.app.set_state("busy")
        self.button("Activity").invoke()
        with (
            patch.object(self.app, "signal_named_event", return_value=True),
            patch.object(self.app, "hide") as hide,
        ):
            self.button("Take over").invoke()
            hide.assert_not_called()
            self.event("[OVERLAY_RESULT]", {
                "outcome": "NEEDS_USER",
                "question": "Paused. Continue when ready.",
                "question_reason": "USER_PAUSE",
            })
            hide.assert_called_once()
        self.process.stdin.write.assert_not_called()


if __name__ == "__main__":
    unittest.main()

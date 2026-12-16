"""Exercise native overlay behavior with captured runtime-style events."""

import base64
from pathlib import Path
import queue
import sys
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from desktop_metrics import DesktopMetrics
from desktop_island import DesktopIsland
from desktop_orb import DesktopOrb
from quick_overlay import Overlay


class DesktopOverlayTests(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.overlay = Overlay.__new__(Overlay)
        self.overlay.closing = False
        self.overlay.state = "busy"
        self.overlay.append = Mock()
        self.overlay.reminders = Mock()
        self.overlay.reminders.command.return_value = None
        self.overlay.info = Mock()
        self.overlay.set_state = Mock()
        self.overlay.set_activity = Mock()
        self.overlay.cancel_wait_cue = Mock()
        self.overlay.notification = Mock()
        self.overlay.activity_drawer = Mock()
        self.overlay.work = Mock()
        self.overlay.metrics = DesktopMetrics(clock=lambda: self.now)
        self.overlay.events = queue.Queue()

    def test_new_reminder_surfaces_once_and_dismiss_targets_displayed_id(self):
        app = self.overlay
        app.alert, app.alert_text, app.dismiss_alert, app.island = Mock(), Mock(), Mock(), Mock()
        app.due_ids = {4}
        older = dict(id=4, body="Earlier", due=100, phone=None)
        newer = dict(id=7, body="Latest", due=101, phone=None)
        app.reminders.poll.return_value = [older, newer]
        app.refresh_reminders()
        self.assertIn("Latest", app.alert_text.configure.call_args.kwargs["text"])
        app.island.reminders.assert_called_once_with(newer, 2, True)
        app.refresh_reminders()
        app.notification.show.assert_called_once()
        app.island.reminders.assert_called_with(newer, 2, False)
        app.reminders.command.return_value = "Dismissed"
        app.reminders.poll.return_value = [older]
        app.dismiss_alert.configure.call_args.kwargs["command"]()
        app.reminders.command.assert_called_once_with("dismiss reminder 7")
        app.island.reminders.assert_called_with(older, 1, False)

    def test_desktop_timer_runs_through_clarification_and_stops_at_completion(self):
        overlay = self.overlay
        self.prepare_composer()
        self.assertTrue(overlay.send())
        overlay.write.assert_called_once_with(":paste\nFind the report\n:end")
        self.now += 4
        overlay.handle_event("[OVERLAY_RESULT] ", '{"outcome":"NEEDS_USER","question":"Which report?"}')
        self.assertEqual(overlay.metrics.timer(), ("00:04", "Desktop · Waiting"))
        self.now += 3
        self.assertEqual(overlay.metrics.timer()[0], "00:07")
        self.assertTrue(overlay.send("The November report"))
        overlay.write.assert_called_with("a\nThe November report")
        self.now += 5
        overlay.handle_event("[OVERLAY_RESULT] ", '{"outcome":"COMPLETED","answer":"Found it"}')
        self.now += 30
        self.assertEqual(overlay.metrics.timer()[0], "00:12")
        self.assertTrue(overlay.send("One more task"))
        self.assertEqual(overlay.metrics.timer(), ("00:00", "Desktop · Running"))

    def test_failed_dispatch_leaves_timer_idle(self):
        self.prepare_composer()
        self.overlay.write.return_value = False
        self.assertFalse(self.overlay.send())
        self.assertEqual(self.overlay.metrics.timer(), ("—", "No task"))

    def test_enter_submits_and_shift_enter_leaves_newline_to_tk(self):
        self.overlay.send = Mock()
        self.assertIsNone(self.overlay.enter(SimpleNamespace(state=1)))
        self.overlay.send.assert_not_called()
        self.assertEqual(self.overlay.enter(SimpleNamespace(state=0)), "break")
        self.overlay.send.assert_called_once_with()

    def test_retryable_reply_resumes_the_existing_timer(self):
        overlay = self.overlay
        self.prepare_composer()
        self.assertTrue(overlay.send())
        self.now += 5
        overlay.handle_event("[OVERLAY_RESULT] ", '{"outcome":"RETRYABLE","retry":true,"message":"Try again"}')
        self.now += 2
        overlay.retry_request()
        overlay.write.assert_called_with("r")
        self.now += 3
        self.assertEqual(overlay.metrics.timer(), ("00:10", "Desktop · Running"))

    def test_start_fresh_cancels_elapsed_time_when_runtime_acknowledges_reset(self):
        overlay = self.overlay
        self.prepare_composer()
        overlay.request_stop = Mock(return_value=True)
        overlay.visible = False
        overlay.listen_voice = Mock()
        self.assertTrue(overlay.send())
        self.now += 3
        self.assertTrue(overlay.start_fresh())
        overlay.request_stop.assert_called_once_with()
        self.assertEqual(overlay.state, "resetting")
        overlay.handle_event("[OVERLAY_RESULT] ", '{"outcome":"CANCELLED"}')
        overlay.write.assert_called_with(":reset")
        self.now += 2
        overlay.handle_event("[OVERLAY_RESET] ", '{"text":"Ready for a new request.","ready":true}')
        self.now += 7
        self.assertEqual(overlay.metrics.timer()[0], "00:05")
        self.assertEqual(overlay.state, "idle")

    def prepare_composer(self):
        self.overlay.state = "idle"
        self.overlay.stop = None
        self.overlay.voice_session = False
        self.overlay.write = Mock(return_value=True)
        self.overlay.draft = Mock(return_value="Find the report")
        self.overlay.box = Mock()

        def set_state(state, **kwargs):
            self.overlay.state = state

        self.overlay.set_state.side_effect = set_state

    def test_phone_timer_runs_through_followup_and_stops_at_terminal_reply(self):
        overlay = self.overlay
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"user","text":"Find the report"}')
        self.now += 3
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"nova","text":"Which report?","awaiting":true}')
        self.now += 4
        self.assertEqual(overlay.metrics.timer(), ("00:07", "Phone · Waiting"))
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"user","text":"The November report"}')
        self.now += 2
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"nova","text":"Done","completed":true,"awaiting":false}')
        self.now += 10
        self.assertEqual(overlay.metrics.timer()[0], "00:09")
        overlay.notification.show.assert_called_once()

    def test_new_phone_goal_replaces_a_waiting_goal_timer(self):
        overlay = self.overlay
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"user","text":"First goal"}')
        self.now += 8
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"nova","text":"Which report?","awaiting":true}')
        overlay.handle_event("[OVERLAY_PHONE] ", '{"role":"user","text":"new goal: second","fresh":true}')
        self.assertEqual(overlay.metrics.timer(), ("00:00", "Phone · Running"))

    def test_model_usage_reads_real_protocol_and_ignores_unrelated_lines(self):
        overlay = self.overlay
        runtime_lines = (
            "[LLM] role=planner model=chatgpt latency_ms=35 status=timed out category=TIMEOUT\n",
            "> [LLM] role=planner model=nvidia/nemotron latency_ms=20 http=200 category=NONE\n",
            "[VOICE] Speech synthesized by heygen/tts (HTTP 200).\n",
            "[LLM_MODEL_FAILOVER] role=planner from=chatgpt to=nemotron\n",
        )
        for line in runtime_lines:
            overlay.read_line(line)
        while not overlay.events.empty():
            overlay.handle_event(*overlay.events.get_nowait())
        self.assertEqual(
            overlay.metrics.rows(),
            [("ChatGPT", "1 call", 1), ("Nemotron", "1 call", 0), ("Tts", "1 clip", 0)],
        )

    def test_planner_meter_reads_runtime_events_and_animates_toward_average(self):
        overlay = self.overlay
        overlay.phone_busy = False
        overlay.metrics.start("desktop")
        overlay.read_line("[PLANNER_IO] Stored exact planner input/output.\n")
        overlay.handle_event(*overlay.events.get_nowait())
        overlay.handle_event("usage-history", (5.0, 10))
        overlay.usage_fraction = 0
        overlay.animate_usage = True
        overlay.usage_text = Mock()
        overlay.draw_usage_bar = Mock()
        overlay.refresh_usage()
        overlay.usage_text.set.assert_called_once_with("Planner · 1 / 5.0 avg")
        self.assertGreater(overlay.usage_fraction, 0)
        self.assertLess(overlay.usage_fraction, .2)
        overlay.animate_usage = False
        overlay.refresh_usage()
        self.assertEqual(overlay.usage_fraction, .2)

class DesktopOrbTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.asset = Path(directory.name) / "nova-orb.gif"

    def create_orb(self):
        with patch("desktop_orb.ORB_ASSET", self.asset):
            return DesktopOrb(self.root, background="#0a1118", accent="#75e0d3", motion=lambda: False)

    def test_missing_or_invalid_gif_draws_placeholder(self):
        for content in (None, b"This is not a GIF"):
            with self.subTest(content=content):
                if content:
                    self.asset.write_bytes(content)
                orb = self.create_orb()
                self.assertFalse(orb.frames)
                self.assertGreater(len(orb.find_all()), 1)
                orb.destroy()

    def test_user_gif_is_loaded_and_reduced_motion_disables_animation(self):
        self.asset.write_bytes(base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"))
        orb = self.create_orb()
        self.assertEqual(len(orb.frames), 1)
        self.assertEqual(orb.type(orb.find_all()[0]), "image")
        orb.resume()
        self.assertIsNone(orb.animation)

    def test_builtin_orb_click_toggles_gaze_and_blink(self):
        orb = self.create_orb()
        self.assertIsNotNone(orb.body)
        with patch.object(orb, "winfo_pointerx", return_value=500):
            orb.toggle_tracking()
            self.assertTrue(orb.tracking)
            orb.draw_face(orb.hit + .05)
            self.assertGreater(orb.gaze[0], 0)
        orb.toggle_tracking()
        self.assertFalse(orb.tracking)
        orb.blink_started = orb.hit
        orb.draw_face(orb.blink_started + .085)
        _, top, _, bottom = orb.coords(orb.eyes[0])
        self.assertLess(bottom - top, 2)

    def test_idle_drift_and_each_clicks_ripples(self):
        orb = self.create_orb()
        orb.motion = lambda: True
        orb.draw_face(orb.started)
        first_position = orb.coords(orb.image_item)
        orb.draw_face(orb.started + .6)
        self.assertNotEqual(orb.coords(orb.image_item), first_position)

        with patch("desktop_orb.time.monotonic", return_value=orb.started + 1):
            orb.toggle_tracking()
        with patch("desktop_orb.time.monotonic", return_value=orb.started + 1.1):
            orb.toggle_tracking()
        self.assertFalse(orb.tracking)
        self.assertEqual(len(orb.ripples), 4)
        orb.draw_ripples(orb.started + 1.25)
        ring = orb.ripples[0][0]
        self.assertEqual(orb.itemcget(ring, "state"), "normal")
        self.assertGreater(orb.coords(ring)[2] - orb.coords(ring)[0], 64)
        orb.draw_ripples(orb.started + 2)
        self.assertFalse(orb.ripples)


class DesktopThemeTests(unittest.TestCase):
    def test_hover_frames_run_between_dashboard_ticks_and_reverse_cleanly(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SimpleNamespace(root=root, status=tk.StringVar(value="Ready"),
                              wake_status=tk.StringVar(value="Listening"), task_time=tk.StringVar())
        with patch("desktop_island.time.monotonic", return_value=10) as clock, (
            patch.object(tk.Toplevel, "winfo_pointerxy", return_value=(0, 300))
        ) as pointer:
            island = DesktopIsland(app, lambda: True)
            pointer.return_value = (root.winfo_screenwidth() // 2, 5)
            with (
                patch.object(island.window, "after", return_value="frame") as schedule,
                patch.object(island.window, "after_cancel") as cancel,
            ):
                island.enter(None)
                self.assertEqual(schedule.call_args.args[0], 7)
                clock.return_value += .007
                schedule.call_args.args[1]()
                self.assertGreater(island.size[0], 108)
                self.assertLess(island.size[0], 120)
                pointer.return_value = (0, 300)
                clock.return_value += .1
                island.update()
                cancel.assert_called_once_with("frame")
                clock.return_value += .25
                schedule.call_args.args[1]()
                self.assertEqual(island.size, (108, 18))
                self.assertIsNone(island.frame)
                self.assertFalse(island.precise_timer)

    def test_island_hover_pin_and_reminder_timeout_without_motion(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        app = SimpleNamespace(root=root, status=tk.StringVar(value="Ready"),
                              wake_status=tk.StringVar(value="Listening for Hey Nova"),
                              task_time=tk.StringVar(value="00:14"), reminder_reply=Mock())
        with patch("desktop_island.time.monotonic", return_value=100) as clock, (
            patch.object(tk.Toplevel, "winfo_pointerxy", return_value=(0, 300))
        ) as pointer:
            island = DesktopIsland(app, lambda: False)
            self.assertEqual(island.mode, "bar")
            pointer.return_value = (root.winfo_screenwidth() // 2, 5)
            island.update()
            self.assertEqual(island.mode, "status")
            island.click(None)
            island.pin(None)
            island.update()
            self.assertIsNone(island.pending)
            self.assertEqual(island.mode, "orb")
            pointer.return_value = (0, 300)
            island.pin(None)
            island.reminders(dict(id=9, body="Check notes", due=99), 2, True)
            clock.return_value = 111
            island.update()
            self.assertEqual(island.mode, "due")
            clock.return_value = 112
            island.update()
            self.assertEqual(island.mode, "bar")
            item, = island.canvas.find_withtag("label")
            self.assertEqual(island.canvas.itemcget(item, "text"), "2 due")
            island.pin(None)
            island.update()
            self.assertEqual(island.mode, "orb")
            item, = island.canvas.find_withtag("label")
            self.assertEqual(island.canvas.itemcget(item, "text"), "2 due")
            pointer.return_value = (root.winfo_screenwidth() // 2, 5)
            island.update()
            island.dismiss.invoke()
            app.reminder_reply.assert_called_once_with("dismiss reminder 9")

    def test_theme_button_recolors_chat_composer_and_orb_without_replacing_windows(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with (
            patch("quick_overlay.tk.Tk", return_value=root),
            patch("quick_overlay.WakeListener"),
            patch("quick_overlay.CompletionNotification"),
            patch("quick_overlay.threading.Thread"),
            patch("quick_overlay.subprocess.Popen"),
            patch.object(Overlay, "hook_keyboard", lambda self: setattr(self, "hook", None)),
            patch.object(Overlay, "show"),
        ):
            app = Overlay("fixture")
        widgets = (app.chat, app.box, app.orb, app.rail)
        dark = [widget.cget("background") for widget in widgets]
        app.theme_button.invoke()
        light = [widget.cget("background") for widget in widgets]
        self.assertTrue(all(before != after for before, after in zip(dark, light)))
        self.assertEqual(app.theme_button.cget("text"), "Dark mode")
        app.theme_button.invoke()
        self.assertEqual([widget.cget("background") for widget in widgets], dark)
        root.after_cancel(app.tick_timer)


if __name__ == "__main__":
    unittest.main()

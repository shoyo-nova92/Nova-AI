"""Top-edge Nova controls sharing the desktop overlay's live state."""
import ctypes
import time
import tkinter as tk
from tkinter import font

from desktop_orb import DesktopOrb, blend

BLACK = "#050507"
WHITE = "#fcfbff"
MUTED = "#b9b8cb"
LILAC = "#cec2ff"
CLEAR = "#010201"
FRAME_SECONDS = 1 / 144
WIDTH = 450


class DesktopIsland:
    def __init__(self, app, motion):
        self.app = app
        self.motion = motion()
        self.window = w = tk.Toplevel(app.root)
        w.withdraw()
        w.title("Nova Island")
        w.overrideredirect(True)
        w.attributes("-topmost", True, "-transparentcolor", CLEAR)
        self.canvas = tk.Canvas(w, bg=CLEAR, highlightthickness=0, cursor="hand2")
        self.canvas.pack(fill="both", expand=True)
        # Keep the native surface stationary. Color-keyed pixels pass clicks through.
        self.center = w.winfo_screenwidth() // 2
        w.geometry(f"{WIDTH}x130+{self.center - WIDTH // 2}+0")
        self.shapes = [make(0, 0, 0, 0, fill=BLACK, outline="")
                       for make in (self.canvas.create_rectangle, self.canvas.create_rectangle,
                                    self.canvas.create_oval, self.canvas.create_oval)]
        self.frame = None
        self.precise_timer = False
        w.bind("<Destroy>", self.stop_frames)
        self.orb = DesktopOrb(self.canvas, background=BLACK, accent=LILAC, motion=motion)
        self.orb.bind("<<NovaOrbTracking>>", self.track)
        self.dismiss = tk.Button(self.canvas, text="Dismiss", command=self.dismiss_current,
                                 font=("Segoe UI Semibold", -14), bg=LILAC, fg=BLACK,
                                 activebackground=WHITE, relief="flat", bd=0, cursor="hand2")
        self.bold = font.Font(root=w, family="Segoe UI", size=-18, weight="bold")
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<Double-Button-1>", self.pin)
        self.delay = ctypes.windll.user32.GetDoubleClickTime()
        self.pending = None
        self.pinned = self.hover = self.wait_exit = False
        self.until = self.leave_at = 0
        self.row = None
        self.count = 0
        self.mode = self.content = None
        self.size = (108, 18)
        self.canvas.bind("<Enter>", self.enter)
        self.update()
        w.deiconify()

    def enter(self, event):
        if not self.hover and not self.wait_exit:
            self.update()

    def stop_frames(self, event=None):
        if event and event.widget is not self.window:
            return
        if self.frame is not None:
            self.window.after_cancel(self.frame)
            self.frame = None
        if self.precise_timer:
            ctypes.windll.winmm.timeEndPeriod(1)
            self.precise_timer = False

    def animate(self):
        self.frame = None
        self.update()

    def track(self, event):
        self.app.orb.tracking = self.orb.tracking
        self.app.orb_tracking()

    def click(self, event):
        if self.pending is None:
            self.pending = self.window.after(self.delay, self.open_chat)

    def open_chat(self):
        self.pending = None
        self.until = 0
        self.wait_exit = True
        self.app.show()

    def pin(self, event):
        if self.pending is not None:
            self.window.after_cancel(self.pending)
            self.pending = None
        self.pinned = not self.pinned
        self.wait_exit = True
        self.until = 0

    def reminders(self, row, count, arrived):
        self.row, self.count = row, count
        if arrived:
            self.until = time.monotonic() + 12
            self.window.lift()
        elif not row:
            self.until = 0

    def dismiss_current(self):
        if self.row:
            self.app.reminder_reply(f"dismiss reminder {self.row['id']}")
            self.until = 0

    def update(self):
        now = time.monotonic()
        w = self.window
        x, y = w.winfo_pointerxy()
        width, height = self.size
        if abs(x - self.center) <= width // 2 and 0 <= y < height:
            self.leave_at = now + .09
            self.hover = not self.wait_exit
        elif now >= self.leave_at:
            self.hover = self.wait_exit = False

        if self.row and (now < self.until or self.hover):
            mode, target = "due", (450, 110)
        elif self.hover:
            mode, target = ("pinned", (420, 112)) if self.pinned else ("status", (338, 70))
        elif self.pinned:
            mode, target = "orb", (124, 130 if self.count else 112)
        else:
            mode, target = "bar", (108, 23 if self.count else 18)
        if mode != self.mode:
            self.stop_frames()
            self.mode = mode
            self.start = self.size
            self.changed = now
            self.content = None
            if mode not in ("orb", "pinned"):
                self.orb.place_forget()
            self.dismiss.place_forget()
            self.canvas.delete("label")
            if self.motion and self.start != target:
                self.precise_timer = ctypes.windll.winmm.timeBeginPeriod(1) == 0
        elif self.frame is not None:
            return
        elapsed = now - self.changed
        progress = min(1, elapsed / .20) if self.motion else 1
        ease = (1 - progress)**3 * (1 + 3 * progress)
        size = tuple(round(b + (a - b) * ease) for a, b in zip(self.start, target))
        if size != self.size or self.content is None:
            self.size = size
            width, height = size
            c = self.canvas
            left = (WIDTH - width) // 2
            right = left + width
            radius = min(23, height - 2)
            top, base, start, end = self.shapes
            c.coords(top, left, 0, right, height-radius)
            c.coords(base, left+radius, 0, right-radius, height)
            c.coords(start, left, height-2*radius, left+2*radius, height)
            c.coords(end, right-2*radius, height-2*radius, right, height)
            self.content = None
        if size == target:
            self.stop_frames()
            self.draw()
        else:
            if mode in ("status", "pinned") and size[0] >= target[0] - 22:
                self.draw(min(1, (size[0] - target[0] + 22) / 22))
            # Anchor deadlines to the transition start so rendering time doesn't accumulate.
            deadline = self.changed + (round(elapsed / FRAME_SECONDS) + 1) * FRAME_SECONDS
            delay = max(1, round((deadline - time.monotonic()) * 1000))
            self.frame = w.after(delay, self.animate)

    def draw(self, opacity=1):
        app = self.app
        body = self.row["body"] if self.row else ""
        due = self.row["due"] if self.row else None
        content = (self.count, body, due, app.status.get(), app.wake_status.get(), app.task_time.get(), opacity)
        if content == self.content:
            return
        self.content = content
        c = self.canvas
        c.delete("label")

        def label(x, y, text, face, color=WHITE, anchor="w"):
            if opacity < 1:
                color = blend(BLACK, color, opacity)
            c.create_text(x, y, text=text, font=face, fill=color, anchor=anchor, tags="label")

        small = ("Segoe UI", -13)
        if self.mode == "bar":
            if self.count:
                label(54, 11, f"{self.count} due", small, LILAC, "center")
            else:
                c.create_line(39, 9, 69, 9, fill="#666574", width=2, capstyle="round", tags="label")
        elif self.mode in ("orb", "pinned"):
            self.orb.place(relx=.5, anchor="n", y=0)
            if self.count:
                label(62, 116, f"{self.count} due", small, LILAC, "center")
            if self.mode == "pinned":
                label(24, 54, app.status.get(), self.bold)
                label(396, 43, app.task_time.get(), ("Consolas", -17), LILAC, "e")
                label(396, 68, "Open Nova", small, MUTED, "e")
        elif self.mode == "status":
            label(22, 22, app.status.get(), self.bold)
            label(316, 22, app.task_time.get(), ("Consolas", -17), LILAC, "e")
            label(22, 47, app.wake_status.get(), small, MUTED)
            label(316, 47, "Open Nova", small, LILAC, "e")
        else:
            when = time.strftime("%I:%M %p", time.localtime(self.row["due"]))
            label(22, 22, f"Reminder   /   {when}   ·   {self.count} due", small, LILAC)
            remaining = " ".join(body.split())
            for y in (51, 77):
                end = min(60, len(remaining))
                while end and self.bold.measure(remaining[:end]) > 290:
                    end -= 1
                if end < len(remaining):
                    space = remaining.rfind(" ", 0, end + 1)
                    if space > 0:
                        end = space
                line, remaining = remaining[:end], remaining[end:].strip()
                label(22, y, line + ("…" if remaining and y == 77 else ""), self.bold)
            self.dismiss.place(x=337, y=39, width=91, height=36)
        c.move("label", (WIDTH - self.size[0]) // 2, 0)

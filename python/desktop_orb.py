"""The welcome mark and its optional local animation."""

import math
from pathlib import Path
import random
import time
import tkinter as tk


ORB_ASSET = Path(__file__).resolve().parents[1] / "assets" / "nova-orb.gif"
ORB_BODY = ORB_ASSET.with_name("nova-orb-body.png")
SIZE = 108
RIPPLE_DURATION = .64


def blend(background, foreground, fraction):
    channels = (
        round(int(background[index:index + 2], 16) * (1 - fraction)
              + int(foreground[index:index + 2], 16) * fraction)
        for index in (1, 3, 5)
    )
    return "#" + "".join(f"{channel:02x}" for channel in channels)


class DesktopOrb(tk.Canvas):
    def __init__(self, parent, *, background, accent, motion):
        super().__init__(parent, width=SIZE, height=SIZE, background=background,
                         borderwidth=0, highlightthickness=1, highlightbackground=background,
                         highlightcolor=accent, takefocus=True, cursor="hand2")
        self.motion = motion
        self.frames = []
        self.frame_index = 0
        self.max_frames = 1
        self.animation = None
        self.image_item = None
        self.body = None
        self.eyes = []
        self.tracking = False
        self.gaze = [0.0, 0.0]
        self.hit = None
        self.started = time.monotonic()
        self.next_blink = self.started + random.uniform(1.7, 3.0)
        self.blink_started = None
        self.ripples = []
        self.flash = None
        try:
            if ORB_ASSET.is_file() and ORB_ASSET.stat().st_size <= 4 * 1024 * 1024:
                self.frames.append(self.load_frame(0))
                self.max_frames = 180
        except (OSError, tk.TclError):
            pass
        if not self.frames:
            try:
                self.body = tk.PhotoImage(master=self, file=ORB_BODY).subsample(2)
            except (OSError, tk.TclError):
                pass
        self.bind("<Button-1>", self.toggle_tracking)
        self.bind("<space>", self.toggle_tracking)
        self.bind("<Return>", self.toggle_tracking)
        self.paint(background, accent)
        self.bind("<Map>", self.resume)
        self.bind("<Unmap>", self.pause)
        self.bind("<Destroy>", self.pause)

    def load_frame(self, index):
        frame = tk.PhotoImage(master=self, file=ORB_ASSET, format=f"gif -index {index}")
        scale = math.ceil(max(frame.width(), frame.height()) / SIZE)
        return frame.subsample(scale) if scale > 1 else frame

    def paint(self, background, accent):
        self.background, self.accent = background, accent
        self.configure(background=background, highlightbackground=background, highlightcolor=accent)
        self.delete("all")
        self.ripples.clear()
        if self.frames:
            self.image_item = self.create_image(SIZE / 2, SIZE / 2, image=self.frames[self.frame_index])
            return
        if self.body:
            center = SIZE / 2
            self.image_item = self.create_image(center, center, image=self.body)
            self.eyes = [self.create_oval(0, 0, 0, 0, fill="#fcf5ff", outline="") for _ in range(2)]
            self.draw_face(time.monotonic(), animated=self.motion())
            return
        center = SIZE / 2
        for radius in range(53, 34, -1):
            intensity = 0.02 + (1 - (radius - 35) / 18) ** 2 * 0.2
            self.create_oval(center - radius, center - radius, center + radius, center + radius,
                             fill=blend(background, accent, intensity), outline="")
        self.create_oval(21, 21, 91, 91, fill=blend(background, accent, .055),
                         outline=blend(background, accent, .82), width=2)
        self.create_oval(27, 27, 85, 85, outline=blend(background, accent, .36))
        self.create_arc(27, 27, 85, 85, start=40, extent=69, style="arc", outline=accent, width=2)
        self.create_arc(27, 27, 85, 85, start=218, extent=42, style="arc",
                        outline=blend(background, accent, .72), width=2)
        for radius in range(21, 0, -1):
            color = blend(background, accent, .10 + (1 - radius / 22) ** 2 * .53)
            self.create_oval(center - radius, center - radius, center + radius, center + radius,
                             fill=color, outline="")
        self.create_line(56, 43, 56, 69, fill=accent, width=1)
        self.create_line(43, 56, 69, 56, fill=accent, width=1)
        self.create_oval(53, 53, 59, 59, fill=accent, outline="")

    def resume(self, _event=None):
        if self.animation is None and self.motion():
            if self.body:
                self.animation = self.after(33, self.animate_face)
            elif self.max_frames > 1:
                self.animation = self.after(80, self.advance)
            elif self.ripples:
                self.animation = self.after(33, self.animate_ripples)

    def toggle_tracking(self, _event=None):
        now = time.monotonic()
        if self.body:
            self.tracking = not self.tracking
            self.hit = now
            self.event_generate("<<NovaOrbTracking>>")
        if self.motion():
            center = SIZE / 2
            for delay in (0, .12):
                ring = self.create_oval(center, center, center, center, width=2, state="hidden")
                self.ripples.append((ring, now + delay))
            self.resume()
        else:
            self.configure(highlightbackground=self.accent)
            if self.flash is not None:
                self.after_cancel(self.flash)
            self.flash = self.after(150, self.clear_flash)
        return "break"

    def clear_flash(self):
        self.flash = None
        if self.winfo_exists():
            self.configure(highlightbackground=self.background)

    def animate_face(self):
        self.animation = None
        now = time.monotonic()
        if now >= self.next_blink:
            self.blink_started = now
            self.next_blink = now + random.uniform(2.1, 4.8)
        self.draw_face(now)
        self.draw_ripples(now)
        self.resume()

    def draw_face(self, now, *, animated=True):
        center = SIZE / 2
        phase = now - self.started
        drift_x = 3.3 * math.sin(phase * 1.7) if animated else 0
        drift_y = 4.0 * math.sin(phase * 2.1) if animated else 0
        hit_offset = 0
        if self.hit is not None:
            elapsed = now - self.hit
            if elapsed < .65:
                hit_offset = 12 * math.sin(30 * elapsed) * math.exp(-7 * elapsed)
            else:
                self.hit = None
        target = (2.5 * math.sin(phase * 1.1), 0) if animated else (0, 0)
        if self.tracking:
            x = self.winfo_pointerx() - self.winfo_rootx() - center
            y = self.winfo_pointery() - self.winfo_rooty() - center
            distance = max(75, math.hypot(x, y))
            target = 9 * x / distance, 6 * y / distance
        for axis in range(2):
            self.gaze[axis] += (target[axis] - self.gaze[axis]) * .28
        openness = 1
        if self.blink_started is not None:
            blink = (now - self.blink_started) / .21
            openness = 1 - .89 * math.sin(math.pi * blink) if blink < 1 else 1
        self.coords(self.image_item, center + drift_x + hit_offset, center + drift_y)
        for eye, offset in zip(self.eyes, (-11.5, 11.5)):
            x = center + offset + drift_x + hit_offset + self.gaze[0]
            y = center - 9.5 + drift_y + self.gaze[1]
            self.coords(eye, x - 3.4, y - 5.4 * openness, x + 3.4, y + 5.4 * openness)

    def draw_ripples(self, now):
        center = SIZE / 2
        remaining = []
        for ring, start in self.ripples:
            phase = (now - start) / RIPPLE_DURATION
            if phase >= 1:
                self.delete(ring)
                continue
            remaining.append((ring, start))
            if phase < 0:
                continue
            radius = 32 + 20 * (1 - (1 - phase) ** 2)
            self.coords(ring, center - radius, center - radius, center + radius, center + radius)
            self.itemconfigure(ring, state="normal", outline=blend(self.background, self.accent, .8 * (1 - phase)))
        self.ripples = remaining

    def animate_ripples(self):
        self.animation = None
        self.draw_ripples(time.monotonic())
        self.resume()

    def pause(self, _event=None):
        if self.flash is not None:
            self.after_cancel(self.flash)
            self.clear_flash()
        if self.animation is not None:
            self.after_cancel(self.animation)
            self.animation = None

    def advance(self):
        self.animation = None
        if not self.winfo_viewable() or not self.motion():
            return
        index = (self.frame_index + 1) % self.max_frames
        if index == len(self.frames):
            try:
                self.frames.append(self.load_frame(index))
            except tk.TclError:
                self.max_frames = len(self.frames)
                index = 0
        self.frame_index = index
        self.itemconfigure(self.image_item, image=self.frames[index])
        self.draw_ripples(time.monotonic())
        self.resume()

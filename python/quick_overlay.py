"""Nova desktop chat and its local runtime on Windows."""
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from uuid import UUID

win = ct.windll.user32
win.SetProcessDPIAware()
win.GetForegroundWindow.restype = wt.HWND
win.GetAncestor.argtypes = [wt.HWND, wt.UINT]
win.GetAncestor.restype = wt.HWND
win.SetForegroundWindow.argtypes = [wt.HWND]
kernel = ct.windll.kernel32
kernel.OpenEventW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
kernel.OpenEventW.restype = wt.HANDLE
kernel.SetEvent.argtypes = [wt.HANDLE]
kernel.SetEvent.restype = wt.BOOL
kernel.CloseHandle.argtypes = [wt.HANDLE]

SURFACE = "#eef3f9"
PAPER = "#ffffff"
HEADER = "#152944"
INK = "#142a42"
MUTED = "#4b6078"
LINE = "#ccd7e5"
BLUE = "#235b97"
PALE_BLUE = "#e9f2fc"
TEXT_FONT = ("Segoe UI", 12)
MIC_ICON, STOP_ICON, SEND_ICON = "", "", ""
DARK_COLORS = {SURFACE:"#101924", PAPER:"#182535", HEADER:"#0b1725",
               INK:"#e6f1fd", MUTED:"#a6bbd1", LINE:"#33485e",
               BLUE:"#83c6ff", PALE_BLUE:"#223d58"}

PROTOCOL = ("[OVERLAY_READY] ", "[OVERLAY_RESULT] ", "[OVERLAY_PHONE] ",
            "[OVERLAY_RESET] ", "[OVERLAY_ACTION] ", "[OVERLAY_MOVE] ", "[OVERLAY_CLICK] ")
PROGRESS = ("[EXPLORING] ", "[STRATEGY_CHANGED] ", "[DEPENDENCY_RETRY] ", "[PAUSE_REQUESTED] ")


class VirtualDesktopManager:
    """Use the documented Windows shell interface on the Tk thread."""

    def __enter__(self):
        self.ole = ct.windll.ole32
        self.ole.CoInitializeEx.restype = ct.c_long
        self.initialized = self.ole.CoInitializeEx(None, 2) >= 0
        clsid = (ct.c_ubyte * 16).from_buffer_copy(UUID("aa509086-5ca9-4c25-8f95-589d3c07b48a").bytes_le)
        iid = (ct.c_ubyte * 16).from_buffer_copy(UUID("a5cd92ff-29be-454c-8d04-d82879fb3f1b").bytes_le)
        self.interface = ct.c_void_p()
        self.ole.CoCreateInstance.restype = ct.c_long
        self.ole.CoCreateInstance(ct.byref(clsid), None, 1, ct.byref(iid), ct.byref(self.interface))
        return self

    def method(self, index, result, *arguments):
        table = ct.cast(self.interface, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        return ct.WINFUNCTYPE(result, ct.c_void_p, *arguments)(table[index])

    def follow(self, window, foreground):
        if not self.interface or not window or not foreground or window == foreground:
            return
        current = wt.BOOL()
        is_current = self.method(3, ct.c_long, wt.HWND, ct.POINTER(wt.BOOL))
        if is_current(self.interface, window, ct.byref(current)) == 0 and current.value:
            return
        desktop = (ct.c_ubyte * 16)()
        get_desktop = self.method(4, ct.c_long, wt.HWND, ct.c_void_p)
        move = self.method(5, ct.c_long, wt.HWND, ct.c_void_p)
        if get_desktop(self.interface, foreground, ct.byref(desktop)) == 0:
            hr = move(self.interface, window, ct.byref(desktop))
            if hr < 0:
                print(f"[OVERLAY] Windows rejected the virtual desktop move (0x{hr & 0xffffffff:08X}).", flush=True)

    def __exit__(self, *args):
        if self.interface:
            self.method(2, wt.ULONG)(self.interface)
        if self.initialized:
            self.ole.CoUninitialize()


class GuiInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD)] + [
        (name, wt.HWND) for name in ("active", "focus", "capture", "menu", "move", "caret")
    ] + [("rect", wt.RECT)]


def typing():
    info = GuiInfo()
    info.size = ct.sizeof(info)
    if not win.GetGUIThreadInfo(0, ct.byref(info)):
        return False
    name = ct.create_unicode_buffer(256)
    if info.focus:
        win.GetClassNameW(wt.HWND(info.focus), name, 256)
    return bool(info.caret) or "edit" in name.value.lower()


class Overlay:
    def __init__(self, exe):
        self.root = r = tk.Tk()
        r.title("Nova")
        r.geometry("900x650")
        r.minsize(570, 440)
        r.configure(bg=SURFACE)
        r.protocol("WM_DELETE_WINDOW", self.close)
        r.bind("<Escape>", self.escape)
        r.bind("<Control-l>", self.focus_prompt)
        self.events = queue.Queue()
        self.state = "starting"
        self.reset_event = None
        self.reset_forwarded = False
        self.question_reason = ""
        self.phone_busy = False
        self.activity = {"local": "", "phone": ""}
        self.stop = None
        self.model = None
        self.visible = False
        self.closing = False
        self.previous = None
        self.down = set()
        self.tap = 0
        self.target = None
        self.position = None
        self.animation = 0

        self.build_chat()
        self.pointer = tk.Toplevel(r)
        self.pointer.withdraw()
        self.pointer.overrideredirect(True)
        self.pointer.attributes("-topmost", True, "-transparentcolor", "#010101")
        self.canvas = tk.Canvas(self.pointer, width=160, height=38, bg="#010101", highlightthickness=0)
        self.canvas.pack()
        self.proc = None
        try:
            self.proc = subprocess.Popen(
                [exe, "--overlay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,
                env=dict(os.environ, NOVA_OVERLAY_POINTER="1"),
            )
        except OSError as error:
            self.append("Nova", f"Couldn't start the Nova runtime. {error}")
            self.set_state("offline")
        else:
            threading.Thread(target=self.read, daemon=True).start()
        self.hook_keyboard()
        self.show()
        r.after(35, self.tick)

    def build_chat(self):
        r = self.root
        style = ttk.Style(r)
        style.theme_use("clam")
        style.configure("Nova.TButton", background=PAPER, foreground=INK,
                        bordercolor=LINE, font=("Segoe UI Semibold", 10), padding=(13, 7))
        style.map("Nova.TButton", background=[("active", PALE_BLUE), ("disabled", SURFACE)],
                  foreground=[("disabled", "#7a8ca0")])
        style.configure("Send.TButton", background=BLUE, foreground=PAPER,
                        bordercolor=BLUE, font=("Segoe UI Semibold", 10), padding=(18, 7))
        style.map("Send.TButton", background=[("active", "#174775"), ("disabled", "#d7e1ee")],
                  foreground=[("disabled", MUTED)])

        header = tk.Frame(r, bg=HEADER, padx=25, pady=15)
        header.pack(fill="x")
        tk.Label(header, text="Nova", bg=HEADER, fg=PAPER,
                 font=("Segoe UI Semibold", 26)).pack(side="left")
        self.phone_status = tk.StringVar()
        tk.Label(header, textvariable=self.phone_status, bg=HEADER, fg="#b9d1ed",
                 font=("Segoe UI", 10)).pack(side="left", padx=(15, 0))
        controls = tk.Frame(header, bg=HEADER)
        controls.pack(side="right")
        self.status = tk.StringVar(value="Starting")
        tk.Label(controls, textvariable=self.status, bg=HEADER, fg="#e4edf8",
                 font=("Segoe UI Semibold", 10)).pack(side="left", padx=(0, 15))
        self.new = ttk.Button(controls, text="Start fresh", style="Nova.TButton", command=self.start_fresh)
        self.new.pack(side="left")
        self.dark = False
        self.theme_button = ttk.Button(controls, text="Dark mode", style="Nova.TButton", command=self.toggle_theme)
        self.theme_button.pack(side="left", padx=(8, 0))
        self.new.state(["disabled"])

        main = tk.Frame(r, bg=SURFACE, padx=24, pady=18)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        conversation = tk.Frame(main, bg=PAPER, highlightthickness=1, highlightbackground=LINE)
        conversation.grid(row=0, column=0, sticky="nsew")
        conversation.rowconfigure(0, weight=1)
        conversation.columnconfigure(0, weight=1)
        self.chat = tk.Text(conversation, wrap="word", font=TEXT_FONT,
                            bg=PAPER, fg=INK, padx=22, pady=15,
                            bd=0, highlightthickness=0, cursor="xterm", state="disabled")
        scroll = ttk.Scrollbar(conversation, orient="vertical", command=self.chat.yview)
        self.chat.configure(yscrollcommand=scroll.set)
        self.chat.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        self.chat.tag_configure("role", foreground=BLUE, font=("Segoe UI Semibold", 10),
                                spacing1=6, spacing3=4)
        self.chat.tag_configure("text", spacing2=3, spacing3=12)
        self.chat.tag_configure("welcome", foreground=MUTED, font=("Segoe UI", 15), spacing1=12)
        self.welcome = True
        self.chat.configure(state="normal")
        self.chat.insert("1.0", "What would you like Nova to do?", "welcome")
        self.chat.configure(state="disabled")

        compose = tk.Frame(main, bg=SURFACE)
        compose.grid(row=1, column=0, sticky="ew", pady=(14, 0))
        compose.columnconfigure(0, weight=1)
        self.prompt_title = tk.StringVar(value="Message Nova")
        tk.Label(compose, textvariable=self.prompt_title, bg=SURFACE, fg=INK,
                 font=("Segoe UI Semibold", 11)).grid(row=0, column=0, sticky="w", pady=(0, 5))
        self.activity_text = tk.StringVar()
        activity_label = tk.Label(compose, textvariable=self.activity_text, bg=PALE_BLUE, fg=INK,
                                  font=("Segoe UI Semibold", 10), padx=10, pady=6,
                                  anchor="w", justify="left")
        activity_label.grid(row=1, column=0, sticky="ew", pady=(0, 5))
        activity_label.grid_remove()
        self.activity_label = activity_label
        compose.bind("<Configure>", lambda event: activity_label.configure(wraplength=max(1, event.width - 20)))
        self.box = tk.Text(compose, width=1, height=3, wrap="word", undo=True, font=TEXT_FONT,
                           bg=PAPER, fg=INK, insertbackground=INK, relief="flat", padx=11, pady=8,
                           highlightthickness=1, highlightbackground=LINE, highlightcolor=BLUE)
        self.box.grid(row=2, column=0, sticky="ew")
        self.box.bind("<Return>", self.enter)
        self.box.bind("<<Modified>>", self.draft_changed)

        toolbar = tk.Frame(compose, bg=SURFACE)
        toolbar.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        self.info = tk.StringVar(value="Shift+Enter for a new line")
        tk.Label(toolbar, textvariable=self.info, bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 10), wraplength=250,
                 justify="left").pack(side="left")
        style.configure("Mic.TButton", font=("Segoe MDL2 Assets", 15), padding=(12, 9))
        style.configure("Send.TButton", font=("Segoe MDL2 Assets", 15), padding=(12, 9))
        self.send_button = ttk.Button(toolbar, text=SEND_ICON, command=self.send, style="Send.TButton")
        self.send_button.pack(side="right")
        self.mic = ttk.Button(toolbar, text=MIC_ICON, command=self.dictate, style="Mic.TButton")
        self.mic.pack(side="right", padx=(0, 8))
        self.retry = ttk.Button(toolbar, text="Retry", command=self.retry_request, style="Nova.TButton")
        for button, hint in ((self.mic, "Start or stop dictation"), (self.send_button, "Send message · Enter")):
            button.bind("<Enter>", lambda _event, text=hint: self.show_button_hint(text))
            button.bind("<Leave>", lambda _event, text=hint: self.clear_button_hint(text))
            button.bind("<FocusIn>", lambda _event, text=hint: self.show_button_hint(text))
            button.bind("<FocusOut>", lambda _event, text=hint: self.clear_button_hint(text))
        self.set_state("starting")
        self.theme_options = []
        self.collect_theme_options(r)
        self.apply_theme()

    def show_button_hint(self, hint):
        if not self.stop and self.info.get() == "Shift+Enter for a new line":
            self.info.set(hint)

    def clear_button_hint(self, hint):
        if self.info.get() == hint:
            self.info.set("Shift+Enter for a new line")

    def collect_theme_options(self, widget):
        for option in ("background", "foreground", "insertbackground", "highlightbackground", "highlightcolor"):
            if option in widget.keys():
                color = widget.cget(option)
                if color in DARK_COLORS and not (option == "foreground" and color == PAPER):
                    self.theme_options.append((widget, option, color))
        for child in widget.winfo_children():
            self.collect_theme_options(child)

    def toggle_theme(self):
        self.dark = not self.dark
        self.apply_theme()

    def apply_theme(self):
        palette = DARK_COLORS if self.dark else {}
        color = lambda value: palette.get(value, value)
        for widget, option, original in self.theme_options:
            widget.configure(**{option: color(original)})
        self.chat.tag_configure("role", foreground=color(BLUE))
        self.chat.tag_configure("welcome", foreground=color(MUTED))
        style = ttk.Style(self.root)
        for name in ("Nova.TButton", "Mic.TButton"):
            style.configure(name, background=color(PAPER), foreground=color(INK), bordercolor=color(LINE))
            style.map(name, background=[("active", color(PALE_BLUE)), ("disabled", color(SURFACE))],
                      foreground=[("disabled", color(MUTED))])
        style.configure("Send.TButton", background=color(BLUE), foreground="#101924" if self.dark else PAPER,
                        bordercolor=color(BLUE))
        style.map("Send.TButton", background=[("active", "#acd9ff" if self.dark else "#174775"),
                  ("disabled", color(LINE))], foreground=[("disabled", color(MUTED))])
        style.configure("Vertical.TScrollbar", background=color(LINE), troughcolor=color(SURFACE),
                        bordercolor=color(SURFACE), arrowcolor=color(INK))
        self.theme_button.configure(text="Light mode" if self.dark else "Dark mode")

    def append(self, role, text):
        if not text or not text.strip():
            return
        at_bottom = self.chat.yview()[1] >= 0.995
        self.chat.configure(state="normal")
        if self.welcome:
            self.chat.delete("1.0", "end")
            self.welcome = False
        self.chat.insert("end", role + "\n", "role")
        self.chat.insert("end", text.rstrip() + "\n", "text")
        self.chat.configure(state="disabled")
        if at_bottom:
            self.chat.see("end")

    def set_state(self, state, retry=False):
        self.state = state
        self.refresh_activity()
        self.prompt_title.set("Answer Nova" if state == "question" else "Message Nova")
        if retry and state in ("result", "question"):
            self.retry.pack(side="right", padx=(0, 8))
        else:
            self.retry.pack_forget()
        self.update_send()

    def refresh_activity(self):
        status = {"starting": "Starting", "idle": "Ready", "busy": "Working",
                  "question": "Waiting for your answer", "result": "Ready",
                  "resetting": "Stopping", "offline": "Offline"}
        if self.state == "resetting":
            detail = "Stopping the current task"
        elif self.phone_busy and self.state != "offline":
            detail = self.activity["phone"]
        elif self.state == "busy":
            detail = self.activity["local"]
        else:
            detail = ""
        self.status.set("Working" if self.phone_busy and self.state not in ("resetting", "offline") else status[self.state])
        self.activity_text.set(detail)
        if detail:
            self.activity_label.grid()
        else:
            self.activity_label.grid_remove()
        reset_available = self.state in ("busy", "question", "result") or (self.state == "idle" and self.phone_busy)
        self.new.state(["!disabled"] if reset_available else ["disabled"])

    def set_activity(self, source, text):
        one_line = " ".join(text.split())
        self.activity[source] = one_line if len(one_line) <= 130 else one_line[:129].rstrip() + "…"
        self.refresh_activity()

    def update_send(self):
        text = self.draft()
        available = self.state in ("idle", "question", "result") or (
            self.state == "busy" and self.is_reset(text)
        )
        self.send_button.state(["!disabled"] if text and available and not self.stop else ["disabled"])
        self.mic.state(["disabled"] if self.state in ("starting", "resetting", "offline") else ["!disabled"])

    def draft(self):
        return self.box.get("1.0", "end-1c").strip()

    def draft_changed(self, _event):
        if self.box.edit_modified():
            self.box.edit_modified(False)
            self.update_send()

    def read(self):
        try:
            log_path = Path("logs") / "desktop-ui.log"
            log_path.parent.mkdir(exist_ok=True)
            with log_path.open("w", encoding="utf-8", buffering=1) as log:
                for line in self.proc.stdout:
                    log.write(line)
                    self.read_line(line)
        except OSError:
            for line in self.proc.stdout:
                self.read_line(line)
        finally:
            self.events.put(("exit", self.proc.wait()))

    def read_line(self, line):
        # The console can write a prompt without a newline while a phone turn arrives.
        for prompt in ("> ", "Your answer: ", "Your guidance: "):
            if line.startswith(prompt):
                line = line[len(prompt):]
                break
        for prefix in PROTOCOL + PROGRESS:
            if line.startswith(prefix):
                self.events.put((prefix, line[len(prefix):].strip()))
                return
        if line.startswith("[NOVA INPUT]"):
            self.events.put(("input", ""))

    def show(self):
        foreground = win.GetForegroundWindow()
        if foreground and foreground != self.window_handle():
            self.previous = foreground
        self.root.deiconify()
        self.root.update_idletasks()
        hwnd = self.window_handle()
        with VirtualDesktopManager() as desktops:
            desktops.follow(hwnd, self.previous)
        self.root.lift()
        win.SetForegroundWindow(hwnd)
        self.box.focus_force()
        self.visible = True

    def window_handle(self):
        return win.GetAncestor(self.root.winfo_id(), 2)

    def escape(self, _event=None):
        if self.state == "busy" or self.phone_busy:
            self.start_fresh("Stop current task")
            return "break"
        if self.state == "resetting":
            return "break"
        return self.dismiss()

    def dismiss(self, _event=None):
        self.hide()
        return "break"

    def hide(self):
        if self.stop:
            self.stop.set()
        self.root.withdraw()
        self.visible = False
        self.restore_foreground()

    def focus_prompt(self, _event=None):
        self.box.focus_set()
        return "break"

    def restore_foreground(self):
        if self.previous and win.IsWindow(wt.HWND(self.previous)):
            win.SetForegroundWindow(self.previous)

    def enter(self, event):
        if event.state & 1:
            return None
        self.send()
        return "break"

    @staticmethod
    def is_reset(text):
        command = " ".join(text.lower().strip().rstrip(".!?").split())
        return command in ("stop and start new instance", "stop and start a new instance")

    def write(self, text):
        if self.proc is None or self.proc.poll() is not None:
            return False
        try:
            self.proc.stdin.write(text + "\n")
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def send(self):
        text = self.draft()
        if not text or self.stop:
            return
        if self.is_reset(text):
            if self.start_fresh(text):
                self.box.delete("1.0", "end")
            return
        if self.state not in ("idle", "question", "result"):
            return
        if self.state == "question":
            control = text.strip().lower().rstrip(".!?")
            if control in ("a", "guidance"):
                self.append("You", text)
                self.append("Nova", "What would you like me to change or try? Send your guidance in the next message.")
                self.box.delete("1.0", "end")
                return
            if control in ("c", "continue") and self.question_reason in ("USER_PAUSE", "STRATEGY_GUIDANCE"):
                data = "c"
            else:
                data = "a\n" + " ".join(text.splitlines())
        else:
            # KeyboardInput already accepts multiline paste.
            if any(line in (":end", ":paste", ":reset") for line in text.splitlines()) or text.lower() in ("q", "quit"):
                self.info.set("Use Start fresh to reset Nova, or close the window to quit.")
                return
            data = ("v\n" if self.state == "result" else "") + ":paste\n" + text + "\n:end"
        if not self.write(data):
            return
        self.append("You", text)
        self.box.delete("1.0", "end")
        self.info.set("Shift+Enter for a new line")
        self.set_activity("local", f"Working on {text}")
        self.set_state("busy")
        self.restore_foreground()

    def request_stop(self):
        if not self.reset_event:
            return False
        handle = kernel.OpenEventW(2, False, self.reset_event)
        if not handle:
            return False
        try:
            return bool(kernel.SetEvent(handle))
        finally:
            kernel.CloseHandle(handle)

    def start_fresh(self, label="Stop and start new instance"):
        if self.state not in ("idle", "busy", "question", "result"):
            return False
        waiting_for_task = self.state == "busy" or self.phone_busy
        sent = self.request_stop() if waiting_for_task else self.write(":reset")
        if not sent:
            self.info.set("Wait for the current action, then try Start fresh again.")
            return False
        self.reset_forwarded = not waiting_for_task
        self.append("You", label)
        self.set_state("resetting")
        return True

    def retry_request(self):
        if self.write("r"):
            self.append("You", "Retry")
            self.set_activity("local", "Retrying the current task")
            self.set_state("busy")

    def dictate(self):
        if self.stop:
            self.stop.set()
            return
        self.stop = threading.Event()
        self.mic.configure(text=STOP_ICON)
        self.info.set("Listening")
        self.update_send()
        threading.Thread(target=self.capture, args=(self.stop,), daemon=True).start()

    def capture(self, stop):
        try:
            import numpy as np
            import sounddevice as sd
            from faster_whisper import WhisperModel
            if self.model is None:
                nvidia = Path(sys.prefix)/"Lib"/"site-packages"/"nvidia"
                for lib in nvidia.glob("*/bin"):
                    os.environ["PATH"] = str(lib)+os.pathsep+os.environ["PATH"]
                self.model = WhisperModel("large-v3", device="auto", compute_type="default")
            def commit(frames):
                audio = np.concatenate(frames).flatten()
                segments, _ = self.model.transcribe(audio, vad_filter=True)
                words = " ".join(seg.text.strip() for seg in segments).strip()
                if words:
                    self.events.put(("words", words))
            chunks = queue.Queue()
            def receive(data, count, timing, status):
                chunks.put(data.copy())
            frames = []
            quiet = 0
            with sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                blocksize=1600, callback=receive):
                while not stop.is_set() or not chunks.empty():
                    try:
                        chunk = chunks.get(timeout=.1)
                    except queue.Empty:
                        continue
                    loud = np.max(np.abs(chunk)) > .012
                    if frames or loud:
                        frames.append(chunk)
                        quiet = 0 if loud else quiet+1
                    if frames and (quiet >= 6 or len(frames) >= 100):
                        commit(frames)
                        frames = []
                    if stop.is_set():
                        break
            while not chunks.empty():
                frames.append(chunks.get_nowait())
            if frames:
                commit(frames)
        except Exception as exc:
            self.events.put(("error", str(exc)))
        finally:
            self.events.put(("mic-off",""))

    def action_pointer(self, label):
        # Some desktop apps expose a caret for text entry. Otherwise anchor the
        # status to the foreground window, without suggesting a click target.
        info = GuiInfo()
        info.size = ct.sizeof(info)
        if label == "Text entered" and win.GetGUIThreadInfo(0, ct.byref(info)) and info.caret:
            point = wt.POINT(info.rect.right, info.rect.bottom)
            if win.ClientToScreen(wt.HWND(info.caret), ct.byref(point)):
                self.point(point.x, point.y, False, "Agent typed here")
                return
        handle = self.window_handle() if label == "Launch requested" else win.GetForegroundWindow()
        rect = wt.RECT()
        if handle and win.GetWindowRect(wt.HWND(handle), ct.byref(rect)):
            x = max(win.GetSystemMetrics(76), rect.left) + 42
            y = max(win.GetSystemMetrics(77), rect.top) + 52
            self.point(x, y, False, label)

    def point(self, x, y, click, label=None):
        self.animation += 1
        token = self.animation
        start = self.position or (x+46,y+28)
        if start == (x,y) and not click:
            start = (x+22,y+12)
        self.position = (x,y)
        def frame(i):
            if token != self.animation:
                return
            px = round(start[0]+(x-start[0])*i/6)
            py = round(start[1]+(y-start[1])*i/6)
            self.canvas.delete("all")
            self.canvas.create_polygon(4,4,24,17,15,18,18,28,14,30,10,20,4,25,fill="white",outline="black")
            self.canvas.create_rectangle(22,11,152,34,fill="white",outline="#adadad")
            self.canvas.create_text(87,22,text=label or ("Agent clicking…" if click else "Agent moving…"),fill="#171717",font=("Segoe UI",10))
            if click and i==6:
                self.canvas.create_oval(1,1,15,15,outline="#81bcff",width=2)
            self.pointer.update_idletasks()
            hwnd = win.GetAncestor(self.pointer.winfo_id(),2)
            flags=win.GetWindowLongW(wt.HWND(hwnd),-20)
            win.SetWindowLongW(wt.HWND(hwnd),-20,flags|0x08080020)
            if i==0:
                self.pointer.deiconify()
                with VirtualDesktopManager() as desktops:
                    desktops.follow(hwnd,win.GetForegroundWindow())
            win.SetWindowPos(wt.HWND(hwnd),wt.HWND(-1),px-4,py-4,160,38,0x0050)
            if i<6:
                self.root.after(30,lambda:frame(i+1))
            else:
                self.root.after(1550,lambda:self.pointer.withdraw() if token==self.animation else None)
        frame(0)

    def hook_keyboard(self):
        # WH_KEYBOARD_LL runs on the Tk message-loop thread. Always pass keys on.
        callback = ct.WINFUNCTYPE(ct.c_ssize_t, ct.c_int, wt.WPARAM, wt.LPARAM)
        win.CallNextHookEx.argtypes = [wt.HANDLE, ct.c_int, wt.WPARAM, wt.LPARAM]
        win.CallNextHookEx.restype = ct.c_ssize_t
        win.SetWindowsHookExW.argtypes = [ct.c_int, callback, wt.HINSTANCE, wt.DWORD]
        win.SetWindowsHookExW.restype = wt.HANDLE
        ct.windll.kernel32.GetModuleHandleW.restype = wt.HMODULE

        @callback
        def on_key(code, event, address):
            if code == 0:
                record = ct.cast(address, ct.POINTER(wt.DWORD))
                key, flags = record[0], record[2]
                if not flags & 0x10:
                    if event in (0x101, 0x105):
                        self.down.discard(key)
                    elif key not in self.down:
                        self.down.add(key)
                        fg = win.GetForegroundWindow()
                        now = time.monotonic()
                        if key == 78 and all(win.GetAsyncKeyState(k)&0x8000 for k in (17,18)):
                            self.events.put(("open",""))
                        elif key == 78 and self.down == {78} and not typing():
                            if fg == self.target and now-self.tap < .30:
                                self.events.put(("open",""))
                                now = 0
                            self.tap, self.target = now, fg
                        else:
                            self.tap = 0
            return win.CallNextHookEx(None, code, event, address)
        self.callback = on_key
        self.hook = win.SetWindowsHookExW(13, on_key, ct.windll.kernel32.GetModuleHandleW(None), 0)
        if not self.hook:
            self.info.set("Global shortcut unavailable")

    def tick(self):
        for _ in range(100):
            try:
                tag, data = self.events.get_nowait()
            except queue.Empty:
                break
            try:
                if self.handle_event(tag, data):
                    return
            except (ValueError, TypeError, KeyError):
                self.info.set("Nova returned an unreadable update. See logs/desktop-ui.log.")
        self.root.after(35, self.tick)

    def handle_event(self, tag, data):
        if tag == "open":
            if not self.closing:
                self.show()
        elif tag == "exit":
            if self.closing:
                self.destroy()
                return True
            self.set_state("offline")
            error = "Nova closed." if data == 0 else "Nova stopped unexpectedly. See logs/desktop-ui.log."
            self.append("Nova", error)
        elif tag == "[OVERLAY_READY] ":
            ready = json.loads(data or "{}")
            self.reset_event = ready.get("reset_event")
            self.phone_status.set("Phone enabled" if ready.get("twring") else "")
            if self.state == "starting":
                self.set_state("idle")
        elif tag == "input":
            if self.state == "starting":
                self.set_state("idle")
        elif tag == "[OVERLAY_RESULT] ":
            if self.state == "resetting":
                # The current task can enter its menu before our event is
                # observed. The menu's explicit reset line closes that race.
                if not self.reset_forwarded:
                    self.reset_forwarded = self.write(":reset")
                return False
            result = json.loads(data)
            question = result.get("question")
            self.question_reason = result.get("question_reason", "")
            answer = result.get("answer")
            if question:
                self.append("Nova", question)
            else:
                self.append("Nova", answer or result.get("message") or "Finished.")
            self.info.set("Shift+Enter for a new line")
            self.set_state("question" if question else "result", retry=result.get("retry", False))
        elif tag == "[OVERLAY_RESET] ":
            reset = json.loads(data)
            ready = reset.get("ready", True) if isinstance(reset, dict) else True
            self.append("Nova", reset.get("text") if isinstance(reset, dict) else reset)
            self.info.set("Shift+Enter for a new line")
            self.set_activity("local", "" if ready else "Starting the new request")
            self.set_state("idle" if ready else "busy")
            if ready and self.visible:
                self.box.focus_set()
        elif tag == "[OVERLAY_PHONE] ":
            turn = json.loads(data)
            from_user = turn.get("role") == "user"
            self.phone_busy = from_user
            text = turn.get("text") or ""
            self.append("You · Phone" if from_user else "Nova · Phone", text)
            self.set_activity("phone", f"Working on {text}" if from_user else "")
            if not from_user and self.state == "resetting" and not self.reset_forwarded:
                self.reset_forwarded = self.write(":reset")
        elif tag == "[OVERLAY_ACTION] ":
            self.action_pointer(data)
        elif tag in ("[OVERLAY_MOVE] ", "[OVERLAY_CLICK] "):
            coords = data.split()
            if len(coords) == 2 and all(x.lstrip("-").isdigit() for x in coords):
                self.point(*map(int, coords), tag == "[OVERLAY_CLICK] ")
        elif tag in PROGRESS and (self.phone_busy or self.state == "busy"):
            detail = {"[DEPENDENCY_RETRY] ": "Retrying the request",
                      "[PAUSE_REQUESTED] ": "Pausing after the current action"}.get(tag, data)
            self.set_activity("phone" if self.phone_busy else "local", detail)
        elif tag == "words":
            self.box.insert("insert", data + " ")
        elif tag == "mic-off":
            self.stop = None
            self.mic.configure(text=MIC_ICON)
            if self.info.get() == "Listening":
                self.info.set("Shift+Enter for a new line")
            self.update_send()
        elif tag == "error":
            self.info.set("Dictation unavailable. Check your microphone and voice setup.")
            self.append("Nova", f"Dictation unavailable. {data}")
        return False

    def destroy(self):
        if self.hook:
            win.UnhookWindowsHookEx(wt.HANDLE(self.hook))
        self.root.destroy()

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.proc is None or self.proc.poll() is not None:
            self.destroy()
            return
        if self.state == "busy":
            self.request_stop()
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        self.hide()


if __name__ == "__main__":
    app = Overlay(sys.argv[1])
    app.root.mainloop()

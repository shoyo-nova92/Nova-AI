"""Nova desktop chat and its local runtime on Windows."""
import ctypes as ct
from ctypes import wintypes as wt
from collections import deque
import json
import logging
import math
import os
from pathlib import Path
import queue
import random
import sqlite3
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
from uuid import UUID
import winsound

from reminders import ROOT, Reminders, describe
from desktop_feedback import CompletionNotification, WakeListener
from desktop_metrics import DesktopMetrics, historical_planner_usage, model_attempt
from desktop_orb import DesktopOrb
from desktop_island import DesktopIsland
from desktop_work import ActivityDrawer, TranscriptWork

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
win.CreateIcon.argtypes = (wt.HINSTANCE, ct.c_int, ct.c_int, wt.BYTE, wt.BYTE, ct.c_char_p, ct.c_char_p)
win.CreateIcon.restype = wt.HICON
win.SendMessageW.argtypes = (wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
win.SendMessageW.restype = ct.c_ssize_t
win.DestroyIcon.argtypes = (wt.HICON,)

SURFACE = "#f2f6f7"
PAPER = "#ffffff"
CHAMPAGNE = "#e9f0f1"
GOLD = "#deefec"
ROSE = "#a7d8d3"
TAUPE = "#89a6aa"
INK = "#152a31"
MUTED = "#495f67"
LINE = "#c7d7da"
ACCENT = "#176961"
READY = "#136b60"
PALE_ROSE = "#e2edee"
CHAT_SURFACE = "#f8fbfb"
ERROR = "#874318"
TEXT_FONT = ("Segoe UI", 12)
MIC_ICON, STOP_ICON, SEND_ICON = "", "", "↑"
DARK_COLORS = {
    SURFACE: "#0A0D1A", PAPER: "#121625", CHAMPAGNE: "#0A0D1A",
    GOLD: "#353258", ROSE: "#D9D2FA", TAUPE: "#726C9C",
    INK: "#F1EEFA", MUTED: "#ACAAC3", LINE: "#292D44",
    ACCENT: "#C0B2FF", READY: "#B5DCCF", PALE_ROSE: "#15192C",
    CHAT_SURFACE: "#0A0D1A", ERROR: "#F0BC79",
}
POINTER_FPS = 120
POINTER_DURATION = 0.16

PROTOCOL = ("[OVERLAY_READY] ", "[OVERLAY_RESULT] ", "[OVERLAY_PHONE] ", "[OVERLAY_ACTIVITY] ",
            "[OVERLAY_RESET] ", "[OVERLAY_ACTION] ", "[OVERLAY_MOVE] ", "[OVERLAY_CLICK] ",
            "[OVERLAY_LISTEN]")
PROGRESS = ("[EXPLORING] ", "[STRATEGY_CHANGED] ", "[DEPENDENCY_RETRY] ", "[PAUSE_REQUESTED] ")
PLANNER_REQUEST = "[PLANNER_IO] "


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


def motion_enabled():
    enabled = wt.BOOL()
    return bool(win.SystemParametersInfoW(0x1042, 0, ct.byref(enabled), 0) and enabled.value)


def blend_window_frame(hwnd, background, foreground, dark):
    set_attribute = ct.windll.dwmapi.DwmSetWindowAttribute
    set_attribute.argtypes = (wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD)
    set_attribute.restype = wt.LONG
    def color_ref(color):
        return int.from_bytes(bytes.fromhex(color[1:]), "little")
    # Keep Windows' caption controls, caption dragging, resizing and Snap.
    for attribute, value in ((20, int(dark)), (34, 0xFFFFFFFE),
                             (35, color_ref(background)), (36, color_ref(foreground))):
        data = wt.DWORD(value)
        set_attribute(hwnd, attribute, ct.byref(data), ct.sizeof(data))


def transparent_caption_icon():
    # Monochrome icon masks: AND 1 and XOR 0 leave the caption pixels untouched.
    return win.CreateIcon(None, 32, 32, 1, 1, b"\xff" * 128, b"\x00" * 128)


class Overlay:
    def __init__(self, exe):
        self.root = r = tk.Tk()
        r.withdraw()
        r.title("")
        self.caption_icon = transparent_caption_icon()
        r.geometry("1060x680")
        r.minsize(570, 440)
        r.configure(bg=SURFACE)
        r.protocol("WM_DELETE_WINDOW", self.close)
        r.bind("<Escape>", self.escape)
        r.bind("<Control-l>", self.focus_prompt)
        self.events = queue.Queue()
        self.state = "starting"
        self.reset_event = None
        self.pause_event = None
        self.pause_requested = False
        self.handoff_requested = False
        self.reset_forwarded = False
        self.question_reason = ""
        self.phone_busy = False
        self.phone_awaiting = False
        self.phone_paused = False
        self.activity = {"local": "", "phone": ""}
        self.metrics = DesktopMetrics()
        self.usage_average = None
        self.usage_samples = None
        self.usage_fraction = 0.0
        self.usage_target = 0.0
        self.animate_usage = motion_enabled()
        self.stop = None
        self.models = {}
        self.model_lock = threading.Lock()
        self.voice_session = False
        self.voice_waiting = False
        self.voice_retry = False
        self.thinking_timer = None
        self.thinking_played = False
        self.last_greeting = None
        self.pending_voice_cue = None
        self.visible = False
        self.closing = False
        self.previous = None
        self.down = set()
        self.tap = None
        self.target = None
        self.position = None
        self.pointer_timer = None
        self.raise_timer = None

        self.wake = WakeListener(lambda tag, data: self.events.put((tag, data)))
        self.reminders = Reminders()
        self.due_ids = set()
        self.build_chat()
        threading.Thread(target=self.load_usage_history, daemon=True).start()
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
            threading.Thread(target=self.prepare_voice, args=(exe,), daemon=True).start()
        self.hook_keyboard()
        self.island = DesktopIsland(self, motion_enabled)
        self.notification = CompletionNotification(self.window_handle())
        self.tick_timer = r.after(35, self.tick)
        self.reminder_timer = r.after_idle(self.check_reminders)

    def build_chat(self):
        r = self.root
        r.rowconfigure(0, weight=1)
        r.columnconfigure(1, weight=1)
        style = ttk.Style(r)
        style.theme_use("clam")
        for name in ("Nova.TButton", "Rail.TButton"):
            style.configure(name, font=("Segoe UI Semibold", 10), padding=(12, 7))
        style.configure("Mic.TButton", font=("Segoe MDL2 Assets", 14), padding=(9, 6))
        style.configure("Send.TButton", font=("Segoe UI Semibold", 14), padding=(9, 4))

        rail = self.rail = tk.Frame(r, bg=CHAMPAGNE, width=204)
        rail.grid(row=0, column=0, sticky="nsew")
        rail.grid_propagate(False)
        rail.columnconfigure(0, weight=1)
        rail.rowconfigure(7, weight=1)
        tk.Frame(rail, bg=LINE, width=1).grid(row=0, column=1, rowspan=9, sticky="ns")
        tk.Label(rail, text="Nova", bg=CHAMPAGNE, fg=INK, font=("Segoe UI Semibold", 23)
                 ).grid(row=0, column=0, padx=17, pady=(19, 12), sticky="w")
        self.new = ttk.Button(rail, text="Start fresh", style="Rail.TButton", command=self.start_fresh)
        self.new.grid(row=1, column=0, sticky="ew", padx=17)

        tk.Frame(rail, bg=LINE, height=1).grid(row=2, column=0, sticky="ew", padx=17, pady=(19, 15))
        status = tk.Frame(rail, bg=CHAMPAGNE)
        status.grid(row=3, column=0, sticky="ew", padx=17)
        status.columnconfigure(1, weight=1)
        tk.Label(status, text="Status", bg=CHAMPAGNE, fg=MUTED, font=("Segoe UI Semibold", 9)
                 ).grid(row=0, column=0, columnspan=2, sticky="w")
        self.status = tk.StringVar(value="Starting")
        self.status_dot = tk.Canvas(status, width=9, height=9, bg=CHAMPAGNE, highlightthickness=0)
        self.status_dot.grid(row=1, column=0, sticky="w", padx=(1, 7), pady=(4, 1))
        self.status_indicator = self.status_dot.create_oval(1, 1, 8, 8, fill=ACCENT, outline="")
        self.status_label = tk.Label(status, textvariable=self.status, bg=CHAMPAGNE, fg=ACCENT,
                                     font=("Segoe UI Semibold", 11), wraplength=144, justify="left")
        self.status_label.grid(row=1, column=1, sticky="w", pady=(4, 1))
        self.activity_text = tk.StringVar()
        self.activity_label = tk.Label(status, textvariable=self.activity_text, bg=CHAMPAGNE, fg=INK,
                                       font=("Segoe UI", 9), justify="left", wraplength=161)
        self.activity_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 6))
        self.activity_label.grid_remove()
        self.wake_status = tk.StringVar(value="Starting Hey Nova")
        self.wake_label = tk.Label(status, textvariable=self.wake_status, bg=CHAMPAGNE, fg=MUTED,
                                   font=("Segoe UI", 9), wraplength=161, justify="left")
        self.wake_label.grid(row=3, column=0, columnspan=2, sticky="w")
        self.phone_status = tk.StringVar()
        self.phone_label = tk.Label(status, textvariable=self.phone_status, bg=CHAMPAGNE, fg=MUTED,
                                    font=("Segoe UI", 9))
        self.phone_label.grid(row=4, column=0, columnspan=2, sticky="w", pady=(2, 0))
        self.phone_label.grid_remove()
        self.phone_status.trace_add("write", lambda *_: self.phone_label.grid() if self.phone_status.get()
                                    else self.phone_label.grid_remove())

        tk.Frame(rail, bg=LINE, height=1).grid(row=4, column=0, sticky="ew", padx=17, pady=(16, 13))
        tk.Label(rail, text="Session model usage", bg=CHAMPAGNE, fg=MUTED, font=("Segoe UI Semibold", 9)
                 ).grid(row=5, column=0, padx=17, sticky="w")
        meter = tk.Frame(rail, bg=CHAMPAGNE)
        meter.grid(row=6, column=0, sticky="ew", padx=17, pady=(5, 7))
        self.usage_text = tk.StringVar(value="Loading task history…")
        tk.Label(meter, textvariable=self.usage_text, bg=CHAMPAGNE, fg=INK, anchor="w",
                 font=("Segoe UI", 9)).pack(fill="x")
        self.usage_bar = tk.Canvas(meter, bg=CHAMPAGNE, height=10, highlightthickness=0)
        self.usage_bar.pack(fill="x", pady=(4, 1))
        self.usage_track = self.usage_bar.create_rectangle(0, 2, 0, 8, width=0)
        self.usage_fill = self.usage_bar.create_rectangle(0, 2, 0, 8, width=0)
        self.usage_bar.bind("<Configure>", lambda _event: self.draw_usage_bar())
        models = tk.Frame(rail, bg=CHAMPAGNE)
        models.grid(row=7, column=0, sticky="nsew", padx=(17, 10), pady=(0, 8))
        models.columnconfigure(0, weight=1)
        models.columnconfigure(1, minsize=12)
        models.rowconfigure(0, weight=1)
        self.model_list = tk.Text(models, width=1, height=1, wrap="word", font=("Segoe UI", 10),
                                  bg=CHAMPAGNE, fg=MUTED, borderwidth=0, relief="flat",
                                  highlightthickness=1, highlightbackground=CHAMPAGNE,
                                  highlightcolor=TAUPE, padx=0, pady=1, cursor="arrow",
                                  state="disabled", takefocus=True)
        self.model_list.grid(row=0, column=0, sticky="nsew")
        model_scroll = ttk.Scrollbar(models, orient="vertical", command=self.model_list.yview)
        model_scroll.grid(row=0, column=1, sticky="ns")

        def update_model_scroll(first, last):
            model_scroll.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                model_scroll.grid_remove()
            else:
                model_scroll.grid()

        self.model_list.configure(yscrollcommand=update_model_scroll)
        self.model_list.tag_configure("model", font=("Segoe UI Semibold", 10), spacing1=3)
        self.model_list.tag_configure("count", font=("Consolas", 9), spacing3=5)
        self.model_list.tag_configure("empty", font=("Segoe UI", 9))
        self.dashboard_rows = None
        self.dashboard_time = None

        self.dark = True
        self.theme_button = ttk.Button(rail, text="Light mode", style="Rail.TButton",
                                       command=self.toggle_theme)
        self.theme_button.grid(row=8, column=0, sticky="w", padx=17, pady=(0, 16))

        main = tk.Frame(r, bg=SURFACE)
        main.grid(row=0, column=1, sticky="nsew")
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)
        self.alert = tk.Frame(main, bg=CHAMPAGNE)
        self.alert.columnconfigure(0, weight=1)
        self.alert_text = tk.Label(self.alert, bg=CHAMPAGNE, fg=INK, anchor="w",
                                   justify="left", wraplength=420, font=("Segoe UI", 10, "bold"))
        self.alert_text.grid(row=0, column=0, sticky="ew", padx=12, pady=8)
        self.dismiss_alert = ttk.Button(self.alert, text="Dismiss")
        self.dismiss_alert.grid(row=0, column=1, padx=10)
        self.stage = stage = tk.Frame(main, bg=SURFACE)
        stage.grid(row=0, column=0, sticky="nsew", padx=28, pady=(21, 18))
        stage.columnconfigure(0, weight=1)
        stage.rowconfigure(2, weight=1)

        header = tk.Frame(stage, bg=SURFACE)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        header.columnconfigure((0, 2), weight=1, uniform="header_sides")
        self.activity_button = ttk.Button(header, text="Activity", style="Nova.TButton",
                                           command=self.toggle_activity_drawer)
        self.activity_button.grid(row=1, column=0, sticky="w")
        self.orb = DesktopOrb(header, background=SURFACE, accent=ACCENT, motion=motion_enabled)
        self.orb.grid(row=0, column=1, rowspan=3)
        self.orb.bind("<<NovaOrbTracking>>", self.orb_tracking)
        self.task_time = tk.StringVar(value="—")
        self.task_time_status = tk.StringVar(value="No task")
        tk.Label(header, text="Task time", bg=SURFACE, fg=MUTED, font=("Segoe UI Semibold", 9)
                 ).grid(row=0, column=2, sticky="se")
        tk.Label(header, textvariable=self.task_time, bg=SURFACE, fg=INK,
                 font=("Consolas", 22), width=9, anchor="e").grid(row=1, column=2, sticky="e")
        tk.Label(header, textvariable=self.task_time_status, bg=SURFACE, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=2, column=2, sticky="ne")

        self.activity_drawer = ActivityDrawer(stage, style="Nova.TButton", background=PAPER,
                                               foreground=INK, secondary=MUTED, border=LINE,
                                               pause=self.pause_work, take_over=self.take_over_work,
                                               resume=self.resume_work)
        self.activity_drawer.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.activity_drawer.grid_remove()
        self.welcome_panel = tk.Frame(stage, bg=CHAT_SURFACE)
        self.welcome_panel.grid(row=2, column=0, sticky="nsew", pady=(0, 12))
        self.welcome_panel.columnconfigure(0, weight=1)
        self.welcome_panel.rowconfigure(0, weight=1)
        invitation = tk.Frame(self.welcome_panel, bg=CHAT_SURFACE)
        invitation.grid(row=0, column=0)
        heading = tk.Label(invitation, text="What can I help you do?", bg=CHAT_SURFACE, fg=INK,
                           font=("Segoe UI Semibold", 26), justify="center")
        heading.pack()
        intro = tk.Label(invitation, text="Type a request or say “Hey Nova”.",
                         bg=CHAT_SURFACE, fg=MUTED, font=("Segoe UI", 11), justify="center")
        intro.pack(pady=(4, 15))
        starters = tk.Frame(invitation, bg=CHAT_SURFACE)
        starters.pack()
        for title, draft in (("Summarize a page", "Summarize the page in my active browser tab."),
                             ("Find a file", "Help me find a file named ")):
            ttk.Button(starters, text=title, style="Nova.TButton",
                       command=lambda prompt=draft: self.fill_starter(prompt)).pack(side="left", padx=4)

        def fit_stage(event):
            compact = event.height < 540
            gutter = max(15, min(28, event.width // 20), (event.width - 860) // 2)
            stage.grid_configure(padx=gutter, pady=(13, 11) if compact else (21, 18))
            rail.configure(width=184 if r.winfo_width() < 720 else 204)
            if self.welcome:
                heading.configure(font=("Segoe UI Semibold", 20 if event.width < 520 or compact else 26))
                intro.pack_configure(pady=(3, 9) if compact else (4, 15))
            self.box.configure(height=1 if compact else 2)

        main.bind("<Configure>", fit_stage)

        self.conversation = tk.Frame(stage, bg=CHAT_SURFACE)
        self.conversation.grid(row=2, column=0, sticky="nsew", pady=(0, 12))
        self.conversation.grid_remove()
        self.conversation.rowconfigure(0, weight=1)
        self.conversation.columnconfigure(0, weight=1)
        self.chat = tk.Text(self.conversation, wrap="word", font=TEXT_FONT, width=1, height=1,
                            bg=CHAT_SURFACE, fg=INK, padx=18, pady=11, bd=0,
                            highlightthickness=1, highlightbackground=CHAT_SURFACE, highlightcolor=TAUPE,
                            cursor="xterm", state="disabled", takefocus=True)
        scroll = ttk.Scrollbar(self.conversation, orient="vertical", command=self.chat.yview)
        self.chat.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        def update_scrollbar(first, last):
            scroll.set(first, last)
            if float(first) == 0 and float(last) == 1:
                scroll.grid_remove()
            elif not scroll.winfo_ismapped():
                scroll.grid()

        self.chat.configure(yscrollcommand=update_scrollbar)
        self.chat.tag_configure("role", foreground=ACCENT, font=("Segoe UI Semibold", 10),
                                spacing1=10, spacing3=4)
        self.chat.tag_configure("text", spacing2=4, spacing3=15)
        self.chat.tag_configure("outgoing", lmargin1=15, lmargin2=15, rmargin=8)
        self.work = TranscriptWork(self.chat, self.work_notice, self.answer_draft_review, self.work_palette)
        self.welcome = True

        self.composer = compose = tk.Frame(stage, bg=PAPER, padx=12, pady=9,
                                          highlightthickness=1, highlightbackground=TAUPE)
        compose.grid(row=3, column=0, sticky="ew")
        compose.columnconfigure(0, weight=1)
        self.prompt_title = tk.StringVar(value="Message Nova")
        tk.Label(compose, textvariable=self.prompt_title, bg=PAPER, fg=INK,
                 font=("Segoe UI Semibold", 10)).grid(row=0, column=0, sticky="w")
        self.box = tk.Text(compose, width=1, height=2, wrap="word", undo=True, font=TEXT_FONT,
                           bg=PAPER, fg=INK, insertbackground=INK, relief="flat", bd=0,
                           padx=2, pady=5, highlightthickness=0)
        self.box.grid(row=1, column=0, sticky="ew")
        self.box.bind("<Return>", self.enter)
        self.box.bind("<Tab>", self.tab_from_composer)
        self.box.bind("<Shift-Tab>", self.tab_from_composer)
        self.box.bind("<ISO_Left_Tab>", self.tab_from_composer)
        self.box.bind("<<Modified>>", self.draft_changed)
        self.box.bind("<FocusIn>", lambda _event: self.update_composer_border())
        self.box.bind("<FocusOut>", lambda _event: self.update_composer_border())

        toolbar = tk.Frame(compose, bg=PAPER)
        toolbar.grid(row=2, column=0, sticky="ew")
        self.info = tk.StringVar(value="Shift+Enter for a new line")
        self.info_label = tk.Label(toolbar, textvariable=self.info, bg=PAPER, fg=MUTED,
                                   font=("Segoe UI", 9), wraplength=170, justify="left")
        self.mic = ttk.Button(toolbar, text=MIC_ICON, width=3, command=self.dictate, style="Mic.TButton")
        self.send_button = ttk.Button(toolbar, text=SEND_ICON, width=3, command=self.send, style="Send.TButton")
        self.send_button.pack(side="right")
        self.mic.pack(side="right", padx=(0, 6))
        self.retry = ttk.Button(toolbar, text="Retry", width=6, command=self.retry_request, style="Nova.TButton")
        self.info_label.pack(side="left")
        for button, hint in ((self.mic, "Start or stop dictation"), (self.send_button, "Send message (Enter)")):
            button.bind("<Enter>", lambda _event, text=hint: self.show_button_hint(text))
            button.bind("<Leave>", lambda _event, text=hint: self.clear_button_hint(text))
            button.bind("<FocusIn>", lambda _event, text=hint: self.show_button_hint(text))
            button.bind("<FocusOut>", lambda _event, text=hint: self.clear_button_hint(text))
        self.theme_options = []
        self.collect_theme_options(r)
        self.apply_theme()
        self.refresh_dashboard()
        self.set_state("starting")

    def fill_starter(self, prompt):
        if not self.draft():
            self.box.insert("1.0", prompt)
            self.box.mark_set("insert", "end-1c")
        self.box.focus_set()

    def tab_from_composer(self, event):
        if event.state & 1:
            self.box.tk_focusPrev().focus_set()
        else:
            self.box.tk_focusNext().focus_set()
        return "break"

    def color(self, value):
        return DARK_COLORS.get(value, value) if self.dark else value

    def work_palette(self):
        return {
            "chat": self.color(CHAT_SURFACE), "card": self.color(PAPER),
            "line": self.color(LINE), "ink": self.color(INK),
            "accent": self.color(ACCENT), "selection": self.color(ROSE),
            "selection_ink": INK,
        }

    def work_notice(self, text):
        self.info.set(text)

    def update_composer_border(self):
        border = ACCENT if self.root.focus_get() == self.box else TAUPE
        self.composer.configure(highlightbackground=self.color(border))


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
                if color in DARK_COLORS:
                    self.theme_options.append((widget, option, color))
        for child in widget.winfo_children():
            self.collect_theme_options(child)

    def toggle_theme(self):
        self.dark = not self.dark
        self.apply_theme()

    def apply_theme(self):
        color = self.color
        for widget, option, original in self.theme_options:
            widget.configure(**{option: color(original)})
        self.chat.tag_configure("role", foreground=color(ACCENT))
        self.chat.tag_configure("outgoing", background=color(PALE_ROSE))
        self.work.apply_theme()
        self.model_list.tag_configure("model", foreground=color(INK))
        self.model_list.tag_configure("count", foreground=color(MUTED))
        self.orb.paint(color(SURFACE), color(ACCENT))
        self.usage_bar.itemconfigure(self.usage_track, fill=color(LINE))
        self.usage_bar.itemconfigure(self.usage_fill, fill=color(ACCENT))
        blend_window_frame(self.window_handle(), color(SURFACE), color(INK), self.dark)
        for widget in (self.chat, self.box, self.model_list):
            widget.configure(selectbackground=color(ROSE), selectforeground=INK)
        style = ttk.Style(self.root)
        for name, base in (("Nova.TButton", SURFACE), ("Rail.TButton", CHAMPAGNE), ("Mic.TButton", PAPER)):
            style.configure(name, background=color(base), foreground=color(INK), bordercolor=color(TAUPE),
                            lightcolor=color(base), darkcolor=color(base), focuscolor=color(ACCENT))
            style.map(name, background=[("pressed", color(GOLD)), ("active", color(PALE_ROSE))],
                      foreground=[("disabled", color(MUTED))],
                      bordercolor=[("focus", color(ACCENT)), ("disabled", color(LINE))])
        send_ink = SURFACE if self.dark else PAPER
        style.configure("Send.TButton", background=color(ACCENT), foreground=send_ink,
                        bordercolor=color(ACCENT), lightcolor=color(ACCENT), darkcolor=color(ACCENT),
                        focuscolor=send_ink)
        style.map("Send.TButton", background=[("disabled", color(PALE_ROSE)), ("active", color(READY))],
                  bordercolor=[("disabled", color(LINE)), ("focus", color(INK))],
                  foreground=[("disabled", color(MUTED))])
        style.configure("Vertical.TScrollbar", background=color(LINE), troughcolor=color(SURFACE),
                        bordercolor=color(SURFACE), lightcolor=color(LINE), darkcolor=color(LINE),
                        arrowcolor=color(MUTED), width=12)
        style.map("Vertical.TScrollbar", background=[("active", color(TAUPE))])
        self.theme_button.configure(text="Light mode" if self.dark else "Dark mode")
        self.update_composer_border()
        self.update_status_color()

    def refresh_dashboard(self):
        self.refresh_usage()
        timer = self.metrics.timer()
        if timer != self.dashboard_time:
            self.dashboard_time = timer
            self.task_time.set(timer[0])
            self.task_time_status.set(timer[1])
        rows = self.metrics.rows()
        if rows == self.dashboard_rows:
            return
        self.dashboard_rows = rows
        scroll = self.model_list.yview()[0]
        self.model_list.configure(state="normal")
        self.model_list.delete("1.0", "end")
        if not rows:
            self.model_list.insert("end", "No model activity yet", "empty")
        for model, count, failures in rows:
            self.model_list.insert("end", model + "\n", "model")
            detail = f"{count} / {failures} failed" if failures else count
            self.model_list.insert("end", detail + "\n", "count")
        self.model_list.configure(state="disabled")
        self.model_list.yview_moveto(scroll)

    def load_usage_history(self):
        root = Path(__file__).resolve().parents[1]
        baseline = historical_planner_usage(root / "logs", root / "local" / "archives")
        self.events.put(("usage-history", baseline))

    def refresh_usage(self):
        count = self.metrics.planner_count()
        average = self.usage_average
        if self.usage_samples is None:
            label = "Loading task history…"
        elif not average:
            label = f"Planner · {count} · no baseline"
        else:
            label = f"Planner · {count} / {average:.1f} avg"
        if self.usage_text.get() != label:
            self.usage_text.set(label)
        self.usage_target = min(1, count / average) if average else 0
        if self.usage_fraction != self.usage_target:
            gap = self.usage_target - self.usage_fraction
            self.usage_fraction = (self.usage_fraction + gap * .24
                                   if self.animate_usage and abs(gap) > .005 else self.usage_target)
            self.draw_usage_bar()

    def draw_usage_bar(self):
        width = self.usage_bar.winfo_width()
        self.usage_bar.coords(self.usage_track, 0, 2, width, 8)
        self.usage_bar.coords(self.usage_fill, 0, 2, width * self.usage_fraction, 8)

    def orb_tracking(self, _event=None):
        self.island.orb.tracking = self.orb.tracking
        self.info.set("Orb follows your cursor" if self.orb.tracking else "Orb tracking off")

    def append(self, role, text):
        if not text or not text.strip():
            return
        at_bottom = self.chat.yview()[1] >= 0.995
        self.chat.configure(state="normal")
        if self.welcome:
            self.welcome = False
            self.welcome_panel.grid_remove()
            self.conversation.grid()
        role_tags = ("role", "outgoing") if role.startswith("You") else ("role",)
        message_tags = ("text", "outgoing") if role.startswith("You") else ("text",)
        self.chat.insert("end", role + "\n", role_tags)
        self.chat.insert("end", text.rstrip() + "\n", message_tags)
        self.chat.configure(state="disabled")
        if at_bottom:
            self.chat.see("end")

    def set_state(self, state, retry=False):
        self.state = state
        if state != "question":
            self.work.deactivate_review()
        self.update_wake()
        self.refresh_activity()
        self.prompt_title.set("Answer Nova" if state == "question" else "Message Nova")
        if retry and state in ("result", "question"):
            self.retry.pack(side="right", before=self.info_label, padx=(0, 6))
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
        self.update_status_color()
        self.activity_text.set(detail)
        if detail:
            self.activity_label.grid()
        else:
            self.activity_label.grid_remove()
        reset_available = self.state in ("busy", "question", "result") or (self.state == "idle" and self.phone_busy)
        self.new.state(["!disabled"] if reset_available else ["disabled"])
        self.refresh_activity_drawer()

    def refresh_activity_drawer(self):
        self.activity_drawer.refresh(
            desktop_running=self.state == "busy" and not self.phone_busy and bool(self.pause_event),
            desktop_paused=self.state == "question" and self.question_reason == "USER_PAUSE" and not self.phone_busy,
            phone_running=self.phone_busy, phone_awaiting=self.phone_awaiting, phone_paused=self.phone_paused,
            requesting_pause=self.pause_requested,
        )

    def toggle_activity_drawer(self):
        self.activity_drawer.toggle()
        self.activity_button.configure(text="Hide activity" if self.activity_drawer.is_open else "Activity")
        self.refresh_activity_drawer()

    def update_status_color(self):
        label = self.status.get()
        color = self.color(ERROR if label == "Offline" else READY if label == "Ready" else ACCENT)
        self.status_label.configure(fg=color)
        self.status_dot.itemconfigure(self.status_indicator, fill=color)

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
        attempt = model_attempt(line)
        if attempt:
            self.events.put(("model-usage", attempt))
            return
        for prefix in (*PROTOCOL, *PROGRESS, PLANNER_REQUEST):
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
        if self.caption_icon:
            win.SendMessageW(hwnd, 0x0080, 0, self.caption_icon)  # WM_SETICON, ICON_SMALL
        blend_window_frame(hwnd, self.color(SURFACE), self.color(INK), self.dark)
        with VirtualDesktopManager() as desktops:
            desktops.follow(hwnd, self.previous)
        if self.raise_timer is not None:
            self.root.after_cancel(self.raise_timer)
        # Raise above the current app even when Windows declines activation.
        # Return to normal stacking so Alt+Tab can put another window above Nova.
        self.root.attributes("-topmost", True)
        self.root.lift()
        win.SetForegroundWindow(hwnd)
        self.box.focus_force()
        self.raise_timer = self.root.after(180, self.release_raise)
        self.visible = True

    def release_raise(self):
        self.raise_timer = None
        self.root.attributes("-topmost", False)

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
        self.end_voice()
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

    def check_reminders(self):
        if self.closing:
            return
        self.refresh_reminders()
        self.reminder_timer = self.root.after(5000, self.check_reminders)

    def refresh_reminders(self):
        try:
            rows = self.reminders.poll()
        except (OSError, sqlite3.Error):
            self.info.set("Could not read local reminders. Retrying shortly.")
            return
        ids = {row["id"] for row in rows}
        arrived = bool(ids - self.due_ids)
        newest = rows[-1] if rows else None
        self.island.reminders(newest, len(rows), arrived)
        if arrived:
            self.notification.show("A reminder is due. Open Nova to see it.")
        self.due_ids = ids
        if not rows:
            self.alert.grid_remove()
            return
        count = f" ({len(rows)} due)" if len(rows) > 1 else ""
        message = describe(newest)
        if len(message) > 165:
            message = message[:160] + "…"
        self.alert_text.configure(text=f"Reminder{count} · {message}")
        self.dismiss_alert.configure(command=lambda: self.reminder_reply(f"dismiss reminder {newest['id']}"))
        self.alert.grid(row=1, column=0, sticky="ew")

    def reminder_reply(self, text):
        try:
            reply = self.reminders.command(text)
        except (OSError, sqlite3.Error):
            reply = "Could not access local reminders. Please check your reminder list."
        if reply is None:
            return False
        self.append("You", text)
        self.append("Nova", reply)
        self.refresh_reminders()
        return True

    def send(self, spoken=None):
        text = self.draft() if spoken is None else spoken
        if not text or self.stop:
            return False
        if self.is_reset(text):
            reset = self.start_fresh(text)
            if reset:
                if spoken is None:
                    self.box.delete("1.0", "end")
            return reset
        if self.state in ("idle", "result", "offline") and self.reminder_reply(text):
            if spoken is None:
                self.box.delete("1.0", "end")
            if self.voice_session:
                self.listen_voice()
            return True
        if self.state not in ("idle", "question", "result"):
            return False
        if self.state == "question":
            control = text.strip().lower().rstrip(".!?")
            if control in ("a", "guidance"):
                self.append("You", text)
                self.append("Nova", "What would you like me to change or try? Send your guidance in the next message.")
                if spoken is None:
                    self.box.delete("1.0", "end")
                return False
            if control in ("c", "continue") and self.question_reason in ("USER_PAUSE", "STRATEGY_GUIDANCE"):
                data = "c"
            else:
                data = "a\n" + " ".join(text.splitlines())
        else:
            # KeyboardInput already accepts multiline paste.
            if any(line in (":end", ":paste", ":reset") for line in text.splitlines()) or text.lower() in ("q", "quit"):
                self.info.set("Use Start fresh to reset Nova, or close the window to quit.")
                return False
            data = ("v\n" if self.state == "result" else "") + ":paste\n" + text + "\n:end"
        if not self.write(data):
            return False
        self.metrics.start("desktop", fresh=self.state != "question")
        self.activity_drawer.select("desktop", fresh=self.state != "question")
        self.append("You", text)
        if spoken is None:
            self.box.delete("1.0", "end")
        self.info.set("Shift+Enter for a new line")
        self.set_activity("local", f"Working on {text}")
        self.set_state("busy")
        if self.voice_session:
            self.voice_waiting = True
            self.thinking_timer = self.root.after(1350, self.acknowledge_wait)
        return True

    def request_stop(self):
        return self.signal_named_event(self.reset_event)

    @staticmethod
    def signal_named_event(event):
        if not event:
            return False
        handle = kernel.OpenEventW(2, False, event)
        if not handle:
            return False
        try:
            return bool(kernel.SetEvent(handle))
        finally:
            kernel.CloseHandle(handle)

    def pause_work(self, handoff=False):
        if self.state != "busy" or self.phone_busy or self.pause_requested:
            return
        if not self.signal_named_event(self.pause_event):
            self.work_notice("Couldn’t request a pause. The current action may still run.")
            return
        self.pause_requested = True
        self.handoff_requested = handoff
        self.refresh_activity_drawer()

    def take_over_work(self):
        if self.state == "question" and self.question_reason == "USER_PAUSE" and not self.phone_busy:
            self.hide()
        else:
            self.pause_work(handoff=True)

    def resume_work(self):
        if self.state == "question" and self.question_reason == "USER_PAUSE" and not self.phone_busy:
            self.restore_foreground()
            self.send("continue")

    def answer_draft_review(self, review_id, decision):
        if self.state != "question" or self.question_reason != "MARKDOWN_DRAFT_REVIEW":
            return
        if self.work.review_id != review_id or decision not in ("approve", "decline"):
            return
        if not self.write(f":draft {decision} {review_id}"):
            self.work_notice("Couldn’t send the review decision. Try again once Nova is available.")
            return
        self.metrics.start("desktop")
        self.append("You", "Approve & save" if decision == "approve" else "Decline")
        self.set_activity("local", "Saving the approved draft" if decision == "approve" else "Declining the draft")
        self.set_state("busy")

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
            self.metrics.start("desktop")
            self.append("You", "Retry")
            self.set_activity("local", "Retrying the current task")
            self.set_state("busy")

    def dictate(self):
        if self.voice_session:
            self.end_voice()
            return
        if self.stop:
            self.stop.set()
            return
        self.stop = threading.Event()
        self.update_wake()
        self.mic.configure(text=STOP_ICON)
        self.info.set("Listening")
        self.update_send()
        threading.Thread(target=self.capture, args=(self.stop,), daemon=True).start()

    def prepare_voice(self, exe):
        try:
            result = subprocess.run([exe, "--cache-voice-cues"], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=180)
            with (Path("logs") / "voice-cues.log").open("a", encoding="utf-8") as log:
                log.write(result.stdout)
            for line in result.stdout.splitlines():
                attempt = model_attempt(line)
                if attempt:
                    self.events.put(("model-usage", attempt))
            result.check_returncode()
        except (OSError, subprocess.SubprocessError):
            logging.exception("Could not prepare HeyGen voice cues")

    def play_cue(self, name, asynchronous=False):
        path = Path("audio_output") / "voice-cues" / (name + ".wav")
        if not path.is_file():
            return False
        flags = winsound.SND_FILENAME | winsound.SND_NODEFAULT
        try:
            winsound.PlaySound(str(path), flags | (winsound.SND_ASYNC if asynchronous else 0))
            return True
        except RuntimeError:
            logging.exception("Could not play the %s voice cue", name)
            return False

    def acknowledge_wait(self):
        self.thinking_timer = None
        if self.voice_session and self.state == "busy":
            self.thinking_played = self.play_cue("hold-on", asynchronous=True)

    def cancel_wait_cue(self):
        if self.thinking_timer is not None:
            self.root.after_cancel(self.thinking_timer)
            self.thinking_timer = None
        if self.thinking_played:
            winsound.PlaySound(None, 0)
            self.thinking_played = False

    def start_voice(self):
        if self.voice_session or self.stop or self.state not in ("idle", "result", "question"):
            return
        self.voice_session = True
        self.voice_retry = False
        greetings = [name for name in ("yeah", "whats-up", "trouble") if name != self.last_greeting]
        self.last_greeting = random.choice(greetings)
        self.pending_voice_cue = self.last_greeting
        self.update_wake()
        self.listen_voice()

    def end_voice(self):
        if not self.voice_session:
            return
        self.voice_session = False
        self.pending_voice_cue = None
        self.cancel_wait_cue()
        if self.stop:
            self.stop.set()
            winsound.PlaySound(None, 0)
        self.info.set("Shift+Enter for a new line")
        self.mic.configure(text=MIC_ICON)
        self.update_wake()

    def listen_voice(self, cue=None):
        if not self.voice_session or self.stop or self.voice_waiting:
            return
        cue = cue or self.pending_voice_cue
        self.pending_voice_cue = None
        self.stop = stop = threading.Event()
        self.update_wake()
        self.mic.configure(text=STOP_ICON)
        self.info.set("Voice chat · Listening")
        self.update_send()
        threading.Thread(target=self.capture_voice, args=(stop, cue), daemon=True).start()

    def speech_model(self, *, hands_free=False, local_files_only=False):
        size = "small" if hands_free else "large-v3"
        with self.model_lock:
            if size not in self.models:
                from faster_whisper import WhisperModel
                nvidia = Path(sys.prefix)/"Lib"/"site-packages"/"nvidia"
                for lib in nvidia.glob("*/bin"):
                    if str(lib) not in os.environ["PATH"].split(os.pathsep):
                        os.environ["PATH"] = str(lib)+os.pathsep+os.environ["PATH"]
                device, precision = ("cuda", "float16") if hands_free else ("auto", "default")
                self.models[size] = WhisperModel(size, device=device, compute_type=precision,
                                                 local_files_only=local_files_only)
            return self.models[size]

    def warm_voice_model(self):
        from huggingface_hub.errors import LocalEntryNotFoundError

        try:
            import numpy as np
            model = self.speech_model(hands_free=True, local_files_only=True)
            segments, _ = model.transcribe(np.zeros(8000, dtype=np.float32), language="en", beam_size=1,
                                          max_new_tokens=1, condition_on_previous_text=False)
            next(segments, None)
        except LocalEntryNotFoundError:
            # Download only on an actual request when the model isn't installed.
            pass
        except Exception:
            logging.exception("Could not warm Whisper")

    def capture_voice(self, stop, cue):
        words = None
        try:
            import numpy as np
            import sounddevice as sd
            if cue and not stop.is_set():
                self.play_cue(cue)
            frames = []
            preroll = deque(maxlen=2)
            quiet = 0
            started = time.monotonic()
            with self.wake.microphone:
                if stop.is_set():
                    return
                with sd.InputStream(samplerate=16000, channels=1, dtype="float32", blocksize=1600) as stream:
                    while not stop.is_set():
                        chunk, _ = stream.read(1600)
                        loud = np.max(np.abs(chunk)) > .012
                        if loud and not frames:
                            frames.extend(preroll)
                        if loud or frames:
                            frames.append(chunk)
                            quiet = 0 if loud else quiet + 1
                        else:
                            preroll.append(chunk)
                        if frames and (quiet >= 6 or len(frames) >= 250):
                            break
                        if not frames and time.monotonic() - started >= 12:
                            break
            if frames and not stop.is_set():
                words = self.transcribe_turn(
                    "Whisper Small", self.speech_model(hands_free=True), np.concatenate(frames).flatten(),
                    beam_size=1, condition_on_previous_text=False,
                )
        except Exception as error:
            self.events.put(("error", str(error)))
        finally:
            self.events.put(("voice-turn", (stop, None if stop.is_set() else words)))

    def update_wake(self):
        if self.voice_session or self.stop or self.closing or self.state in ("starting", "offline"):
            self.wake.enabled.clear()
        else:
            self.wake.enabled.set()

    def transcribe_turn(self, label, model, audio, **options):
        success = False
        try:
            segments, _ = model.transcribe(audio, vad_filter=True, **options)
            words = " ".join(segment.text.strip() for segment in segments).strip()
            success = True
            return words
        finally:
            self.events.put(("model-usage", (label, "turn", success)))

    def capture(self, stop):
        try:
            import numpy as np
            import sounddevice as sd
            model = self.speech_model()
            def commit(frames):
                audio = np.concatenate(frames).flatten()
                words = self.transcribe_turn("Whisper Large-v3", model, audio)
                if words:
                    self.events.put(("words", words))
            chunks = queue.Queue()
            def receive(data, count, timing, status):
                chunks.put(data.copy())
            frames = []
            quiet = 0
            with self.wake.microphone, sd.InputStream(
                samplerate=16000, channels=1, dtype="float32", blocksize=1600, callback=receive
            ):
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
        if self.pointer_timer is not None:
            self.root.after_cancel(self.pointer_timer)
            self.pointer_timer = None

        start = self.position or (x + 22, y + 12)
        duration = POINTER_DURATION if not click and start != (x, y) and motion_enabled() else 0
        self.canvas.delete("all")
        self.canvas.create_polygon(4, 4, 24, 17, 15, 18, 18, 28, 14, 30, 10, 20, 4, 25,
                                   fill=CHAMPAGNE, outline=INK)
        self.canvas.create_rectangle(22, 11, 152, 34, fill=PAPER, outline=TAUPE)
        self.canvas.create_text(87, 22, text=label or ("Agent clicking…" if click else "Agent moving…"),
                                fill=INK, font=("Segoe UI", 10))
        if click:
            self.canvas.create_oval(1, 1, 15, 15, outline=ACCENT, width=2)

        hwnd = win.GetAncestor(self.pointer.winfo_id(), 2)
        if not self.pointer.winfo_viewable():
            foreground = win.GetForegroundWindow()
            flags = win.GetWindowLongW(wt.HWND(hwnd), -20)
            win.SetWindowLongW(wt.HWND(hwnd), -20, flags | 0x08080020)
            with VirtualDesktopManager() as desktops:
                desktops.follow(hwnd, foreground)
        started = time.perf_counter()

        def hide_pointer():
            self.pointer_timer = None
            self.position = None
            self.pointer.withdraw()

        def frame():
            elapsed = time.perf_counter() - started
            progress = min(1.0, elapsed / duration) if duration else 1.0
            eased = 1 - (1 - progress) ** 3
            px = round(start[0] + (x - start[0]) * eased)
            py = round(start[1] + (y - start[1]) * eased)
            self.position = (px, py)
            win.SetWindowPos(wt.HWND(hwnd), wt.HWND(-1), px - 4, py - 4, 160, 38, 0x0010)
            if progress < 1:
                next_frame = min(duration, (int(elapsed * POINTER_FPS) + 1) / POINTER_FPS)
                remaining = next_frame - (time.perf_counter() - started)
                self.pointer_timer = self.root.after(max(1, math.ceil(1000 * remaining)), frame)
            else:
                self.pointer_timer = self.root.after(1550, hide_pointer)

        frame()
        self.pointer.deiconify()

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
                            self.tap = None
                            self.events.put(("open",""))
                        elif key == 78 and self.down == {78} and not any(
                            win.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)
                        ):
                            if self.tap is not None and fg == self.target and now - self.tap <= 0.45:
                                self.events.put(("open",""))
                                self.tap = None
                            else:
                                self.tap, self.target = now, fg
                        else:
                            self.tap = None
            return win.CallNextHookEx(None, code, event, address)
        self.callback = on_key
        self.hook = win.SetWindowsHookExW(13, on_key, ct.windll.kernel32.GetModuleHandleW(None), 0)
        if not self.hook:
            self.info.set("Global shortcut unavailable")

    def tick(self):
        self.tick_timer = None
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
        self.refresh_dashboard()
        self.island.update()
        self.tick_timer = self.root.after(35, self.tick)

    def handle_event(self, tag, data):
        if tag == "open" or (tag == "wake" and self.wake.enabled.is_set()):
            if not self.closing:
                self.show()
                if tag == "wake":
                    self.start_voice()
        elif tag == "wake-status":
            if not self.closing:
                self.wake_status.set(data)
        elif tag == "model-usage":
            self.metrics.record(data)
        elif tag == PLANNER_REQUEST:
            self.metrics.planner_request("phone" if self.phone_busy else "desktop")
        elif tag == "usage-history":
            self.usage_average, self.usage_samples = data
        elif tag == "exit":
            if self.closing:
                self.destroy()
                return True
            self.metrics.finish("desktop", "Stopped")
            self.metrics.finish("phone", "Stopped")
            self.set_state("offline")
            error = "Nova closed." if data == 0 else "Nova stopped unexpectedly. See logs/desktop-ui.log."
            self.append("Nova", error)
        elif tag == "[OVERLAY_READY] ":
            ready = json.loads(data or "{}")
            self.reset_event = ready.get("reset_event")
            self.pause_event = ready.get("pause_event")
            if ready.get("twring"):
                profile = ready.get("twring_profile")
                self.reminders.profile = ROOT / profile if profile else Path(os.environ["APPDATA"]) / "cord-connect"
            self.reminders.ready = True
            self.refresh_reminders()
            self.phone_status.set("Phone enabled" if ready.get("twring") else "")
            if self.state == "starting":
                self.set_state("idle")
                if self.proc is not None:
                    threading.Thread(target=self.warm_voice_model, daemon=True).start()
        elif tag == "input":
            if self.state == "starting":
                self.set_state("idle")
        elif tag == "[OVERLAY_ACTIVITY] ":
            self.activity_drawer.update_snapshot(json.loads(data))
            self.refresh_activity_drawer()
        elif tag == "[OVERLAY_RESULT] ":
            self.cancel_wait_cue()
            if self.closing:
                return False
            if self.state == "resetting":
                # The current task can enter its menu before our event is
                # observed. The menu's explicit reset line closes that race.
                if not self.reset_forwarded:
                    self.reset_forwarded = self.write(":reset")
                return False
            result = json.loads(data)
            self.pause_requested = False
            handoff = getattr(self, "handoff_requested", False)
            self.handoff_requested = False
            self.voice_waiting = True
            question = result.get("question")
            outcome = result.get("outcome")
            if question or result.get("retry"):
                self.metrics.waiting("desktop")
            else:
                status = {"FAILED": "Failed", "CANCELLED": "Stopped",
                          "PARTIAL_SUCCESS": "Partial"}.get(outcome, "Finished")
                self.metrics.finish("desktop", status)
            self.question_reason = result.get("question_reason", "")
            answer = result.get("answer")
            if question:
                self.append("Nova", question)
            else:
                self.append("Nova", answer or result.get("message") or "Finished.")
            self.info.set("Shift+Enter for a new line")
            self.set_state("question" if question else "result", retry=result.get("retry", False))
            work = getattr(self, "work", None)
            if work is not None:
                work.deactivate_review()
                receipt = result.get("receipt")
                draft = result.get("draft_review")
                if isinstance(receipt, dict) and receipt:
                    work.receipt(receipt)
                if question and isinstance(draft, dict):
                    work.review(draft)
            if handoff and self.question_reason == "USER_PAUSE":
                self.take_over_work()
            if not question and result.get("outcome") == "COMPLETED" and not result.get("conversational"):
                self.notification.show()
        elif tag == "[OVERLAY_LISTEN]":
            if self.state in ("result", "question"):
                self.voice_waiting = False
                self.listen_voice()
        elif tag == "[OVERLAY_RESET] ":
            self.cancel_wait_cue()
            self.pause_requested = self.handoff_requested = self.phone_paused = self.phone_awaiting = False
            reset = json.loads(data)
            ready = reset.get("ready", True) if isinstance(reset, dict) else True
            self.metrics.finish("desktop", "Stopped")
            self.metrics.finish("phone", "Stopped")
            if not ready:
                self.metrics.start("desktop", fresh=True)
            self.append("Nova", reset.get("text") if isinstance(reset, dict) else reset)
            self.info.set("Shift+Enter for a new line")
            self.set_activity("local", "" if ready else "Starting the new request")
            self.set_state("idle" if ready else "busy")
            if ready and self.visible:
                self.box.focus_set()
            if ready:
                self.voice_waiting = False
                self.listen_voice()
        elif tag == "[OVERLAY_PHONE] ":
            turn = json.loads(data)
            from_user = turn.get("role") == "user"
            self.phone_busy = from_user
            self.phone_awaiting = not from_user and bool(turn.get("awaiting"))
            self.phone_paused = self.phone_awaiting and turn.get("question_reason") == "USER_PAUSE"
            if from_user:
                self.metrics.start("phone", fresh=bool(turn.get("fresh")))
                self.activity_drawer.select("phone", fresh=bool(turn.get("fresh")))
            elif turn.get("awaiting"):
                self.metrics.waiting("phone")
            else:
                status = "Finished" if turn.get("completed") else "Ended"
                self.metrics.finish("phone", status)
            text = turn.get("text") or ""
            self.append("You · Phone" if from_user else "Nova · Phone", text)
            receipt = turn.get("receipt")
            if not from_user and isinstance(receipt, dict) and receipt:
                self.work.receipt(receipt)
            self.set_activity("phone", f"Working on {text}" if from_user else "")
            if not self.closing and self.state != "resetting" and turn.get("completed"):
                self.notification.show()
            if not from_user and self.state == "resetting" and not self.reset_forwarded:
                self.reset_forwarded = self.write(":reset")
        elif tag == "[OVERLAY_ACTION] ":
            self.action_pointer(data)
        elif tag in ("[OVERLAY_MOVE] ", "[OVERLAY_CLICK] "):
            coords = data.split()
            if len(coords) == 2 and all(x.lstrip("-").isdigit() for x in coords):
                self.point(*map(int, coords), tag == "[OVERLAY_CLICK] ")
        elif tag in PROGRESS and (self.phone_busy or self.state == "busy"):
            self.cancel_wait_cue()
            detail = {"[DEPENDENCY_RETRY] ": "Retrying the request",
                      "[PAUSE_REQUESTED] ": "Pausing after the current action"}.get(tag, data)
            self.set_activity("phone" if self.phone_busy else "local", detail)
        elif tag == "words":
            self.box.insert("insert", data + " ")
        elif tag == "voice-turn":
            stop, words = data
            if stop is not self.stop:
                return False
            self.stop = None
            self.update_wake()
            self.update_send()
            if not self.voice_session:
                return False
            if words:
                self.voice_retry = False
                if words.lower().strip(" .!?") in ("stop listening", "end voice chat"):
                    self.end_voice()
                elif not self.send(words):
                    self.listen_voice()
            elif words == "" and not self.voice_retry:
                self.voice_retry = True
                self.listen_voice("again")
            else:
                self.end_voice()
        elif tag == "mic-off":
            self.stop = None
            self.update_wake()
            self.mic.configure(text=MIC_ICON)
            if self.info.get() == "Listening":
                self.info.set("Shift+Enter for a new line")
            self.update_send()
        elif tag == "error":
            self.end_voice()
            self.info.set("Dictation unavailable. Check your microphone and voice setup.")
            self.append("Nova", f"Dictation unavailable. {data}")
        return False

    def destroy(self):
        self.wake.close()
        self.notification.close()
        for timer in (self.tick_timer, self.pointer_timer, self.reminder_timer):
            if timer is not None:
                self.root.after_cancel(timer)
        if self.hook:
            win.UnhookWindowsHookEx(wt.HANDLE(self.hook))
        self.root.destroy()
        if self.caption_icon:
            win.DestroyIcon(self.caption_icon)

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.wake.close()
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
    Path("logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=Path("logs") / "desktop-features.log", encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
    try:
        app = Overlay(sys.argv[1])
    except Exception:
        logging.exception("Nova desktop startup failed")
        raise
    app.root.mainloop()

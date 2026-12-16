"""Native work receipts, Markdown previews, and activity controls."""

import logging
import os
from pathlib import Path
import subprocess
import tkinter as tk
from tkinter import font, ttk
from urllib.parse import urlsplit
import webbrowser


OUTCOMES = {
    "COMPLETED": "Completed",
    "PARTIAL_SUCCESS": "Partial result",
    "NEEDS_USER": "Waiting for your input",
    "RETRYABLE": "Ready to retry",
    "EXTERNAL_UNAVAILABLE": "Dependency unavailable",
    "FAILED": "Couldn’t finish",
    "CANCELLED": "Stopped",
}
ASSURANCES = {
    "DISPATCH_CONFIRMED": "Dispatched. Outcome unconfirmed.",
    "CORRELATED": "Verified by Nova from matching evidence.",
    "EXACT": "Verified by Nova.",
    "USER_CONFIRMED": "Confirmed by you.",
    "UNAVAILABLE": "Outcome unconfirmed.",
}
EVIDENCE_SOURCES = {
    "accessibility": "Windows accessibility",
    "human_attestation": "Your confirmation",
    "ocr": "Screen text",
    "dom": "Page content",
    "file_readback": "File readback",
}


def usable_url(value):
    if not isinstance(value, str) or any(ord(char) <= 32 for char in value):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme in ("http", "https") and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def local_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return None
    path = Path(value)
    return path if path.is_absolute() else None


def short_text(value, length):
    text = " ".join(value.split()) if isinstance(value, str) else ""
    return text if len(text) <= length else text[:length - 1].rstrip() + "…"


class TranscriptWork:
    def __init__(self, chat, notify, draft_action, palette):
        self.chat = chat
        self.notify = notify
        self.draft_action = draft_action
        self.palette = palette
        self.review_id = None
        self.review_buttons = ()
        self.preview_font = font.Font(root=chat, family="Consolas", size=10)
        self.previews = []
        self.action_rows = []
        chat.tag_configure("work-heading", font=("Segoe UI Semibold", 11),
                           lmargin1=12, lmargin2=12, rmargin=14, spacing1=9, spacing3=5)
        chat.tag_configure("work-details", font=("Segoe UI", 10),
                           lmargin1=12, lmargin2=12, rmargin=14, spacing2=2, spacing3=4)
        chat.tag_configure("work-control", lmargin1=12, lmargin2=12, spacing1=4, spacing3=9)
        chat.bind("<Configure>", self.resize_previews, add="+")
        self.apply_theme()

    def apply_theme(self):
        colors = self.palette()
        self.chat.tag_configure("work-heading", foreground=colors["accent"])
        self.chat.tag_configure("work-details", foreground=colors["ink"])
        for row in self.action_rows:
            row.configure(background=colors["chat"])
        for frame, preview in self.previews:
            frame.configure(background=colors["card"])
            preview.configure(background=colors["card"], foreground=colors["ink"],
                              highlightbackground=colors["line"], highlightcolor=colors["accent"],
                              selectbackground=colors["selection"], selectforeground=colors["selection_ink"])

    def resize_previews(self, _event=None):
        width = self.chat.winfo_width()
        if width <= 1:
            return
        chars = max(17, min(94, (width - 76) // self.preview_font.measure("M")))
        for _, preview in self.previews:
            if int(preview["width"]) != chars:
                preview.configure(width=chars)

    def deactivate_review(self):
        self.review_id = None
        for button in self.review_buttons:
            button.state(["disabled"])
        self.review_buttons = ()

    def open_url(self, url):
        if not usable_url(url):
            return
        try:
            if not webbrowser.open(url, new=2):
                self.notify("Couldn’t open the link.")
        except (OSError, webbrowser.Error):
            logging.exception("Could not open a receipt link")
            self.notify("Couldn’t open the link.")

    def open_path(self, path, kind):
        try:
            if kind == "saved_draft" and path.is_file() and path.suffix.lower() == ".md":
                os.startfile(path)
            elif kind == "folder" and path.is_dir():
                os.startfile(path)
            elif kind == "file" and path.is_file():
                subprocess.Popen([str(Path(os.environ["SystemRoot"]) / "explorer.exe"), f"/select,{path}"])
            else:
                self.notify("That item is no longer available.")
        except (OSError, KeyError):
            logging.exception("Could not open a receipt item")
            self.notify("Couldn’t open that item.")

    def line(self, value, heading=False):
        if isinstance(value, str) and value.strip():
            self.chat.insert("end", value + "\n", "work-heading" if heading else "work-details")

    def buttons(self, actions):
        row = tk.Frame(self.chat, background=self.palette()["chat"])
        self.action_rows.append(row)
        buttons = []
        for label, action in actions:
            button = ttk.Button(row, style="Nova.TButton", text=label, command=action)
            button.pack(side="left", padx=(0, 7))
            buttons.append(button)
        self.chat.window_create("end", window=row, padx=8)
        self.chat.insert("end", "\n", "work-control")
        return tuple(buttons)

    def receipt(self, data):
        scrolled_to_end = self.chat.yview()[1] >= .995
        self.chat.configure(state="normal")
        try:
            outcome = OUTCOMES.get(data.get("outcome"))
            self.line(f"Work receipt  /  {outcome}" if outcome else "Work receipt", heading=True)
            assurance = ASSURANCES.get(data.get("assurance"))
            self.line(assurance)
            for step in data.get("steps", ()):
                if isinstance(step, dict):
                    self.line(step.get("text"))
            for effect in data.get("effects", ()):
                if not isinstance(effect, dict):
                    continue
                description = ASSURANCES.get(effect.get("assurance"))
                source = effect.get("source")
                if not isinstance(source, str):
                    source = ""
                source = EVIDENCE_SOURCES.get(source, source.replace("_", " "))
                effect_text = (effect.get("step"), description, source)
                self.line(" · ".join(field for field in effect_text if isinstance(field, str) and field))
            for target in data.get("targets", ()):
                if not isinstance(target, dict):
                    continue
                path = local_path(target.get("path"))
                url = target.get("url")
                kind = target.get("kind")
                self.line(target.get("label"))
                if usable_url(url):
                    self.buttons((("Open link", lambda value=url: self.open_url(value)),))
                elif path is not None and kind in ("saved_draft", "file", "folder"):
                    label = "Open file" if kind == "saved_draft" else "Show in Explorer"
                    self.buttons(((label, lambda value=path, item=kind: self.open_path(value, item)),))
            self.line(data.get("issue"))
            self.line(data.get("recovery"))
        finally:
            self.chat.configure(state="disabled")
        if scrolled_to_end:
            self.chat.see("end")

    def review(self, data):
        review_id, markdown = data.get("id"), data.get("markdown")
        if not isinstance(review_id, str) or not review_id or not isinstance(markdown, str):
            return
        self.deactivate_review()
        self.review_id = review_id
        scrolled_to_end = self.chat.yview()[1] >= .995
        self.chat.configure(state="normal")
        try:
            self.line("Review Markdown draft", heading=True)
            self.line(data.get("path"))
            frame = tk.Frame(self.chat)
            preview = tk.Text(frame, font=self.preview_font, width=49,
                              height=max(4, min(8, len(markdown.splitlines()))),
                              wrap="word", padx=9, pady=6, borderwidth=0, highlightthickness=1)
            scroll = ttk.Scrollbar(frame, orient="vertical", command=preview.yview)
            preview.configure(yscrollcommand=scroll.set)
            preview.pack(side="left", fill="both", expand=True)
            scroll.pack(side="right", fill="y")
            preview.insert("1.0", markdown)
            preview.configure(state="disabled")
            self.previews.append((frame, preview))
            self.chat.window_create("end", window=frame, padx=12)
            self.chat.insert("end", "\n", "work-control")
            self.apply_theme()
            self.resize_previews()
            sources = data.get("sources", ())
            if sources:
                self.line("Sources", heading=True)
            for index, source in enumerate(sources, 1):
                if not isinstance(source, dict):
                    continue
                url = source.get("url")
                title = source.get("title") or url
                if isinstance(title, str):
                    provenance = "Observed link" if source.get("evidence_id") else "Planner supplied"
                    self.line(f"{title} · {provenance}")
                if usable_url(url):
                    if source.get("title") != url:
                        self.line(url)
                    self.buttons(((f"Open source {index}", lambda value=url: self.open_url(value)),))

            def respond(decision):
                if self.review_id == review_id:
                    self.draft_action(review_id, decision)

            self.review_buttons = self.buttons((("Approve & save", lambda: respond("approve")),
                                                ("Decline", lambda: respond("decline"))))
        finally:
            self.chat.configure(state="disabled")
        if scrolled_to_end:
            self.chat.see("end")


class ActivityDrawer(tk.Frame):
    def __init__(self, parent, *, style, background, foreground, secondary, border, pause, take_over, resume):
        super().__init__(parent, background=background, highlightbackground=border, highlightthickness=1,
                         padx=12, pady=8)
        self.columnconfigure(1, weight=1)
        self.entries = {"desktop": {}, "phone": {}}
        self.current = "desktop"
        self.is_open = False
        self.heading = tk.Label(self, text="Desktop activity", bg=background, fg=foreground,
                                font=("Segoe UI Semibold", 10))
        self.heading.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 3))
        self.target = tk.Label(self, bg=background, fg=foreground, font=("Segoe UI", 9), justify="left")
        self.verified = tk.Label(self, bg=background, fg=foreground, font=("Segoe UI", 9), justify="left")
        for row, title, label in ((1, "Target", self.target), (2, "Last verified", self.verified)):
            tk.Label(self, text=title, bg=background, fg=secondary, font=("Segoe UI", 9)
                     ).grid(row=row, column=0, sticky="nw", padx=(0, 9))
            label.grid(row=row, column=1, sticky="w")
        self.status = tk.Label(self, bg=background, fg=secondary, font=("Segoe UI", 9), justify="left")
        self.status.grid(row=3, column=0, columnspan=2, sticky="w", pady=(3, 0))
        self.controls = tk.Frame(self, bg=background)
        self.controls.grid(row=4, column=0, columnspan=2, sticky="w", pady=(5, 0))
        self.pause = ttk.Button(self.controls, text="Pause", style=style, command=pause)
        self.take_over = ttk.Button(self.controls, text="Take over", style=style, command=take_over)
        self.resume = ttk.Button(self.controls, text="Resume", style=style, command=resume)
        self.bind("<Configure>", self.resize_labels)

    def resize_labels(self, event):
        for label in (self.target, self.verified):
            label.configure(wraplength=max(130, event.width - 117))
        self.status.configure(wraplength=max(180, event.width - 26))

    def toggle(self):
        self.is_open = not self.is_open
        if self.is_open:
            self.grid()
        else:
            self.grid_remove()

    def select(self, source, fresh=False):
        if source not in self.entries:
            return
        if fresh:
            self.entries[source].clear()
        self.current = source

    def update_snapshot(self, value):
        source = value.get("source")
        if source not in self.entries:
            return
        self.select(source, fresh=bool(value.get("reset")))
        for key in ("target", "verified"):
            if key in value:
                self.entries[source][key] = short_text(value[key], 165)

    def refresh(self, *, desktop_running, desktop_paused, phone_running, phone_awaiting,
                phone_paused, requesting_pause):
        current = self.entries[self.current]
        phone = self.current == "phone"
        self.heading.configure(text="Phone activity" if phone else "Desktop activity")
        self.target.configure(text=current.get("target") or "No target observed")
        self.verified.configure(text=current.get("verified") or "No step verified yet")
        status = ""
        if phone and phone_paused:
            status = "Use Continue in Twring when you’re ready."
        elif phone and phone_awaiting:
            status = "Respond to Nova in Twring."
        elif phone and phone_running:
            status = "Phone task in progress."
        elif requesting_pause:
            status = "Pausing after the current action…"
        elif desktop_paused:
            status = "Nova is paused. Resume checks the target again."
        self.status.configure(text=status)
        if status:
            self.status.grid()
        else:
            self.status.grid_remove()
        buttons = (self.take_over, self.resume) if desktop_paused and not phone else (
            (self.pause, self.take_over) if desktop_running and not phone else ()
        )
        for button in (self.pause, self.take_over, self.resume):
            if button not in buttons:
                button.pack_forget()
            elif button.winfo_manager() != "pack":
                button.pack(side="left", padx=(0, 7))
        self.pause.state(["disabled"] if requesting_pause else ["!disabled"])
        self.take_over.state(["disabled"] if requesting_pause else ["!disabled"])
        if buttons:
            self.controls.grid()
        else:
            self.controls.grid_remove()

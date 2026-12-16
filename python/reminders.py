"""Local one-shot reminders for Nova's desktop overlay."""
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import os
import re
import sqlite3
import subprocess
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
CONNECTOR = ROOT / "logs/twring/twring-connect.mjs"
EXAMPLE = 'Try “Remind me in 20 minutes to call Alex” or “Call me tomorrow at 9 AM to remind me to leave”.'
CREATE = re.compile(r"(remind me|call me) (?=in\b|after\b|at\b|today\b|tomorrow\b|to\b)(.+)", re.I)
RELATIVE = r"(?:in|after) (\d{1,6}|a|an|one)\s*(second|sec|s|minute|min|m|hour|hr|h|day|d)s?"
ABSOLUTE = r"(?:(today|tomorrow) )?at (\d{1,2})(?::(\d\d))?\s*([ap]\.?m\.?)?"
TRAILING_TIME = re.compile(rf"to (?P<body>.+) (?P<when>{RELATIVE}|{ABSOLUTE})", re.I)


def due_time(phrase, now):
    relative = re.fullmatch(RELATIVE, phrase)
    if relative:
        amount, unit = relative.groups()
        seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        return now + (int(amount) if amount.isdigit() else 1) * seconds[unit[0]]
    absolute = re.fullmatch(ABSOLUTE, phrase)
    if not absolute:
        raise ValueError
    day, hour, minute, suffix = absolute.groups()
    hour = int(hour)
    if suffix:
        if not 1 <= hour <= 12:
            raise ValueError
        hour = hour % 12 + (12 if suffix.startswith("p") else 0)
    elif minute is None:
        raise ValueError
    local = datetime.fromtimestamp(now) + timedelta(days=int(day == "tomorrow"))
    target = local.replace(hour=hour, minute=int(minute or 0), second=0, microsecond=0)
    # A skipped or repeated local time needs clarification at a DST transition.
    if target.timestamp() != target.replace(fold=1).timestamp():
        raise ValueError
    return int(target.timestamp())


def describe(row):
    when = datetime.fromtimestamp(row["due"]).strftime("%a %d %b %Y, %I:%M %p")
    channel = f" · Twring {row['phone']}" if row["phone"] else ""
    return f"#{row['id']} · {when}{channel} · {row['body']}"


class Reminders:
    def __init__(self, path=ROOT / "local/reminders.sqlite3"):
        self.path = path
        self.worker = None
        self.profile = None
        self.ready = False

    def connect(self):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        db = sqlite3.connect(self.path, timeout=0.25)
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, due INTEGER NOT NULL,
            body TEXT NOT NULL, phone TEXT, dismissed INTEGER NOT NULL DEFAULT 0
        )""")
        return db

    def command(self, raw):
        text = " ".join(raw.split()).rstrip(".!?")
        text = re.sub(r"^(?:hey nova[, ]+)?(?:please )?", "", text, flags=re.I)
        listing = re.fullmatch(r"(?:show|list)(?: me)?(?: my| all)? reminders|what are my reminders", text, re.I)
        cancel = re.fullmatch(r"(?:dismiss|cancel|delete) reminder (?:number )?#?(\d{1,18})", text, re.I)
        create = CREATE.fullmatch(text)
        if not (listing or cancel or create):
            if re.match(r"remind me\b|call me (?:in|at|tomorrow|today)\b", text, re.I):
                return EXAMPLE
            return None
        with closing(self.connect()) as db, db:
            if listing:
                rows = db.execute("SELECT * FROM reminders WHERE dismissed=0 ORDER BY due,id")
                return "\n".join(map(describe, rows)) or "You have no pending reminders."
            if cancel:
                return self.dismiss(db, int(cancel[1]))
            phone = create[1].lower() == "call me"
            trailing = TRAILING_TIME.fullmatch(create[2])
            if trailing:
                when, body = trailing.group("when", "body")
            else:
                when, *description = re.split(" to ", create[2], maxsplit=1, flags=re.I)
                if description:
                    body = description[0]
                elif when.lower().startswith(("in ", "after ")):
                    body = f"Time’s up · {when.split(' ', 1)[1]}"
                else:
                    body = "Scheduled reminder"
            now = int(time.time())
            try:
                due = due_time(when.lower(), now)
            except (ValueError, OverflowError, OSError):
                return EXAMPLE
            if due <= now:
                return "Please choose a future time. " + EXAMPLE
            if phone:
                body = re.sub(r"^remind me (?:to )?", "", body, flags=re.I).strip()
                if not self.profile:
                    return "Twring is unavailable. Enable and pair Nova, or use “Remind me” for a desktop alert."
                if len("Reminder: " + body) > 140:
                    return "Please shorten the phone reminder to 130 characters."
            cursor = db.execute("INSERT INTO reminders(due,body,phone) VALUES(?,?,?)",
                                (due, body, "scheduled" if phone else None))
            row = db.execute("SELECT * FROM reminders WHERE id=?", (cursor.lastrowid,)).fetchone()
            return "Reminder saved " + describe(row)

    @staticmethod
    def dismiss(db, number):
        cursor = db.execute("UPDATE reminders SET dismissed=1 WHERE id=? AND dismissed=0", (number,))
        return f"Dismissed reminder #{number}." if cursor.rowcount else "No active reminder with that number."

    def poll(self):
        now = int(time.time())
        with closing(self.connect()) as db:
            if self.ready and (self.worker is None or not self.worker.is_alive()):
                # Commit the claim before launching Node. An interrupted ring must never be replayed.
                with db:
                    row = db.execute("""UPDATE reminders SET phone='dispatch attempted'
                        WHERE id=(SELECT id FROM reminders WHERE dismissed=0 AND due<=?
                        AND phone='scheduled' ORDER BY due,id LIMIT 1)
                        RETURNING id,body""", (now,)).fetchone()
                if row:
                    self.worker = threading.Thread(target=self.ring, args=(row,), daemon=True)
                    self.worker.start()
            return db.execute("SELECT * FROM reminders WHERE dismissed=0 AND due<=? ORDER BY due,id",
                              (now,)).fetchall()

    def ring(self, row):
        status = "unavailable"
        if self.profile and CONNECTOR.is_file():
            allowed = {"APPDATA", "COMSPEC", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
                       "PATH", "SYSTEMROOT", "TEMP", "TMP", "USERPROFILE"}
            env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
            env["CORD_CONNECT_CONFIG_DIR"] = str(self.profile)
            try:
                result = subprocess.run(
                    ["node.exe", str(CONNECTOR), "ring", "Reminder: " + row["body"],
                     "--agent", "custom", "--wait"], cwd=ROOT, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
                status = {0: "answered", 2: "refused", 3: "declined", 4: "missed",
                          5: "cancelled"}.get(result.returncode, "failed")
            except subprocess.TimeoutExpired:
                status = "outcome unknown"
            except OSError:
                status = "failed to start"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE reminders SET phone=? WHERE id=?", (status, row["id"]))

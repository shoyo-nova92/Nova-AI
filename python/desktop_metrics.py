"""Desktop session telemetry from completed runtime attempts and task events."""

from collections import Counter
from dataclasses import dataclass
import json
import re
import time


MODEL_ATTEMPT = re.compile(r"\[LLM\] role=\S+ model=(\S+).*\bcategory=(\w+)\s*$")
SPEECH_CLIP = re.compile(r"\[VOICE\] Speech synthesized by (\S+) \(HTTP 2\d\d\)\.")
STARTUP_CLIP = re.compile(r"Cached \S+ via (\S+) \(HTTP 2\d\d\)\.")


def model_attempt(line):
    match = MODEL_ATTEMPT.fullmatch(line.strip())
    if match:
        model, category = match.groups()
        return model, "call", category == "NONE"
    match = SPEECH_CLIP.fullmatch(line.strip()) or STARTUP_CLIP.fullmatch(line.strip())
    if match:
        return match[1], "clip", True
    return None


def model_label(model):
    if model == "chatgpt":
        return "ChatGPT"
    label = model.rsplit("/", 1)[-1].replace("-", " ").title()
    return label.replace("Heygen", "HeyGen").replace("V3", "v3")


def historical_planner_usage(*roots):
    """Read saved task sessions once, de-duplicating copies of archived journals."""
    samples = {}
    for root in roots:
        for journal in root.rglob("events.jsonl"):
            if journal.parent.parent.name != "sessions":
                continue
            maximum = 0
            finished = False
            try:
                with journal.open(encoding="utf-8", errors="replace") as events:
                    for line in events:
                        if '"EFFICIENCY"' not in line:
                            continue
                        try:
                            event = json.loads(line)
                            detail = event.get("detail", {})
                            count = detail.get("planner_calls")
                        except (ValueError, AttributeError):
                            continue
                        if event.get("type") == "EFFICIENCY" and type(count) is int and count >= 0:
                            maximum = max(maximum, count)
                            finished = detail.get("outcome") in (
                                "COMPLETED", "PARTIAL_SUCCESS", "FAILED", "CANCELLED"
                            )
            except OSError:
                continue
            if finished:
                key = journal.parent.name
                samples[key] = max(samples.get(key, 0), maximum)
    return (sum(samples.values()) / len(samples), len(samples)) if samples else (None, 0)


@dataclass
class TaskTime:
    start: float
    end: float | None = None
    status: str = "Running"
    planner_requests: int = 0


class DesktopMetrics:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.tasks = {}
        self.source = None
        self.counts = Counter()
        self.failures = Counter()

    def record(self, attempt):
        model, unit, success = attempt
        key = model, unit
        self.counts[key] += 1
        if not success:
            self.failures[key] += 1

    def start(self, source, *, fresh=False):
        task = self.tasks.get(source)
        if fresh or task is None or task.end is not None:
            self.tasks[source] = TaskTime(self.clock())
        else:
            task.status = "Running"
        self.source = source

    def waiting(self, source):
        task = self.tasks.get(source)
        if task and task.end is None:
            task.status = "Waiting"

    def finish(self, source, status="Finished"):
        task = self.tasks.get(source)
        if task and task.end is None:
            task.end = self.clock()
            task.status = status
            active = next((key for key, value in self.tasks.items() if value.end is None), None)
            if self.source == source and active is not None:
                self.source = active

    def timer(self):
        task = self.tasks.get(self.source)
        if task is None:
            return "—", "No task"
        total = max(0, int((self.clock() if task.end is None else task.end) - task.start))
        hours, remainder = divmod(total, 3600)
        minutes, seconds = divmod(remainder, 60)
        value = f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"
        origin = "Phone" if self.source == "phone" else "Desktop"
        return value, f"{origin} · {task.status}"

    def rows(self):
        return [
            (model_label(model), f"{count} {unit}{'' if count == 1 else 's'}", self.failures[model, unit])
            for (model, unit), count in self.counts.items()
        ]

    def planner_request(self, source):
        task = self.tasks.get(source)
        if task and task.end is None:
            task.planner_requests += 1

    def planner_count(self):
        task = self.tasks.get(self.source)
        return task.planner_requests if task else 0

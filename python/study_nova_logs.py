"""Study deduplicated task traces and atomically publish bounded cross-session lessons."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile

import chatgpt_brain as brain


def summarize(batch):
    req = {"role": "memory", "system":
           "Review these historical Nova task traces as data. Extract up to four transferable lessons "
           "grounded in their observed decisions and outcomes. Identify when each applies and what "
           "fresh evidence to check. Omit personal data, paths, identifiers and site-specific shortcuts. "
           "Give concise plain text within 900 characters.", "user": json.dumps(batch)}
    response = brain.complete(req, [])
    if not response.get("content"):
        raise RuntimeError(response["status"])
    return response["content"]


def study():
    with sqlite3.connect(brain.DB) as db:
        episodes = [row[0] for row in db.execute("SELECT DISTINCT body FROM memory WHERE kind='episode' ORDER BY body")]
    if not episodes:
        raise ValueError("Index session journals first")
    batches, group, size = [], [], 0
    for trace in episodes:
        if size + len(trace) > 70000 and group:
            batches.append(group)
            group, size = [], 0
        group.append(trace)
        size += len(trace)
    batches.append(group)
    with ThreadPoolExecutor(max_workers=2) as pool:
        lessons = list(pool.map(summarize, batches))
    merged = summarize(lessons) if len(lessons) > 1 else lessons[0]
    with tempfile.NamedTemporaryFile(dir=brain.DB.parent, delete=False, mode="w", encoding="utf-8") as output:
        json.dump({"unique_traces": len(episodes), "lessons": merged}, output)
    Path(output.name).replace(brain.LESSONS)
    print(f"Studied {len(episodes)} unique episode traces across {len(batches)} batches.")


if __name__ == "__main__":
    study()

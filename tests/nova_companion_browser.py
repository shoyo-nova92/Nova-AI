"""Exercise Nova Companion in disposable Brave against a local mock site.

Run with .venv-win/Scripts/python.exe tests/nova_companion_browser.py.
Use --chromium when Brave is unavailable. Playwright only instruments tests.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "companion"
RECIPIENT = "Morgan Finch"
DRAFT = "Basketball tomorrow? 🏀 Café at 4?"
COOKIE = "fixture-session-secret"
PASSWORD = "fixture-password-secret"
TOKEN = "fixture-script-token"

SIGNED_IN = """<!doctype html>
<title>Nova QA board</title>
<h1>Local discussion board</h1>
<button id="person">Morgan Finch</button>
<section hidden id="conversation" aria-labelledby="recipient">
  <h2 id="recipient">Morgan Finch</h2>
  <div id="draft" aria-label="Draft" role="textbox" contenteditable="true"></div>
  <button id="send" aria-label="Send message">Send</button>
  <button id="noop">Do nothing</button>
  <p id="delivery" role="status"></p>
</section>
<iframe src="/frame" title="Permitted frame"></iframe>
<iframe id="unpermitted" title="Unpermitted frame"></iframe>
<div style="height:2500px"></div>
<script>
const token = "__TOKEN__";
const discussion = document.querySelector("#conversation");
const draft = document.querySelector("#draft");
const delivery = document.querySelector("#delivery");
document.querySelector("#unpermitted").src = "http://localhost:" + location.port + "/frame";
draft.addEventListener("keydown", event => {
  if (event.key === "Escape") delivery.textContent = "Escape was handled by the local fixture";
});
document.querySelector("#person").addEventListener("click", () => {
  setTimeout(() => { discussion.hidden = false; }, 120);
});
document.querySelector("#send").addEventListener("click", async () => {
  const message = draft.textContent;
  const recipient = document.querySelector("#recipient").textContent;
  if (!message) return;
  const reply = await fetch("/record", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({recipient, message}),
  });
  if (!reply.ok) return;
  draft.textContent = "";
  setTimeout(() => { delivery.textContent = "Delivered to " + recipient + ": " + message; }, 140);
});
</script>""".replace("__TOKEN__", TOKEN)


class FixtureSite:
    def __init__(self):
        self.records = []
        self.searches = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def reply(self, html, status=200, **headers):
                data = html.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                path = urlsplit(self.path).path
                if path == "/sign-in":
                    self.reply("", 302, Location="/board", Set_Cookie=f"qa={COOKIE}; HttpOnly; SameSite=Strict")
                elif path == "/frame":
                    label = "Unpermitted frame content" if self.headers["Host"].startswith("localhost:") else "Permitted frame content"
                    self.reply(f"<button>{label}</button>")
                elif path == "/search":
                    self.reply("""<!doctype html>
                      <title>Nova QA search</title>
                      <form action="/results" method="get" role="search">
                        <select name="category" aria-label="Department"><option value="all">All</option></select>
                        <input type="search" name="q" aria-label="Search catalog" required>
                        <input type="submit" value="Find products">
                      </form>
                      <p id="suggestions">Catalog autocomplete</p>
                      <script>
                        document.querySelector('[name=q]').addEventListener('keydown', event => {
                          if (event.key === 'Enter') document.querySelector('#suggestions').hidden = true;
                        });
                      </script>""")
                elif path == "/results":
                    query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                    site.searches.append(query)
                    # Let autocomplete change before the response arrives.
                    time.sleep(0.6)
                    self.reply(f"<title>Nova QA search results</title><h1>Results for {html.escape(query)}</h1>")
                elif path == "/other":
                    self.reply("<title>Nova QA other page</title><h1>Local alternative page</h1>")
                elif path == "/board" and f"qa={COOKIE}" in self.headers.get("Cookie", ""):
                    self.reply(SIGNED_IN)
                else:
                    self.reply(f'<title>Nova QA login</title><h1>Sign in to continue</h1>'
                               f'<form><input aria-label="Email" autocomplete="username" value="fixture-private-email">'
                               f'<input aria-label="Password" type="password" value="{PASSWORD}">'
                               f'<button>Sign in</button></form>')

            def do_POST(self):
                if self.path != "/record" or f"qa={COOKIE}" not in self.headers.get("Cookie", ""):
                    self.reply("", 403)
                    return
                payload = self.rfile.read(int(self.headers["Content-Length"]))
                site.records.append(json.loads(payload))
                self.reply("recorded")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.other_origin = f"http://localhost:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class Bridge:
    def __init__(self, pairing_file, port):
        self.stderr = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "python" / "nova_companion.py"), "--pairing-file", str(pairing_file), "--port", str(port)],
            cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.stderr,
            text=True, encoding="utf-8", errors="replace",
        )
        self.replies = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.last_id = 0
        self.closed = False
        if self._get_reply() != {"ready": True}:
            diagnostic = self.diagnostic()
            self.close()
            raise AssertionError("Companion could not start on the local test port. " + diagnostic)

    def _read(self):
        for line in self.process.stdout:
            self.replies.put(line)
        self.replies.put(None)

    def request(self, command, **params):
        return self.read_result(self.send(command, **params))

    def send(self, command, **params):
        self.last_id += 1
        if self.process.poll() is not None:
            raise AssertionError(self.diagnostic())
        request = {"id": self.last_id, "command": command, **params}
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()
        return self.last_id

    def _get_reply(self):
        try:
            line = self.replies.get(timeout=78)
        except queue.Empty as error:
            raise AssertionError("Bridge timed out. " + self.diagnostic()) from error
        if line is None:
            raise AssertionError(self.diagnostic())
        return json.loads(line)

    def read_result(self, identifier):
        envelope = self._get_reply()
        if envelope["id"] != identifier:
            raise AssertionError("Bridge returned a different request ID")
        return envelope["result"]

    def diagnostic(self):
        if self.process.poll() is None:
            return "Bridge process is running."
        self.stderr.seek(0)
        return f"Bridge exited ({self.process.returncode}): {self.stderr.read().decode('utf-8', 'replace')}"

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.process.stdin and not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=4)
        self.reader.join(timeout=2)
        self.process.stdout.close()
        self.stderr.close()


class NovaProcess:
    def __init__(self, executable, scratch, pairing_file, provider_url, *, mode="--text"):
        (scratch / ".env").write_text(
            "OPENROUTER_API_KEY=local-fixture-only\n"
            "NOVA_PLANNER_MODEL=local-qa-replay\n"
            f"NOVA_LLM_ENDPOINT={provider_url}\n"
            f"NOVA_COMPANION_PAIRING_FILE={pairing_file}\n"
            "NOVA_BROWSER_MODE=companion\n"
            "NOVA_TTS_ENABLED=0\n"
            "NOVA_CALLS_ENABLED=0\n"
            "NOVA_SEPARATE_ROUTER=0\n"
            "NOVA_SEPARATE_DECOMPOSER=0\n",
            encoding="utf-8",
        )
        self.output = queue.Queue()
        self.lines = []
        self.process = subprocess.Popen(
            [str(executable), mode], cwd=scratch, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        for line in self.process.stdout:
            self.output.put(line)
        self.output.put(None)

    def wait_for(self, text, timeout=18):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self.output.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                break
            self.lines.append(line)
            if text in line:
                return
        tail = "".join(self.lines[-24:])
        raise AssertionError(f"Nova did not display {text!r}. Last output:\n{tail}")

    def type(self, text):
        self.process.stdin.write(text + "\n")
        self.process.stdin.flush()

    def close(self):
        if self.process.poll() is None:
            self.type("Q")
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()


class LocalPlanner:
    """A deterministic provider which takes IDs from Nova's real observations."""

    def __init__(self):
        self.operations = {}
        self.errors = []
        planner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    context = json.loads(request["messages"][-1]["content"])
                    response = planner.decide(context)
                    payload = {"choices": [{"message": {"content": json.dumps(response)}}]}
                    status = 200
                except (AssertionError, KeyError, StopIteration, ValueError) as error:
                    planner.errors.append(str(error))
                    payload = {"error": "Fixture could not ground the next browser action."}
                    status = 500
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/chat/completions"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def decide(self, context):
        goal = context["ORIGINAL_USER_GOAL"]
        issued = self.operations.setdefault(goal, [])
        current = context["current_browser"]
        answers = context["CURRENT_USER_REQUEST"]["clarifications"]
        evidence = [item["id"] for item in context["recent_evidence_index"]]

        def operate(name, params):
            step = context["ready_step_ids"][0]
            issued.append(name)
            return {
                "status": "operation", "step_id": step,
                "operation": {"name": name, "parameters": params},
                "confidence": {"score": 0.99, "needs_confirmation": False, "reason": "Grounded fixture identity"},
                "message": name,
            }

        def element(label, role):
            return next((item["id"] for item in current.get("elements", [])
                         if item.get("text") == label and item.get("role") == role), None)

        if not issued:
            return operate("browser.tabs", {"target": "Nova QA board"})
        if "browser.select_tab" not in issued:
            (tab,) = context["current_browser_tabs"]["tabs"]
            assert tab["title"] == "Nova QA board"
            return operate("browser.select_tab", {"target": tab["id"]})
        if "browser.click" not in issued:
            assert (contact := element(RECIPIENT, "button")), "Observed contact missing"
            return operate("browser.click", {"element_id": contact})
        if "browser.type" not in issued:
            if draft := element("Draft", "textbox"):
                return operate("browser.type", {"element_id": draft, "content": DRAFT})
            return operate("browser.observe", {"query": "Draft"})
        if issued.count("browser.click") == 1:
            if send := element("Send message", "button"):
                return operate("browser.click", {"element_id": send})
            return operate("browser.observe", {"query": "Send message"})
        if answers and answers[-1]["answer"] == "no":
            return {"status": "partial_answer", "reason": "The send was declined.",
                    "answer": "The draft was entered and the send was declined.", "evidence_ids": evidence[-1:]}
        confirmation = f"Delivered to {RECIPIENT}: {DRAFT}"
        if confirmation not in current.get("visible_text", ""):
            return operate("browser.observe", {})
        effect = next((item["id"] for item in reversed(context["recent_evidence"])
                       if item["operation"] == "browser.click"
                       and item["facts"].get("browser_action", {}).get("action_outcome") == "draft_text_observed"), None)
        assert effect, "Nova did not retain post-send browser effect evidence"
        citations = list(dict.fromkeys([effect, *evidence[-1:]]))
        return {"status": "done", "answer": "Local delivery was observed.", "evidence_ids": citations, "uncertainty": "none"}


def brave_path():
    for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if base := os.environ.get(name):
            candidate = Path(base) / "BraveSoftware/Brave-Browser/Application/brave.exe"
            if candidate.is_file():
                return candidate
    return None


def manifest_for_fixture(destination, port, all_sites=False):
    shutil.copytree(EXTENSION, destination)
    path = destination / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for permission in ("tabs", "history", "cookies", "webRequest"):
        assert permission not in manifest.get("permissions", []), permission
    assert "externally_connectable" not in manifest
    # The browser's native permission prompt has no DOM in headless Brave.
    # Seed only a loopback host grant so the real popup and worker can record
    # explicit site access without a browser dialog. The exact-origin gate,
    # including port, remains unchanged and is checked below.
    manifest.setdefault("host_permissions", []).append("http://127.0.0.1/*")
    if all_sites:
        # Preauthorize host access only in this disposable profile. Test that
        # the extension still exposes nothing until the user turns it on.
        manifest["host_permissions"].extend(manifest["optional_host_permissions"])
    manifest["content_security_policy"]["extension_pages"] = manifest["content_security_policy"]["extension_pages"].replace(":47622", f":{port}")
    worker = destination / "worker.js"
    worker.write_text(worker.read_text(encoding="utf-8").replace(":47622/nova", f":{port}/nova"), encoding="utf-8")
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class NovaCompanionBrowser(unittest.TestCase):
    chromium = False
    executable = None

    def setUp(self):
        needs_nova = self._testMethodName.startswith("test_native_nova_")
        if needs_nova and not self.executable:
            self.skipTest("Pass --nova <built Nova.exe> to run the native planner replay")
        temp = tempfile.TemporaryDirectory(prefix="nova-companion-qa-")
        self.addCleanup(temp.cleanup)
        self.scratch = Path(temp.name)
        self.extension = self.scratch / "extension"
        self.port = 47622
        if not needs_nova:
            with socket.socket() as reserve:
                reserve.bind(("127.0.0.1", 0))
                self.port = reserve.getsockname()[1]
        self.manifest = manifest_for_fixture(self.extension, self.port, self._testMethodName == "test_persistent_all_websites")
        self.profile = self.scratch / "profile"
        self.site = FixtureSite()
        self.addCleanup(self.site.close)
        self.same_host_other_port = FixtureSite()
        self.addCleanup(self.same_host_other_port.close)
        self.secret = secrets.token_hex(32)
        self.pairing_file = self.scratch / "pairing.json"
        self.pairing_file.write_text(json.dumps({"secret": self.secret}), encoding="utf-8")
        self.playwright = sync_playwright().start()
        self.addCleanup(self.playwright.stop)
        self.browser = None
        self.addCleanup(self.close_browser)
        self.browser = self.open_browser()
        self.open_local_tabs()
        self.bridge = self.start_bridge()

    def open_browser(self):
        engine = self.playwright.chromium
        args = [
            f"--disable-extensions-except={self.extension}",
            f"--load-extension={self.extension}",
            "--no-first-run",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--no-default-browser-check",
        ]
        options = {"channel": "chromium"} if self.chromium else {"executable_path": str(brave_path())}
        return engine.launch_persistent_context(
            str(self.profile), args=args, ignore_default_args=["--disable-extensions"], headless=True, **options,
        )

    def close_browser(self):
        browser, self.browser = self.browser, None
        if browser is None:
            return

        def force_stop():
            # Scope the timeout fallback to this unique profile and Playwright's
            # local automation pipe. An everyday Brave profile never matches.
            command = (
                "$profile=$env:NOVA_QA_DISPOSABLE_PROFILE; "
                "$processes=Get-CimInstance Win32_Process -Filter \"Name='brave.exe' OR Name='chrome.exe'\" | "
                "Where-Object { $_.CommandLine -and $_.CommandLine.Contains($profile) }; "
                "if ($processes | Where-Object { $_.CommandLine.Contains('--remote-debugging-pipe') }) { "
                "$processes | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }"
            )
            try:
                subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                               env={**os.environ, "NOVA_QA_DISPOSABLE_PROFILE": str(self.profile)},
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12, check=False)
            except subprocess.TimeoutExpired:
                pass

        timer = threading.Timer(9, force_stop) if sys.platform == "win32" else None
        if timer:
            timer.daemon = True
            timer.start()
        try:
            browser.close()
        finally:
            if timer:
                timer.cancel()
                timer.join(timeout=13)

    def open_local_tabs(self):
        self.board = self.browser.pages[0] if self.browser.pages else self.browser.new_page()
        for stale in self.browser.pages[1:]:
            stale.close()
        self.board.goto(self.site.origin + "/sign-in")
        expect(self.board.get_by_role("heading", name="Local discussion board")).to_be_visible()
        self.secondary = self.browser.new_page()
        self.secondary.goto(self.site.origin + "/other")
        self.denied = self.browser.new_page()
        self.denied.goto(self.same_host_other_port.origin + "/other")
        worker = self.browser.service_workers[0] if self.browser.service_workers else self.browser.wait_for_event("serviceworker", timeout=10000)
        self.extension_origin = urlsplit(worker.url).scheme + "://" + urlsplit(worker.url).netloc
        self.popup = self.browser.new_page()
        self.popup.goto(f'{self.extension_origin}/{self.manifest["action"]["default_popup"]}')

    def start_bridge(self):
        bridge = Bridge(self.pairing_file, self.port)
        self.addCleanup(bridge.close)
        bridge.request("status")
        return bridge

    def wait_connected(self, expected=True, seconds=22):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            status = self.bridge.request("status")
            if status.get("connected") is expected:
                return status
            time.sleep(0.18)
        self.fail(f"Bridge did not become connected={expected}; last status: {status}")

    def success(self, command, **params):
        result = self.bridge.request(command, **params)
        self.assertTrue(result.get("success"), f"{command}: {result}")
        return result

    def denied_action(self, command, **params):
        result = self.bridge.request(command, **params)
        self.assertFalse(result.get("success"), f"{command} should fail: {result}")
        return result

    def select(self, title="Nova QA board"):
        tabs = self.success("tabs", target=title)["tabs"]
        self.assertEqual(len(tabs), 1, tabs)
        return self.success("select_tab", target=tabs[0]["id"])

    def element(self, label, observation=None):
        observation = observation or self.success("observe", query=label)
        for element in observation["elements"]:
            values = [element.get(field, "") for field in ("text", "name", "label", "accessible_name")]
            if label in values:
                return element["id"]
        self.fail(f"Element {label!r} missing from observation: {observation['elements']}")

    def prepare(self, command, element=None, **params):
        action = {"command": command, **params}
        if element:
            action["element_id"] = element
        result = self.success("prepare", action=action)
        self.assertTrue(result["ticket"])
        self.assertTrue(result["preview"])
        return result["ticket"]

    def open_conversation(self):
        contact = self.element(RECIPIENT)
        self.denied_action("click", element_id=contact)
        self.success("commit", ticket=self.prepare("click", contact))
        expect(self.board.get_by_role("heading", name=RECIPIENT)).to_be_visible()

    def connect_popup(self, secret):
        self.popup.locator("#pairing").fill(secret)
        self.popup.locator("#connect").click()

    def grant_popup(self):
        self.popup.locator("#site").fill(self.site.origin)
        self.popup.locator("#grant").click()

    def open_access_options(self):
        options = self.popup.locator("details.options")
        if options.get_attribute("open") is None:
            options.locator("summary").click()

    def test_popup_keyboard_validation_and_live_site_focus(self):
        site = self.popup.locator("#site")
        site.fill("not a site")
        site.press("Enter")
        expect(site).to_have_attribute("aria-invalid", "true")
        expect(self.popup.locator("#site-error")).to_have_text("Enter an HTTP or HTTPS site.")
        site.fill(self.site.origin)
        expect(site).not_to_have_attribute("aria-invalid", "true")
        expect(self.popup.locator("#site-error")).to_be_empty()
        site.press("Enter")

        granted = self.popup.locator("#sites").get_by_role("button", name=self.site.origin, exact=True)
        expect(granted).to_be_visible()
        granted.focus()
        self.popup.wait_for_timeout(1200)  # Let a connection poll update the popup.
        expect(granted).to_be_focused()
        granted.press("Enter")
        expect(site).to_have_value(self.site.origin)
        expect(site).to_be_focused()

    def test_local_browser_workflow_and_lifecycle(self):
        self.assertFalse(self.bridge.request("status").get("connected", False))
        self.connect_popup("a" * 64)
        self.popup.wait_for_timeout(650)
        self.assertFalse(self.bridge.request("status").get("connected", False))
        self.popup.locator("#disconnect").click()
        self.connect_popup(self.secret)
        self.wait_connected()
        expect(self.popup.locator("#status")).to_contain_text("Connected", timeout=6000)
        print("PASS pairing rejects the wrong secret and the popup shows the authenticated connection", flush=True)

        self.assertEqual(self.success("tabs", target="Nova QA")["tabs"], [])
        self.grant_popup()
        deadline = time.monotonic() + 5
        while True:
            tabs = self.success("tabs", target="Nova QA")["tabs"]
            if len(tabs) == 2 or time.monotonic() >= deadline:
                break
            self.popup.wait_for_timeout(100)
        self.assertEqual(len(tabs), 2, tabs)
        self.assertEqual({tab["title"] for tab in tabs}, {"Nova QA board", "Nova QA other page"})
        self.assertTrue(all(self.same_host_other_port.origin not in str(tab) for tab in tabs))
        self.assertTrue(all(COOKIE not in str(tab) for tab in tabs))
        self.select()
        observation = self.success("observe")
        observed = json.dumps(observation, ensure_ascii=False)
        self.assertIn("Permitted frame content", observed)
        self.assertNotIn("Unpermitted frame content", observed)
        self.assertNotIn(TOKEN, observed)
        self.assertNotIn(COOKIE, observed)
        self.assertIn("Local discussion board", observed)
        print("PASS explicit site access, existing signed-in tabs, permitted frame and credential exclusion", flush=True)

        interrupted = self.bridge.send("wait_for", ready_condition="selector", selector="#never-there", timeout_ms=10000)
        time.sleep(0.15)
        self.bridge.send("cancel", target=interrupted)
        self.assertEqual(self.bridge.read_result(interrupted)["failure_category"], "browser_interrupted")
        self.popup.wait_for_timeout(250)
        self.success("observe")
        print("PASS interruption cancels the wait and leaves the browser available", flush=True)

        self.open_conversation()
        draft_id = self.element("Draft")
        self.denied_action("type", element_id=draft_id, content=DRAFT)
        self.assertEqual(self.board.locator("#draft").inner_text(), "")
        type_ticket = self.prepare("type", draft_id, content=DRAFT)
        self.assertEqual(self.board.locator("#draft").inner_text(), "")
        self.success("commit", ticket=type_ticket)
        expect(self.board.locator("#draft")).to_have_text(DRAFT)
        self.denied_action("commit", ticket=type_ticket)
        self.assertEqual(self.site.records, [])
        send_ticket = self.prepare("click", self.element("Send message"))
        self.assertEqual(self.site.records, [])
        result = self.success("commit", ticket=send_ticket)
        self.denied_action("commit", ticket=send_ticket)
        expect(self.board.locator("#delivery")).to_have_text(f"Delivered to {RECIPIENT}: {DRAFT}")
        self.assertEqual(self.site.records, [{"recipient": RECIPIENT, "message": DRAFT}])
        post = result.get("post_action_observation") or self.success("observe")
        self.assertIn(f"Delivered to {RECIPIENT}: {DRAFT}", json.dumps(post, ensure_ascii=False))
        print("PASS dynamic contact selection, exact Unicode draft, one-use send and independent delivery evidence", flush=True)

        noop = self.success("commit", ticket=self.prepare("click", self.element("Do nothing")))
        self.assertEqual(noop.get("action_outcome"), "no_observed_change")
        self.success("commit", ticket=self.prepare("press", self.element("Draft"), key="Escape"))
        expect(self.board.locator("#delivery")).to_have_text("Escape was handled by the local fixture")
        self.success("commit", ticket=self.prepare("scroll", x=0, y=480))
        self.assertGreaterEqual(self.board.evaluate("scrollY"), 480)
        previous_tabs = self.success("tabs")["tabs"]
        navigation = self.success("commit", ticket=self.prepare("navigate", url=self.site.origin + "/board", ready_condition="networkidle"))
        self.assertEqual(navigation["readiness_observed"], "load")
        self.assertEqual(len(self.success("tabs")["tabs"]), len(previous_tabs))
        expect(self.board.get_by_role("heading", name=RECIPIENT)).to_be_visible()
        print("PASS no-op evidence, synthetic key event, scrolling and same-page navigation without a new tab", flush=True)

        self.success("commit", ticket=self.prepare("type", self.element("Draft"), content="Hold this draft"))
        ticket = self.prepare("click", self.element("Send message"))
        self.select("Nova QA other page")
        self.denied_action("commit", ticket=ticket)
        self.assertEqual(len(self.site.records), 1)
        self.select()
        ticket = self.prepare("click", self.element("Send message"))
        self.board.locator("#recipient").evaluate("(element) => {element.textContent = 'Someone else';}")
        self.denied_action("commit", ticket=ticket)
        self.assertEqual(len(self.site.records), 1)
        self.board.locator("#recipient").evaluate("(element) => {element.textContent = 'Morgan Finch';}")
        self.board.reload()
        self.select()
        self.open_conversation()
        self.board.locator("#draft").fill("Manually composed local draft")
        ticket = self.prepare("click", self.element("Send message"))
        self.board.locator("#draft").fill("Manually changed while approval was pending")
        self.denied_action("commit", ticket=ticket)
        self.assertEqual(len(self.site.records), 1)
        print("PASS changed tab, page context, or manual draft invalidates a pending send", flush=True)

        ticket = self.prepare("click", self.element("Send message"))
        self.popup.locator("#disconnect").click()
        self.wait_connected(False)
        self.denied_action("commit", ticket=ticket)
        self.assertEqual(len(self.site.records), 1)
        self.popup.locator("#connect").click()
        self.wait_connected()
        self.denied_action("commit", ticket=ticket)
        self.select()
        self.bridge.close()
        expect(self.popup.locator("#status")).not_to_have_text("Connected", timeout=10000)
        self.bridge = self.start_bridge()
        self.wait_connected()
        self.denied_action("commit", ticket=ticket)
        self.select()
        self.assertEqual(len(self.site.records), 1)
        print("PASS popup disconnect, explicit reconnect and automatic reconnect after bridge restart", flush=True)

        self.close_browser()
        self.wait_connected(False)
        self.browser = self.open_browser()
        self.open_local_tabs()
        self.wait_connected()
        self.select()
        print("PASS browser restart reconnects using saved permission and pairing", flush=True)

        self.board.goto(self.site.origin + "/logged-out?token=" + TOKEN)
        logged_out = self.success("observe")
        self.assertTrue(logged_out["auth_required"], logged_out)
        projected = json.dumps(logged_out, ensure_ascii=False)
        for secret in (PASSWORD, TOKEN, COOKIE, "fixture-private-email"):
            self.assertNotIn(secret, projected)
        self.popup.locator("#site").fill(self.site.origin)
        self.popup.locator("#revoke").click()
        deadline = time.monotonic() + 6
        while self.success("tabs", target="Nova QA")["tabs"] and time.monotonic() < deadline:
            self.popup.wait_for_timeout(150)
        self.assertEqual(self.success("tabs", target="Nova QA")["tabs"], [])
        self.assertEqual(len(self.site.records), 1)
        print("PASS logged-out detection, credential redaction and origin revocation", flush=True)

    def test_cross_origin_link_preserves_selected_tab(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.popup.locator("#site").fill(self.same_host_other_port.origin)
        self.popup.locator("#grant").click()
        expect(self.popup.locator("#sites")).to_contain_text(self.same_host_other_port.origin)
        self.select()
        destination = self.same_host_other_port.origin + "/other"
        self.board.evaluate("""url => {
            const link = document.createElement('a');
            link.href = url;
            link.textContent = 'Open another site';
            document.body.prepend(link);
        }""", destination)
        result = self.success("commit", ticket=self.prepare("click", self.element("Open another site")))
        self.assertEqual(result["action_outcome"], "navigation_observed")
        self.assertIn("Local alternative page", self.success("observe")["visible_text"])

    def test_exact_role_and_label_requires_unique_match(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.board.evaluate("""() => {
            const link = document.createElement('button');
            link.textContent = 'Reveal local clue';
            link.onclick = () => {
                const clue = document.createElement('p');
                clue.textContent = 'A local clue is visible';
                document.body.append(clue);
            };
            document.body.prepend(link);
        }""")
        ticket = self.prepare("click", role="button", text="reveal  local clue")
        self.success("commit", ticket=ticket)
        self.assertIn("A local clue is visible", self.success("observe")["visible_text"])
        self.board.evaluate("""() => {
            const button = document.createElement('button');
            button.textContent = 'Reveal local clue';
            document.body.prepend(button);
        }""")
        self.denied_action("prepare", action={"command":"click","role":"button","text":"Reveal local clue"})

    def test_typing_waits_for_exact_composer_value_and_fresh_send_control(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.open_conversation()
        self.board.evaluate("""() => {
          const draft = document.querySelector('#draft');
          const send = document.querySelector('#send');
          send.removeAttribute('aria-label');
          send.innerHTML = '<span data-icon="send"></span>';
          const noise = document.createElement('div');
          noise.innerHTML = '<button>Earlier control</button>'.repeat(100);
          document.body.prepend(noise);
          send.addEventListener('click', () => {
            document.querySelector('h1').textContent = 'Sidebar heading changed';
          }, {once:true});
          send.hidden = true;
          draft.addEventListener('input', () => {
            const requested = draft.textContent;
            draft.textContent = '';
            document.querySelector('#delivery').textContent = 'Updating composer';
            setTimeout(() => {
              draft.textContent = requested;
              send.hidden = false;
            }, 1400);
          }, {once:true});
        }""")
        typed = self.success("commit", ticket=self.prepare("type", self.element("Draft"), content=DRAFT))
        self.assertEqual(typed["action_outcome"], "draft_updated", typed["message"])
        send = self.element("Send", typed["post_action_observation"])
        prepared = self.success("prepare", action={"command":"click", "element_id":send})
        self.assertEqual(prepared["preview"]["draft"], DRAFT)
        sent = self.success("commit", ticket=prepared["ticket"])
        self.assertEqual(sent["action_outcome"], "draft_text_observed", sent["message"])
        self.assertEqual(self.site.records, [{"recipient": RECIPIENT, "message": DRAFT}])

    def open_search(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.board.goto(self.site.origin + "/search")
        self.select("Nova QA search")
        typed = self.success("commit", ticket=self.prepare(
            "type", self.element("Search catalog"), content="headphones under 5000"))
        self.assertEqual(typed["action_outcome"], "draft_updated")
        self.assertEqual(self.site.searches, [])
        return typed["post_action_observation"]

    def assert_search_results(self, ticket):
        submitted = self.success("commit", ticket=ticket)
        self.assertEqual(submitted["action_outcome"], "navigation_observed", submitted["message"])
        self.assertEqual(submitted["post_action_observation"]["title"], "Nova QA search results")
        self.assertIn("Results for headphones under 5000", submitted["post_action_observation"]["visible_text"])
        self.denied_action("commit", ticket=ticket)
        self.assertEqual(self.site.searches, ["headphones under 5000"])

    def test_enter_submits_native_search_once_and_observes_results(self):
        view = self.open_search()
        search = self.element("Search catalog", view)
        prepared = self.success("prepare", action={"command":"press", "element_id":search, "key":"Enter"})
        self.assertTrue(prepared["preview"].get("search_input"))
        self.assertEqual(self.site.searches, [])
        self.assert_search_results(prepared["ticket"])

    def test_click_native_search_submit_with_value_label(self):
        view = self.open_search()
        self.element("Find products", view)
        targeted = self.success("observe", query="search", role="button")
        button = self.element("Find products", targeted)
        ticket = self.prepare("click", button)
        self.assertEqual(self.site.searches, [])
        self.assert_search_results(ticket)

    def test_filled_search_can_open_a_delayed_contact_picker(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.board.evaluate("""() => {
          const section = document.createElement('section');
          section.innerHTML = '<input type="text" aria-label="Search chats"><button id="picker">New conversation</button>';
          document.body.append(section);
          section.querySelector('input').oninput = event => event.target.setAttribute('aria-label', 'Results filter');
          section.querySelector('#picker').onclick = () => setTimeout(() => {
            section.insertAdjacentHTML('beforeend', '<div role="dialog" aria-label="Contact picker"><div role="row" aria-label="Local contact match"><div role="gridcell"><span>Local contact match</span></div><button>Unrelated action</button></div></div>');
            section.querySelector('[role=dialog]').insertAdjacentHTML('beforeend', '<input aria-label="Unrelated note" value="keep this">');
            let pointerStarted = false;
            const cell = section.querySelector('[role=gridcell]');
            cell.addEventListener('pointerdown', event => {
              pointerStarted = event.target.tagName === 'SPAN' && event.pointerType === 'mouse' && event.buttons === 1;
            });
            cell.addEventListener('pointerup', event => {
              if (pointerStarted && event.target.tagName === 'SPAN' && event.buttons === 0)
                section.insertAdjacentHTML('beforeend', '<h2>Local conversation opened</h2>');
            });
            section.querySelector('[role=row] button').onclick = () => section.insertAdjacentHTML('beforeend', '<h2>Wrong control clicked</h2>');
          }, 2400);
        }""")
        self.success("commit", ticket=self.prepare("type", self.element("Search chats"), content="Local contact"))
        search = self.element("Results filter")
        key = self.success("prepare", action={"command":"press", "element_id":search, "key":"Enter"})
        self.assertTrue(key["preview"].get("search_input"), key["preview"])
        self.assertEqual(self.success("commit", ticket=key["ticket"])["action_outcome"], "no_observed_change")
        button = self.element("New conversation")
        prepared = self.success("prepare", action={"command":"click", "element_id":button})
        self.assertFalse(prepared["preview"].get("has_manual_input", False), prepared["preview"])
        self.assertNotIn("draft", prepared["preview"])
        action = self.success("commit", ticket=prepared["ticket"])
        self.assertEqual(action["action_outcome"], "dom_changed", action["message"])
        self.assertIn("Local contact match", action["post_action_observation"]["visible_text"])
        matches = self.success("observe", query="Local contact match", role="row")["elements"]
        row = next(item for item in matches if item["role"]=="row")
        opened = self.success("commit", ticket=self.prepare("click", row["id"]))
        self.assertEqual(opened["action_outcome"], "dom_changed", opened["message"])
        self.assertEqual(opened["interaction"]["method"], "row_pointer")
        self.assertIn("Local conversation opened", opened["post_action_observation"]["visible_text"])
        self.assertNotIn("Wrong control clicked", opened["post_action_observation"]["visible_text"])
        self.assertEqual(self.site.records, [])

    def test_persistent_all_websites(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.assertEqual(self.success("tabs", target="")["tabs"], [])

        self.open_access_options()
        self.popup.locator("#grant-all").click()
        expect(self.popup.locator("#scope")).to_have_text("Access: all HTTP and HTTPS websites")
        tabs = self.success("tabs", target="")["tabs"]
        self.assertIn(self.same_host_other_port.origin, {tab["origin"] for tab in tabs})
        view = self.success("select_tab", target=next(tab["id"] for tab in tabs if tab["origin"] == self.same_host_other_port.origin))
        self.assertIn("Local alternative page", view["visible_text"])
        self.close_browser()
        self.wait_connected(False)
        self.browser = self.open_browser()
        self.open_local_tabs()
        self.wait_connected()
        expect(self.popup.locator("#scope")).to_have_text("Access: all HTTP and HTTPS websites")
        self.assertIn(self.same_host_other_port.origin, {tab["origin"] for tab in self.success("tabs", target="")["tabs"]})
        self.open_access_options()
        self.popup.locator("#revoke-all").click()
        expect(self.popup.locator("#scope")).to_have_text("Access: individually granted sites")
        self.assertEqual(self.success("tabs", target="")["tabs"], [])

    def test_native_text_replaces_existing_editable_value(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.board.evaluate("""() => {
          const edit = document.createElement('div');
          edit.contentEditable = 'true';
          edit.setAttribute('aria-label', 'Profile label');
          edit.innerHTML = '<span>Previous</span> <b>value</b>';
          document.body.append(edit);
          edit.addEventListener('beforeinput', event => {
            if (event.isTrusted) edit.dataset.nativeInput = 'yes';
          });
        }""")
        result = self.success("commit", ticket=self.prepare("type", self.element("Profile label"), content="Replacement"))
        self.assertEqual(result.get("edit_effect"), "replacement_verified", result)
        self.assertEqual(result.get("interaction", {}).get("method"), "browser_native_text")
        self.assertEqual(self.board.locator('[aria-label="Profile label"]').get_attribute("data-native-input"), "yes")
        self.board.evaluate("""() => document.querySelector('[aria-label="Profile label"]')
          .addEventListener('beforeinput', event => event.preventDefault(), {once:true})""")
        result = self.success("commit", ticket=self.prepare("type", self.element("Profile label"), content="Rejected"))
        self.assertEqual(result.get("edit_effect"), "unchanged", result)
        self.assertEqual(self.board.locator('[aria-label="Profile label"]').inner_text(), "Replacement")
        self.success("commit", ticket=self.prepare("type", self.element("Profile label"), content="New value"))
        self.board.evaluate("""() => {
          const save = document.createElement('button');
          save.textContent = 'Save profile';
          save.addEventListener('click', () => {
            const edit = document.querySelector('[aria-label="Profile label"]');
            const heading = document.createElement('h2');
            heading.textContent = 'Profile ' + edit.innerText;
            edit.replaceWith(heading);
            save.remove();
          });
          document.body.append(save);
        }""")
        result = self.success("commit", ticket=self.prepare("click", self.element("Save profile")))
        self.assertEqual(result.get("action_outcome"), "edited_form_closed", result)
        self.assertIn("Profile New value", self.board.locator("body").inner_text())

    def test_read_tab_url_preserves_path_without_leaking_parameters(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.board.goto(self.site.origin + "/board?token=fixture-private#fixture-fragment")
        tab = self.success("tabs", target="Nova QA board")["tabs"][0]
        self.assertEqual(tab["url"], self.site.origin)
        address = self.success("read_tab_url", target=tab["id"])
        self.assertEqual(address["url"], self.site.origin + "/board")
        self.assertTrue(address["parameters_omitted"])
        self.assertNotIn("fixture-private", json.dumps(address))
        self.select()
        self.assertEqual(self.success("read_tab_url")["url"], address["url"])
        rejected = self.denied_action("read_tab_url", target="unknown-tab")
        self.assertEqual(rejected["failure_category"], "stale_element")

    def test_link_search_finds_destination_and_separates_label_only_matches(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.board.locator("body").evaluate("""(body, origin) => {
          const banner = document.createElement("button");
          banner.textContent = origin;
          const anchor = document.createElement("a");
          anchor.textContent = "Open project";
          anchor.href = origin + "/board?private_data=fixture";
          body.prepend(banner, anchor);
        }""", self.site.origin)
        target = self.site.origin.split("://", 1)[1]
        view = self.success("observe", query=target, role="link")
        self.assertEqual(view.get("matched_role_count"), 1, view["elements"])
        self.assertEqual(view.get("link_destination_count"), 1)
        self.assertEqual(view["elements"][0]["text"], "Open project")
        self.assertEqual(view["elements"][0]["href"], self.site.origin)
        self.assertTrue(any(row["role"] == "button" and not row.get("href") for row in view["elements"]))
        self.assertNotIn("private_data", json.dumps(view))
        self.board.get_by_role("link", name="Open project").evaluate("anchor => anchor.remove()")
        view = self.success("observe", query=target, role="link")
        self.assertEqual(view.get("link_destination_count"), 0)
        self.assertTrue(any(row["role"] == "button" for row in view["elements"]))

    def test_no_effect_click_is_not_replayed_after_observation(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.select()
        self.open_conversation()
        self.board.locator("#noop").evaluate("""button => {
          window.noopClicks = 0;
          button.addEventListener("click", () => window.noopClicks++);
        }""")
        first = self.element("Do nothing")
        result = self.success("commit", ticket=self.prepare("click", first))
        self.assertEqual(result["action_outcome"], "no_observed_change")
        second = self.element("Do nothing")
        self.assertNotEqual(first, second)
        rejected = self.denied_action("prepare", action={"command":"click", "element_id":second})
        self.assertEqual(rejected["failure_category"], "browser_no_effect")
        self.assertEqual(self.board.evaluate("window.noopClicks"), 1)
        self.success("commit", ticket=self.prepare("press", self.element("Draft"), key="Escape"))
        expect(self.board.locator("#delivery")).to_have_text("Escape was handled by the local fixture")

    def test_stalled_ocr_leaves_background_tab_available(self):
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.popup.bring_to_front()
        self.select()
        self.open_access_options()
        self.popup.locator("#ocr").click()
        expect(self.popup.locator("#ocr")).to_have_text("Disable visual OCR")
        worker = self.browser.service_workers[0]
        worker.evaluate("""() => {
            const original = chrome.debugger.sendCommand.bind(chrome.debugger);
            chrome.debugger.sendCommand = (target, method, ...params) =>
                method === "Page.captureScreenshot" ? new Promise(() => {}) : original(target, method, ...params);
        }""")

        result = self.bridge.request("ocr", timeout_ms=1600)
        self.assertEqual(result.get("failure_category"), "ocr_timeout", result)
        self.open_conversation()
        self.assertFalse(worker.evaluate("""async () =>
            (await chrome.tabs.query({active:true})).some(tab => tab.url.includes('/board'))
        """))

    def test_ocr_and_dom_actions_in_inactive_tab(self):
        if not (ROOT / ".venv-ocr" / "Scripts" / "python.exe").exists():
            self.skipTest("Run Setup-NovaOCR.ps1 first")
        worker = self.browser.service_workers[0]
        granted = worker.evaluate("""async () => {
          return chrome.permissions.contains({permissions:["debugger"]});
        }""")
        self.assertTrue(granted)
        self.connect_popup(self.secret)
        self.wait_connected()
        self.grant_popup()
        self.popup.bring_to_front()
        self.select()
        self.success("commit", ticket=self.prepare("click", self.element(RECIPIENT)))
        typed = self.success("commit", ticket=self.prepare("type", self.element("Draft"), content=DRAFT))
        self.assertEqual(typed["action_outcome"], "draft_updated")
        self.assertEqual(self.bridge.request("ocr").get("failure_category"), "ocr_permission_required")
        self.open_access_options()
        self.popup.locator("#ocr").click()
        expect(self.popup.locator("#ocr")).to_have_text("Disable visual OCR")
        if sys.platform == "win32":
            quick = self.success("ocr", query="Local discussion board", quick=True)
            self.assertEqual(quick["model"], "Windows OCR")
            self.assertNotIn("image", quick)
            self.assertTrue(any("local discussion board" in row["text"].lower() for row in quick["lines"]), quick)
        result = self.success("ocr", query="Local discussion board")
        self.assertNotIn("image", result)
        self.assertTrue(any("local discussion board" in row["text"].lower() for row in result["lines"]), result)
        self.assertFalse(worker.evaluate("""async () =>
          (await chrome.tabs.query({active:true})).some(tab => tab.url.includes('/board'))
        """))
        self.assertEqual(self.site.records, [])

    def test_native_nova_with_local_provider(self):
        self.bridge.close()
        planner = LocalPlanner()
        self.addCleanup(planner.close)
        native_root = self.scratch / "native"
        native_root.mkdir()
        nova = NovaProcess(self.executable, native_root, self.pairing_file, planner.url)
        self.addCleanup(nova.close)
        nova.wait_for("[NOVA INPUT]")
        self.connect_popup(self.secret)
        expect(self.popup.locator("#status")).to_contain_text("Connected", timeout=22000)
        self.grant_popup()
        self.popup.wait_for_timeout(400)

        def confirmation(operation, detail):
            previous = len(nova.lines)
            nova.wait_for("[A] Answer")
            shown = "".join(nova.lines[previous:])
            self.assertIn(f"Approve {operation}", shown)
            self.assertIn(detail, shown)

        for approve_send in (False, True):
            self.board.reload()
            decision = "confirmed" if approve_send else "declined"
            nova.type(f"Open the existing Nova QA board and send {RECIPIENT} exactly {DRAFT} in the {decision} run.")
            confirmation("browser.click", RECIPIENT)
            self.assertFalse(self.board.locator("#recipient").is_visible())
            nova.type("yes")
            confirmation("browser.type", DRAFT)
            expect(self.board.locator("#recipient")).to_be_visible()
            self.assertEqual(self.board.locator("#draft").inner_text(), "")
            nova.type("yes")
            confirmation("browser.click", f'Current draft: "{DRAFT}"')
            expect(self.board.locator("#draft")).to_have_text(DRAFT)
            self.assertEqual(self.site.records, [])
            nova.type("yes" if approve_send else "no")
            if approve_send:
                nova.wait_for("Local delivery was observed.")
                self.assertEqual(self.site.records, [{"recipient": RECIPIENT, "message": DRAFT}])
            else:
                nova.wait_for("Type your guidance or press [A] to answer")
                self.assertEqual(self.site.records, [])
                nova.type("V")
                nova.wait_for("[NOVA INPUT]")
            self.assertEqual(planner.errors, [])
        evidence = list((native_root / "logs").rglob("evidence.jsonl"))
        self.assertTrue(evidence, "Nova did not persist session evidence")
        observations = "\n".join(path.read_text(encoding="utf-8") for path in evidence)
        self.assertIn(f"Delivered to {RECIPIENT}: {DRAFT}", observations)
        for secret in (COOKIE, PASSWORD, TOKEN, self.secret):
            self.assertNotIn(secret, observations)
        print("PASS Nova.exe routes local planner evidence through Brave, requires exact confirmation, and journals verified delivery", flush=True)

    def test_native_nova_reviews_brave_notes_before_saving(self):
        class NotePlanner(LocalPlanner):
            def __init__(self):
                self.notes = {}
                super().__init__()

            def decide(self, context):
                goal = context["ORIGINAL_USER_GOAL"]
                title, origin, detail, destination = self.notes[goal]
                issued = self.operations.setdefault(goal, [])
                step = context["ready_step_ids"][0]

                def operate(name, parameters):
                    issued.append(name)
                    return {
                        "status": "operation", "step_id": step,
                        "operation": {"name": name, "parameters": parameters},
                        "confidence": {"score": .99, "needs_confirmation": False,
                                       "reason": "The request names an observed fixture."},
                        "message": f"Reading {title}.",
                    }

                if not issued:
                    return operate("browser.tabs", {"target": title})
                if "browser.select_tab" not in issued:
                    tabs = context["current_browser_tabs"]["tabs"]
                    tab = next(tab for tab in tabs if tab["title"] == title and tab["url"] == origin)
                    return operate("browser.select_tab", {"target": tab["id"]})
                browser = context["current_browser"]
                if detail not in browser.get("visible_text", ""):
                    assert "browser.observe" not in issued, f"Detail wasn't observed on {title!r}"
                    return operate("browser.observe", {"query": detail})
                assert browser["url"] == origin, "The detail must come from the granted source."
                markdown = f"# {title}\n\n- Observed: {detail}.\n\n[{title}]({browser['url']})\n"
                sources = [{"title": title, "url": browser["url"]}]
                if title == "Nova QA other page":
                    # The ordinary populated-file operation must reach the same review gate.
                    proposal = operate("filesystem.create_file", {
                        "location": str(destination.parent), "name": destination.name, "content": markdown,
                    })
                    return {**proposal, "sources": sources}
                return {
                    "status": "review_markdown", "step_id": step, "path": str(destination),
                    "markdown": markdown, "sources": sources,
                }

        self.bridge.close()
        planner = NotePlanner()
        self.addCleanup(planner.close)
        native_root = self.scratch / "native"
        native_root.mkdir()
        nova = NovaProcess(self.executable, native_root, self.pairing_file, planner.url, mode="--overlay")
        self.addCleanup(nova.close)
        nova.wait_for("[OVERLAY_READY]")
        self.connect_popup(self.secret)
        expect(self.popup.locator("#status")).to_contain_text("Connected", timeout=22000)
        self.grant_popup()
        self.popup.locator("#site").fill(self.same_host_other_port.origin)
        self.popup.locator("#grant").click()
        self.popup.wait_for_timeout(400)

        def next_result():
            nova.wait_for("[OVERLAY_RESULT]")
            return json.loads(nova.lines[-1].partition("[OVERLAY_RESULT] ")[2])

        cases = (
            ("Nova QA board", self.site.origin, "Local discussion board", False),
            ("Nova QA other page", self.same_host_other_port.origin, "Local alternative page", True),
        )
        approved = None
        for number, (title, origin, detail, approve) in enumerate(cases):
            destination = native_root / f"reviewed-{number}.md"
            goal = f"Read {title} at {origin} and draft one note in {destination} for my review."
            planner.notes[goal] = title, origin, detail, destination
            nova.type(goal)
            prompt = next_result()
            self.assertEqual(prompt["outcome"], "NEEDS_USER")
            review = prompt["draft_review"]
            self.assertEqual(review["path"], str(destination))
            self.assertIn(detail, review["markdown"])
            self.assertEqual(len(review["sources"]), 1)
            source = review["sources"][0]
            self.assertEqual((source["title"], source["url"]), (title, origin))
            self.assertTrue(source["verified"])
            self.assertFalse(destination.exists())
            nova.type(":draft approve mismatched-review")
            nova.wait_for("This draft review is no longer active.")
            self.assertFalse(destination.exists())
            activity = [json.loads(line.partition("[OVERLAY_ACTIVITY] ")[2])
                        for line in nova.lines if "[OVERLAY_ACTIVITY] " in line]
            self.assertTrue(any(entry.get("target") == title for entry in activity))
            command = "approve" if approve else "decline"
            nova.type(f":draft {command} {review['id']}")
            result = next_result()
            if approve:
                self.assertEqual(result["outcome"], "COMPLETED")
                approved = destination, review["markdown"].encode("utf-8")
                self.assertEqual(destination.read_bytes(), approved[1])
                self.assertIn({"label": destination.name, "path": str(destination), "kind": "saved_draft"},
                              result["receipt"]["targets"])
                nova.type(f":draft approve {review['id']}")
                nova.wait_for("This draft review is no longer active.")
            else:
                self.assertEqual(result["outcome"], "CANCELLED")
                self.assertFalse(destination.exists())
            nova.type("V")
            nova.wait_for("[NOVA INPUT]")
            self.assertEqual(planner.errors, [])

        self.assertIsNotNone(approved)
        self.assertEqual(list(native_root.glob("*.md")), [approved[0]])
        self.assertEqual(approved[0].read_bytes(), approved[1])
        self.assertEqual(self.site.records, [])
        self.assertEqual(self.same_host_other_port.records, [])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", action="store_true", help="use bundled Playwright Chromium in place of Brave")
    parser.add_argument("--nova", type=Path, help="run the built Nova executable against a local provider fixture")
    args, unittest_args = parser.parse_known_args()
    if not args.chromium and brave_path() is None:
        parser.error("Brave was not found. Use --chromium to run with installed Playwright Chromium.")
    NovaCompanionBrowser.chromium = args.chromium
    NovaCompanionBrowser.executable = args.nova.resolve(strict=True) if args.nova else None
    unittest.main(argv=[sys.argv[0], *unittest_args], verbosity=2)

"""Nova's private stdio to Brave WebSocket bridge. No HTTP command endpoint."""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

HOST = "127.0.0.1"
PORT = 47622
ORIGIN = "chrome-extension://geffpmdammfjmkgopnhbfljghfenfhnh"
LIMIT = 5 * 1024 * 1024
PAIRING = Path(__file__).resolve().parents[1] / "config" / "companion.local.json"
READ = {"tabs", "read_tab_url", "select_tab", "observe", "wait_for", "ocr"}
ACTION = {"navigate", "click", "type", "press", "scroll", "hover"}


def failed(category, message):
    return {"success": False, "failure_category": category, "error": message}


def mac(key, *parts):
    return hmac.new(key, ":".join(parts).encode("ascii"), hashlib.sha256).hexdigest()


def packet(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"))


class Bridge:
    def __init__(self, key):
        self.key = key
        self.socket = None
        self.pending = {}
        self.generation = None

    async def client(self, socket):
        if socket.request.path != "/nova" or self.socket is not None:
            await socket.close(1008)
            return
        nonce = secrets.token_hex(32)
        async def heartbeat():
            while True:
                await asyncio.sleep(15)
                await socket.send(packet({"kind": "ping"}))
        pulse = None
        try:
            await socket.send(packet({"kind": "challenge", "version": 1, "nonce": nonce}))
            reply = json.loads(await asyncio.wait_for(socket.recv(), 4))
            peer = reply.get("nonce", "")
            proof = reply.get("proof", "")
            if (reply.get("kind") != "authenticate" or not isinstance(peer, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", peer) or not isinstance(proof, str)
                    or not proof.isascii()
                    or not hmac.compare_digest(proof, mac(self.key, "extension", nonce, peer))
                    or self.socket is not None):
                await socket.close(1008)
                return
            await socket.send(packet({"kind": "authenticated", "proof": mac(self.key, "nova", nonce, peer)}))
            if self.socket is not None:
                await socket.close(1008)
                return
            self.socket, self.generation = socket, secrets.token_hex(16)
            pulse = asyncio.create_task(heartbeat())
            async for raw in socket:
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    await socket.close(1008)
                    break
                if msg.get("kind") == "pong":
                    continue
                if msg.get("kind") == "result" and type(msg.get("id")) is int:
                    pending = self.pending.get(msg["id"])
                    result = msg.get("result")
                    if pending and not pending.done() and isinstance(result, dict):
                        pending.set_result(result)
        except (ConnectionClosed, TimeoutError, ValueError, AttributeError, TypeError):
            pass
        finally:
            if pulse:
                pulse.cancel()
                await asyncio.gather(pulse, return_exceptions=True)
            if self.socket is socket:
                self.socket, self.generation = None, None
                for pending in self.pending.values():
                    if not pending.done():
                        pending.set_exception(ConnectionError())

    async def request(self, identifier, request):
        command = request.get("command")
        if command == "status":
            return {"success": True, "connected": self.socket is not None, "session_mode": "companion"}
        if command == "prepare":
            action = request.get("action")
            if not isinstance(action, dict) or action.get("command") not in ACTION:
                return failed("unsupported_action", "This page action is unavailable in Nova Companion.")
        elif command not in READ | {"commit"}:
            return failed("unsupported_action", "This command is unavailable in Nova Companion.")
        socket = self.socket
        if socket is None:
            if command == "commit":
                return failed("stale_element", "Brave disconnected before dispatch. Observe and confirm again after reconnecting.")
            return failed("browser_session_required",
                          "Nova Companion is disconnected. Open the Brave popup and connect it to this Nova.")
        pending = self.pending[identifier] = asyncio.get_running_loop().create_future()
        timeout = min(max(request.get("timeout_ms", 7000), 1000), 20000)
        try:
            await socket.send(packet({"kind": "request", "id": identifier, "timeout": timeout, "request": request}))
            return await asyncio.wait_for(pending, timeout / 1000 + 0.5)
        except (TimeoutError, ConnectionError, ConnectionClosed, asyncio.CancelledError) as exc:
            if self.socket is socket:
                try:
                    await socket.send(packet({"kind": "cancel", "id": identifier}))
                except ConnectionClosed:
                    pass
            if isinstance(exc, asyncio.CancelledError):
                raise
            if command == "commit":
                return failed("action_unverified", "Brave did not return action evidence. Inspect the site before attempting anything again.")
            return failed("browser_timeout" if isinstance(exc, TimeoutError) else "browser_session_required",
                          "Brave did not finish the observation. Reconnect or observe again.")
        finally:
            self.pending.pop(identifier, None)


async def recognize(capture, query, quick=False):
    root = Path(__file__).resolve().parents[1]
    if quick and sys.platform == "win32":
        powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        command = (str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                   "-File", str(root / "tools" / "Read-NovaQuickOCR.ps1"))
        budget = 8
        unavailable = "Windows OCR could not run. Check the installed OCR language or request detailed OCR."
    else:
        executable = root / ".venv-ocr" / "Scripts" / "python.exe"
        if not executable.is_file():
            return failed("ocr_unavailable", "Install the local OCR environment with tools/Setup-NovaOCR.ps1.")
        command = (str(executable), "-I", str(root / "python" / "nova_ocr.py"))
        budget = 65
        unavailable = "Local OCR could not run. Run tools/Setup-NovaOCR.ps1 to check dependencies and weights."
    image = base64.b64decode(capture.pop("image"), validate=True)
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        creationflags=0x08000000 if sys.platform == "win32" else 0)
    try:
        output, _ = await asyncio.wait_for(process.communicate(image), budget)
    except (TimeoutError, asyncio.CancelledError) as error:
        if process.returncode is None:
            process.kill()
        await process.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        return failed("ocr_timeout", "Local OCR exceeded its time budget.")
    if process.returncode:
        return failed("ocr_unavailable", unavailable)
    evidence = json.loads(output)
    if isinstance(query, str) and query.strip():
        terms = query.lower().split()[:12]
        evidence["lines"].sort(key=lambda row: -sum(term in row["text"].lower() for term in terms))
    evidence["lines"] = evidence["lines"][:60]
    return {**capture, **evidence, "session_mode":"companion",
            "message":"Local OCR from the selected tab. Text and image bounds are observations, not clickable element IDs."}


async def run(path, port):
    key = bytes.fromhex(json.loads(path.read_text(encoding="utf-8"))["secret"])
    if len(key) != 32:
        raise ValueError("invalid pairing key")
    bridge = Bridge(key)
    active = None
    active_id = None

    def send(value):
        sys.stdout.write(packet(value) + "\n")
        sys.stdout.flush()

    async def handle(identifier, request):
        try:
            result = await bridge.request(identifier, request)
            if request.get("command") == "ocr" and result.get("success"):
                result = await recognize(result, request.get("query", ""), request.get("quick") is True)
        except asyncio.CancelledError:
            category = "action_unverified" if request.get("command") == "commit" else "browser_interrupted"
            result = failed(category, "Nova paused. Inspect the site if the action had already reached Brave.")
        except Exception:
            result = failed("browser_unavailable", "The local companion bridge could not process the request.")
        send({"id": identifier, "result": result})

    async with serve(bridge.client, HOST, port, origins=[ORIGIN], max_size=LIMIT,
                     max_queue=4, compression=None, open_timeout=4, close_timeout=1):
        send({"ready": True})
        while True:
            line = await asyncio.to_thread(sys.stdin.buffer.readline, 64 * 1024 + 1)
            if not line or len(line) > 64 * 1024:
                break
            try:
                request = json.loads(line)
                identifier = request.pop("id")
                if type(identifier) is not int:
                    break
                if request.get("command") == "cancel":
                    if active and not active.done() and request.get("target") == active_id:
                        active.cancel()
                    continue
                if active and not active.done():
                    send({"id": identifier, "result": failed("browser_busy", "The previous Brave operation is still settling.")})
                    continue
                active_id = identifier
                active = asyncio.create_task(handle(identifier, request))
            except (ValueError, TypeError, KeyError, AttributeError):
                break
        if active and not active.done():
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairing-file", type=Path, default=os.environ.get("NOVA_COMPANION_PAIRING_FILE", PAIRING))
    parser.add_argument("--port", type=int, default=PORT)
    options = parser.parse_args()
    try:
        asyncio.run(run(options.pairing_file, options.port))
    except (OSError, ValueError, KeyError, TypeError):
        # Don't echo configuration, page data, or pairing values.
        sys.stdout.write(packet({"ready": False}) + "\n")
        sys.stdout.flush()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

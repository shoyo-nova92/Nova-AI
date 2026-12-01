"""Exercise bridge authentication and command isolation with loopback fixtures."""
import json
import queue
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from nova_companion import HOST, ORIGIN, mac


class BridgeAuthentication(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_bytes(32)
        with socket.socket() as reservation:
            reservation.bind((HOST, 0))
            port = reservation.getsockname()[1]
        self.endpoint = f"ws://{HOST}:{port}/nova"
        temporary = tempfile.TemporaryDirectory(prefix="nova-bridge-test-")
        self.addCleanup(temporary.cleanup)
        pairing = Path(temporary.name) / "pairing.json"
        pairing.write_text(json.dumps({"secret": self.key.hex()}), encoding="ascii")
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "python" / "nova_companion.py"),
             "--pairing-file", str(pairing), "--port", str(port)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8",
        )
        self.addCleanup(self.stop_process)
        self.output = queue.Queue()
        reader = threading.Thread(target=self.read_output, daemon=True)
        reader.start()
        self.assertEqual(self.output.get(timeout=5), {"ready": True})

    def stop_process(self):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        self.process.stdout.close()

    def read_output(self):
        for line in self.process.stdout:
            self.output.put(json.loads(line))

    def ws(self, origin=ORIGIN):
        return connect(self.endpoint, origin=origin, proxy=None, open_timeout=3, close_timeout=1)

    def request(self, identifier, command, **parameters):
        self.process.stdin.write(json.dumps({"id": identifier, "command": command, **parameters}) + "\n")
        self.process.stdin.flush()

    def response(self, identifier):
        reply = self.output.get(timeout=5)
        self.assertEqual(reply["id"], identifier)
        return reply["result"]

    def proof(self, server_nonce):
        peer = secrets.token_hex(32)
        return {"kind": "authenticate", "nonce": peer,
                "proof": mac(self.key, "extension", server_nonce, peer)}

    def authenticate(self, websocket):
        challenge = json.loads(websocket.recv(timeout=3))
        self.assertEqual((challenge["kind"], challenge["version"]), ("challenge", 1))
        auth = self.proof(challenge["nonce"])
        websocket.send(json.dumps(auth))
        response = json.loads(websocket.recv(timeout=3))
        self.assertEqual(response["kind"], "authenticated")
        self.assertEqual(response["proof"], mac(self.key, "nova", challenge["nonce"], auth["nonce"]))
        return auth

    def test_foreign_or_missing_origin_cannot_start_authentication(self):
        for origin in ("https://fixture.invalid", None):
            with self.subTest(origin=origin), self.assertRaises(InvalidStatus) as error:
                self.ws(origin)
            self.assertEqual(error.exception.response.status_code, 403)
        self.request(1, "status")
        self.assertFalse(self.response(1)["connected"])

    def test_fake_proof_and_old_transcript_are_rejected(self):
        with self.ws() as wrong:
            challenge = json.loads(wrong.recv(timeout=3))
            auth = self.proof(challenge["nonce"])
            auth["proof"] = "0" * 64
            wrong.send(json.dumps(auth))
            with self.assertRaises(ConnectionClosed) as closed:
                wrong.recv(timeout=3)
            self.assertEqual(closed.exception.rcvd.code, 1008)
        with self.ws() as good:
            old = self.authenticate(good)
            self.request(1, "status")
            self.assertTrue(self.response(1)["connected"])
        with self.ws() as replay:
            replay.recv(timeout=3)
            replay.send(json.dumps(old))
            with self.assertRaises(ConnectionClosed) as closed:
                replay.recv(timeout=3)
            self.assertEqual(closed.exception.rcvd.code, 1008)
        self.request(2, "status")
        self.assertFalse(self.response(2)["connected"])

    def test_only_private_native_requests_dispatch_and_reconnect_works(self):
        with self.ws() as good:
            self.authenticate(good)
            good.send(json.dumps({"kind": "request", "id": 999, "request": {"command": "tabs"}}))
            with self.assertRaises(queue.Empty):
                self.output.get(timeout=0.25)
            self.request(1, "prepare", action={"command": "evaluate_approved"})
            self.assertEqual(self.response(1)["failure_category"], "unsupported_action")
            self.request(2, "tabs")
            request = json.loads(good.recv(timeout=3))
            self.assertEqual((request["kind"], request["id"], request["request"]["command"]), ("request", 2, "tabs"))
            good.send(json.dumps({"kind": "result", "id": 2, "result": {"success": True, "tabs": []}}))
            self.assertEqual(self.response(2)["tabs"], [])
        with self.ws() as reconnected:
            self.authenticate(reconnected)
            self.request(3, "status")
            self.assertTrue(self.response(3)["connected"])
        self.process.stdin.close()
        self.assertEqual(self.process.wait(timeout=5), 0)

    def test_connection_loss_after_commit_is_unverified_and_is_not_replayed(self):
        with self.ws() as first:
            self.authenticate(first)
            self.request(1, "commit", ticket="mock-ticket")
            action = json.loads(first.recv(timeout=3))
            self.assertEqual(action["request"], {"command": "commit", "ticket": "mock-ticket"})
        self.assertEqual(self.response(1)["failure_category"], "action_unverified")
        self.request(2, "commit", ticket="mock-ticket")
        self.assertEqual(self.response(2)["failure_category"], "stale_element")
        with self.ws() as second:
            self.authenticate(second)
            with self.assertRaises(TimeoutError):
                second.recv(timeout=0.3)


if __name__ == "__main__":
    unittest.main(verbosity=2)

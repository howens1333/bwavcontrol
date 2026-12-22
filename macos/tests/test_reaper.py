"""REAPER restart logic, with small stand-ins for the macOS commands."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import pin
import reaper


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.flag = os.path.join(self.dir.name, "running")
        sh = lambda cmd: ["/bin/sh", "-c", cmd]
        self.sh = sh
        reaper.RUNNING = sh(f"test -e {self.flag}")
        reaper.QUIT = sh(f"rm -f {self.flag}")
        reaper.OPEN = sh(f"touch {self.flag}")
        reaper.QUIT_SECONDS = reaper.OPEN_SECONDS = 1

    def start(self):
        open(self.flag, "w").close()

    def test_restarts_a_running_app(self):
        self.start()
        self.assertEqual(reaper._restart()[0], 200)
        self.assertTrue(os.path.exists(self.flag))

    def test_opens_it_after_a_crash(self):
        self.assertEqual(reaper._restart()[0], 200)
        self.assertTrue(os.path.exists(self.flag))

    def test_save_question_leaves_it_alone(self):
        self.start()
        reaper.QUIT = self.sh("exec sleep 30")
        reaper.OPEN = self.sh("exit 99")       # must not be reached
        status, message = reaper._restart()
        self.assertEqual(status, 409)
        self.assertIn("save", message)

    def test_macos_permission_is_explained(self):
        self.start()
        reaper.QUIT = self.sh("echo 'Not authorized (-1743)' >&2; exit 1")
        self.assertIn("Automation", reaper._restart()[1])

    def test_not_installed(self):
        reaper.OPEN = self.sh("exit 1")
        self.assertEqual(reaper._restart()[0], 502)


class OtherMac(BaseHTTPRequestHandler):
    pin, asked = "2468", []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.asked.append((self.path, self.headers.get("Cookie"), self.headers.get("X-AVControl-Forwarded")))
        status = 200
        if self.path == "/api/pin" and json.loads(body)["pin"] != self.pin:
            status = 403
        reply = json.dumps({"message": "REAPER was restarted."}).encode()
        self.send_response(status)
        if self.path == "/api/pin":
            self.send_header("Set-Cookie", "avcontrol_unlock=abc; Path=/")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        pass


class OtherMacTests(unittest.TestCase):
    def setUp(self):
        server = HTTPServer(("127.0.0.1", 0), OtherMac)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        OtherMac.asked.clear()
        reaper.HOST, reaper.PORT = "127.0.0.1", server.server_port
        self.addCleanup(setattr, pin, "PIN", pin.PIN)

    def test_asks_the_other_mac_with_the_shared_pin(self):
        pin.PIN = "2468"
        self.assertEqual(reaper._ask_other_mac(), (200, "REAPER was restarted."))
        self.assertEqual(OtherMac.asked[-1], ("/api/reaper/restart", "avcontrol_unlock=abc", "1"))

    def test_different_pin_is_explained(self):
        pin.PIN = "1111"
        status, message = reaper._ask_other_mac()
        self.assertEqual(status, 502)
        self.assertIn("different PIN", message)
        self.assertEqual(len(OtherMac.asked), 1)

    def test_unreachable_is_explained(self):
        reaper.PORT = 1
        self.assertIn("can't be reached", reaper._ask_other_mac()[1])


if __name__ == "__main__":
    unittest.main()

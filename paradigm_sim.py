"""A pretend Paradigm processor for demo mode and tests.

Answers as a real one was recorded doing: numbers as keys without quotes,
"Altered" right after Preset 1, and a polite reply, but no change, when a
request leaves out on=1.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class FakeParadigm:
    def __init__(self, port=0, names=("Preset 1", "Preset 2", "Preset 3", "Preset 4")):
        fake = self
        self.on, self.asked, self.ignore, self.names = 0, [], False, names

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlparse(self.path)
                query = {k: v[0] for k, v in parse_qs(url.query).items()}
                if url.path.startswith("/do/"):
                    fake.asked.append(self.path)
                reply = fake.answer(url.path, query)
                raw = (reply or "").encode()
                self.send_response(200 if reply else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def state(self, n):
        return "Deactivated" if n != self.on else "Altered" if n == 0 else "Activated"

    def answer(self, path, query):
        n = int(query.get("id", -1))
        if path == "/get/presets":
            return json.dumps([{"id": i, "name": name, "space": 1, "state": self.state(i)} for i, name in enumerate(self.names)])
        if path == "/get/control_status":
            return '{"presets":{%s},"sequences":{},"walls":{},"channels":{0:100,9:53},"macros":{0:0},"overrides":{}}' % ",".join(
                '%d:"%s"' % (i, self.state(i)) for i in range(len(self.names)))
        if path == "/get/preset_status":
            return json.dumps({"id": n, "state": self.state(n)})
        if path == "/do/preset_activate":
            if query.get("on") == "1" and not self.ignore:
                self.on = n
            return json.dumps({"id": n})
        return None

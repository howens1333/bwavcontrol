#!/usr/bin/env python3
"""Small JSON storage API for Crosspoint AV announcements.

Run alongside server.py with: python3 announcements_server.py
Listens on port 8081 and stores announcements.json beside this file.
"""
import json
import os
import re
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import date

HOST = "0.0.0.0"
PORT = 8081
ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(ROOT, "announcements.json")
LOCK = threading.Lock()
MAX_ITEMS = 30


def read_announcements():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError):
        return []


def validate_announcements(items):
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise ValueError("You can save up to 30 announcements.")
    cleaned = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid announcement entry.")
        identifier = str(item.get("id", "")).strip()[:80]
        title = str(item.get("title", "")).strip()
        message = str(item.get("message", "")).strip()
        expires = str(item.get("expires", "")).strip()
        enabled = item.get("enabled", True)
        if not identifier or identifier in seen:
            raise ValueError("Each announcement needs a unique ID.")
        if not title or len(title) > 80:
            raise ValueError("Titles must be between 1 and 80 characters.")
        if not message or len(message) > 280:
            raise ValueError("Messages must be between 1 and 280 characters.")
        if expires:
            try:
                date.fromisoformat(expires)
            except ValueError:
                raise ValueError("Expiration dates must be valid dates.")
        if not isinstance(enabled, bool):
            raise ValueError("Show on Home must be enabled or disabled.")
        seen.add(identifier)
        cleaned.append({"id":identifier, "title":title, "message":message,
                        "expires":expires, "enabled":enabled})
    return cleaned


class Handler(BaseHTTPRequestHandler):
    def send_payload(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, PUT, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_GET(self):
        if self.path != "/api/announcements":
            self.send_payload(404, {"error":"Not found"})
            return
        with LOCK:
            self.send_payload(200, {"announcements":read_announcements()})

    def do_PUT(self):
        if self.path != "/api/announcements":
            self.send_payload(404, {"error":"Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 65536:
                raise ValueError("Invalid request size.")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            cleaned = validate_announcements(payload.get("announcements") if isinstance(payload, dict) else None)
            with LOCK:
                fd, temporary = tempfile.mkstemp(prefix=".announcements-", suffix=".tmp", dir=ROOT)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        json.dump(cleaned, handle, ensure_ascii=False, indent=2)
                        handle.write("\n")
                    os.replace(temporary, DATA_FILE)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
            self.send_payload(200, {"announcements":cleaned})
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self.send_payload(400, {"error":str(exc)})
        except OSError:
            self.send_payload(500, {"error":"Could not write announcements file."})

    def log_message(self, fmt, *args):
        print("Announcements API:", fmt % args)


if __name__ == "__main__":
    print(f"Announcements API running on http://{HOST}:{PORT}")
    print(f"Saving to {DATA_FILE}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()

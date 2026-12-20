"""Loopback-only HTTP adapter for the synthetic exercise."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from workflow import Fault, apply, initialize, records, require


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data):
        payload = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_api(self):
        try:
            if self.command == "GET":
                data = records(self.server.path, self.path)
            else:
                require(self.headers.get_content_type() == "application/json",
                        415, "Use application/json")
                length = int(self.headers.get("Content-Length", 0))
                require(0 < length <= 8192, 400, "Invalid payload length")
                body = json.loads(self.rfile.read(length))
                data = apply(self.server.path, self.path, self.headers.get("X-Demo-Actor", ""),
                             self.headers.get("Idempotency-Key", ""), body)
            self.reply(200, data)
        except Fault as exc:
            self.reply(exc.code, {"error": str(exc)})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "Invalid JSON or request length"})

    do_POST = do_GET = handle_api


def create(path, port=8765):
    initialize(path)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.path = path
    return httpd


if __name__ == "__main__":
    with create(Path(__file__).with_name("demo.sqlite")) as server:
        print("Synthetic AP workflow on http://127.0.0.1:8765")
        server.serve_forever()

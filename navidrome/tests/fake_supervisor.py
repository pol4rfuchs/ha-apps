"""Synthetic read-only Supervisor API for the container smoke test."""
import json
import sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeSupervisor(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/addons/self/info":
            data = {
                "name": "Navidrome CI",
                "description": "Synthetic test",
                "version": "2.1.18",
                "version_latest": "2.1.18",
                "update_available": False,
            }
        elif self.path == "/addons/self/options/config":
            data = json.loads(Path(sys.argv[1]).read_text())
        elif self.path == "/info":
            data = {
                "operating_system": "CI",
                "arch": "test",
                "machine": "test",
                "homeassistant": "test",
                "supervisor": "test",
            }
        else:
            self.send_error(404)
            return
        body = json.dumps({"result": "ok", "data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 18765), FakeSupervisor).serve_forever()

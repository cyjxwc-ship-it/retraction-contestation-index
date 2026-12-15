"""Run the search UI locally without Flask. Binds to loopback only."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from lib.search import search
from lib.rw import pubpeer_full


class Handler(BaseHTTPRequestHandler):
    def respond(self, payload, status=200):
        html = isinstance(payload, bytes)
        body = payload if html else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8" if html else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        params = dict(parse_qsl(url.query))
        if url.path == "/":
            self.respond(Path(__file__).with_name("index.html").read_bytes())
        elif url.path == "/api/search":
            self.query(params)
        elif url.path == "/api/discussion":
            self.respond(pubpeer_full(params.get("doi", "")))
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/api/search":
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 131072:
            return self.send_error(413)
        self.query(dict(parse_qsl(self.rfile.read(size).decode())))

    def query(self, params):
        try:
            self.respond(search(params))
        except ValueError as exc:
            self.respond({"error": str(exc)}, 400)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8765), Handler) as server:
        print("RCI http://127.0.0.1:8765", flush=True)
        server.serve_forever()

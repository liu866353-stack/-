import argparse
import errno
import json
import secrets
import sqlite3
import sys
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from subject_store import SubjectStore


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "review_ui"
FILES = {
    "/": ("index.html", "text/html"),
    "/review.css": ("review.css", "text/css"),
    "/review.js": ("review.js", "text/javascript"),
}
APP_NAME = "kaoyan-local-review"


class ReviewServer(ThreadingHTTPServer):
    def __init__(self, port, store):
        super().__init__(("127.0.0.1", port), ReviewHandler)
        self.store = store
        self.token = secrets.token_urlsafe(24)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"


class ReviewHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def respond(self, status, content_type, content):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, payload):
        self.respond(status, "application/json", json.dumps(payload, ensure_ascii=False).encode())

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            self.send_json(403, {"error": "请从本机复习台入口打开。"})
            return
        try:
            if self.path == "/api/health":
                self.send_json(200, {"app": APP_NAME})
            elif self.path == "/api/review":
                snapshot = self.server.store.review_records()
                self.send_json(200, {**snapshot, "today": date.today().isoformat(), "token": self.server.token})
            elif self.path in FILES:
                filename, content_type = FILES[self.path]
                self.respond(200, content_type, (STATIC / filename).read_bytes())
            else:
                self.send_json(404, {"error": "找不到这个页面。"})
        except (OSError, sqlite3.Error):
            self.send_json(500, {"error": "暂时无法读取本地数据，请刷新重试。"})

    def do_POST(self):
        if (
            self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != self.server.origin
            or not secrets.compare_digest(self.headers.get("X-Review-Token", ""), self.server.token)
        ):
            self.send_json(403, {"error": "页面连接已失效，请刷新后再试。"})
            return
        if self.path == "/api/close":
            self.send_json(200, {"closed": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        if self.path != "/api/review":
            self.send_json(404, {"error": "找不到这个操作。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 4096:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            subject, mistake_id, done = payload["subject"], payload["id"], payload["done"]
            if (
                not isinstance(subject, str) or not subject.strip()
                or type(mistake_id) is not int or not 0 < mistake_id <= 2**63 - 1
                or type(done) is not bool
            ):
                raise ValueError
            if not self.server.store.set_review_status(subject, mistake_id, done):
                self.send_json(404, {"error": "这道错题已找不到，请刷新列表。"})
                return
            self.send_json(200, {"done": done})
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "无法识别这次操作，请刷新后再试。"})
        except sqlite3.Error:
            self.send_json(500, {"error": "复做状态保存失败，请稍后重试。"})


def existing_preview(port):
    origin = f"http://127.0.0.1:{port}"
    try:
        with urlopen(f"{origin}/api/health", timeout=2) as response:
            if json.load(response).get("app") == APP_NAME:
                return origin
    except (OSError, URLError, ValueError, AttributeError):
        return None
    return None


def main():
    parser = argparse.ArgumentParser(description="考研复习台")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    store = SubjectStore(ROOT / "study_data", ROOT / "study.db")
    try:
        server = ReviewServer(args.port, store)
    except OSError as error:
        if error.errno not in (errno.EADDRINUSE, 10048):
            raise
        existing = existing_preview(args.port)
        if existing:
            if not args.no_browser:
                webbrowser.open(existing)
            return
        server = ReviewServer(0, store)
    with server:
        if sys.stdout:
            print(server.origin, flush=True)
        if not args.no_browser:
            threading.Timer(0.15, webbrowser.open, args=(server.origin,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

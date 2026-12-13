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
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from subject_store import SubjectStore


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "review_ui"
FILES = {
    "/": ("index.html", "text/html"),
    "/review.css": ("review.css", "text/css"),
    "/review.js": ("review.js", "text/javascript"),
    "/review_plan.js": ("review_plan.js", "text/javascript"),
}
APP_NAME = "kaoyan-local-review"


def schedule_day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError
    return value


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
            url = urlsplit(self.path)
            if self.path == "/api/health":
                self.send_json(200, {"app": APP_NAME})
            elif self.path == "/api/review":
                snapshot = self.server.store.review_records()
                self.send_json(200, {**snapshot, "today": date.today().isoformat(), "token": self.server.token})
            elif url.path == "/api/plan":
                values = parse_qs(url.query).get("day", [])
                if len(values) != 1:
                    raise ValueError
                day = schedule_day(values[0])
                self.send_json(200, {"hours": self.server.store.planned_hours(day)})
            elif self.path in FILES:
                filename, content_type = FILES[self.path]
                self.respond(200, content_type, (STATIC / filename).read_bytes())
            else:
                self.send_json(404, {"error": "找不到这个页面。"})
        except ValueError:
            self.send_json(400, {"error": "请选择有效日期。"})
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
        if self.path not in ("/api/review", "/api/plan", "/api/plan/agenda"):
            self.send_json(404, {"error": "找不到这个操作。"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = 12288 if self.path == "/api/plan/agenda" else 4096
            if self.headers.get_content_type() != "application/json" or not 0 < length <= limit:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            if self.path == "/api/plan/agenda":
                self.save_agenda(payload)
                return
            if self.path == "/api/plan":
                day = schedule_day(payload["day"])
                hours, subject, selected = payload["hours"], payload["subject"], payload["selected"]
                clear_agenda = payload.get("clearAgenda", False)
                if (
                    not isinstance(hours, list) or not 1 <= len(hours) <= 24
                    or any(type(hour) is not int or not 0 <= hour < 24 for hour in hours)
                    or not isinstance(subject, str)
                    or type(selected) is not bool
                    or type(clear_agenda) is not bool
                ):
                    raise ValueError
                if subject:
                    subjects = self.server.store.databases(subject) if subject.strip() else []
                    if not subjects:
                        self.send_json(404, {"error": "找不到这个学科，请刷新学科列表。"})
                        return
                    subject = subjects[0][0]
                updated = self.server.store.update_planned_hours(day, hours, subject, selected, clear_agenda)
                if updated is None:
                    self.send_json(409, {"error": "时段已有复习事项。请刷新后再确认取消。"})
                    return
                self.send_json(200, {"hours": updated})
                return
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
            self.send_json(500, {"error": "保存失败，请稍后重试。"})

    def save_agenda(self, payload):
        day = schedule_day(payload["day"])
        start, end, subject = payload["start"], payload["end"], payload["subject"]
        previous, agenda = payload["previous"], payload["agenda"]
        if (
            type(start) is not int or type(end) is not int or not 0 <= start < end <= 24
            or not isinstance(subject, str)
            or not isinstance(previous, str) or len(previous) > 1000
            or not isinstance(agenda, str) or len(agenda) > 1000
        ):
            raise ValueError
        hours = self.server.store.set_plan_agenda(day, start, end, subject, previous, agenda.strip())
        if hours is None:
            self.send_json(409, {"error": "这段规划已发生变化。请关闭编辑框并刷新后再试。"})
            return
        self.send_json(200, {"hours": hours})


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

"""A stand-in for Tesserae, answering what the app asks of it as Tesserae 0.581 does: its sign-in pages (a first
password at /setup, then /login and a session cookie; a form is taken only from its own pages), its Calendar Feeds
page, and its management API (/api/mcp: open from this machine, or by a token).

In a test's own process: `with fake.running() as t:` (t.url, t.state). As a program, where the test is about running
one: `python main.py --host H --port N` (this file copied to <program>/src/app/main.py), which keeps its state in
TESSERAE_DATA_ROOT as Tesserae does.
"""
import contextlib
import html
import http.server
import json
import os
import re
import secrets
import sys
import threading
import urllib.parse
from pathlib import Path

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


class State:
    def __init__(self, path: Path = None):
        self.path = path
        self.password = ""          # '' : nobody has set Tesserae up yet
        self.sessions = set()
        self.token = ""             # '' : the API is open (as from this machine); else asked for as a bearer token
        self.feeds = []             # {id, name, url, colour, auth_mode, username, password} or {id, name, source: "ha"}
        self.devices = [{"id": "kitchen", "name": "Kitchen", "w": 800, "h": 480}]
        self.calls = []             # (method, path, body) of the API
        if path and path.exists():
            self.__dict__.update({k: v for k, v in json.loads(path.read_text()).items() if k in ("password", "feeds")})

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"password": self.password, "feeds": self.feeds}))


def _page(state: State) -> str:
    rows = []
    for f in state.feeds:
        fid = html.escape(f["id"])
        rows.append(f'<form method="post" action="/plugins/calendar_core/feeds/{fid}/colour" class="inline cf-colour"></form>'
                    + (f'<span class="cf-url" title="{html.escape(f["url"])}">{html.escape(f["url"])}</span>' if f.get("url") else "<span>Home Assistant</span>")
                    + f'<form method="post" action="/plugins/calendar_core/feeds/{fid}/delete" class="inline"></form>')
    return '<html><body><h1>Calendar Feeds</h1><form method="post" action="/plugins/calendar_core/feeds"></form>' + "\n".join(rows) + "</body></html>"


def handler(state: State):
    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=()):
            body = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _to(self, where, headers=()):
            self._send(302, headers=(("Location", where), *headers))

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj), "application/json")

        def _authed(self):
            m = re.search(r"session=(\w+)", self.headers.get("Cookie") or "")
            return bool(m and m.group(1) in state.sessions)

        def _login(self):
            sid = secrets.token_hex(8)
            state.sessions.add(sid)
            return (("Set-Cookie", f"session={sid}; Path=/; HttpOnly"),)

        def _body(self):
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def _api(self, method, path, raw):
            if state.token and self.headers.get("Authorization") != f"Bearer {state.token}":
                return self._json({"error": "unauthorized: present the MCP token"}, 401)
            body = None
            if raw and "json" in (self.headers.get("Content-Type") or ""):
                body = json.loads(raw)
            state.calls.append((method, path, body if body is not None else (len(raw) if raw else None)))
            if path == "/devices":
                return self._json({"devices": state.devices})
            if path.endswith("/preview.png"):
                return self._send(200, PNG, "image/png")
            if method == "POST" and path == "/pages":
                return self._json({"id": "p1", "name": (body or {}).get("name")})
            if path.startswith("/nothing"):
                return self._json({"error": "no such thing"}, 404)
            return self._json({"ok": True, "path": path})

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            if u.path == "/healthz":
                return self._send(200, "ok", "text/plain")
            if u.path.startswith("/api/mcp/"):
                return self._api("GET", u.path[8:] + (f"?{u.query}" if u.query else ""), b"")
            if u.path == "/setup":
                return self._to("/settings") if state.password else self._send(200, "<h1>Set a password</h1>")
            if u.path == "/login":
                return self._send(200, "<h1>Sign in</h1>") if state.password else self._to("/setup")
            if not self._authed():
                return self._to("/login?next=" + urllib.parse.quote(u.path))
            if u.path == "/plugins/calendar_core/":
                return self._send(200, _page(state))
            return self._send(200, "<h1>Tesserae</h1>")

        def _write(self, method):
            u = urllib.parse.urlsplit(self.path)
            raw = self._body()
            if u.path.startswith("/api/mcp/"):
                return self._api(method, u.path[8:], raw)
            origin = self.headers.get("Origin")
            if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
                return self._send(403, "cross-site")
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode(), keep_blank_values=True).items()}
            if u.path == "/setup":
                if state.password:
                    return self._to("/settings")
                if len(form.get("password", "")) < 8 or form.get("password") != form.get("password_confirm"):
                    return self._send(200, "<h1>Set a password</h1>")
                state.password = form["password"]
                state.save()
                return self._to("/onboarding", self._login())
            if u.path == "/login":
                if not state.password:
                    return self._to("/setup")
                return self._to("/", self._login()) if form.get("password") == state.password else self._send(200, "Incorrect password.")
            if not self._authed():
                return self._to("/login")
            if u.path == "/plugins/calendar_core/feeds":
                fid, n = re.sub(r"[^a-z0-9]+", "-", form["name"].lower()).strip("-") or "feed", 1
                while any(f["id"] == (fid if n == 1 else f"{fid}-{n}") for f in state.feeds):
                    n += 1
                state.feeds.append({"id": fid if n == 1 else f"{fid}-{n}", **{k: form.get(k, "") for k in ("name", "url", "colour", "auth_mode", "username", "password")}})
                state.save()
                return self._to("/plugins/calendar_core/")
            m = re.fullmatch(r"/plugins/calendar_core/feeds/([^/]+)/delete", u.path)
            if m:
                state.feeds[:] = [f for f in state.feeds if f["id"] != urllib.parse.unquote(m.group(1))]
                state.save()
                return self._to("/plugins/calendar_core/")
            return self._send(404, "no such page")

        def do_POST(self):
            self._write("POST")

        def do_PUT(self):
            self._write("PUT")

        def do_DELETE(self):
            self._write("DELETE")
    return H


class Running:
    def __init__(self, state, server):
        self.state, self.server = state, server
        self.port = server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"


@contextlib.contextmanager
def running(state: State = None, port: int = 0):
    state = state or State()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield Running(state, server)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":   # as Tesserae is started: python -m app.main --host H --port N  (or with --reset-password)
    port = int(sys.argv[sys.argv.index("--port") + 1])
    root = os.environ.get("TESSERAE_DATA_ROOT")
    if "--reset-password" in sys.argv:
        kept = State(Path(root) / "fake.json")
        kept.password = ""
        kept.save()
        print("Admin password cleared.")
        sys.exit(0)
    print(f"Tesserae (a stand-in) on port {port}, data in {root}", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), handler(State(Path(root) / "fake.json" if root else None))).serve_forever()

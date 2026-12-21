"""The setup page: a small local web server on 127.0.0.1:8888 (the Spotify app's redirect URI).

It walks through creating the Spotify developer app, picks the Client ID up from the clipboard, runs the
PKCE login (the /callback route) and explains failures in plain words. It also offers demo mode and
Start with Windows. The server only runs while the page is in use: it stops after IDLE_STOP seconds
without a request.
"""
from __future__ import annotations

import http.server
import json
import logging
import re
import threading
import time
import urllib.parse
from pathlib import Path

from . import winutil
from .spotify_api import REDIRECT_URI, SpotifyAuth, SpotifyClient, SpotifyError, save_config

log = logging.getLogger(__name__)

HOST, PORT = "127.0.0.1", 8888
ORIGIN = f"http://{HOST}:{PORT}"
SETUP_URL = ORIGIN + "/setup"
IDLE_STOP = 15 * 60
CLIENT_ID_RE = re.compile(r"^\s*([0-9a-fA-F]{32})\s*$")
PAGE = Path(__file__).with_name("setup.html")


def explain(status: int | None, text: str) -> str:
    """Turns a Spotify login or API failure into a sentence a person can act on."""
    t = (text or "").lower()
    if "premium" in t:
        return ("Spotify says this account needs Premium. Spotify only lets developer apps be used by "
                "Premium accounts.")
    if "not registered" in t or "user not" in t or (status == 403 and "developer" in t):
        return ("This Spotify account isn't a user of the app. Log in with the account that created the app, "
                "or add this account under User Management in the app's settings.")
    if "invalid_client" in t or "invalid client" in t:
        return "Spotify doesn't know this Client ID. Copy it again from your app's settings page."
    if "redirect" in t:
        return f"The redirect URI doesn't match. In your app's settings it must be exactly {REDIRECT_URI}"
    if "invalid_grant" in t or "code_verifier" in t or "expired" in t:
        return "That login attempt expired. Click Log in with Spotify again."
    if status == 403:
        return ("Spotify refused this account (403). Check that it has Premium and is the account that created "
                "the app.")
    if status is None:
        return f"Could not reach Spotify: {text}. Check the internet connection and try again."
    return f"Spotify said: {text[:200]}"


class SetupServer:
    """controller is the tray app: it has .demo, set_demo(on), status_text(), credentials_changed()."""

    def __init__(self, data: Path, cfg: dict, cfg_path: Path, controller):
        self.data, self.cfg, self.cfg_path, self.ctl = data, cfg, cfg_path, controller
        self.httpd = None
        self.lock = threading.Lock()
        self.pending = None          # PendingLogin while a login is open in the browser
        self.error = None
        self.just_connected = False
        self.clipboard = None        # a Client ID seen on the clipboard
        self.last_request = 0.0
        self.last_poll = 0.0

    # ---------- lifecycle ----------
    @property
    def running(self):
        return self.httpd is not None

    def start(self):
        """Raises OSError if port 8888 is taken by another program."""
        if self.httpd:
            return
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                server._handle(self, "GET")

            def do_POST(self):  # noqa: N802
                server._handle(self, "POST")

            def log_message(self, *a):
                pass

        self.httpd = http.server.ThreadingHTTPServer((HOST, PORT), Handler)
        self.httpd.daemon_threads = True
        self.last_request = time.time()
        threading.Thread(target=self.httpd.serve_forever, name="setup-web", daemon=True).start()
        threading.Thread(target=self._watch, name="setup-watch", daemon=True).start()
        log.info("Setup page at %s", SETUP_URL)

    def stop(self):
        httpd, self.httpd = self.httpd, None
        if httpd:
            httpd.shutdown()
            httpd.server_close()
            log.info("Setup page stopped")

    def _watch(self):
        """Stops the server when idle, and looks for a Client ID on the clipboard while the page is open."""
        while self.httpd:
            now = time.time()
            if now - self.last_request > IDLE_STOP and not self.pending:
                self.stop()
                return
            if now - self.last_poll < 4 and not self.logged_in():
                m = CLIENT_ID_RE.match(winutil.read_clipboard_text() or "")
                if m:
                    self.clipboard = m.group(1).lower()
            time.sleep(0.7)

    # ---------- state ----------
    def auth(self):
        cid = self.cfg.get("client_id")
        return SpotifyAuth(cid, self.data / "token.json") if cid else None

    def logged_in(self):
        a = self.auth()
        return bool(a and a.logged_in)

    def state(self):
        cid = self.cfg.get("client_id") or ""
        return {
            "configured": bool(cid),
            "client_id_hint": ("…" + cid[-4:]) if cid else "",
            "logged_in": self.logged_in(),
            "account": self.cfg.get("account") or "",
            "login_pending": self.pending is not None,
            "error": self.error,
            "just_connected": self.just_connected,
            "clipboard": self.clipboard if self.clipboard != cid else None,
            "demo": bool(self.ctl.demo),
            "status": self.ctl.status_text(),
            "autostart": winutil.autostart_enabled(),
            "autostart_supported": winutil.IS_WINDOWS,
            "redirect_uri": REDIRECT_URI,
        }

    # ---------- actions ----------
    def set_client_id(self, cid: str):
        m = CLIENT_ID_RE.match(cid or "")
        if not m:
            raise ValueError("A Client ID is 32 letters and digits (0-9, a-f). Copy it again from your app's page.")
        cid = m.group(1).lower()
        with self.lock:
            if cid != self.cfg.get("client_id"):
                self.cfg["client_id"] = cid
                self.cfg.pop("account", None)
                (self.data / "token.json").unlink(missing_ok=True)
                save_config(self.cfg_path, self.cfg)
                self.ctl.credentials_changed()
            self.clipboard = None
            self.error = None

    def begin_login(self):
        a = self.auth()
        if not a:
            raise ValueError("Paste your Client ID first.")
        self.pending = a.begin_login()
        self.error = None
        self.just_connected = False
        return self.pending.url

    def finish_login(self, q: dict) -> bool:
        pending = self.pending
        state, code, err = (q.get(k, [None])[0] for k in ("state", "code", "error"))
        if not pending or state != pending.state:
            self.error = "That login link is old. Click Log in with Spotify again."
            return False
        self.pending = None
        if err:
            self.error = ("You pressed Cancel on Spotify's page. Click Log in with Spotify to try again."
                          if err == "access_denied" else explain(400, err))
            return False
        try:
            pending.finish(code)
            me = SpotifyClient(pending.auth).me() or {}
        except SpotifyError as e:
            self.error = explain(e.status, str(e))
            return False
        except Exception as e:  # noqa: BLE001
            self.error = explain(None, str(e))
            return False
        self.cfg["account"] = me.get("display_name") or me.get("id") or "your account"
        save_config(self.cfg_path, self.cfg)
        self.error = None
        self.just_connected = True
        log.info("Logged in to Spotify as %s", self.cfg["account"])
        self.ctl.credentials_changed()
        return True

    def reset(self):
        with self.lock:
            self.cfg.pop("client_id", None)
            self.cfg.pop("account", None)
            (self.data / "token.json").unlink(missing_ok=True)
            save_config(self.cfg_path, self.cfg)
            self.pending = None
            self.error = None
            self.just_connected = False
        self.ctl.credentials_changed()

    # ---------- HTTP ----------
    def _handle(self, h, method):
        self.last_request = time.time()
        url = urllib.parse.urlparse(h.path)
        try:
            if method == "GET":
                if url.path in ("/", "/setup"):
                    if url.path == "/":
                        return self._redirect(h, "/setup")
                    return self._send(h, 200, PAGE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/api/state":
                    self.last_poll = time.time()
                    return self._json(h, self.state())
                if url.path == "/callback":
                    ok = self.finish_login(urllib.parse.parse_qs(url.query))
                    return self._send(h, 200, _callback_page(ok, self.error), "text/html; charset=utf-8")
                return self._send(h, 404, b"Not found", "text/plain")
            # POST: same-origin JSON only, so other web pages can't drive this server
            if h.headers.get("Origin", ORIGIN) != ORIGIN or \
                    not (h.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(h, 403, b"Forbidden", "text/plain")
            n = int(h.headers.get("Content-Length") or 0)
            body = json.loads(h.rfile.read(n) or b"{}") if n else {}
            if url.path == "/api/client_id":
                self.set_client_id(str(body.get("client_id", "")))
                return self._json(h, self.state())
            if url.path == "/api/login":
                return self._json(h, {"auth_url": self.begin_login()})
            if url.path == "/api/demo":
                self.ctl.set_demo(bool(body.get("on")))
                return self._json(h, self.state())
            if url.path == "/api/autostart":
                winutil.set_autostart(bool(body.get("on")))
                return self._json(h, self.state())
            if url.path == "/api/reset":
                self.reset()
                return self._json(h, self.state())
            return self._send(h, 404, b"Not found", "text/plain")
        except ValueError as e:
            return self._json(h, {"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            log.exception("setup page")
            return self._json(h, {"error": f"Something went wrong: {e}"}, 500)

    @staticmethod
    def _send(h, code, body: bytes, ctype):
        h.send_response(code)
        h.send_header("Content-Type", ctype)
        h.send_header("Cache-Control", "no-store")
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)

    def _json(self, h, obj, code=200):
        self._send(h, code, json.dumps(obj).encode(), "application/json")

    @staticmethod
    def _redirect(h, to):
        h.send_response(302)
        h.send_header("Location", to)
        h.end_headers()


def _callback_page(ok: bool, error: str | None) -> bytes:
    import html
    if ok:
        title, text = "Connected", "Push 2 Spotify mode is connected to your Spotify account. You can close this tab."
    else:
        title, text = "Login didn't work", (error or "Unknown error") + " The setup page has the details."
    return f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
<body style="font:16px system-ui,sans-serif;background:#111;color:#eee;display:grid;place-items:center;height:90vh">
<div style="max-width:520px"><h2 style="color:{'#2bd98a' if ok else '#ff5a5f'}">{title}</h2><p>{html.escape(text)}</p></div>
<script>setTimeout(function(){{window.close()}}, {1500 if ok else 60000});</script>""".encode()

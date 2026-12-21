"""Checks the setup page server without Spotify or a Push: Client ID validation, clipboard pickup,
the login callback (token exchange and /me are faked), plain-language errors, and the POST guard.
Run:  ..\\.venv\\Scripts\\python.exe tests\\setup_page_check.py
"""
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from push2spotify import setup_web, spotify_api, winutil  # noqa: E402

CID = "0123456789abcdef0123456789abcdef"
fails = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


class Ctl:
    demo = False
    changes = 0

    def set_demo(self, on):
        self.demo = on

    def status_text(self):
        return "Waiting for Spotify to open"

    def credentials_changed(self):
        self.changes += 1


def call(path, body=None, headers=None):
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(setup_web.ORIGIN + path, data=None if body is None else json.dumps(body).encode(),
                                 headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


data = Path(tempfile.mkdtemp())
cfg = {}
ctl = Ctl()
srv = setup_web.SetupServer(data, cfg, data / "config.json", ctl)
clip = {"text": None}
winutil.read_clipboard_text = lambda: clip["text"]
srv.start()
try:
    code, page = call("/setup")
    check("setup page served", code == 200 and b"Client ID" in page)
    st = json.loads(call("/api/state")[1])
    check("starts unconfigured", not st["configured"] and not st["logged_in"])

    code, body = call("/api/client_id", {"client_id": "nope"})
    check("bad Client ID refused with a sentence", code == 400 and b"32 letters" in body)

    code, body = call("/api/client_id", {"client_id": CID}, {"Origin": "https://evil.example"})
    check("POST from another site refused", code == 403)
    code, body = call("/api/reset", None)
    check("GET on a POST route is not found", code == 404)

    clip["text"] = "some private text"
    seen = None
    for _ in range(9):  # poll for 2.5 s: the watcher only reads the clipboard while the page is being polled
        seen = json.loads(call("/api/state")[1])["clipboard"]
        if seen is not None:
            break
        time.sleep(0.3)
    check("ordinary clipboard text ignored", seen is None)
    clip["text"] = "  " + CID.upper() + "\r\n"
    seen = None
    for _ in range(17):  # poll for up to 5 s
        seen = json.loads(call("/api/state")[1])["clipboard"]
        if seen == CID:
            break
        time.sleep(0.3)
    check("Client ID picked up from the clipboard", seen == CID)

    code, body = call("/api/client_id", {"client_id": CID})
    check("saving the Client ID doesn't start a login by itself", not json.loads(body)["login_pending"])
    code, body = call("/api/login", {})
    url = json.loads(body)["auth_url"]
    check("Log in returns a Spotify login URL",
          code == 200 and url.startswith(spotify_api.AUTH_URL) and CID in url and cfg["client_id"] == CID)
    check("credentials change reported", ctl.changes == 1)

    state = srv.pending.state
    code, body = call(f"/callback?error=access_denied&state={state}")
    check("Cancel on Spotify explained", b"pressed Cancel" in body and "Cancel" in srv.state()["error"])

    code, body = call("/callback?code=x&state=wrong")
    check("stale login link explained", b"old" in body)

    # successful login, with the network faked
    call("/api/login", {})
    def fake_finish(self, code):
        self.auth.token = {"access_token": "a", "refresh_token": "r", "expires_at": time.time() + 3600}
        self.auth._save()
    spotify_api.PendingLogin.finish = fake_finish
    spotify_api.SpotifyClient.me = lambda self: {"display_name": "Test User"}
    code, body = call(f"/callback?code=abc&state={srv.pending.state}")
    st = json.loads(call("/api/state")[1])
    check("login completes", code == 200 and b"Connected" in body and st["logged_in"] and st["account"] == "Test User")
    check("token saved", (data / "token.json").exists())

    # a Premium refusal after login
    call("/api/login", {})
    def premium_refused(self):
        raise spotify_api.SpotifyError(403, '{"error":{"status":403,"message":"Active premium subscription required for the owner of the app."}}')
    spotify_api.SpotifyClient.me = premium_refused
    code, body = call(f"/callback?code=abc&state={srv.pending.state}")
    check("Premium refusal explained", b"Premium" in body)

    st = json.loads(call("/api/demo", {"on": True})[1])
    check("demo switch", st["demo"] and ctl.demo)

    st = json.loads(call("/api/reset", {})[1])
    check("disconnect forgets the Client ID and token",
          not st["configured"] and not (data / "token.json").exists() and "client_id" not in cfg)
finally:
    srv.stop()

print("PASS" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)

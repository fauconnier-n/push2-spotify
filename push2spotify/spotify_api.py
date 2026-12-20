"""Minimal Spotify Web API client (Authorization Code + PKCE, no client secret).

Written against the API as it stands after Spotify's February 2026 Development Mode changes:
- playlist items live at /playlists/{id}/items (field `items`, entries have `item`)
- like/unlike uses PUT/DELETE /me/library and GET /me/library/contains with Spotify URIs
- /artists/{id}/top-tracks is gone, so "go to artist" uses search
- search returns at most 10 results per type
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import logging
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import requests

log = logging.getLogger(__name__)

API = "https://api.spotify.com/v1"
AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = " ".join([
    "user-read-playback-state", "user-modify-playback-state", "user-read-currently-playing",
    "playlist-read-private", "playlist-read-collaborative", "playlist-modify-private",
    "playlist-modify-public", "user-library-read", "user-library-modify",
])


class SpotifyError(Exception):
    def __init__(self, status, text):
        super().__init__(f"{status}: {text[:200]}")
        self.status = status


class SpotifyAuth:
    def __init__(self, client_id: str, cache_path: Path):
        self.client_id = client_id
        self.cache_path = cache_path
        self.token = None
        if cache_path.exists():
            try:
                self.token = json.loads(cache_path.read_text())
            except Exception:  # noqa: BLE001
                self.token = None

    def _save(self):
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self.token))

    @property
    def logged_in(self):
        return bool(self.token and self.token.get("refresh_token"))

    def login_interactive(self, timeout=300):
        """Opens the browser for consent and catches the redirect on 127.0.0.1:8888."""
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        params = {
            "client_id": self.client_id, "response_type": "code", "redirect_uri": REDIRECT_URI,
            "code_challenge_method": "S256", "code_challenge": challenge, "scope": SCOPES, "state": state,
        }
        result = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if q.get("state", [None])[0] == state:
                    result["code"] = q.get("code", [None])[0]
                    result["error"] = q.get("error", [None])[0]
                ok = bool(result.get("code"))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                msg = "Push 2 Spotify mode is connected. You can close this tab." if ok else "Login failed, check the console."
                self.wfile.write(f"<html><body style='font-family:sans-serif'><h2>{msg}</h2></body></html>".encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 8888), Handler)
        srv.timeout = 1
        url = AUTH_URL + "?" + urllib.parse.urlencode(params)
        print("Opening the Spotify login page. If no browser opens, visit:\n" + url, flush=True)
        webbrowser.open(url)
        t0 = time.time()
        while "code" not in result and "error" not in result and time.time() - t0 < timeout:
            srv.handle_request()
        srv.server_close()
        if not result.get("code"):
            raise RuntimeError(f"Spotify login failed: {result.get('error') or 'timeout'}")
        r = requests.post(TOKEN_URL, data={
            "grant_type": "authorization_code", "code": result["code"], "redirect_uri": REDIRECT_URI,
            "client_id": self.client_id, "code_verifier": verifier,
        }, timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"Token exchange failed: {r.status_code} {r.text}")
        self.token = r.json()
        self.token["expires_at"] = time.time() + self.token["expires_in"] - 60
        self._save()

    def access_token(self):
        if not self.token:
            raise RuntimeError("Not logged in to Spotify (run: login)")
        if time.time() >= self.token.get("expires_at", 0):
            r = requests.post(TOKEN_URL, data={
                "grant_type": "refresh_token", "refresh_token": self.token["refresh_token"],
                "client_id": self.client_id,
            }, timeout=15)
            if r.status_code != 200:
                raise RuntimeError(f"Token refresh failed: {r.status_code} {r.text}")
            new = r.json()
            new.setdefault("refresh_token", self.token["refresh_token"])
            new["expires_at"] = time.time() + new["expires_in"] - 60
            self.token = new
            self._save()
        return self.token["access_token"]


class SpotifyClient:
    def __init__(self, auth: SpotifyAuth):
        self.auth = auth
        self.s = requests.Session()
        self._lock = threading.Lock()

    def req(self, method, path, params=None, body=None, ok_empty=True):
        url = path if path.startswith("http") else API + path
        for attempt in range(3):
            headers = {"Authorization": "Bearer " + self.auth.access_token()}
            r = self.s.request(method, url, params=params, json=body, headers=headers, timeout=10)
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                log.warning("rate limited, waiting %.0fs", wait)
                time.sleep(min(wait, 10))
                continue
            if r.status_code == 401 and attempt == 0:
                self.auth.token["expires_at"] = 0
                continue
            if r.status_code >= 400:
                raise SpotifyError(r.status_code, r.text)
            if r.status_code == 204 or not r.content:
                return None
            try:
                return r.json()
            except ValueError:
                return None
        raise SpotifyError(429, "rate limited")

    # ---- reads ----
    def me(self):
        return self.req("GET", "/me")

    def playback(self):
        return self.req("GET", "/me/player", params={"additional_types": "track,episode"})

    def queue(self):
        return self.req("GET", "/me/player/queue")

    def devices(self):
        return (self.req("GET", "/me/player/devices") or {}).get("devices", [])

    def my_playlists(self, limit=50, offset=0):
        return self.req("GET", "/me/playlists", params={"limit": limit, "offset": offset})

    def saved_albums(self, limit=50, offset=0):
        return self.req("GET", "/me/albums", params={"limit": limit, "offset": offset})

    def saved_tracks(self, limit=50, offset=0):
        return self.req("GET", "/me/tracks", params={"limit": limit, "offset": offset})

    def album_tracks(self, album_id, limit=50):
        return self.req("GET", f"/albums/{album_id}/tracks", params={"limit": limit})

    def search(self, q, types, limit=10, offset=0):
        return self.req("GET", "/search", params={"q": q, "type": ",".join(types), "limit": limit, "offset": offset})

    def library_contains(self, uris):
        return self.req("GET", "/me/library/contains", params={"uris": ",".join(uris)})

    # ---- writes ----
    def play(self, context_uri=None, uris=None, offset=None, device_id=None, position_ms=None):
        body = {}
        if context_uri:
            body["context_uri"] = context_uri
        if uris:
            body["uris"] = uris
        if offset is not None:
            body["offset"] = offset
        if position_ms is not None:
            body["position_ms"] = position_ms
        params = {"device_id": device_id} if device_id else None
        return self.req("PUT", "/me/player/play", params=params, body=body or None)

    def pause(self):
        return self.req("PUT", "/me/player/pause")

    def next(self):
        return self.req("POST", "/me/player/next")

    def previous(self):
        return self.req("POST", "/me/player/previous")

    def seek(self, ms):
        return self.req("PUT", "/me/player/seek", params={"position_ms": int(max(0, ms))})

    def volume(self, pct, device_id=None):
        p = {"volume_percent": int(max(0, min(100, pct)))}
        if device_id:
            p["device_id"] = device_id
        return self.req("PUT", "/me/player/volume", params=p)

    def shuffle(self, on):
        return self.req("PUT", "/me/player/shuffle", params={"state": "true" if on else "false"})

    def repeat(self, mode):  # off | context | track
        return self.req("PUT", "/me/player/repeat", params={"state": mode})

    def transfer(self, device_id, play=True):
        return self.req("PUT", "/me/player", body={"device_ids": [device_id], "play": play})

    def add_to_queue(self, uri):
        return self.req("POST", "/me/player/queue", params={"uri": uri})

    def save(self, uris):
        return self.req("PUT", "/me/library", params={"uris": ",".join(uris)})

    def unsave(self, uris):
        return self.req("DELETE", "/me/library", params={"uris": ",".join(uris)})

    def add_to_playlist(self, playlist_id, uris):
        return self.req("POST", f"/playlists/{playlist_id}/items", body={"uris": uris})


def load_config(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save_config(path: Path, cfg: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2))


def default_data_dir() -> Path:
    return Path(os.environ.get("PUSH2SPOTIFY_HOME", Path(__file__).resolve().parent.parent / "data"))

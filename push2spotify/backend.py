"""Music backends behind one interface: the real Spotify Web API, and a fake player
used for tests and for trying the Push side without a Spotify login.

All items are plain dicts:
  track:   {kind:'track', uri, id, name, sub (artists), artist, artist_id, album, album_id,
            image, duration_ms}
  context: {kind:'playlist'|'album'|'artist'|'liked', uri, id, name, sub, image, mine}
  device:  {id, name, type, active, volume, supports_volume}
"""
from __future__ import annotations

import colorsys
import hashlib
import io
import logging
import random
import threading
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw

from .spotify_api import SpotifyClient, SpotifyError

log = logging.getLogger(__name__)


class BackendError(Exception):
    pass


# ---------------------------------------------------------------- images
class ImageCache:
    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.mem: dict = {}
        self.failed: dict = {}
        self.lock = threading.Lock()

    def get(self, url: str | None, size: int):
        """Returns a PIL RGB image or None (never blocks on the network if not cached: see fetch)."""
        if not url:
            return None
        key = (url, size)
        with self.lock:
            if key in self.mem:
                return self.mem[key]
        base = self._load(url)
        if base is None:
            return None
        img = base.resize((size, size), Image.LANCZOS)
        with self.lock:
            self.mem[key] = img
        return img

    def _path(self, url):
        return self.folder / (hashlib.sha1(url.encode()).hexdigest() + ".png")

    def _load(self, url):
        with self.lock:
            if (url, 0) in self.mem:
                return self.mem[(url, 0)]
        if url.startswith("fake:"):
            img = fake_cover(url)
        else:
            p = self._path(url)
            if not p.exists():
                return None
            try:
                img = Image.open(p).convert("RGB")
            except Exception:  # noqa: BLE001
                return None
        with self.lock:
            self.mem[(url, 0)] = img
        return img

    def fetch(self, url: str | None):
        """Download into the disk cache (call from a worker thread)."""
        if not url or url.startswith("fake:"):
            return
        p = self._path(url)
        if p.exists() or self.failed.get(url, 0) > time.time():
            return
        self.failed[url] = time.time() + 300  # don't retry a failing image for 5 minutes
        try:
            r = requests.get(url, timeout=10)
            r.raise_for_status()
            Image.open(io.BytesIO(r.content)).convert("RGB").save(p)
        except Exception as e:  # noqa: BLE001
            log.warning("image fetch failed %s: %s", url, e)

    def has(self, url):
        return bool(url) and (url.startswith("fake:") or self._path(url).exists()
                              or self.failed.get(url, 0) > time.time())


def avg_color(img, boost=True):
    """Representative colour for a pad: the most saturated of the dominant colours."""
    small = img.resize((16, 16)).quantize(colors=5, method=Image.MEDIANCUT).convert("RGB")
    best, best_score = (128, 128, 128), -1
    for count, rgb in small.getcolors(256) or []:
        h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
        score = count * (0.3 + s) * (0.2 + min(l, 1 - l))
        if score > best_score:
            best, best_score = rgb, score
    if boost:
        h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in best))
        l = min(max(l, 0.35), 0.6)
        s = min(1.0, s * 1.3 + 0.1)
        best = tuple(int(c * 255) for c in colorsys.hls_to_rgb(h, l, s))
    return best


def fake_cover(url: str):
    """Procedural cover like the mockup: gradient sky, sun, ground stripes."""
    seed = int(hashlib.md5(url.encode()).hexdigest()[:8], 16)
    rnd = random.Random(seed)
    h = rnd.random()
    top = tuple(int(c * 255) for c in colorsys.hls_to_rgb(h, 0.45, 0.8))
    bot = tuple(int(c * 255) for c in colorsys.hls_to_rgb((h + 0.08) % 1, 0.6, 0.9))
    sun = tuple(int(c * 255) for c in colorsys.hls_to_rgb((h + 0.15) % 1, 0.8, 0.9))
    ground = tuple(int(c * 255) for c in colorsys.hls_to_rgb((h + 0.6) % 1, 0.25, 0.4))
    img = Image.new("RGB", (300, 300))
    d = ImageDraw.Draw(img)
    for y in range(300):
        t = y / 300
        d.line([(0, y), (300, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
    cx, cy, r = rnd.randint(80, 220), rnd.randint(70, 140), rnd.randint(40, 70)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=sun)
    d.rectangle([0, 225, 300, 300], fill=ground)
    d.rectangle([0, 210, 300, 225], fill=tuple(min(255, c + 30) for c in ground))
    return img


# ---------------------------------------------------------------- state
def empty_state():
    return {"track": None, "is_playing": False, "progress_ms": 0, "ts": time.time(), "shuffle": False,
            "repeat": "off", "volume": 50, "device": None, "context_uri": None, "context_name": "",
            "liked": False}


def progress_now(st):
    p = st["progress_ms"]
    if st["is_playing"]:
        p += (time.time() - st["ts"]) * 1000
    d = (st["track"] or {}).get("duration_ms") or 1
    return min(p, d)


# ---------------------------------------------------------------- fake
FAKE_ARTISTS = ["Nova Lines", "Harbor Kids", "Mona Vale", "The Greenery", "Kilo Echo", "Arden Fold",
                "Tess Mirren", "Low Tide Club"]
FAKE_PL = ["Morning Coffee", "Deep Focus", "Late Night Jazz", "Running Mix", "Weekend Vinyl", "Ambient Sleep",
           "Road Trip", "Weekly Discoveries", "Rainy Sundays", "Kitchen Disco", "Synth Drives", "Lo-fi Desk",
           "Old School Hip Hop", "Piano Moods", "Summer 2026", "Workout Burn", "Chill Electronic",
           "Indie Mornings", "Jazz Standards", "Throwbacks", "Ambient Rooms", "Dinner Party", "Focus Flow",
           "Night Bus", "Sunday Brunch", "Guitar Heroes", "Deep House", "Soul Classics", "Bossa Nova Nights",
           "Movie Scores", "Techno Bunker", "Acoustic Covers", "Reggae Roots", "Funk Fridays",
           "Classical Calm", "Dream Pop", "French Touch", "Latin Heat", "Garage Rock", "Downtempo",
           "Disco Fever", "Brit Pop", "Metal Mondays", "Country Roads", "K-Pop Hits", "Afrobeats",
           "Ambient Dub", "Release Radar", "Daily Mix 1", "Daily Mix 2", "Daily Mix 3", "Daily Mix 4"]
FAKE_AL = ["Sunset Tapes", "Blue Hours", "Violet Rooms", "Field Notes", "Red Shift", "Grey Weather",
           "Copper Lines", "Night Ferry", "Paper Moons", "Quiet Static", "Glass Gardens", "Long Way Home"]
WORDS = ["Golden", "Hour", "Avenue", "Paper", "Planes", "Overhead", "Quiet", "Static", "Long", "Way", "to",
         "Lisbon", "Cold", "Brew", "Morning", "Satellite", "Hearts", "Slow", "Tram", "Home", "Window", "Seat",
         "Neon", "Laundromat", "Small", "Hours", "Last", "Ferry", "Blue", "River", "Night", "Drive"]


class FakeBackend:
    """In-memory player that behaves like Spotify, with procedural covers."""

    name = "Demo player"

    def __init__(self):
        rnd = random.Random(7)

        def track(i):
            name = " ".join(rnd.sample(WORDS, rnd.randint(2, 3)))
            a = FAKE_ARTISTS[i % len(FAKE_ARTISTS)]
            al = FAKE_AL[i % len(FAKE_AL)]
            return {"kind": "track", "uri": f"fake:track:{i}", "id": str(i), "name": name, "sub": a, "artist": a,
                    "artist_id": a, "album": al, "album_id": al, "image": f"fake:album:{al}",
                    "duration_ms": rnd.randint(150, 300) * 1000}

        self.tracks = [track(i) for i in range(120)]
        self.tracks[0].update(name="Golden Hour Avenue", artist="Nova Lines", sub="Nova Lines", album="Sunset Tapes",
                              image="fake:album:Sunset Tapes")
        self.playlists = [{"kind": "playlist", "uri": f"fake:playlist:{i}", "id": str(i), "name": n,
                           "sub": f"{rnd.randint(20, 150)} songs", "image": f"fake:pl:{n}", "mine": i % 3 != 2}
                          for i, n in enumerate(FAKE_PL)]
        self.albums = [{"kind": "album", "uri": f"fake:album:{n}", "id": n, "name": n,
                        "sub": FAKE_ARTISTS[i % 8], "image": f"fake:album:{n}"} for i, n in enumerate(FAKE_AL)]
        self.liked_uris = {t["uri"] for t in self.tracks[::3]}
        self.devices = [
            {"id": "pc", "name": "This PC", "type": "Computer", "active": True, "volume": 68, "supports_volume": True},
            {"id": "lr", "name": "Living Room", "type": "Speaker", "active": False, "volume": 40, "supports_volume": True},
            {"id": "ph", "name": "My Phone", "type": "Smartphone", "active": False, "volume": 80, "supports_volume": False},
        ]
        self.order = list(range(len(self.tracks)))
        self.pos = 0
        self.st = empty_state()
        self.st.update(is_playing=True, progress_ms=102000, shuffle=True, repeat="context", volume=68,
                       context_uri=self.playlists[0]["uri"], context_name=self.playlists[0]["name"])
        self._set_track()

    def _set_track(self):
        t = self.tracks[self.order[self.pos % len(self.order)]]
        self.st.update(track=t, liked=t["uri"] in self.liked_uris, device=self.devices[0]["name"])

    def _tick(self):
        st = self.st
        if st["is_playing"]:
            p = progress_now(st)
            if p >= st["track"]["duration_ms"]:
                self.pos += 1
                self._set_track()
                p = 0
            st["progress_ms"], st["ts"] = p, time.time()

    # reads
    def playback(self):
        self._tick()
        return dict(self.st)

    def queue(self):
        return [self.tracks[self.order[(self.pos + i) % len(self.order)]] for i in range(1, 21)]

    def list_devices(self):
        return [dict(d) for d in self.devices]

    def list_playlists(self):
        return self.playlists

    def list_albums(self):
        return self.albums

    def list_liked(self):
        return [t for t in self.tracks if t["uri"] in self.liked_uris][:50]

    def context_tracks(self, ctx):
        n = abs(hash(ctx["uri"])) % 60
        return self.tracks[n:n + 12]

    def context_track_list(self, uri, name="", image=None):
        if ":album:" in uri:
            return [t for t in self.tracks if t["album"] == uri.split(":")[-1]][:12]
        return self.context_tracks({"uri": uri})

    def artist_tracks(self, track):
        return [t for t in self.tracks if t["artist"] == track["artist"]][:10]

    def artist_albums(self, artist):
        out = [dict(a, sub=f"Album · {2010 + i}") for i, a in enumerate(self.albums) if a["sub"] == artist["name"]]
        out += [{"kind": "album", "uri": f"fake:album:{artist['name']} EP {i}", "id": f"{artist['name']} EP {i}",
                 "name": f"{w} EP", "sub": f"Single/EP · {2015 + i}", "image": f"fake:album:{artist['name']}{i}"}
                for i, w in enumerate(["Paper", "Static", "Harbor", "Neon"])]
        return out

    def album_tracks(self, track):
        return [t for t in self.tracks if t["album"] == track["album"]][:12]

    def search(self, q, kind):
        q = q.lower().strip()
        if not q:
            return []
        out = []
        if kind in ("all", "artist"):
            out += [{"kind": "artist", "uri": f"fake:artist:{a}", "id": a, "name": a, "sub": "Artist",
                     "image": f"fake:artist:{a}"} for a in FAKE_ARTISTS if q in a.lower()]
        if kind in ("all", "track"):
            out += [dict(t, sub="Song · " + t["artist"]) for t in self.tracks if q in t["name"].lower() or q in t["artist"].lower()][:10]
        if kind in ("all", "album"):
            out += [dict(a, sub="Album · " + a["sub"]) for a in self.albums if q in a["name"].lower() or q in a["sub"].lower()]
        if kind in ("all", "playlist"):
            out += [dict(p, sub="Playlist") for p in self.playlists if q in p["name"].lower()]
        return out[:20]

    # writes
    def set_playing(self, on):
        self._tick()
        self.st["is_playing"] = on
        self.st["ts"] = time.time()

    def next(self):
        self.pos += 1
        self._set_track()
        self.st.update(progress_ms=0, ts=time.time())

    def previous(self):
        if progress_now(self.st) > 3000:
            self.st.update(progress_ms=0, ts=time.time())
            return
        self.pos = max(0, self.pos - 1)
        self._set_track()
        self.st.update(progress_ms=0, ts=time.time())

    def seek(self, ms):
        self.st.update(progress_ms=max(0, ms), ts=time.time())

    def set_volume(self, v, device_id=None):
        for d in self.devices:
            if (device_id and d["id"] == device_id) or (not device_id and d["active"]):
                d["volume"] = int(v)
        if not device_id or device_id == self._active()["id"]:
            self.st["volume"] = int(v)

    def _active(self):
        return next(d for d in self.devices if d["active"])

    def set_shuffle(self, on):
        self.st["shuffle"] = on

    def set_repeat(self, mode):
        self.st["repeat"] = mode

    def set_liked(self, uri, on):
        (self.liked_uris.add if on else self.liked_uris.discard)(uri)
        if self.st["track"] and self.st["track"]["uri"] == uri:
            self.st["liked"] = on

    def is_liked(self, uri):
        return uri in self.liked_uris

    def liked_cached(self, uri):
        return uri in self.liked_uris

    def play_context(self, ctx, offset_uri=None):
        n = abs(hash(ctx["uri"])) % 60
        self.order = list(range(n, n + 30))
        self.pos = 0
        self.st.update(context_uri=ctx["uri"], context_name=ctx["name"], is_playing=True, progress_ms=0, ts=time.time())
        self._set_track()

    def play_tracks(self, tracks, index=0, name=""):
        ids = [int(t["id"]) for t in tracks if t["uri"].startswith("fake:track")]
        if ids:
            self.order = ids
            self.pos = index
        self.st.update(context_uri=None, context_name=name, is_playing=True, progress_ms=0, ts=time.time())
        self._set_track()

    def enqueue(self, item):
        pass

    def transfer(self, device_id):
        for d in self.devices:
            d["active"] = d["id"] == device_id
        self.st["device"] = self._active()["name"]
        self.st["volume"] = self._active()["volume"]

    def add_to_playlist(self, playlist, track):
        pass

    def skip_to(self, n):
        self.pos += n
        self._set_track()
        self.st.update(progress_ms=0, ts=time.time())

    def account_name(self):
        return "Demo (no Spotify login)"


# ---------------------------------------------------------------- real
def _img(images, prefer=300):
    if not images:
        return None
    images = sorted(images, key=lambda i: abs((i.get("width") or prefer) - prefer))
    return images[0]["url"]


def _track(t):
    if not t:
        return None
    artists = t.get("artists") or []
    album = t.get("album") or {}
    if t.get("type") == "episode":
        show = t.get("show") or {}
        return {"kind": "track", "uri": t["uri"], "id": t["id"], "name": t["name"], "sub": show.get("name", ""),
                "artist": show.get("name", ""), "artist_id": None, "album": show.get("name", ""), "album_id": None,
                "image": _img(t.get("images") or show.get("images")), "duration_ms": t.get("duration_ms") or 1}
    return {"kind": "track", "uri": t["uri"], "id": t.get("id"), "name": t["name"],
            "sub": ", ".join(a["name"] for a in artists), "artist": artists[0]["name"] if artists else "",
            "artist_id": artists[0]["id"] if artists else None, "album": album.get("name", ""),
            "album_id": album.get("id"), "image": _img(album.get("images")), "duration_ms": t.get("duration_ms") or 1}


class SpotifyBackend:
    name = "Spotify"

    def __init__(self, client: SpotifyClient):
        self.c = client
        self._me = None
        self._ctx_names: dict = {}
        self._liked_cache: dict = {}
        self._last_volume = 50
        self._last_device = None

    def _call(self, fn, *a, **k):
        try:
            return fn(*a, **k)
        except SpotifyError as e:
            if e.status == 404 and "NO_ACTIVE_DEVICE" in str(e):
                raise BackendError("No active Spotify device. Start playing in Spotify once.") from e
            if e.status == 403 and "PREMIUM" in str(e).upper():
                raise BackendError("Spotify Premium is needed for playback control.") from e
            if e.status == 403 and "restriction" in str(e).lower():
                raise BackendError("Spotify refused: not allowed on this device right now.") from e
            raise BackendError(f"Spotify error {e.status}") from e
        except BackendError:
            raise
        except Exception as e:  # noqa: BLE001
            raise BackendError(str(e)[:80]) from e

    def me(self):
        if self._me is None:
            self._me = self._call(self.c.me)
        return self._me

    def account_name(self):
        m = self.me() or {}
        return m.get("display_name") or m.get("id") or "Spotify"

    # reads
    def playback(self):
        pb = self._call(self.c.playback)
        st = empty_state()
        if not pb:
            st["volume"] = self._last_volume
            return st
        dev = pb.get("device") or {}
        tr = _track(pb.get("item"))
        st.update(track=tr, is_playing=pb.get("is_playing", False), progress_ms=pb.get("progress_ms") or 0,
                  ts=time.time(), shuffle=pb.get("shuffle_state", False), repeat=pb.get("repeat_state", "off"),
                  volume=dev.get("volume_percent") if dev.get("volume_percent") is not None else self._last_volume,
                  device=dev.get("name"))
        self._last_volume = st["volume"]
        self._last_device = dev.get("id")
        ctx = pb.get("context") or {}
        st["context_uri"] = ctx.get("uri")
        st["context_name"] = self._ctx_names.get(ctx.get("uri"), "")
        if ctx.get("type") == "collection":
            st["context_name"] = "Liked Songs"
        elif ctx.get("uri") and not st["context_name"]:
            st["context_name"] = self._context_name(ctx, tr)
        if tr:
            st["liked"] = self.is_liked(tr["uri"])
        return st

    def _context_name(self, ctx, tr):
        """Name of an album or playlist that is not in your library (looked up once)."""
        uri = ctx["uri"]
        cid = uri.split(":")[-1]
        name = ""
        if ctx.get("type") == "album" and tr and tr.get("album_id") == cid:
            name = tr["album"]
        elif ctx.get("type") in ("album", "playlist"):
            try:
                r = self._call(self.c.req, "GET", f"/{ctx['type']}s/{cid}", {"fields": "name"}) or {}
                name = r.get("name", "")
            except BackendError:
                pass
        self._ctx_names[uri] = name
        return name

    def is_liked(self, uri, refresh=False):
        if uri.startswith("spotify:local"):
            return False
        if refresh or uri not in self._liked_cache:
            try:
                r = self._call(self.c.library_contains, [uri])
                self._liked_cache[uri] = bool(r and r[0])
            except BackendError:
                self._liked_cache[uri] = False
        return self._liked_cache[uri]

    def liked_cached(self, uri):
        return self._liked_cache.get(uri, False)

    def queue(self):
        q = self._call(self.c.queue) or {}
        return [x for x in (_track(t) for t in q.get("queue", [])) if x]

    def list_devices(self):
        return [{"id": d["id"], "name": d["name"], "type": d.get("type", ""), "active": d.get("is_active", False),
                 "volume": d.get("volume_percent") or 0, "supports_volume": d.get("supports_volume", True)}
                for d in self._call(self.c.devices)]

    def list_playlists(self):
        me = (self.me() or {}).get("id")
        out, offset = [], 0
        while offset < 200:
            page = self._call(self.c.my_playlists, 50, offset) or {}
            for p in page.get("items", []):
                if not p:
                    continue
                count = (p.get("items") or p.get("tracks") or {}).get("total")
                out.append({"kind": "playlist", "uri": p["uri"], "id": p["id"], "name": p["name"],
                            "sub": f"{count} songs" if count is not None else (p.get("owner") or {}).get("display_name", ""),
                            "image": _img(p.get("images"), 300),
                            "mine": (p.get("owner") or {}).get("id") == me or p.get("collaborative", False)})
                self._ctx_names[p["uri"]] = p["name"]
            if not page.get("next"):
                break
            offset += 50
        return out

    def list_albums(self):
        out, offset = [], 0
        while offset < 200:
            page = self._call(self.c.saved_albums, 50, offset) or {}
            for it in page.get("items", []):
                a = it.get("album") or {}
                out.append({"kind": "album", "uri": a["uri"], "id": a["id"], "name": a["name"],
                            "sub": ", ".join(x["name"] for x in a.get("artists", [])), "image": _img(a.get("images"))})
                self._ctx_names[a["uri"]] = a["name"]
            if not page.get("next"):
                break
            offset += 50
        return out

    def list_liked(self):
        out, offset = [], 0
        while offset < 200:
            page = self._call(self.c.saved_tracks, 50, offset) or {}
            out += [_track(it.get("track")) for it in page.get("items", [])]
            if not page.get("next"):
                break
            offset += 50
        for t in out:
            if t:
                self._liked_cache[t["uri"]] = True
        return [t for t in out if t]

    def album_tracks(self, track):
        if not track.get("album_id"):
            return []
        page = self._call(self.c.album_tracks, track["album_id"]) or {}
        out = []
        for t in page.get("items", []):
            t = dict(t, album={"name": track["album"], "id": track["album_id"], "images": []})
            x = _track(t)
            x["image"] = track.get("image")
            out.append(x)
        return out

    def artist_tracks(self, track):
        name = track.get("artist") or ""
        r = self._call(self.c.search, f'artist:"{name}"', ["track"], 10) or {}
        return [_track(t) for t in (r.get("tracks") or {}).get("items", []) if t]

    def artist_albums(self, artist):
        """Albums first, then singles and EPs (Spotify files EPs as singles). Newest first in each group."""
        out = []
        for group, label in (("album", "Album"), ("single", "Single/EP")):
            offset = 0
            while offset < 50:  # dev-mode apps get at most 10 per page
                page = self._call(self.c.req, "GET", f"/artists/{artist['id']}/albums",
                                  {"include_groups": group, "limit": 10, "offset": offset}) or {}
                for a in page.get("items", []):
                    year = (a.get("release_date") or "")[:4]
                    out.append({"kind": "album", "uri": a["uri"], "id": a["id"], "name": a["name"],
                                "sub": f"{label} · {year}" if year else label, "image": _img(a.get("images"))})
                    self._ctx_names[a["uri"]] = a["name"]
                if not page.get("next"):
                    break
                offset += 10
        return out

    def context_tracks(self, ctx):
        if ctx["kind"] == "album":
            page = self._call(self.c.album_tracks, ctx["id"]) or {}
            return [dict(_track(dict(t, album={"name": ctx["name"], "id": ctx["id"], "images": []})), image=ctx.get("image"))
                    for t in page.get("items", [])]
        if ctx["kind"] == "playlist":
            page = self._call(self.c.req, "GET", f"/playlists/{ctx['id']}/items", {"limit": 50}) or {}
            return [x for x in (_track(it.get("item") or it.get("track")) for it in page.get("items", [])) if x]
        if ctx["kind"] == "artist":
            return self.artist_tracks({"artist": ctx["name"]})
        return []

    def context_track_list(self, uri, name="", image=None):
        """All songs of an album or playlist, in order, for the Now Playing side panel and pads.
        None when Spotify won't let us read it."""
        cid = uri.split(":")[-1]
        try:
            if ":album:" in uri:
                return self.context_tracks({"kind": "album", "id": cid, "name": name, "image": image})
            out, offset = [], 0
            while offset < 500:
                page = self._call(self.c.req, "GET", f"/playlists/{cid}/items", {"limit": 50, "offset": offset}) or {}
                out += [x for x in (_track(it.get("item") or it.get("track")) for it in page.get("items", [])) if x]
                if not page.get("next"):
                    break
                offset += 50
            return out
        except BackendError:
            return None

    def search(self, q, kind):
        q = q.strip()
        if not q:
            return []
        types = ["artist", "track", "album", "playlist"] if kind == "all" else [kind]
        r = self._call(self.c.search, q, types, 10 if kind != "all" else 5) or {}
        out = []
        for t in types:
            for it in (r.get(t + "s") or {}).get("items", []) or []:
                if not it:
                    continue
                if t == "track":
                    x = _track(it)
                    x["sub"] = "Song · " + x["artist"]
                elif t == "artist":
                    x = {"kind": "artist", "uri": it["uri"], "id": it["id"], "name": it["name"], "sub": "Artist",
                         "image": _img(it.get("images"), 160)}
                elif t == "album":
                    x = {"kind": "album", "uri": it["uri"], "id": it["id"], "name": it["name"],
                         "sub": "Album · " + ", ".join(a["name"] for a in it.get("artists", [])),
                         "image": _img(it.get("images"), 160)}
                else:
                    x = {"kind": "playlist", "uri": it["uri"], "id": it["id"], "name": it["name"], "sub": "Playlist",
                         "image": _img(it.get("images"), 160)}
                self._ctx_names.setdefault(x["uri"], x["name"])
                out.append(x)
        if kind == "all":  # interleave so the first 4 shows a mix, best match first per type
            buckets = [[x for x in out if x["kind"] == k] for k in ("artist", "track", "album", "playlist")]
            out = [b[i] for i in range(10) for b in buckets if i < len(b)]
        return out

    # writes
    def _ensure_device(self):
        if self._last_device:
            return None
        devs = self.list_devices()
        if not devs:
            raise BackendError("No Spotify device found. Open Spotify on this PC.")
        pick = next((d for d in devs if d["type"] == "Computer"), devs[0])
        return pick["id"]

    def set_playing(self, on):
        if on:
            dev = self._ensure_device()
            self._call(self.c.play, device_id=dev)
        else:
            self._call(self.c.pause)

    def next(self):
        self._call(self.c.next)

    def previous(self):
        self._call(self.c.previous)

    def seek(self, ms):
        self._call(self.c.seek, ms)

    def set_volume(self, v, device_id=None):
        self._call(self.c.volume, v, device_id)
        if not device_id:
            self._last_volume = int(v)

    def set_shuffle(self, on):
        self._call(self.c.shuffle, on)

    def set_repeat(self, mode):
        self._call(self.c.repeat, mode)

    def set_liked(self, uri, on):
        self._call(self.c.save if on else self.c.unsave, [uri])
        self._liked_cache[uri] = on

    def play_context(self, ctx, offset_uri=None):
        dev = self._ensure_device()
        if ctx["kind"] == "liked":
            tracks = self.list_liked()
            self._call(self.c.play, uris=[t["uri"] for t in tracks], device_id=dev)
            return
        if ctx["kind"] == "artist":
            tracks = self.artist_tracks({"artist": ctx["name"]})
            self._call(self.c.play, uris=[t["uri"] for t in tracks], device_id=dev)
            return
        self._ctx_names[ctx["uri"]] = ctx["name"]
        self._call(self.c.play, context_uri=ctx["uri"], offset={"uri": offset_uri} if offset_uri else None, device_id=dev)

    def play_tracks(self, tracks, index=0, name=""):
        dev = self._ensure_device()
        self._call(self.c.play, uris=[t["uri"] for t in tracks][:100], offset={"position": index}, device_id=dev)

    def enqueue(self, item):
        if item["kind"] == "track":
            self._call(self.c.add_to_queue, item["uri"])
            return 1
        tracks = self.context_tracks(item)[:20]
        for t in tracks:
            self._call(self.c.add_to_queue, t["uri"])
        return len(tracks)

    def transfer(self, device_id):
        self._call(self.c.transfer, device_id, True)
        self._last_device = device_id

    def add_to_playlist(self, playlist, track):
        self._call(self.c.add_to_playlist, playlist["id"], [track["uri"]])

    def skip_to(self, n):
        for _ in range(n):
            self._call(self.c.next)

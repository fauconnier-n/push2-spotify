"""Spotify mode logic: screens, what every control does, and what every LED shows."""
from __future__ import annotations

import collections
import logging
import threading
import time
import traceback

from . import render
from .backend import BackendError, avg_color, progress_now, empty_state
from .push2 import PAL_FIXED

log = logging.getLogger(__name__)

# palette indices from push2.PAL_FIXED
C_OFF, C_DIM, C_WHITE, C_GREEN, C_RED, C_AMBER = 0, 101, 102, 103, 104, 105
REPEAT_CYCLE = ["off", "context", "track"]
LIST_SCREENS = ("playlists", "albums", "liked", "queue", "list", "addto", "artist")


PANEL_ROWS, PANEL_SIZE = 5, 10  # Now Playing side panel: 2 columns of 5 songs, like Spotify's track list


QUEUE_COLS = 4  # Queue page: the same list style across the whole width, 4 columns of 5
QUEUE_SIZE = QUEUE_COLS * PANEL_ROWS
# pages that show songs as a numbered track list across the whole screen (4 columns of 5)
TRACKLISTS = ("queue", "liked", "list")
# pages whose screen is the 6x8 pad grid: one cell per pad, same order (2 = the screen mirrors the pads)
GRIDS = ("playlists", "albums", "artist", "addto")
GRID_ROWS = 6
UNDO_SECS = 10  # Undo reverts the last like / shuffle / repeat / mute for this long
SONG_WHITE = (110, 110, 110)  # 6: calmer white for song pads


def song_pad_cols(screen):
    """Pad columns that mirror the song columns on screen, one pad column per song column
    (each under the left edge of its column on the screen), rows 0-4 = the 5 songs of that column."""
    if screen in TRACKLISTS:
        return (0, 2, 4, 6)
    return {"nowplaying": (4, 6)}.get(screen)


def panel_last(n):
    """Last scroll position of the side panel (a multiple of a column) for a list of n songs."""
    return max(0, -(-(n - PANEL_SIZE) // PANEL_ROWS) * PANEL_ROWS)


def led_rgb(rgb, gamma=1.6):
    """Screen colours look washed out on LEDs: darken mid tones."""
    return tuple(int(255 * (c / 255) ** gamma) for c in rgb)


class Jobs:
    """One worker thread for Spotify calls. Keyed jobs replace an older pending job with the same key
    (volume and seek send only the latest value)."""

    def __init__(self, on_error):
        self.q = collections.deque()
        self.keyed = {}
        self.cv = threading.Condition()
        self.on_error = on_error
        threading.Thread(target=self._run, name="spotify-jobs", daemon=True).start()

    def add(self, fn, key=None):
        with self.cv:
            if key is not None:
                if key not in self.keyed:
                    self.q.append(key)
                self.keyed[key] = fn
            else:
                self.q.append(fn)
            self.cv.notify()

    def _run(self):
        while True:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                item = self.q.popleft()
                fn = self.keyed.pop(item) if not callable(item) else item
            try:
                fn()
            except BackendError as e:
                self.on_error(str(e))
            except Exception as e:  # noqa: BLE001
                log.error("job failed: %s\n%s", e, traceback.format_exc())
                self.on_error("Something went wrong (see log)")


class App:
    TABS = [("nowplaying", "Now Playing"), ("queue", "Queue"), ("playlists", "Playlists"), ("albums", "Albums"),
            ("liked", "Liked"), ("search", "Search"), ("devices", "Devices"), ("", "")]
    FILTERS = [("all", "All types"), ("artist", "Artists"), ("track", "Songs"), ("album", "Albums"),
               ("playlist", "Playlists")]

    def __init__(self, backend, images, cfg, save_cfg):
        self.b = backend
        self.images = images
        self.cfg = cfg
        cfg.setdefault("pad_brightness", 100)
        cfg.setdefault("display_brightness", 200)
        cfg.setdefault("pins", [None] * 8)
        self.save_cfg = save_cfg
        self.push = None
        self.active = False
        self.account = backend.name

        self.state = empty_state()
        self.queue_items, self.playlists, self.albums, self.liked, self.devices = [], [], [], [], []
        self.list_items, self.list_title, self.list_ctx = [], "", None
        self.artist, self.artist_items = None, []
        self.history = []  # previous screens, for Undo = back
        self.screen = "nowplaying"
        self.offsets = collections.defaultdict(int)
        self.sel = collections.defaultdict(int)
        self.pad_set, self.pad_mode, self.pad_row = "playlists", "library", 0
        self.shift = self.select_held = self._select_used = False
        self.muted, self.unmute_volume = False, 50
        self.query, self.search_filter, self.search_results = "", 0, []
        self.search_offset, self.search_busy, self._search_due = 0, False, None
        self.message = None
        self.toast = None
        self.banner = None       # (kind, text): an error that stays until it is fixed (10)
        self.undo_action = None  # (label, fn, time) for Undo on actions (12)
        self.help = False        # Setup held: help map of the current page (11)
        self._setup_down = None
        self.request_release = False
        self.colors = {}
        self._acc = collections.defaultdict(float)
        self._hold_poll_until = 0
        self._last_track_uri = None
        self._ctx_tracks = {}  # album/playlist uri -> its songs in order (None if Spotify won't let us read it)
        self.np_browse = None  # album opened with Go to album, shown in the Now Playing side panel
        self.np_stack = []     # what the side panel showed before each Go to album (None = what is playing)
        self.np_off = None     # side panel scroll position, None = follow the playing song
        self._last_render = 0
        self._last_queue = 0
        self._last_devices = 0
        self._wanted_images = set()
        self._img_cv = threading.Condition()

        self.jobs = Jobs(self._job_error)
        threading.Thread(target=self._poll_loop, name="spotify-poll", daemon=True).start()
        threading.Thread(target=self._image_loop, name="images", daemon=True).start()

    # ------------------------------------------------------------ lifecycle
    def attach(self, push):
        """Called when we own the Push."""
        self.push = push
        self.active = True
        self.request_release = False
        self._hold_poll_until = 0
        push.set_led_brightness(self.cfg["pad_brightness"])
        push.set_display_brightness(self.cfg["display_brightness"])
        self.jobs.add(self._load_library)

    def detach(self):
        self.active = False
        self.push = None

    def _job_error(self, text):
        if "No active Spotify device" in text:
            self.banner = ("device", "No Spotify device. Open Spotify on this PC or your phone, then press Play.")
        else:
            self.show_toast(text)

    def show_toast(self, text, secs=3.0):
        log.info("toast: %s", text)
        self.toast = (text, time.time() + secs)

    # ------------------------------------------------------------ background
    def _load_library(self):
        try:
            self.account = self.b.account_name()
        except BackendError:
            pass
        self.playlists = self.b.list_playlists()
        self.albums = self.b.list_albums()
        for it in self.playlists + self.albums:
            self.want_image(it.get("image"))

    def _poll_loop(self):
        while True:
            time.sleep(1.0)
            if not self.active:
                continue
            try:
                if time.time() >= self._hold_poll_until:
                    st = self.b.playback()
                    if self.banner and (self.banner[0] == "network" or (self.banner[0] == "device" and st.get("device"))):
                        self.banner = None
                    if time.time() >= self._hold_poll_until:
                        if self.muted and st["volume"]:
                            self.muted = False  # volume changed elsewhere
                        self.state = st
                t = self.state.get("track")
                uri = t and t["uri"]
                now = time.time()
                if uri != self._last_track_uri or now - self._last_queue > 8:
                    if uri != self._last_track_uri:
                        self.np_off = None  # side panel follows the new song
                    self._last_track_uri = uri
                    self._last_queue = now
                    self.queue_items = self.b.queue()
                    ctx = self.state.get("context_uri") or ""
                    if (":playlist:" in ctx or ":album:" in ctx) and ctx not in self._ctx_tracks:
                        self._ctx_tracks[ctx] = self.b.context_track_list(
                            ctx, self.state.get("context_name", ""), t and t.get("image"))
                    if t:
                        self.want_image(t.get("image"))
                if self.screen == "devices" and now - self._last_devices > 3:
                    self._last_devices = now
                    self.devices = self.b.list_devices()
            except BackendError as e:
                log.warning("poll: %s", e)
            except Exception as e:  # noqa: BLE001
                if type(e).__module__.startswith(("requests", "urllib3")):
                    log.warning("poll: %s", e)
                    self.banner = ("network", "Can't reach Spotify. Check the internet connection; this goes away by itself.")
                else:
                    log.exception("poll failed")

    def want_image(self, url):
        if url and not self.images.has(url):
            with self._img_cv:
                if url not in self._wanted_images:
                    self._wanted_images.add(url)
                    self._img_cv.notify()

    def _image_loop(self):
        while True:
            with self._img_cv:
                while not self._wanted_images:
                    self._img_cv.wait()
                url = self._wanted_images.pop()
            self.images.fetch(url)

    def act(self, fn, hold=1.5, key=None):
        """Run a Spotify call in the background; ignore polls for a moment so the optimistic state stays."""
        self._hold_poll_until = time.time() + hold
        self.jobs.add(fn, key)

    # ------------------------------------------------------------ helpers
    def pad_items(self):
        """Items on the pad grid of the current page (Playlists, Albums, Artist, Add to playlist)."""
        return self.list_items_for(self.screen) if self.screen in GRIDS else []

    def grid_index(self, r, c):
        return self.offsets[self.screen] + r * 8 + c

    def item_color(self, it):
        uri = it["uri"]
        if uri in self.colors:
            return self.colors[uri]
        img = self.images.get(it.get("image"), 64) if it.get("image") else None
        if img is None:
            if it.get("image"):
                self.want_image(it["image"])
            return (50, 50, 50)
        c = avg_color(img)
        self.colors[uri] = c
        return c

    def list_items_for(self, scr):
        if scr == "playlists":
            return self.playlists
        if scr == "albums":
            return self.albums
        if scr == "liked":
            return self.liked
        if scr == "queue":
            t = self.state.get("track")
            return ([t] if t else []) + self.queue_items
        if scr == "list":
            return self.list_items
        if scr == "artist":
            return self.artist_items
        if scr == "addto":
            return [p for p in self.playlists if p.get("mine")]
        return []

    def list_view(self):
        items = self.list_items_for(self.screen)
        return items, self.offsets[self.screen], self.sel[self.screen]

    def panel(self):
        """What the Now Playing side panel (and the pads under it) show.
        Returns dict(title, tracks, start, ctx, cur): the album opened with Go to album, else the
        album or playlist that is playing (all its songs, starting after the current one), else the queue."""
        st = self.state
        t = st.get("track")
        uri = t and t["uri"]
        ctx = self.np_browse
        if ctx is None and st.get("context_uri") and (":album:" in st["context_uri"] or ":playlist:" in st["context_uri"]):
            cu = st["context_uri"]
            ctx = {"kind": "album" if ":album:" in cu else "playlist", "uri": cu, "id": cu.split(":")[-1],
                   "name": st.get("context_name") or ("Album" if ":album:" in cu else "Playlist")}
        tracks = self._ctx_tracks.get(ctx["uri"]) if ctx else None
        if ctx and tracks:
            cur = next((i for i, x in enumerate(tracks) if x["uri"] == uri), -1)
            start = self.np_off if self.np_off is not None else (max(0, cur) // PANEL_ROWS) * PANEL_ROWS
            start = min(start, panel_last(len(tracks)))
            return {"title": ctx["name"], "tracks": tracks, "start": start, "ctx": ctx, "cur": cur}
        q = self.queue_items
        if ctx and ctx["kind"] == "album" and not self.np_browse:
            q = [x for x in q if x.get("album_id") == ctx["id"]]
        if ctx and self.np_browse:
            q = []  # still loading
        return {"title": ctx["name"] if ctx else "Up next", "tracks": q, "start": self.np_off or 0,
                "ctx": None, "cur": -1, "loading": bool(ctx)}

    def song_view(self):
        """(songs, first shown, playing index) for the screen whose pads are song pads."""
        scr = self.screen
        if scr == "queue":
            return self.list_items_for("queue"), self.offsets["queue"], 0 if self.state.get("track") else -1
        if scr in TRACKLISTS:
            items = self.list_items_for(scr)
            t = self.state.get("track")
            cur = next((i for i, x in enumerate(items) if t and x["uri"] == t["uri"]), -1)
            return items, self.offsets[scr], cur
        pn = self.panel()
        return pn["tracks"], pn["start"], pn["cur"]

    def song_at_pad(self, r, c):
        cols = song_pad_cols(self.screen)
        if not cols or c not in cols or r >= PANEL_ROWS:
            return None
        _, start, _ = self.song_view()
        return start + cols.index(c) * PANEL_ROWS + r

    def scroll_panel(self, n):
        p = self.panel()
        last = panel_last(len(p["tracks"]))
        self.np_off = max(0, min(last, p["start"] + n))

    def browse_album(self):
        """Go to album: show the album of the playing song in the side panel, stay on Now Playing."""
        t = self.state.get("track")
        if not t or not t.get("album_id"):
            return
        prefix = "fake:album:" if t["uri"].startswith("fake:") else "spotify:album:"
        ctx = {"kind": "album", "uri": prefix + t["album_id"], "id": t["album_id"], "name": t["album"],
               "image": t.get("image")}
        if (self.np_browse or {"uri": self.state.get("context_uri")})["uri"] == ctx["uri"]:
            self.show_toast("Already showing this album")
            return
        self.np_stack.append(self.panel()["ctx"])  # the album/playlist shown now (None = the queue)
        self.np_browse, self.np_off = ctx, None
        if ctx["uri"] not in self._ctx_tracks:
            def job():
                self._ctx_tracks[ctx["uri"]] = self.b.context_track_list(ctx["uri"], ctx["name"], ctx["image"])
            self.jobs.add(job)

    def panel_back(self):
        """Back / Undo on Now Playing: the side panel shows again what it showed before Go to album."""
        prev = self.np_stack.pop() if self.np_stack else None
        self.np_browse = None if prev and prev["uri"] == self.state.get("context_uri") else prev
        self.np_off = None

    def reset_panel(self):
        """Something new was started from another page: the side panel follows it again."""
        self.np_browse, self.np_stack, self.np_off = None, [], None

    def play_from_panel(self, k):
        """Play song k of the side panel's list."""
        p = self.panel()
        if k >= len(p["tracks"]):
            return
        it = p["tracks"][k]
        if self.select_held:
            return self.enqueue(it)
        if p["ctx"]:
            ctx = p["ctx"]
            self.act(lambda: self.b.play_context(ctx, offset_uri=it["uri"]))
            self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True,
                              context_name=ctx["name"], context_uri=ctx["uri"])
            self.np_off = None
        else:
            j = next((i for i, x in enumerate(self.queue_items) if x is it), None)
            if j is None:
                return
            self.act(lambda: self.b.skip_to(j + 1))
            self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True)
            self.queue_items = self.queue_items[j + 1:]
            self.np_off = None

    def song_tag(self, k):
        if self.screen == "queue":
            if k == 0:
                return ("PLAYING" if self.state["is_playing"] else "PAUSED"), render.GREEN
            return f"NEXT {k}", render.GREY
        return f"#{k + 1}", render.GREY

    def empty_text(self):
        return {"liked": "Loading Liked Songs…", "queue": "The queue is empty", "addto": "No playlists of yours",
                "list": "Loading…"}.get(self.screen, "Loading your library…")

    def top_labels(self):
        st, scr = self.state, self.screen
        if scr == "nowplaying":
            rep = {"off": ("Repeat off", "dim"), "context": ("Repeat all", "green"), "track": ("Repeat one", "green")}
            return [("Liked", "red") if st["liked"] else ("Like", None),
                    ("Shuffle on", "green") if st["shuffle"] else ("Shuffle off", None),
                    rep.get(st["repeat"], ("Repeat off", None)), ("Add to…", None), ("Go to album", None),
                    ("Go to artist", None), ("Muted", "amber") if self.muted else ("Mute", None), ("", None)]
        if scr == "search":
            if self.search_wide():
                res = self.search_results[self.search_offset:self.search_offset + 8]
                out = [(("Open" if r["kind"] == "artist" else "Play"), None) for r in res]
                return out + [("", None)] * (8 - len(out))
            rec = self.cfg.get("recent", [])[:4]
            f = self.FILTERS[self.search_filter][1]
            return ([(f, "on" if self.search_filter else None, "filter"), ("Clear", None), ("", None), ("", None)]
                    + [(q, None, "search") for q in rec] + [("", None)] * (4 - len(rec)))
        if scr == "devices":
            out = []
            for i in range(4):
                dv = self.devices[i] if i < len(self.devices) else None
                out += [(("Playing here", "on") if dv["active"] else ("Play here", None)) if dv else ("", None),
                        ("", None)]
            return out
        return [("", None)] * 8  # grids and song pages: the pads do the work, no repeated labels

    # ------------------------------------------------------------ main step
    def step(self):
        """Called ~30x per second by the runner while we own the Push."""
        push = self.push
        while push and not push.events.empty():
            ev = push.events.get()
            try:
                self.handle(ev)
            except Exception:  # noqa: BLE001
                log.exception("handling %s", ev)
        if self._setup_down and not self.help and time.time() - self._setup_down > 0.45:
            self.help = True
        if self._search_due and time.time() >= self._search_due:
            self._search_due = None
            self._run_search()
        now = time.time()
        if push and now - self._last_render > 0.08:
            self._last_render = now
            push.show(render.render(self))
            self.update_leds()

    # ------------------------------------------------------------ input
    def handle(self, ev):
        kind = ev[0]
        if kind == "button":
            self.on_button(ev[1], ev[2])
        elif kind == "pad":
            if ev[3] > 0:
                self.on_pad(ev[1], ev[2])
        elif kind == "encoder":
            self.on_encoder(ev[1], ev[2])
        elif kind == "touch":
            if ev[2]:
                self.on_touch(ev[1])
        elif kind == "strip":
            self.set_volume(round(ev[1] * 100))

    def page_title(self):
        """Shown in the 8th slot under the screen for pages that are not tabs."""
        if self.screen == "nowplaying" and self.np_stack:
            return "Back"  # Go to album was used: back to what the side panel showed before
        return {"artist": (self.artist or {}).get("name", "Artist"), "list": self.list_title,
                "addto": "Add to playlist", "setup": "Setup"}.get(self.screen, "")

    def can_undo_action(self):
        return bool(self.undo_action) and time.time() - self.undo_action[2] < UNDO_SECS

    def remember_undo(self, label, fn):
        self.undo_action = (label, fn, time.time())

    def can_back(self):
        return bool(self.history) or (self.screen == "nowplaying" and bool(self.np_stack))

    def _snapshot(self):
        s = self.screen
        return (s, self.list_items, self.list_title, self.list_ctx, self.artist, self.artist_items,
                self.offsets[s], self.sel[s])

    def back(self):
        if not self.history:
            return
        (s, self.list_items, self.list_title, self.list_ctx, self.artist, self.artist_items,
         off, sel) = self.history.pop()
        self.screen = s
        self.offsets[s], self.sel[s] = off, sel

    def go(self, scr, remember=True):
        if remember and scr != self.screen:
            self.history = (self.history + [self._snapshot()])[-20:]
        self.screen = scr
        if scr == "liked" and not self.liked:
            self.jobs.add(self._load_liked)
        if scr == "devices":
            self._last_devices = 0
            self.jobs.add(self._load_devices)
        if scr == "queue":
            self.offsets["queue"] = self.sel["queue"] = 0

    def go_tab(self, scr):
        """A tab: top level, so there is nothing to go back to afterwards."""
        self.go(scr, remember=False)
        self.history = []

    def _load_liked(self):
        self.liked = self.b.list_liked()

    def _load_devices(self):
        self.devices = self.b.list_devices()

    def on_button(self, name, pressed):
        if name == "shift":
            self.shift = pressed
            return
        if name == "select":  # hold Select + tap a pad = add it to the queue
            self.select_held = pressed
            return
        if name == "setup":  # short press = Setup page, hold = help map of this page (11)
            if pressed:
                self._setup_down = time.time()
            else:
                if self.help:
                    self.help = False
                elif self.screen == "setup":
                    self.back() if self.history else self.go_tab("nowplaying")
                else:
                    self.go("setup")
                self._setup_down = None
            return
        if not pressed:
            return
        st = self.state
        if name == "play":
            if self.shift:
                self.seek_to(0)
            else:
                self.toggle_play()
        elif name == "record":
            self.toggle_like()
        elif name == "accent":
            self.toggle_shuffle()
        elif name == "repeat":
            self.cycle_repeat()
        elif name == "mute":
            self.toggle_mute()
        elif name == "aleft":
            self.seek_by(-10000) if self.shift else self.prev()
        elif name == "aright":
            self.seek_by(10000) if self.shift else self.next()
        elif name in ("aup", "adown") and self.screen == "nowplaying":
            self.scroll_panel(-PANEL_SIZE if name == "aup" else PANEL_SIZE)
        elif name in ("aup", "adown"):
            self.scroll(-1 if name == "aup" else 1)
        elif name == "layout":
            self.pad_mode = "library" if self.pad_mode == "cover" else "cover"
        elif name == "note":
            self.pad_mode = "library"
            self.go_tab("playlists")
        elif name == "session":
            self.pad_mode = "library"
            self.go_tab("albums")
        elif name in ("octup", "octdown", "pagel", "pager") and song_pad_cols(self.screen):
            cols = {"octup": -1, "octdown": 1, "pagel": -4, "pager": 4}[name]
            if self.screen in TRACKLISTS:
                self.scroll(cols)
            else:
                self.scroll_panel(max(-2, min(2, cols)) * PANEL_ROWS)
        elif name in ("octup", "octdown", "pagel", "pager") and self.screen in GRIDS:
            self.scroll({"octup": -1, "octdown": 1, "pagel": -GRID_ROWS, "pager": GRID_ROWS}[name])
        elif name == "delete":
            if self.screen == "search":
                self.set_query(self.query[:-1])
        elif name == "addtrack":
            if st["track"]:
                self.go("addto")
        elif name in ("clip", "browse", "mix", "device"):
            self.go_tab({"clip": "nowplaying", "browse": "playlists", "mix": "queue", "device": "devices"}[name])
        elif name == "user":
            self.request_release = True
        elif name == "undo" and self.can_undo_action():
            label, fn, _ = self.undo_action
            self.undo_action = None
            fn()
            self.show_toast("Undone: " + label)
        elif name in ("undo", "low7") and self.screen == "nowplaying" and self.np_stack:
            self.panel_back()
        elif name == "undo" or (name == "low7" and self.history):
            self.back()
        elif name.startswith("low"):
            k = self.TABS[int(name[3:])][0]
            if k:
                self.go_tab(k)
        elif name.startswith("up"):
            self.on_upper(int(name[2:]))
        elif name[:2] == "sc" and name[2:].isdigit():  # not "scale"
            self.on_scene(int(name[2:]))

    def on_upper(self, i):
        scr, st = self.screen, self.state
        if scr == "nowplaying":
            t = st["track"]
            if i == 0:
                self.toggle_like()
            elif i == 1:
                self.toggle_shuffle()
            elif i == 2:
                self.cycle_repeat()
            elif i == 3 and t:
                self.go("addto")
            elif i == 4 and t:
                self.browse_album()
            elif i == 5 and t:
                self.open_list(t, album=False)
            elif i == 6:
                self.toggle_mute()
            return
        if scr == "search":
            if self.search_wide():
                k = self.search_offset + i
                if k < len(self.search_results):
                    self.remember_search()
                    self.activate(self.search_results[k])
                return
            if i == 0:
                self.search_filter = (self.search_filter + 1) % len(self.FILTERS)
                self._search_due = time.time()
            elif i == 1:
                self.set_query("")
            elif i >= 4:
                rec = self.cfg.get("recent", [])
                if i - 4 < len(rec):
                    self.set_query(rec[i - 4])
                    self._search_due = time.time()
            return
        if scr == "devices":
            k = i // 2
            if i % 2 == 0 and k < len(self.devices):
                dv = self.devices[k]
                for d in self.devices:
                    d["active"] = d is dv
                self.act(lambda: self.b.transfer(dv["id"]))
                self.show_toast(f"Playing on {dv['name']}")
            return
        if scr in LIST_SCREENS and scr not in TRACKLISTS:
            items, off, _ = self.list_view()
            k = off + i
            if k < len(items):
                self.sel[scr] = k
                self.activate_list_item(k)

    def activate_list_item(self, k):
        scr = self.screen
        items = self.list_items_for(scr)
        it = items[k]
        if self.select_held and scr != "addto":
            return self.enqueue(it)
        if scr == "addto":
            t = self.state["track"]
            if t:
                self.act(lambda: self.b.add_to_playlist(it, t), hold=0)
                self.show_toast(f"Added to {it['name']}")
            self.back() if self.history else self.go_tab("nowplaying")
        elif scr in ("playlists", "albums"):
            self.play_context(it)
        elif scr == "artist":
            if it["kind"] == "artist_songs":
                self.open_tracks(self.artist["name"], lambda: self.b.artist_tracks({"artist": self.artist["name"]}))
            elif self.shift:
                self.play_context(it)
            else:
                self.open_tracks(it["name"], lambda: self.b.context_tracks(it), ctx=it)
        elif scr == "list" and self.list_ctx:
            self.reset_panel()
            ctx = self.list_ctx
            self.act(lambda: self.b.play_context(ctx, offset_uri=it["uri"]))
            self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True,
                              context_name=ctx["name"], context_uri=ctx["uri"])
        elif scr == "queue":
            if k > 0:
                self.act(lambda: self.b.skip_to(k))
                self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True)
                self.queue_items = self.queue_items[k:]
        elif scr in ("liked", "list"):
            name = "Liked Songs" if scr == "liked" else self.list_title
            self.reset_panel()
            self.act(lambda: self.b.play_tracks(items, k, name))
            self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True,
                              context_name=name, context_uri=None)

    def activate(self, it):
        """Search result or pinned item."""
        if self.select_held:
            self._select_used = True
            return self.enqueue(it)
        if it["kind"] == "artist":
            self.open_artist(it)
        elif it["kind"] == "track":
            self.reset_panel()
            self.act(lambda: self.b.play_tracks([it], 0, it["name"]))
            self.state = dict(self.state, track=it, progress_ms=0, ts=time.time(), is_playing=True,
                              context_uri=None, context_name="")
            self.go("nowplaying")
        else:
            self.play_context(it)

    def open_list(self, t, album):
        """Go to album / go to artist from the song that is playing."""
        if not album:
            return self.open_artist({"kind": "artist", "id": t.get("artist_id"), "name": t["artist"]})
        ctx = None
        if t.get("album_id"):
            prefix = "fake:album:" if t["uri"].startswith("fake:") else "spotify:album:"
            ctx = {"kind": "album", "uri": prefix + t["album_id"], "id": t["album_id"], "name": t["album"],
                   "image": t.get("image")}
        self.open_tracks(t["album"], lambda: self.b.album_tracks(t), ctx=ctx)

    def open_tracks(self, title, loader, ctx=None):
        """A page of songs. With ctx (an album), playing a song plays the album from that song."""
        self.go("list")
        self.list_items, self.list_title, self.list_ctx = [], title, ctx
        self.offsets["list"] = self.sel["list"] = 0

        def job():
            items = loader()
            if self.list_title == title:
                self.list_items = items
        self.jobs.add(job)

    def open_artist(self, artist):
        """Artist page: a Songs tile, then albums, then singles and EPs."""
        self.go("artist")
        self.artist = artist
        songs = {"kind": "artist_songs", "uri": "songs:" + artist["name"], "name": "Songs",
                 "sub": artist["name"], "image": artist.get("image")}
        self.artist_items = [songs]
        self.offsets["artist"] = self.sel["artist"] = 0

        def job():
            a = artist
            if not a.get("id"):
                return
            items = self.b.artist_albums(a)
            if self.artist is a:
                self.artist_items = [songs] + items
                for x in items:
                    self.want_image(x.get("image"))
        self.jobs.add(job)

    def play_context(self, it):
        self.reset_panel()
        self.act(lambda: self.b.play_context(it))
        self.state = dict(self.state, context_uri=it["uri"], context_name=it["name"], is_playing=True)
        self.go("nowplaying")

    def enqueue(self, it):
        def job():
            n = self.b.enqueue(it)
            self.show_toast(f"Added {n} songs to the queue" if (n or 0) > 1 else "Added to the queue")
            self._last_queue = 0
        self.jobs.add(job)

    def play_selection(self):
        scr = self.screen
        if scr in LIST_SCREENS:
            items = self.list_items_for(scr)
            if self.sel[scr] < len(items):
                self.activate_list_item(self.sel[scr])
        elif scr == "search" and self.search_results:
            self.activate(self.search_results[min(self.search_offset, len(self.search_results) - 1)])

    def queue_selection(self):
        scr = self.screen
        if scr in LIST_SCREENS and scr not in ("queue", "addto"):
            items = self.list_items_for(scr)
            if self.sel[scr] < len(items):
                self.enqueue(items[self.sel[scr]])
        elif scr == "search" and self.search_results:
            self.enqueue(self.search_results[min(self.search_offset, len(self.search_results) - 1)])

    def on_scene(self, i):
        pins = self.cfg["pins"]
        if self.shift:
            st = self.state
            pin = None
            if st.get("context_uri"):
                pin = next((x for x in self.playlists + self.albums if x["uri"] == st["context_uri"]), None)
                if pin is None:
                    pin = {"kind": "playlist" if ":playlist:" in st["context_uri"] else "album",
                           "uri": st["context_uri"], "id": st["context_uri"].split(":")[-1],
                           "name": st.get("context_name") or "Pinned", "image": (st["track"] or {}).get("image")}
            elif st["track"]:
                pin = st["track"]
            if pin:
                pins[i] = {k: pin.get(k) for k in ("kind", "uri", "id", "name", "image", "sub")}
                self.save_cfg()
                self.show_toast(f"Pinned {pin['name']} to scene {i + 1}")
            return
        pin = pins[i]
        if pin:
            self.activate(pin) if pin["kind"] == "track" else self.play_context(pin)
        else:
            self.show_toast("Shift + this button pins what is playing")

    def on_pad(self, r, c):
        if self.pad_mode == "cover":
            self.pad_mode = "library"
            return
        if r < 6 and self.screen == "search":
            k = render.KEY_LABELS[r * 8 + c]
            if r < 5:
                self.set_query(self.query + k)
            elif k == "Space":
                self.set_query(self.query + " ")
            elif k == "Erase":
                self.set_query(self.query[:-1])
            elif k == "Clear":
                self.set_query("")
            else:
                self.search_filter = c - 3
                self._search_due = time.time()
            return
        if song_pad_cols(self.screen):
            if r < 6:
                k = self.song_at_pad(r, c)
                if k is not None:
                    if self.screen in TRACKLISTS:
                        if k < len(self.list_items_for(self.screen)):
                            self.sel[self.screen] = k
                            self.activate_list_item(k)
                    else:
                        self.play_from_panel(k)
                return
        if r < 6:
            if self.screen in GRIDS:
                k = self.grid_index(r, c)
                if k < len(self.pad_items()):
                    self.activate_list_item(k)
            return
        if r == 6:
            t = self.state["track"]
            if t:
                self.seek_to(t["duration_ms"] * c / 8)
            return
        [self.prev, self.toggle_play, self.next, self.toggle_shuffle, self.cycle_repeat, self.toggle_like,
         lambda: self.set_volume(self.state["volume"] - 5), lambda: self.set_volume(self.state["volume"] + 5)][c]()

    def _ticks(self, key, delta, per_step):
        self._acc[key] += delta
        steps = int(self._acc[key] / per_step)
        self._acc[key] -= steps * per_step
        return steps

    def on_encoder(self, name, delta):
        scr = self.screen
        if name == "master":
            return self.set_volume(self.state["volume"] + delta)
        if name == "swing":
            return self.seek_by(delta * 500)
        if scr == "nowplaying":
            if name == "e0":
                self.seek_by(delta * 2000)
            elif name == "e1":
                n = self._ticks("skip", delta, 6)
                for _ in range(abs(n)):
                    self.next() if n > 0 else self.prev()
            elif name == "e7":
                self.set_volume(self.state["volume"] + delta)
            elif name in ("e4", "e5", "e6"):
                n = self._ticks("panel", delta, 4)
                if n:
                    self.scroll_panel(n * PANEL_ROWS)
            return
        if scr == "devices":
            if name in ("e0", "e2", "e4", "e6"):
                k = int(name[1]) // 2
                if k < len(self.devices) and self.devices[k].get("supports_volume", True):
                    dv = self.devices[k]
                    dv["volume"] = max(0, min(100, dv["volume"] + delta))
                    if dv["active"]:
                        self.state = dict(self.state, volume=dv["volume"])
                    v, did = dv["volume"], dv["id"]
                    self.act(lambda: self.b.set_volume(v, did), key=("devvol", did))
            return
        if scr == "setup":
            if name == "e0":
                self.cfg["pad_brightness"] = max(5, min(127, self.cfg["pad_brightness"] + delta))
                self.push and self.push.set_led_brightness(self.cfg["pad_brightness"])
                self.save_cfg()
            elif name == "e1":
                self.cfg["display_brightness"] = max(10, min(255, self.cfg["display_brightness"] + delta * 2))
                self.push and self.push.set_display_brightness(self.cfg["display_brightness"])
                self.save_cfg()
            return
        if scr == "search":
            n = self._ticks("scroll", delta, 4)
            if n:
                last = max(0, len(self.search_results) - (8 if self.search_wide() else 4))
                self.search_offset = max(0, min(last, self.search_offset + n))
            return
        if scr in TRACKLISTS and name != "tempo":
            n = self._ticks("scroll", delta, 4)
            if n:
                self.scroll(n)
            return
        if scr in GRIDS:
            n = self._ticks("scroll", delta, 4)
            if n:
                self.scroll(n)

    def on_touch(self, name):
        pass  # touching an encoder no longer selects: pads are the one way to choose (5)

    def scroll(self, n):
        scr = self.screen
        if scr in TRACKLISTS:
            items = self.list_items_for(scr)
            last = max(0, -(-(len(items) - QUEUE_SIZE) // PANEL_ROWS) * PANEL_ROWS)
            self.offsets[scr] = max(0, min(last, self.offsets[scr] + n * PANEL_ROWS))
            off = self.offsets[scr]
            self.sel[scr] = max(off, min(off + QUEUE_SIZE - 1, self.sel[scr]))
            return
        if scr in GRIDS:  # n rows of 8
            items = self.list_items_for(scr)
            rows = (len(items) + 7) // 8
            self.offsets[scr] = max(0, min(max(0, rows - GRID_ROWS), self.offsets[scr] // 8 + n)) * 8

    def move_sel(self, n):
        scr = self.screen
        if scr == "search":
            last = max(0, len(self.search_results) - 4)
            self.search_offset = max(0, min(last, self.search_offset + n))
            return
        if scr not in LIST_SCREENS:
            return
        items = self.list_items_for(scr)
        if not items:
            return
        s = max(0, min(len(items) - 1, self.sel[scr] + n))
        self.sel[scr] = s
        if scr in TRACKLISTS:
            off = self.offsets[scr]
            if s < off:
                self.offsets[scr] = (s // PANEL_ROWS) * PANEL_ROWS
            elif s >= off + QUEUE_SIZE:
                self.offsets[scr] = (s // PANEL_ROWS + 1) * PANEL_ROWS - QUEUE_SIZE
            return
        if s < self.offsets[scr]:
            self.offsets[scr] = s
        elif s > self.offsets[scr] + 7:
            self.offsets[scr] = s - 7

    # ------------------------------------------------------------ actions
    def toggle_play(self):
        on = not self.state["is_playing"]
        st = dict(self.state)
        st["progress_ms"], st["ts"], st["is_playing"] = progress_now(self.state), time.time(), on
        self.state = st
        self.act(lambda: self.b.set_playing(on))

    def next(self):
        if self.queue_items:
            nxt = self.queue_items[0]
            self.state = dict(self.state, track=nxt, progress_ms=0, ts=time.time(),
                              liked=self.b.liked_cached(nxt["uri"]))
            self.queue_items = self.queue_items[1:]
        self.act(self.b.next)

    def prev(self):
        self.state = dict(self.state, progress_ms=0, ts=time.time())
        self.act(self.b.previous)

    def seek_to(self, ms):
        t = self.state["track"]
        if not t:
            return
        ms = max(0, min(t["duration_ms"] - 1000, ms))
        self.state = dict(self.state, progress_ms=ms, ts=time.time())
        self.act(lambda: self.b.seek(ms), key="seek")

    def seek_by(self, delta_ms):
        self.seek_to(progress_now(self.state) + delta_ms)

    def set_volume(self, v):
        v = int(max(0, min(100, v)))
        self.muted = False
        self.state = dict(self.state, volume=v)
        self.act(lambda: self.b.set_volume(v), key="volume")

    def toggle_mute(self):
        self.remember_undo("unmute" if not self.muted else "mute", self._toggle_mute)
        self._toggle_mute()

    def _toggle_mute(self):
        if self.muted:
            v = self.unmute_volume or 50
            self.set_volume(v)
        else:
            self.unmute_volume = self.state["volume"] or 50
            self.state = dict(self.state, volume=0)
            self.act(lambda: self.b.set_volume(0), key="volume")
            self.muted = True

    def toggle_shuffle(self):
        self.remember_undo("shuffle " + ("off" if not self.state["shuffle"] else "on"), self._toggle_shuffle)
        self._toggle_shuffle()

    def _toggle_shuffle(self):
        on = not self.state["shuffle"]
        self.state = dict(self.state, shuffle=on)
        self.act(lambda: self.b.set_shuffle(on))

    def cycle_repeat(self):
        cur = self.state["repeat"]
        nxt = REPEAT_CYCLE[(REPEAT_CYCLE.index(cur) + 1) % 3] if cur in REPEAT_CYCLE else "context"
        self.remember_undo("repeat " + {"off": "off", "context": "all", "track": "one"}.get(cur, cur),
                           lambda: self._set_repeat(cur))
        self._set_repeat(nxt)

    def _set_repeat(self, nxt):
        self.state = dict(self.state, repeat=nxt)
        self.act(lambda: self.b.set_repeat(nxt))

    def toggle_like(self, undoing=False):
        t = self.state["track"]
        if not t:
            return
        on = not self.state["liked"]
        if not undoing:
            self.remember_undo(("unlike " if on else "like ") + t["name"], lambda: self.toggle_like(undoing=True))
        self.state = dict(self.state, liked=on)
        uri = t["uri"]
        self.act(lambda: self.b.set_liked(uri, on))
        if on:
            self.liked = [t] + [x for x in self.liked if x["uri"] != uri]
        else:
            self.liked = [x for x in self.liked if x["uri"] != uri]

    def search_wide(self):
        """Results take the whole screen once you typed 2 letters and something came back."""
        return len(self.query) >= 2 and bool(self.search_results)

    def remember_search(self):
        q = self.query.strip()
        if len(q) >= 2:
            rec = [x for x in self.cfg.get("recent", []) if x.lower() != q.lower()]
            self.cfg["recent"] = [q] + rec[:7]
            self.save_cfg()

    def set_query(self, q):
        self.query = q[:40]
        self.search_offset = 0
        if not self.query:
            self.search_results, self._search_due = [], None
        else:
            self._search_due = time.time() + 0.35

    def _run_search(self):
        q, kind = self.query, self.FILTERS[self.search_filter][0]
        self.search_busy = True

        def job():
            try:
                res = self.b.search(q, kind)
                if q == self.query and kind == self.FILTERS[self.search_filter][0]:
                    self.search_results, self.search_offset = res, 0
                    for r in res[:12]:
                        self.want_image(r.get("image"))
            finally:
                self.search_busy = False
        self.jobs.add(job, key="search")

    # ------------------------------------------------------------ LEDs
    def update_leds(self):
        p = self.push
        if not p:
            return
        st, scr = self.state, self.screen
        dim_white, on_white = 16, 127

        def white(name, on, used=True):
            p.button_led(name, 0, on_white if on else (dim_white if used else 0))

        def rgb(name, idx):
            p.button_led(name, idx)

        # transport & toggles
        rgb("play", C_GREEN if st["is_playing"] else C_DIM)
        rgb("record", C_RED if st["liked"] else C_DIM)
        rgb("mute", C_AMBER if self.muted else C_DIM)
        white("accent", st["shuffle"])
        white("repeat", st["repeat"] != "off")
        white("layout", self.pad_mode == "cover")
        white("note", scr == "playlists")
        white("session", scr == "albums")
        white("clip", scr == "nowplaying")
        white("browse", scr == "playlists")
        white("mix", scr == "queue")
        white("device", scr == "devices")
        white("setup", scr == "setup")
        white("user", False)
        white("addtrack", scr == "addto")
        white("duplicate", False, False)
        white("delete", False, scr == "search")
        for n in ("aleft", "aright", "shift", "select"):
            white(n, n == "shift" and self.shift or n == "select" and self.select_held)
        lst = scr in LIST_SCREENS or scr == "search" or scr == "nowplaying"  # arrows scroll
        white("aup", False, lst)
        white("adown", False, lst)
        lib = self.pad_mode == "library"
        if song_pad_cols(scr) and lib:
            tracks, start, _ = self.song_view()
            size = QUEUE_SIZE if scr in TRACKLISTS else PANEL_SIZE
            up, down = start > 0, start + size < len(tracks)
        elif lib and scr in GRIDS:
            rows = (len(self.pad_items()) + 7) // 8
            up, down = self.offsets[scr] > 0, self.offsets[scr] // 8 < rows - GRID_ROWS
        else:
            up = down = False
        white("octup", False, up)
        white("octdown", False, down)
        white("pagel", False, up)
        white("pager", False, down)
        white("undo", self.can_back() or self.can_undo_action())
        for n in ("tap", "metro", "solo", "stop", "convert", "double", "quantize", "new", "fixed",
                  "automate", "adddev", "master", "scale"):
            p.button_led(n, 0, 0)
        # tabs and upper row
        for i, (k, _) in enumerate(self.TABS):
            if not k:
                rgb(f"low{i}", C_WHITE if self.page_title() else (C_DIM if self.history else C_OFF))
            else:
                rgb(f"low{i}", C_WHITE if k == scr else C_DIM)
        style_idx = {None: C_DIM, "dim": C_DIM, "on": C_WHITE, "green": C_GREEN, "red": C_RED, "amber": C_AMBER}
        for i, lab in enumerate(self.top_labels()):
            rgb(f"up{i}", style_idx[lab[1]] if lab[0] else C_OFF)
        # scene buttons = pins
        for i, pin in enumerate(self.cfg["pins"]):
            if not pin:
                rgb(f"sc{i}", C_OFF)
            else:
                rgb(f"sc{i}", C_GREEN if pin["uri"] in (st.get("context_uri"), (st["track"] or {}).get("uri")) else C_DIM)
        # touch strip: volume bar
        p.strip_level((self.unmute_volume if self.muted else st["volume"] or 0) / 100 if not self.muted else 0)
        self.update_pads()
        p.flush_palette()

    def _song_pads(self):
        """Pads laid out in columns like the songs on screen: white = a song you can play, green = playing."""
        p = self.push
        tracks, _, cur = self.song_view()
        for r in range(6):
            for c in range(8):
                k = self.song_at_pad(r, c)
                if k is None or k >= len(tracks):
                    p.pad_rgb(r, c, (0, 0, 0))
                else:
                    p.pad_rgb(r, c, PAL_FIXED[103] if k == cur else SONG_WHITE)

    def update_pads(self):
        p, st = self.push, self.state
        if self.pad_mode == "cover":
            t = st["track"]
            img = self.images.get(t.get("image"), 8) if t and t.get("image") else None
            for r in range(8):
                for c in range(8):
                    p.pad_rgb(r, c, led_rgb(img.getpixel((c, r))) if img else (20, 20, 20))
            return
        song_pads = bool(song_pad_cols(self.screen))
        if song_pads:
            self._song_pads()
        for r in range(0 if song_pads else 6):
            for c in range(8):
                if self.screen == "search":
                    bg, _ = render.key_colors(r, c, self.search_filter, led=True)
                    p.pad_rgb(r, c, bg if bg == render.LED_BLUE_A else led_rgb(bg, 1.3))
                    continue
                items = self.pad_items()
                k = self.grid_index(r, c) if self.screen in GRIDS else len(items)
                if k >= len(items):
                    p.pad_rgb(r, c, (0, 0, 0))
                    continue
                it = items[k]
                if it["uri"] == st.get("context_uri"):
                    p.pad_rgb(r, c, PAL_FIXED[103])  # playing = green everywhere (1)
                elif it.get("kind") == "artist_songs":
                    p.pad_rgb(r, c, SONG_WHITE)
                else:
                    p.pad_rgb(r, c, led_rgb(self.item_color(it)))
        # progress row
        t = st["track"]
        frac = progress_now(st) / t["duration_ms"] if t else 0
        for c in range(8):
            part = frac * 8 - c
            if part >= 1:
                col = (200, 200, 200)
            elif part > 0:
                col = (70, 70, 70)
            else:
                col = (8, 8, 8)
            p.pad_rgb(6, c, col)
        g, rd, grey = PAL_FIXED[103], PAL_FIXED[104], (45, 45, 45)
        row = [grey, g if st["is_playing"] else grey, grey, g if st["shuffle"] else grey,
               g if st["repeat"] != "off" else grey, rd if st["liked"] else grey, grey, grey]
        for c, col in enumerate(row):
            p.pad_rgb(7, c, col)

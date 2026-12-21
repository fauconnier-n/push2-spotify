"""Walks every control on every screen with the demo player and checks the app's reactions.

No Push needed:  ..\\.venv\\Scripts\\python.exe tests\\ui_walk.py [out_dir]
Fails loudly on exceptions; prints FAIL lines for broken expectations; renders each screen to out_dir.
"""
import itertools
import random
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from push2spotify import render  # noqa: E402
from push2spotify.app import App, LIST_SCREENS  # noqa: E402
from push2spotify.backend import FakeBackend, ImageCache  # noqa: E402
from push2spotify.push2 import BUTTONS  # noqa: E402

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "preview" / "walk"
OUT.mkdir(parents=True, exist_ok=True)
data = Path(__file__).resolve().parents[1] / "data"
fails = []


class FakePush:
    def __init__(self):
        import queue
        self.events = queue.Queue()
        self.pads, self.leds = {}, {}

    def __getattr__(self, name):
        return lambda *a, **k: None

    def pad_rgb(self, r, c, rgb):
        self.pads[(r, c)] = rgb

    def button_led(self, name, idx, white=None):
        self.leds[name] = (idx, white)


def new_app():
    b = FakeBackend()
    app = App(b, ImageCache(data / "covers"), {}, lambda: None)
    app.push, app.active = FakePush(), False  # no background polling: the walk drives the state
    app.state = b.playback()
    app.queue_items = b.queue()
    app.playlists, app.albums = b.list_playlists(), b.list_albums()
    cu = app.state["context_uri"]
    app._ctx_tracks[cu] = b.context_track_list(cu)
    return app


def settle(app, secs=0.15):
    time.sleep(secs)
    app.step()


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("FAIL:", msg)


def safe(app, what, fn):
    try:
        fn()
        render.render(app)
        app.update_leds()
    except Exception:  # noqa: BLE001
        fails.append(f"{what}: exception\n{traceback.format_exc()}")
        print("EXCEPTION in", what)
        traceback.print_exc()


def press(app, name):
    app.on_button(name, True)
    app.on_button(name, False)


SCREENS = ["nowplaying", "queue", "playlists", "albums", "liked", "search", "devices", "list", "artist", "addto",
           "setup"]


def goto(app, scr):
    if scr == "list":
        app.go("nowplaying")
        app.open_list(app.state["track"], album=True)
    elif scr == "artist":
        app.go("nowplaying")
        app.open_list(app.state["track"], album=False)
    else:
        app.go(scr)
    if scr == "search":
        app.query = "ha"
        app.search_results = app.b.search("ha", "all")


# 1. every control on every screen: no exceptions, render + LEDs OK
buttons = [n for n in BUTTONS if n not in ("user",)]
for scr in SCREENS:
    for name in buttons:
        app = new_app()
        goto(app, scr)
        safe(app, f"{scr}: button {name}", lambda: (press(app, name), app.step()))
        app = new_app()
        goto(app, scr)
        safe(app, f"{scr}: shift+{name}", lambda: (app.on_button("shift", True), press(app, name),
                                                    app.on_button("shift", False)))
        app = new_app()
        goto(app, scr)
        safe(app, f"{scr}: select+{name}", lambda: (app.on_button("select", True), press(app, name),
                                                     app.on_button("select", False)))
    for r, c in itertools.product(range(8), range(8)):
        app = new_app()
        goto(app, scr)
        safe(app, f"{scr}: pad {r},{c}", lambda: (app.on_pad(r, c), app.step()))
    for enc in ["tempo", "swing", "master"] + [f"e{i}" for i in range(8)]:
        for d in (-7, 7, -40, 40):
            app = new_app()
            goto(app, scr)
            safe(app, f"{scr}: encoder {enc} {d}", lambda: (app.on_encoder(enc, d), app.on_touch(enc)))
    app = new_app()
    goto(app, scr)
    safe(app, f"{scr}: strip", lambda: app.handle(("strip", 0.3)))
    render.render(app).save(OUT / f"{scr}.png")
print("walk 1 done")

# 2. random fuzz: 3000 random events across screens
rnd = random.Random(1)
app = new_app()
for i in range(3000):
    kind = rnd.random()
    if kind < 0.45:
        name = rnd.choice(buttons + [f"low{i}" for i in range(7)] * 3)
        ev = lambda: press(app, name)
    elif kind < 0.8:
        r, c = rnd.randrange(8), rnd.randrange(8)
        ev = lambda: app.on_pad(r, c)
    else:
        enc = rnd.choice(["tempo", "swing", "master"] + [f"e{i}" for i in range(8)])
        d = rnd.choice([-5, -1, 1, 5])
        ev = lambda: app.on_encoder(enc, d)
    safe(app, f"fuzz {i} on {app.screen}", ev)
    if i % 50 == 0:
        settle(app, 0.05)
print("fuzz done")

# 3. behaviour checks
app = new_app()
press(app, "low1")
check(app.screen == "queue", "Queue tab is the 2nd button")
press(app, "low2")
check(app.screen == "playlists", "Playlists tab is the 3rd button")
check(not app.can_back(), "switching tabs should not build a back history (Undo lit on top-level tabs)")
app = new_app()
app.open_list(app.state["track"], album=False)
check(app.screen == "artist" and app.can_back(), "artist page can go back")
press(app, "undo")
check(app.screen == "nowplaying", "undo from artist page returns to Now Playing")
# Undo LED
app = new_app()
app.update_leds()
check(app.push.leds.get("undo", (0, 0))[1] != 127, "Undo only dimly lit when there is nothing to go back to")
app.open_list(app.state["track"], album=False)
app.update_leds()
check(app.push.leds["undo"][1] == 127, "Undo fully lit when Back is possible")
# arrows light on Now Playing (they scroll the panel)
app = new_app()
app.update_leds()
check(app.push.leds["adown"][1] and app.push.leds["adown"][1] > 0, "down arrow lit on Now Playing (scrolls the panel)")
# octave/page buttons on song-pad screens
app = new_app()
start = app.panel()["start"]
press(app, "octdown")
check(app.panel()["start"] != start or len(app.panel()["tracks"]) <= 10,
      "Octave down on Now Playing should scroll the song pads (it changed an invisible pad set)")
# note on queue goes to playlists
app = new_app()
app.go("queue")
press(app, "note")
check(app.screen == "playlists", "Note on Queue opens Playlists (its pads would not change otherwise)")
# add to playlist via pad
app = new_app()
app.go("addto")
mine = [p for p in app.playlists if p.get("mine")]
before = app.state.get("context_uri")
app.on_pad(0, 0)
settle(app, 0.2)
check(app.state.get("context_uri") == before, "pad on 'Add to playlist' must add the song, not start the playlist")
check(app.toast and mine[0]["name"] in app.toast[0], "first pad on 'Add to playlist' adds to the first own playlist")
# panel back flow
app = new_app()
pl_uri = app.state["context_uri"]
app.browse_album()
settle(app, 0.2)
check(app.page_title() == "Back" and app.can_back(), "Go to album shows Back")
app.play_from_panel(1)
settle(app, 0.2)
check(app.page_title() == "Back", "Back stays after playing a song of the album")
press(app, "low7")
check(app.panel()["ctx"] and app.panel()["ctx"]["uri"] == pl_uri, "Back returns the panel to the playlist")
check(not app.can_back(), "no more Back after returning")
# liked loads more than 50
app = new_app()
app.go("liked")
settle(app, 0.3)
check(len(app.liked) > 0, "Liked loads")
# queue pad press skips
app = new_app()
app.go("queue")
q = app.list_items_for("queue")
app.on_pad(1, 0)
check(app.state["track"]["uri"] == q[1]["uri"], "queue pad row 2 col 1 plays song 2")
# mute/unmute
app = new_app()
v = app.state["volume"]
press(app, "mute")
check(app.state["volume"] == 0 and app.muted, "mute")
press(app, "mute")
check(app.state["volume"] == v and not app.muted, "unmute restores volume")
# repeat cycle
app = new_app()
seen = []
for _ in range(3):
    press(app, "repeat")
    seen.append(app.state["repeat"])
check(sorted(seen) == ["context", "off", "track"], f"repeat cycles all 3 ({seen})")
# seek pads
app = new_app()
app.on_pad(6, 4)
check(abs(app.state["progress_ms"] - app.state["track"]["duration_ms"] / 2) < 2000, "progress pad 5 seeks to 50%")
# search keyboard
app = new_app()
app.go("search")
for r, c in [(0, 7), (0, 0)]:
    app.on_pad(r, c)
check(app.query == "HA", f"search typing ({app.query})")
app.on_pad(5, 1)
check(app.query == "H", "Erase key")
app.on_pad(5, 2)
check(app.query == "", "Clear key")

# track-list pages: Liked and album songs use the queue layout and column pads
app = new_app()
app.liked = app.b.list_liked()
app.go("liked")
app.update_leds()
check(app.push.pads[(0, 0)] != (0, 0, 0) and app.push.pads[(0, 1)] == (0, 0, 0), "Liked pads are in columns")
app.on_pad(2, 2)
check(app.state["track"]["uri"] == app.liked[7]["uri"], "Liked pad row 3 col 3 plays song 8")

# UX pass: grids mirror the pads, playing = green, undo for actions, help, banners, search
app = new_app()
app.go("playlists")
app.update_leds()
k = next(i for i, p in enumerate(app.playlists) if p["uri"] == app.state["context_uri"])
check(app.push.pads[(k // 8, k % 8)][1] > 150 and app.push.pads[(k // 8, k % 8)][0] < 100, "playing playlist pad is green")
check(all(lab[0] == "" for lab in app.top_labels()), "no repeated Play labels on grids")
app.on_pad(1, 2)
check(app.state["context_uri"] == app.playlists[10]["uri"], "Playlists pad row 2 col 3 plays playlist 11 (same cell as on screen)")
app = new_app()
liked = app.state["liked"]
press(app, "record")
check(app.state["liked"] != liked and app.can_undo_action(), "like is undoable")
press(app, "undo")
check(app.state["liked"] == liked, "Undo reverts the like")
press(app, "accent")
sh = app.state["shuffle"]
press(app, "undo")
check(app.state["shuffle"] != sh, "Undo reverts shuffle")
app = new_app()
app.on_button("setup", True)
app._setup_down -= 1
app.step()
check(app.help, "holding Setup shows help")
render.render(app).save(OUT / "help.png")
app.on_button("setup", False)
check(not app.help and app.screen == "nowplaying", "releasing Setup closes help without opening Setup")
press(app, "setup")
check(app.screen == "setup", "short Setup press opens Setup")
app = new_app()
app._job_error("No active Spotify device. Open Spotify on a device first.")
check(app.banner and app.banner[0] == "device", "no-device error is a banner, not a toast")
render.render(app).save(OUT / "banner.png")
app = new_app()
app.go("search")
app.set_query("HA")
app.search_results = app.b.search("HA", "all")
check(app.search_wide(), "results go wide after 2 letters")
app.on_upper(2)
check(app.cfg.get("recent", [None])[0] == "HA", "playing a result remembers the search")
app.on_button("shift", True)
render.render(app).save(OUT / "search_shift.png")
app.on_button("shift", False)
app = new_app()
app.cfg["recent"] = ["daft punk"]
app.go("search")
app.on_upper(4)
check(app.query == "daft punk", "upper 5 with nothing typed reruns a recent search")

print(f"\n{len(fails)} problem(s)")
for f in fails[:40]:
    print("-", f.splitlines()[0])

"""push2spotify command line.

  python -m push2spotify setup <client_id>   save the Spotify app's Client ID and log in
  python -m push2spotify login               log in again
  python -m push2spotify run [--demo]        the helper: takes the Push when Spotify runs and Live does not
  python -m push2spotify preview [--out DIR] render every screen to PNG with the demo player (no Push needed)
  python -m push2spotify tray                the tray app with the setup page (what the installer runs)
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import socket
import sys
import threading
import time
from pathlib import Path

import psutil

from .app import App
from .backend import FakeBackend, ImageCache, SpotifyBackend
from .spotify_api import SpotifyAuth, SpotifyClient, default_data_dir, load_config, save_config

log = logging.getLogger("push2spotify")
LOCK_PORT = 47823


def setup_logging(data: Path, console=True):
    data.mkdir(parents=True, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(data / "push2spotify.log", maxBytes=1_000_000, backupCount=2,
                                                     encoding="utf-8")]
    if console and sys.stdout:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class ProcessWatch:
    """Polls the process list in a thread: is Live running, is Spotify running."""
    _shared = None

    @classmethod
    def shared(cls):
        """One watcher per process, reused when the tray app restarts the helper."""
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def __init__(self):
        self.live = False
        self.spotify = False
        self.ready = threading.Event()
        threading.Thread(target=self._run, name="procwatch", daemon=True).start()

    def _run(self):
        while True:
            live = spot = False
            for p in psutil.process_iter(["name"]):
                n = (p.info.get("name") or "").lower()
                if n.startswith("ableton live"):
                    live = True
                elif n == "spotify.exe":
                    spot = True
            self.live, self.spotify = live, spot
            self.ready.set()
            time.sleep(0.4)


def make_backend(args, data: Path, cfg: dict):
    if args.demo:
        return FakeBackend()
    if not cfg.get("client_id"):
        raise SystemExit("No Spotify Client ID yet. Run: python -m push2spotify setup <client_id>  (or use --demo)")
    auth = SpotifyAuth(cfg["client_id"], data / "token.json")
    if not auth.logged_in:
        raise SystemExit("Not logged in to Spotify. Run: python -m push2spotify login")
    return SpotifyBackend(SpotifyClient(auth))


RESUME_HOTKEY = "Ctrl+Alt+P"


def _hotkey_thread(on_press):
    """Ctrl+Alt+P anywhere in Windows brings Spotify mode back after User (13). Plain Win32, no extra package."""
    import ctypes
    from ctypes import wintypes

    def run():
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0x0001 | 0x0002 | 0x4000, ord("P")):  # Alt | Ctrl | no-repeat
            log.warning("Could not register %s (another app uses it)", RESUME_HOTKEY)
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                on_press()
    threading.Thread(target=run, name="hotkey", daemon=True).start()


def _resume_listener(lock, on_command):
    """Other copies connect to the single-instance port and send a command: b"resume" (`python -m push2spotify
    resume`) or b"show" (the tray app started a second time: show the setup page)."""
    lock.listen(2)

    def run():
        while True:
            try:
                c, _ = lock.accept()
                with c:
                    c.settimeout(1.0)
                    on_command(c.recv(16).strip())
            except OSError:
                time.sleep(0.5)
    threading.Thread(target=run, name="resume", daemon=True).start()


def cmd_resume(args):
    try:
        with socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=2) as c:
            c.sendall(b"resume")
        print("Spotify mode resumed.")
    except OSError:
        print("The helper is not running. Start it with: pythonw -m push2spotify run --quiet")


STATUS_TEXT = {
    "starting": "Starting",
    "waiting": "Waiting for Spotify to open",
    "active": "Spotify mode is on the Push",
    "live": "Ableton Live has the Push",
    "paused": "Paused (Ctrl+Alt+P brings it back)",
    "nopush": "Push 2 not found (plugged in and on?)",
    "stopped": "Stopped",
}


class Helper:
    """The handover loop: takes the Push when Spotify runs and Live does not, gives it back when Live starts.
    run() blocks until stop() is called (or Ctrl+C); status is one of STATUS_TEXT's keys."""

    def __init__(self, backend, data: Path, cfg: dict, cfg_path: Path, demo=False):
        self.backend = backend
        self.data, self.cfg, self.cfg_path, self.demo = data, cfg, cfg_path, demo
        self.status = "starting"
        self.resume_flag = threading.Event()
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def resume(self):
        self.resume_flag.set()

    def run(self):
        from .push2 import Push2Device

        cfg, cfg_path = self.cfg, self.cfg_path
        app = App(self.backend, ImageCache(self.data / "covers"), cfg, lambda: save_config(cfg_path, cfg))
        watch = ProcessWatch.shared()
        watch.ready.wait(5)
        log.info("Started (%s). Watching for Spotify and Ableton Live.", self.backend.name)

        push = None
        paused = False           # User button: hands the Push back until Spotify restarts
        live_seen = False        # to show "Spotify mode is back" after Live closes
        next_try = 0.0
        next_check = 0.0         # next time we look for the Push MIDI port while we own it
        leaving = None           # (deadline, reason) while showing a goodbye message
        resume_flag = self.resume_flag
        demo = self.demo

        def release():
            nonlocal push
            app.detach()
            if push:
                push.close()
                push = None
            log.info("Released the Push")

        def tick():
            nonlocal push, paused, live_seen, next_try, next_check, leaving
            live, spot = watch.live, watch.spotify or demo
            if live:
                live_seen = True
            if not spot:
                paused = False
            if resume_flag.is_set():
                resume_flag.clear()
                if paused:
                    log.info("Resumed (hotkey or resume command)")
                paused = False
            want = spot and not live and not paused
            now = time.time()
            if push and not leaving and want:
                self.status = "active"
            elif live:
                self.status = "live"
            elif paused:
                self.status = "paused"
            elif not spot:
                self.status = "waiting"
            elif not push:
                self.status = "nopush"

            if push and leaving:
                if now >= leaving[0] or (live and leaving[1] != "live"):
                    leaving = None
                    release()
                else:
                    app.step()
            elif push and not want:
                if live:
                    app.message = ("Ableton Live has the Push", "Spotify mode is paused. It comes back on its own when Live closes.", (255, 255, 255))
                    leaving = (now + 0.6, "live")
                elif paused:
                    app.message = ("Spotify mode paused", "Press Ctrl+Alt+P on the PC (or restart Spotify) to bring it back.", (140, 140, 140))
                    leaving = (now + 2.0, "paused")
                else:
                    app.message = ("Push is idle", "Spotify mode starts when Spotify opens. Ableton Live takes over whenever it opens.", (140, 140, 140))
                    leaving = (now + 2.5, "idle")
                app.step()
            elif push:
                if app.request_release:
                    paused = True
                    app.request_release = False
                    return 0
                if push.broken or (now >= next_check and not Push2Device.available()):
                    log.info("Push switched off or unplugged")
                    try:
                        app.detach()
                        push.close(blank=False)
                    except Exception:  # noqa: BLE001
                        log.exception("close after disconnect")
                    push = None
                    next_try = now + 3.0
                    return 0
                if now >= next_check:
                    next_check = now + 1.0
                if app.message and now >= getattr(app, "_msg_until", 0):
                    app.message = None
                app.step()
            elif want and now >= next_try and Push2Device.available():
                try:
                    dev = Push2Device()
                    dev.open()
                    push = dev
                    app.attach(push)
                    log.info("Took the Push")
                    if live_seen:
                        app.message = ("Spotify mode is back", "Live closed and Spotify is still running, so the Push switched back.", (43, 217, 138))
                        app._msg_until = now + 2.0
                        live_seen = False
                    else:
                        app.message = None
                except Exception as e:  # noqa: BLE001
                    log.warning("Could not take the Push yet: %s", e)
                    try:
                        dev.close(blank=False)
                    except Exception:  # noqa: BLE001
                        pass
                    next_try = now + 2.0
            return 0.02 if push else 0.2

        try:
            while not self._stop.is_set():
                try:
                    time.sleep(tick())
                except Exception:  # noqa: BLE001  never let the helper die
                    log.exception("main loop error")
                    try:
                        app.detach()
                        if push:
                            push.close(blank=False)
                    except Exception:  # noqa: BLE001
                        pass
                    push = None
                    leaving = None
                    next_try = time.time() + 3.0
                    time.sleep(1.0)
        except KeyboardInterrupt:
            pass
        finally:
            if push:
                release()
            self.status = "stopped"
            log.info("Stopped (%s)", self.backend.name)


def take_lock():
    """Single instance: the first copy binds LOCK_PORT. Returns the socket, or None if another copy runs."""
    try:
        lock = socket.socket()
        lock.bind(("127.0.0.1", LOCK_PORT))
        return lock
    except OSError:
        return None


def cmd_run(args):
    data = default_data_dir()
    setup_logging(data, console=not args.quiet)
    lock = take_lock()
    if lock is None:
        log.info("Already running, exiting.")
        return
    cfg_path = data / "config.json"
    cfg = load_config(cfg_path)
    backend = make_backend(args, data, cfg)
    helper = Helper(backend, data, cfg, cfg_path, demo=args.demo)
    _resume_listener(lock, lambda cmd: helper.resume() if cmd == b"resume" else None)
    _hotkey_thread(helper.resume)
    helper.run()


def cmd_setup(args):
    data = default_data_dir()
    cfg_path = data / "config.json"
    cfg = load_config(cfg_path)
    cfg["client_id"] = args.client_id.strip()
    save_config(cfg_path, cfg)
    print("Saved the Client ID.")
    cmd_login(args)


def cmd_login(args):
    data = default_data_dir()
    cfg = load_config(data / "config.json")
    if not cfg.get("client_id"):
        raise SystemExit("Run setup <client_id> first.")
    auth = SpotifyAuth(cfg["client_id"], data / "token.json")
    auth.login_interactive()
    me = SpotifyClient(auth).me()
    print(f"Logged in as {me.get('display_name') or me.get('id')}.")


def cmd_preview(args):
    """Render every screen with the demo player to PNG files, plus the pad colours."""
    from PIL import Image, ImageDraw

    from . import render

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data = default_data_dir()
    cfg = {}
    app = App(FakeBackend(), ImageCache(data / "covers"), cfg, lambda: None)

    class FakePush:
        def __init__(self):
            self.pads = {}
            import queue
            self.events = queue.Queue()

        def __getattr__(self, name):
            return lambda *a, **k: None

        def pad_rgb(self, r, c, rgb):
            self.pads[(r, c)] = rgb

    fp = FakePush()
    app.push, app.active = fp, True
    app._load_library()
    app.state = app.b.playback()
    app.queue_items = app.b.queue()
    app.liked = app.b.list_liked()
    app.devices = app.b.list_devices()

    def shot(name):
        img = render.render(app)
        app.update_pads()
        pads = Image.new("RGB", (8 * 30 + 9 * 4, 8 * 30 + 9 * 4), (20, 20, 20))
        d = ImageDraw.Draw(pads)
        for (r, c), rgb in fp.pads.items():
            x, y = 4 + c * 34, 4 + r * 34
            d.rounded_rectangle([x, y, x + 29, y + 29], radius=4, fill=rgb)
        sheet = Image.new("RGB", (960 + pads.width + 20, max(160, pads.height)), (11, 11, 12))
        sheet.paste(img, (0, 0))
        sheet.paste(pads, (980, 0))
        sheet.save(out / f"{name}.png")
        print("wrote", out / f"{name}.png")

    for scr in ("nowplaying", "playlists", "albums", "liked", "queue", "devices", "setup"):
        app.go(scr)
        shot(scr)
    app.go("search")
    shot("search_empty")
    app.query = "NOVA"
    app.search_results = app.b.search("nova", "all")
    shot("search")
    app.go("nowplaying")
    app.open_list(app.state["track"], album=True)
    app.list_items = app.b.album_tracks(app.state["track"])
    shot("goto_album")
    app.go("addto")
    shot("addto")
    art = {"kind": "artist", "id": "Nova Lines", "name": "Nova Lines", "image": "fake:artist:Nova Lines"}
    app.open_artist(art)
    time.sleep(0.5)
    shot("artist")
    app.back()
    shot("after_back")
    app.go("nowplaying")
    app.pad_mode = "cover"
    shot("cover_mode")
    app.pad_mode = "library"
    for key, msg in {"msg_live": ("Ableton Live has the Push", "Spotify mode is paused. It comes back on its own when Live closes.", (255, 255, 255)),
                     "msg_back": ("Spotify mode is back", "Live closed and Spotify is still running, so the Push switched back.", (43, 217, 138))}.items():
        app.message = msg
        shot(key)
    app.message = None


def main():
    ap = argparse.ArgumentParser(prog="push2spotify")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--demo", action="store_true", help="use the built-in demo player instead of Spotify")
    r.add_argument("--quiet", action="store_true")
    s = sub.add_parser("setup")
    s.add_argument("client_id")
    sub.add_parser("login")
    sub.add_parser("resume", help="bring Spotify mode back after the User button")
    p = sub.add_parser("preview")
    p.add_argument("--out", default="preview")
    sub.add_parser("tray", help="the tray app with the setup page (what the installer runs)")
    sub.add_parser("selftest", help="check the install has everything it needs (no Push or Spotify needed)")
    args = ap.parse_args()
    if args.cmd == "tray":
        from .tray import TrayApp
        return TrayApp().run()
    if args.cmd == "selftest":
        from .selftest import main as selftest
        sys.exit(selftest())
    {"run": cmd_run, "setup": cmd_setup, "login": cmd_login, "preview": cmd_preview, "resume": cmd_resume}[args.cmd](args)


if __name__ == "__main__":
    main()

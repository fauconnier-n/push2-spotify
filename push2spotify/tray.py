"""The tray app: what the installer starts. Runs the handover helper in a thread, shows its status in a
tray icon, and opens the setup page on first run (or from the menu)."""
from __future__ import annotations

import logging
import socket
import sys
import threading
import time
import webbrowser

from . import __version__, winutil
from .__main__ import (LOCK_PORT, STATUS_TEXT, Helper, _hotkey_thread, _resume_listener, setup_logging,
                       take_lock)
from .backend import FakeBackend, SpotifyBackend
from .icon import make_icon
from .spotify_api import SpotifyAuth, SpotifyClient, default_data_dir, load_config

log = logging.getLogger("push2spotify.tray")


class TrayApp:
    def __init__(self):
        self.data = default_data_dir()
        self.cfg_path = self.data / "config.json"
        self.cfg = load_config(self.cfg_path)
        self.demo = False
        self.helper: Helper | None = None
        self.thread: threading.Thread | None = None
        self.icon = None
        self._swap = threading.Lock()
        from .setup_web import SetupServer
        self.setup = SetupServer(self.data, self.cfg, self.cfg_path, self)

    # ---------- what the setup page and the menu call ----------
    def logged_in(self):
        cid = self.cfg.get("client_id")
        return bool(cid and SpotifyAuth(cid, self.data / "token.json").logged_in)

    def status_text(self):
        if self.helper:
            return STATUS_TEXT.get(self.helper.status, self.helper.status)
        return "Not connected to Spotify yet" if not self.logged_in() else "Stopped"

    def set_demo(self, on: bool):
        self.demo = on
        self.restart_helper()

    def credentials_changed(self):
        self.restart_helper()

    def resume(self):
        if self.helper:
            self.helper.resume()

    def open_setup(self, *_):
        try:
            self.setup.start()
        except OSError as e:
            log.error("Port 8888 is in use: %s", e)
            self.notify("Can't open the setup page: another program uses port 8888. Close it and try again.")
            return
        from .setup_web import SETUP_URL
        webbrowser.open(SETUP_URL)

    def notify(self, text):
        try:
            if self.icon:
                self.icon.notify(text, "Push 2 Spotify mode")
        except Exception:  # noqa: BLE001
            pass

    # ---------- helper thread ----------
    def restart_helper(self):
        with self._swap:
            if self.helper:
                self.helper.stop()
                if self.thread:
                    self.thread.join(10)
                self.helper = self.thread = None
            if self.demo:
                backend = FakeBackend()
            elif self.logged_in():
                backend = SpotifyBackend(SpotifyClient(SpotifyAuth(self.cfg["client_id"], self.data / "token.json")))
            else:
                self.refresh()
                return
            self.helper = Helper(backend, self.data, self.cfg, self.cfg_path, demo=self.demo)
            self.thread = threading.Thread(target=self.helper.run, name="helper", daemon=True)
            self.thread.start()
        self.refresh()

    # ---------- tray ----------
    def refresh(self):
        if self.icon:
            active = bool(self.helper and self.helper.status == "active")
            self.icon.icon = make_icon(64, active=active)
            self.icon.title = "Push 2 Spotify mode: " + ("Demo, " if self.demo else "") + self.status_text()
            self.icon.update_menu()

    def _status_loop(self):
        last = None
        while True:
            now = (self.status_text(), self.demo)
            if now != last:
                last = now
                self.refresh()
            time.sleep(1.0)

    def quit(self, *_):
        log.info("Quit from the tray")
        self.setup.stop()
        if self.helper:
            self.helper.stop()
            if self.thread:
                self.thread.join(10)
        if self.icon:
            self.icon.stop()

    def build_menu(self):
        import pystray
        from pystray import MenuItem as Item

        return pystray.Menu(
            Item(lambda _: ("Demo, " if self.demo else "") + self.status_text(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            Item(lambda _: "Spotify settings…" if self.logged_in() else "Set up Spotify…", self.open_setup,
                 default=True),
            Item("Demo mode", lambda *_: self.set_demo(not self.demo), checked=lambda _: self.demo),
            Item("Start with Windows", lambda *_: winutil.set_autostart(not winutil.autostart_enabled()),
                 checked=lambda _: winutil.autostart_enabled(), visible=winutil.IS_WINDOWS),
            Item("Bring Spotify mode back (Ctrl+Alt+P)", lambda *_: self.resume(),
                 visible=lambda _: bool(self.helper and self.helper.status == "paused")),
            Item("Open log folder", lambda *_: winutil.open_path(self.data)),
            pystray.Menu.SEPARATOR,
            Item(f"Quit (version {__version__})", self.quit),
        )

    def run(self):
        import pystray

        setup_logging(self.data, console=False)
        lock = take_lock()
        if lock is None:  # already running: ask that copy to show the setup page
            try:
                with socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=2) as c:
                    c.sendall(b"show")
            except OSError:
                pass
            return
        log.info("Tray app %s started, data in %s", __version__, self.data)

        def on_command(cmd):
            if cmd == b"resume":
                self.resume()
            elif cmd == b"show":
                self.open_setup()
        _resume_listener(lock, on_command)
        if winutil.IS_WINDOWS:
            _hotkey_thread(self.resume)

        self.icon = pystray.Icon("Push2Spotify", make_icon(64, active=False), "Push 2 Spotify mode",
                                 self.build_menu())
        if winutil.autostart_enabled():
            winutil.set_autostart(True)  # keep the Run entry pointing at this copy if the app moved

        def setup(icon):
            icon.visible = True
            threading.Thread(target=self._status_loop, name="tray-status", daemon=True).start()
            self.restart_helper()
            if not self.logged_in():
                self.open_setup()
        self.icon.run(setup=setup)


def main():
    if "--selftest" in sys.argv:
        from .selftest import main as selftest
        sys.exit(selftest())
    TrayApp().run()

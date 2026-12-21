"""`Push2Spotify.exe --selftest [report.txt]`: checks that the packaged app has everything it needs
(MIDI, the libusb DLL, the tray backend, the setup page, screen drawing) without a Push or Spotify.
Exit code 0 = all good. Used by the release build in GitHub Actions."""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path


def main() -> int:
    out = []
    ok = True
    tmp = tempfile.mkdtemp(prefix="push2spotify-selftest-")
    os.environ["PUSH2SPOTIFY_HOME"] = tmp

    def check(name, fn):
        nonlocal ok
        try:
            detail = fn()
            out.append(f"ok   {name}" + (f": {detail}" if detail else ""))
        except Exception:  # noqa: BLE001
            ok = False
            out.append(f"FAIL {name}\n" + traceback.format_exc())

    def midi():
        import mido
        return f"{len(mido.get_input_names())} MIDI inputs"

    def usb():
        from .push2 import _backend
        if _backend() is None:
            raise RuntimeError("libusb DLL not found")

    def tray():
        import pystray
        if sys.platform == "win32":
            import pystray._win32  # noqa: F401
        return pystray.Icon.__module__

    def page():
        from .setup_web import PAGE
        if b"Client ID" not in PAGE.read_bytes():
            raise RuntimeError(f"{PAGE} missing")

    def draw():
        from types import SimpleNamespace

        from .__main__ import cmd_preview
        cmd_preview(SimpleNamespace(out=str(Path(tmp) / "preview")))
        n = len(list((Path(tmp) / "preview").glob("*.png")))
        if n < 10:
            raise RuntimeError(f"only {n} screens rendered")
        return f"{n} screens"

    def https():
        import requests  # noqa: F401
        import truststore  # noqa: F401

    def icon():
        from .icon import make_icon
        make_icon(32)

    for name, fn in [("MIDI (rtmidi)", midi), ("USB display (libusb)", usb), ("tray icon (pystray)", tray),
                     ("setup page", page), ("screen drawing", draw), ("https libraries", https), ("icon", icon)]:
        check(name, fn)
    report = "\n".join(out) + f"\n{'PASS' if ok else 'FAIL'}\n"
    args = [a for a in sys.argv[1:] if a not in ("--selftest", "selftest")]
    if args:
        Path(args[0]).write_text(report, encoding="utf-8")
    if sys.stdout:
        print(report)
    return 0 if ok else 1

"""Starts the tray app (what the installer runs). From the repo: pythonw Push2Spotify.pyw"""
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from push2spotify.tray import main  # noqa: E402

main()

"""Hardware smoke test: drives the real Push with the demo player and scripted button presses.
Run with Live closed:  ..\\.venv\\Scripts\\python.exe tests\\hw_smoke.py
"""
import faulthandler
import sys
import time

faulthandler.dump_traceback_later(60, exit=True)
sys.stdout.reconfigure(line_buffering=True)
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from push2spotify.app import App  # noqa: E402
from push2spotify.backend import FakeBackend, ImageCache  # noqa: E402
from push2spotify.push2 import Push2Device  # noqa: E402

data = Path(__file__).resolve().parents[1] / "data"
cfg = {}
app = App(FakeBackend(), ImageCache(data / "covers"), cfg, lambda: None)
dev = Push2Device()
dev.open()
app.attach(dev)
errors = []


def run_for(secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        app.step()
        time.sleep(0.02)


def press(name):
    dev.events.put(("button", name, True))
    dev.events.put(("button", name, False))


try:
    run_for(2)
    script = [("low1", 1.5), ("low2", 1.5), ("low3", 1.5), ("low4", 1.5), ("low6", 1.5), ("low5", 0.5)]  # ends on Search (6th button)
    for name, secs in script:
        press(name)
        run_for(secs)
        print("screen:", app.screen)
    for r, c in [(0, 7), (0, 0), (2, 2), (5, 3)]:  # H A S, then "All" filter
        dev.events.put(("pad", r, c, 100))
    run_for(1.5)
    print("query:", app.query, "results:", len(app.search_results))
    press("up4")
    run_for(1)
    print("after playing result, screen:", app.screen, "track:", app.state["track"]["name"])
    press("layout")
    run_for(2)
    press("layout")
    dev.events.put(("encoder", "master", -5))
    dev.events.put(("strip", 0.4))
    press("play")
    run_for(1.5)
    print("volume:", app.state["volume"], "playing:", app.state["is_playing"])
    press("play")
    press("clip")
    run_for(2)
except Exception as e:  # noqa: BLE001
    errors.append(e)
    raise
finally:
    dev.close()
print("display endpoint ok:", dev.display_ok is False, "| errors:", errors or "none")

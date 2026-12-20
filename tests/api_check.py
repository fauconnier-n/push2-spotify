"""Read-only check of the Spotify calls the app uses (no playback changes)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from push2spotify.backend import SpotifyBackend  # noqa: E402
from push2spotify.spotify_api import SpotifyAuth, SpotifyClient, default_data_dir, load_config  # noqa: E402

data = default_data_dir()
cfg = load_config(data / "config.json")
b = SpotifyBackend(SpotifyClient(SpotifyAuth(cfg["client_id"], data / "token.json")))


def check(name, fn):
    try:
        r = fn()
        n = len(r) if isinstance(r, list) else ""
        print(f"OK   {name} {n}")
        return r
    except Exception as e:  # noqa: BLE001
        print(f"FAIL {name}: {e}")


print("account:", b.account_name())
st = check("playback", b.playback)
if st:
    t = st["track"]
    print("     ", t and t["name"], "| playing", st["is_playing"], "| vol", st["volume"], "| dev", st["device"],
          "| liked", st["liked"])
check("queue", b.queue)
check("devices", b.list_devices)
pls = check("playlists", b.list_playlists)
check("albums", b.list_albums)
check("liked", b.list_liked)
check("search all", lambda: b.search("daft punk", "all"))
check("search artist", lambda: b.search("daft punk", "artist"))
if st and st["track"]:
    check("album tracks", lambda: b.album_tracks(st["track"]))
    check("artist tracks", lambda: b.artist_tracks(st["track"]))
if pls:
    mine = [p for p in pls if p["mine"]]
    print("      own playlists:", len(mine))
    if mine:
        check("own playlist items", lambda: b.context_tracks(mine[0]))

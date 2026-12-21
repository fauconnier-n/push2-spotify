# Push 2 Spotify mode

Shows and controls Spotify on an Ableton Push 2 when Spotify is open and Ableton Live is not.
When Live starts, the helper lets go of the Push so Live takes it over; when Live closes and
Spotify is still open, Spotify mode comes back.

**Try it in the browser:** <https://fauconnier-n.github.io/push2-spotify/> is an interactive Push 2 running the
same screens and controls (demo player, or connect your own Spotify), with setup instructions. It is the
reference for the UI and lives in `docs/`: when the app's screens or controls change, change `docs/push2.js` too.

Runs from the shared venv in `C:\claude\push\.venv` (Python 3.12). Extra packages: `requests`, `psutil`.

## First-time setup

1. Create a Spotify developer app at <https://developer.spotify.com/dashboard> (needs Spotify Premium):
   - Redirect URI: `http://127.0.0.1:8888/callback` (exactly this)
   - API: Web API
   - Copy the **Client ID** (no client secret is used: login is PKCE).
2. From this folder:

   ```powershell
   ..\.venv\Scripts\python.exe -m push2spotify setup <CLIENT_ID>
   ```

   A browser opens for the Spotify login. The token is stored in `data\token.json` (git-ignored).
3. Start the helper (or install it at login, below):

   ```powershell
   ..\.venv\Scripts\python.exe -m push2spotify run
   ```

## Commands

| Command | What it does |
|---|---|
| `run` | The helper. Takes the Push when Spotify runs and Live does not. |
| `run --demo` | Same, with a built-in fake player (no Spotify login, no Spotify process needed). |
| `login` | Log in again. |
| `preview --out preview` | Render every screen and the pad colours to PNGs, no Push needed. |
| `scripts\install_autostart.ps1 [-Remove]` | Start the helper at Windows login (Startup folder shortcut, `pythonw`). |

Log: `data\push2spotify.log`. Settings and scene pins: `data\config.json`.

## Controls (summary)

- **Colours** mean the same everywhere: green = playing, white = available, red = liked, amber = muted.
- **Grid pages** (Playlists, Albums, Artist, Add to playlist): the screen shows the same 6×8 grid as the pads, cell for
  cell (small cover + name), so the pad under a name plays it. Pads are lit in each cover's colour, the playing one
  green. Octave, ▲ ▼ and the encoders scroll a row, Page 6 rows. On Artist, a pad opens that album's songs
  (Shift + pad plays it). On Add to playlist, a pad adds the song. Hold Select + pad = add to the queue.
  Note / Session open Playlists / Albums. Layout = cover as 8×8 pixels.
- **Song pages** (Now Playing, Queue, Liked, album and artist songs): songs are a numbered list in columns of 5, like
  Spotify's track list, and the pads mirror the columns: one pad column per song column, 5 songs high
  (soft white = tap to play, green = playing). Now Playing's right panel is the playing album or playlist from track 1
  (2 columns); the other song pages use the whole screen (4 columns). Encoders, ▲ ▼, Octave and Page scroll.
  Go to album shows the album in that panel without leaving Now Playing; Back/Undo returns to what it showed before.
- **Bottom pad rows**: row 7 = progress (tap to jump); row 8 = previous, play, next, shuffle, repeat, like, vol −, vol +.
- **Below the screen**: Now Playing, Queue, Playlists, Albums, Liked, Search, Devices, and Back on opened pages.
- **Above the screen**: only where pads can't do the job. Now Playing: like, shuffle, repeat, add to playlist,
  go to album, go to artist, mute. Search: the results. Devices: play here.
- **Now Playing** also shows shuffle, repeat and the device under the progress bar.
- **Search** (6th button below the screen): top 6 pad rows become a keyboard, mapped on the left of the screen.
  Upper 1 = type filter, upper 2 = clear, Delete = erase. After 2 letters the results take the whole screen and the
  8 buttons above play them (an artist opens their page); hold Shift to see the keyboard map again. With nothing
  typed, upper 5–8 rerun your recent searches.
- **Shift**: while held, the top row lists what Shift does (Play = restart, ◀ ▶ = ±10 s, scene = pin, …).
- **Transport**: Play, ◀ ▶ previous/next, Record = like, Accent = shuffle, Repeat, Mute. Master encoder and touch
  strip = volume. Swing encoder = fine seek. Now Playing: encoder 1 seeks, encoder 2 skips, encoders 5–7 scroll the
  panel, encoder 8 = volume.
- **Undo**: for 10 s after a like, shuffle, repeat or mute, Undo reverts it. Otherwise it goes back from a page you
  opened (artist, album songs, Add to playlist, an album in the Now Playing panel), like the 8th button. Tabs are top
  level, so Undo is only fully lit when it does something.
- **Errors that need you** (no Spotify device, no internet) stay as a banner until fixed.
- **Setup**: press = pad and screen brightness, account. **Hold Setup** = help: what every control does on this page.
- **Scene buttons**: 8 pins. Shift + scene pins what is playing; press plays it.
- **Add Track**: add the playing song to one of your playlists.
- **User**: hand the Push back now. Bring Spotify mode back with **Ctrl+Alt+P** anywhere in Windows,
  `python -m push2spotify resume`, or by restarting Spotify.

## Notes and limits

- Spotify's February 2026 rules for new developer apps apply: Premium required, at most 5 users,
  search returns at most 10 results per type, no artist "top tracks" endpoint (Go to artist uses search),
  and only your own playlists can be read track by track (others can still be played).
- Windows lets one program at a time use the Push MIDI port and display, so Spotify mode cannot run while
  Live is open. The helper releases the Push within about half a second of Live starting.
- Volume control needs a device that allows it (most phones do not).

## Layout

```
push2spotify/
  push2.py        Push 2 driver: MIDI in/out, LEDs, palette, touch strip, display thread, clean release
  spotify_api.py  Spotify Web API client + PKCE login
  backend.py      SpotifyBackend and FakeBackend (demo), image cache, cover colours
  app.py          screens, controls, LEDs
  render.py       960x160 screen drawing (Pillow)
  __main__.py     CLI and the handover loop (watches Spotify.exe / Ableton Live)
tests/hw_smoke.py scripted run on the real Push with the demo player
```

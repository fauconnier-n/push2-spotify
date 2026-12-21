# Push 2 Spotify mode

Shows and controls Spotify on an Ableton Push 2 when Spotify is open and Ableton Live is not.
When Live starts, the helper lets go of the Push so Live takes it over; when Live closes and
Spotify is still open, Spotify mode comes back.

**Try it in the browser:** <https://fauconnier-n.github.io/push2-spotify/> is an interactive Push 2 running the
same screens and controls (demo player, or connect your own Spotify), with setup instructions. It is the
reference for the UI and lives in `docs/`: when the app's screens or controls change, change `docs/push2.js` too.

## Install (Windows)

1. Download **Push2Spotify-Setup-<version>.exe** from the
   [latest release](https://github.com/fauconnier-n/push2-spotify/releases/latest) and run it. No admin rights needed.
   The app isn't code-signed yet, so Windows may show "Windows protected your PC": click **More info**, then **Run anyway**.
2. At the end of the install the app starts and opens its setup page in your browser. It walks you through:
   - **Demo mode** (optional): see the Push working right away with a pretend library.
   - **Creating your Spotify app** (needs Spotify Premium): an "Open the Spotify dashboard" button and Copy buttons
     for each field. Each person uses their own Spotify developer app, so Spotify's 5-user limit for developer apps
     never applies.
   - **The Client ID**: copy it on Spotify's page and the setup page picks it up from the clipboard by itself.
   - **Log in with Spotify**: one click. If something goes wrong, the page says what to fix.
3. That's it. The app sits in the tray next to the clock (right-click for status, demo mode, Start with Windows,
   Spotify settings, the log, Quit). It takes the Push whenever Spotify is open and Live is not.

Settings, the Spotify login and the log live in `%APPDATA%\Push2Spotify` and survive upgrades and uninstalls.
Starting the app again from the Start menu opens the setup page.

## Running from the source

Runs from the shared venv in `C:\claude\push\.venv` (Python 3.12): `pip install -r requirements.txt`.

- Tray app with the setup page, like the installed version: `..\.venv\Scripts\pythonw.exe Push2Spotify.pyw`
- Or the command line: `..\.venv\Scripts\python.exe -m push2spotify setup <CLIENT_ID>`, then `... -m push2spotify run`

| Command | What it does |
|---|---|
| `tray` | The tray app and setup page (what the installer runs). |
| `run` | The helper alone, no tray. Takes the Push when Spotify runs and Live does not. |
| `run --demo` | Same, with a built-in fake player (no Spotify login, no Spotify process needed). |
| `setup <CLIENT_ID>` / `login` | Save the Client ID and log in / log in again, from the command line. |
| `preview --out preview` | Render every screen and the pad colours to PNGs, no Push needed. |
| `selftest` | Check that everything the app needs loads (MIDI, libusb, tray, setup page, drawing). |
| `scripts\install_autostart.ps1 [-Remove]` | Start the tray app at Windows login (same entry as the tray menu's toggle). |

When run from the source, data lives in `data\` (log `data\push2spotify.log`, settings and scene pins
`data\config.json`); set `PUSH2SPOTIFY_HOME` to use another folder.

## Building the installer

`scripts\build.ps1` makes `dist\Push2Spotify\` (PyInstaller folder build), runs its self-test, and, if
[Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed, `dist\Push2Spotify-Setup-<version>.exe`
(`installer\Push2Spotify.iss`). Needs `pip install -r requirements-build.txt`.

GitHub Actions (`.github/workflows/build.yml`) does the same on every pull request, installs the result silently,
self-tests the installed app and uninstalls it. To publish a release: bump `__version__` in
`push2spotify/__init__.py`, then push a tag `v<version>`; the workflow attaches the installer to a GitHub release.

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
  tray.py         tray app: runs the handover loop in a thread, status, menu
  setup_web.py    setup page server on 127.0.0.1:8888 (also the login redirect), setup.html is the page
  winutil.py      clipboard, Start with Windows (HKCU Run), open folder
  selftest.py     checks a build has everything it needs
Push2Spotify.pyw  entry point of the tray app and of the PyInstaller build
installer/        Inno Setup script
scripts/build.ps1 builds the app and the installer
tests/hw_smoke.py scripted run on the real Push with the demo player
tests/setup_page_check.py  the setup page and login flow, with Spotify faked
```

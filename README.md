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

- **Pads**: top 6 rows = 48 playlists (Note) or saved albums (Session), lit in each cover's colour, the
  playing one white. Octave up/down scrolls a row, Page ‹ › a page. Row 7 = progress (tap to jump).
  Bottom row = previous, play, next, shuffle, repeat, like, volume −, volume +. Layout = cover as 8×8 pixels.
  Hold Select + pad = add to queue.
  On Now Playing and Queue the pads mirror the song columns on screen instead: one pad column per song column,
  5 songs high (white = tap to play, green = playing). Now Playing's right panel is the playing album or playlist
  from track 1, 2 columns of 5; Queue uses the same list across the whole screen, 4 columns of 5. Encoders or
  ▲ ▼ scroll. Go to album shows the album in that panel without leaving Now Playing (Undo closes it).
- **Below the screen**: Now Playing, Playlists, Albums, Liked, Search, Devices, Queue.
- **Above the screen**: the action written above it (Now Playing: like, shuffle, repeat, add to playlist,
  go to album, go to artist, mute; lists: play that item; Devices: play here).
- **Search** (5th button below the screen): top 6 pad rows become a keyboard, mapped on the left of the screen. Upper 1 = type filter,
  upper 2 = clear, Delete = erase, upper 5–8 = play the result (an artist opens their songs).
- **Transport**: Play (Shift = restart), ◀ ▶ previous/next (Shift = ±10 s), Record = like, Accent = shuffle,
  Repeat, Mute. Master encoder and touch strip = volume. Swing encoder = fine seek. Now Playing: encoder 1 seeks,
  encoder 2 skips, encoder 8 = volume. Lists: encoders scroll, touching one highlights the item above it,
  Up/Down move the highlight, Select plays it, Duplicate queues it.
- **Undo** = back to the previous screen (the 8th button under the screen too; it shows the page name).
- **Artist page** (Go to artist on Now Playing, or an artist in Search): a Songs tile, then albums, then
  singles/EPs, newest first. The button above an album opens its songs (Shift + button plays the whole album);
  playing a song from an album page plays the album from that song.
- **Scene buttons**: 8 pins. Shift + scene pins what is playing; press plays it.
- **Add Track**: add the playing song to one of your playlists. **Setup**: pad and screen brightness.
- **User**: hand the Push back now (Spotify mode stays off until Spotify is restarted).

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

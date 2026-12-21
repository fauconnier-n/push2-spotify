"""Draws the 960x160 Push 2 screen with Pillow, following the approved mockup."""
from __future__ import annotations

import time

from PIL import Image, ImageDraw, ImageFont

from .backend import progress_now

W, H = 960, 160
FONT_DIR = "C:/Windows/Fonts/"
_fonts: dict = {}

GREEN = (43, 217, 138)
RED = (255, 90, 95)
AMBER = (255, 181, 71)
WHITE = (255, 255, 255)
GREY = (154, 154, 154)
DIM = (140, 140, 140)
LINE = (38, 38, 38)


def font(size, weight="regular"):
    key = (size, weight)
    if key not in _fonts:
        name = {"regular": "segoeui.ttf", "semibold": "seguisb.ttf", "bold": "segoeuib.ttf",
                "symbol": "seguisym.ttf"}[weight]
        try:
            _fonts[key] = ImageFont.truetype(FONT_DIR + name, size)
        except OSError:
            _fonts[key] = ImageFont.load_default(size)
    return _fonts[key]


def fit(d, text, f, width):
    """Truncate text with an ellipsis to fit width."""
    text = text or ""
    if d.textlength(text, font=f) <= width:
        return text
    while text and d.textlength(text + "…", font=f) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def ctext(d, cx, y, text, f, fill, width=None):
    if width:
        text = fit(d, text, f, width)
    w = d.textlength(text, font=f)
    d.text((cx - w / 2, y), text, font=f, fill=fill)


def fmt_ms(ms):
    s = int(ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


LABEL_H = 15          # height of the label rows at the top and bottom edge
BODY_Y0 = LABEL_H + 1  # body area: y 16 .. 143 (128 px)
BODY_Y1 = H - LABEL_H - 1


# Segoe Fluent Icons (Windows 11) code points for the label icons
ICONS = {"play": 0xE768, "shuffle": 0xE8B1, "rep_all": 0xE8EE, "rep_one": 0xE8ED, "heart": 0xEB51,
         "heart_f": 0xEB52, "add": 0xE710, "album": 0xE93C, "artist": 0xE77B, "vol": 0xE767, "mute": 0xE74F,
         "search": 0xE721, "back": 0xE72B, "speakers": 0xE7F5, "note": 0xE8D6, "settings": 0xE713,
         "check": 0xE73E, "filter": 0xE71C, "clear": 0xE711, "open": 0xE76C, "playlist": 0xE90B,
         "queue": 0xE9D5}
LABEL_ICONS = {"liked": "heart_f", "like": "heart", "shuffle on": "shuffle", "shuffle off": "shuffle",
               "repeat off": "rep_all", "repeat all": "rep_all", "repeat one": "rep_one", "add to…": "add",
               "go to album": "album", "go to artist": "artist", "mute": "vol", "muted": "mute", "play": "play",
               "open": "open", "songs": "note", "now": "play", "add": "add", "playing here": "check",
               "play here": "speakers", "clear": "clear", "all types": "filter", "artists": "filter",
               "albums": "album", "playlists": "playlist", "now playing": "note", "liked songs": "heart_f",
               "queue": "queue", "devices": "speakers", "search": "search", "back": "back", "setup": "settings"}


def icon_font(size=11):
    key = ("icons", size)
    if key not in _fonts:
        try:
            _fonts[key] = ImageFont.truetype(FONT_DIR + "SegoeIcons.ttf", size)
        except OSError:
            _fonts[key] = None
    return _fonts[key]


def label_row(d, y, labels):
    """8 labels hugging the screen edge, each with a small icon.
    Each label is (text, style[, icon]); style None|'on'|'dim'|'green'|'red'|'amber'."""
    cw = W / 8
    f = font(10, "semibold")
    fi = icon_font(11)
    for i, lab in enumerate(labels):
        text, style = lab[0], lab[1]
        if not text:
            continue
        icon = lab[2] if len(lab) > 2 else LABEL_ICONS.get(text.lower())
        glyph = chr(ICONS[icon]) if icon and fi else ""
        x0, x1 = i * cw + 3, (i + 1) * cw - 3
        text = text.upper()
        fg = (208, 208, 208)
        if style in ("on", "green", "red", "amber"):
            bg = {"on": WHITE, "green": GREEN, "red": RED, "amber": AMBER}[style]
            d.rounded_rectangle([x0, y, x1, y + LABEL_H - 1], radius=3, fill=bg)
            fg = (0, 0, 0)
        elif style == "dim":
            fg = DIM
        gw = d.textlength(glyph, font=fi) + 4 if glyph else 0
        text = fit(d, text, f, x1 - x0 - 6 - gw)
        tw = d.textlength(text, font=f)
        sx = (x0 + x1) / 2 - (gw + tw) / 2
        if glyph:
            d.text((sx, y + 2), glyph, font=fi, fill=fg)
        d.text((sx + gw, y), text, font=f, fill=fg)


def paste_cover(img, app, url, x, y, size, radius=3):
    c = app.images.get(url, size) if url else None
    if c is None:
        ImageDraw.Draw(img).rounded_rectangle([x, y, x + size - 1, y + size - 1], radius=radius, fill=(40, 40, 42))
        if url:
            app.want_image(url)
        return
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    img.paste(c, (x, y), mask)


def paste_round(img, app, url, x, y, size):
    c = app.images.get(url, size) if url else None
    d = ImageDraw.Draw(img)
    if c is None:
        d.ellipse([x, y, x + size - 1, y + size - 1], fill=(60, 60, 64))
        if url:
            app.want_image(url)
        return
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    img.paste(c, (x, y), mask)


def bar(d, x0, y, x1, frac, color, h=4):
    d.rounded_rectangle([x0, y, x1, y + h - 1], radius=2, fill=(51, 51, 51))
    if frac > 0:
        d.rounded_rectangle([x0, y, x0 + max(h, (x1 - x0) * min(1, frac)), y + h - 1], radius=2, fill=color)


def wrap2(d, text, f, width):
    """Up to 2 lines, the second one truncated."""
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if d.textlength(trial, font=f) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) > 2:
        lines = [lines[0], " ".join(lines[1:])]
    return [fit(d, ln, f, width) for ln in lines[:2]]


# ------------------------------------------------------------------ screens
def render(app):
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    scr = app.screen
    if app.message:
        _message(img, d, *app.message)
        return img
    label_row(d, 0, app.top_labels())
    body = {"nowplaying": _now, "playlists": _tiles, "albums": _tiles, "addto": _tiles, "artist": _tiles,
            "liked": _tracklist, "queue": _tracklist, "list": _tracklist, "devices": _devices, "search": _search,
            "setup": _setup}[scr]
    body(img, d, app)
    tabs = [(n, "on" if k == scr else "dim") if n else ("", None) for k, n in app.TABS]
    title = app.page_title()
    tabs[7] = (title, "on", "back") if title else (("Back", "dim") if app.history else ("", None))
    label_row(d, H - LABEL_H, tabs)
    if app.toast and app.toast[1] > time.time():
        f = font(15, "semibold")
        tw = d.textlength(app.toast[0], font=f)
        x0 = (W - tw) / 2 - 14
        d.rounded_rectangle([x0, 58, x0 + tw + 28, 98], radius=6, fill=(30, 30, 32), outline=(90, 90, 95))
        d.text((x0 + 14, 66), app.toast[0], font=f, fill=WHITE)
    return img


def _message(img, d, title, body, color):
    ctext(d, W / 2, 46, title, font(24, "bold"), color)
    ctext(d, W / 2, 86, body, font(14), (168, 168, 168))


def _now(img, d, app):
    st = app.state
    t = st["track"]
    if not t:
        ctext(d, W / 2, 50, "Nothing playing", font(24, "bold"), WHITE)
        ctext(d, W / 2, 88, "Pick something in Playlists, Albums or Search, or press Play", font(14), GREY)
        return
    y0 = BODY_Y0
    # left: 144 px column with a centred 124 px cover
    size = 124
    paste_cover(img, app, t.get("image"), 10, y0 + 2, size, radius=4)
    # middle: 330 px column with status, title, artist, album and progress
    x, tw_max = 152, 474 - 152 - 14
    src = f" · from {st['context_name']}" if st.get("context_name") else ""
    status = ("Playing" if st["is_playing"] else "Paused") + src
    fs = font(11, "semibold")
    d.text((x, y0 + 2), fit(d, status.upper(), fs, tw_max), font=fs, fill=GREEN if st["is_playing"] else GREY)
    ft = font(25, "bold")
    title = wrap2(d, t["name"], ft, tw_max)
    for j, ln in enumerate(title):
        d.text((x, y0 + 15 + j * 26), ln, font=ft, fill=WHITE)
    y = y0 + 15 + len(title) * 26 + 4
    fa = font(16, "semibold")
    d.text((x, y), fit(d, t["sub"], fa, tw_max), font=fa, fill=(225, 225, 225))
    if y + 21 + 15 <= y0 + 108:
        d.text((x, y + 21), fit(d, t["album"], font(13), tw_max), font=font(13), fill=(160, 160, 160))
    p = progress_now(st)
    dur = t.get("duration_ms") or 1
    f = font(12)
    yb = BODY_Y1 - 13
    ptxt, dtxt = fmt_ms(p), fmt_ms(dur)
    d.text((x, yb - 5), ptxt, font=f, fill=(189, 189, 189))
    dtw = d.textlength(dtxt, font=f)
    d.text((x + tw_max - dtw, yb - 5), dtxt, font=f, fill=(189, 189, 189))
    bar(d, x + d.textlength(ptxt, font=f) + 8, yb + 1, x + tw_max - dtw - 8, p / dur, WHITE, h=5)
    # right: the album or playlist as a numbered track list (2 columns of 5), like Spotify;
    # the pads below the screen show the same list
    xr = 474
    d.line([(xr, y0), (xr, BODY_Y1)], fill=LINE)
    fh = font(11, "semibold")
    pn = app.panel()
    tracks, start = pn["tracks"], pn["start"]
    items = tracks[start:start + 10]
    vol = st.get("volume") or 0
    muted = app.muted
    vtxt = "MUTED" if muted else f"VOL {vol}%"
    bx1 = W - 10
    bar(d, bx1 - 70, y0 + 8, bx1, (app.unmute_volume if muted else vol) / 100, (85, 85, 85) if muted else GREEN)
    vx = bx1 - 76 - d.textlength(vtxt, font=fh)
    d.text((vx, y0 + 2), vtxt, font=fh, fill=AMBER if muted else GREY)
    n = len(tracks)
    pos = f"  {n} songs" if n else ""
    if n > 10:
        pos = f"  {start + 1}-{start + len(items)} of {n}"
    title = fit(d, pn["title"].upper(), fh, vx - xr - 24 - d.textlength(pos, font=fh))
    d.text((xr + 10, y0 + 2), title, font=fh, fill=WHITE)
    d.text((xr + 10 + d.textlength(title, font=fh), y0 + 2), pos, font=fh, fill=(110, 110, 110))
    cw = (W - xr) / 2
    song_columns(d, xr, cw, items, start, pn["cur"])
    if not items:
        msg = "Loading…" if pn.get("loading") else "Nothing queued"
        ctext(d, xr + (W - xr) / 2, y0 + 58, msg, font(14), GREY)


def song_columns(d, x, cw, items, start, cur, sel=None, rows=5):
    """Numbered song rows in columns of 5, like Spotify's track list. The playing one is green."""
    y0 = BODY_Y0
    fn, ftt, far = font(12), font(13, "semibold"), font(11)
    fi = icon_font(10)
    for i, q in enumerate(items):
        col, row = divmod(i, rows)
        x0 = x + col * cw + 6
        y = y0 + 19 + row * 21
        k = start + i
        playing = k == cur
        if playing or k == sel:
            d.rounded_rectangle([x0 - 2, y - 1, x0 + cw - 10, y + 19], radius=3,
                                fill=(34, 34, 36), outline=(110, 110, 115) if k == sel else None)
        if playing and fi:
            d.text((x0 + 8, y + 5), chr(ICONS["play"]), font=fi, fill=GREEN)
        else:
            num = str(k + 1)
            d.text((x0 + 18 - d.textlength(num, font=fn), y + 2), num, font=fn, fill=(150, 150, 150))
        tx = x0 + 26
        room = x0 + cw - 16 - tx
        name = fit(d, q["name"], ftt, room)
        d.text((tx, y + 1), name, font=ftt, fill=GREEN if playing else WHITE)
        left = room - d.textlength(name, font=ftt) - 8
        if left > 30 and q.get("sub"):
            d.text((tx + room - left, y + 3), fit(d, q["sub"], far, left), font=far, fill=(150, 150, 150))
    for c in range(1, (len(items) + rows - 1) // rows):
        d.line([(x + c * cw, y0 + 20), (x + c * cw, BODY_Y1 - 4)], fill=(26, 26, 26))


def _tracklist(img, d, app):
    """Queue, Liked and album/artist song pages: the Now Playing track list across the whole width,
    4 columns of 5. The pads below mirror the columns."""
    items, off, sel = app.list_view()
    y0 = BODY_Y0
    fh = font(11, "semibold")
    n = len(items)
    shown = items[off:off + 20]
    st = app.state
    _, _, cur = app.song_view()
    if app.screen == "queue":
        head = "QUEUE"
        src = f"  ·  PLAYING FROM {st['context_name'].upper()}" if st.get("context_name") else ""
    else:
        head = "LIKED SONGS" if app.screen == "liked" else (app.list_title or "SONGS").upper()
        src = ""
    pos = f"  {off + 1}-{off + len(shown)} of {n}" if n > 20 else (f"  {n} songs" if n else "")
    head = fit(d, head, fh, 400)
    d.text((10, y0 + 2), head, font=fh, fill=WHITE)
    x = 10 + d.textlength(head, font=fh)
    d.text((x, y0 + 2), pos, font=fh, fill=(110, 110, 110))
    x += d.textlength(pos, font=fh)
    d.text((x, y0 + 2), fit(d, src, fh, W - x - 10), font=fh, fill=GREY)
    song_columns(d, 0, W / 4, shown, off, cur, sel)
    if not items:
        ctext(d, W / 2, 68, app.empty_text(), font(15), GREY)


def _tiles(img, d, app):
    items, off, sel = app.list_view()
    cw = W / 8
    playing = app.state.get("context_uri")
    size = 80
    for i in range(8):
        k = off + i
        if k >= len(items):
            break
        it = items[k]
        cx = int(i * cw + cw / 2)
        if k == sel:
            d.rounded_rectangle([i * cw + 2, BODY_Y0 + 1, (i + 1) * cw - 2, BODY_Y1 - 1], radius=4,
                                outline=(110, 110, 115))
        paste_cover(img, app, it.get("image"), cx - size // 2, BODY_Y0 + 5, size)
        col = GREEN if it.get("uri") == playing else WHITE
        ctext(d, cx, BODY_Y0 + 88, it["name"], font(13, "semibold"), col, width=cw - 10)
        ctext(d, cx, BODY_Y0 + 106, it.get("sub", ""), font(11), GREY, width=cw - 10)
    if not items:
        ctext(d, W / 2, 68, app.empty_text(), font(15), GREY)


def _songs(img, d, app):
    items, off, sel = app.list_view()
    cw = W / 8
    for i in range(8):
        k = off + i
        if k >= len(items):
            break
        it = items[k]
        x0 = i * cw
        if k == sel:
            d.rounded_rectangle([x0 + 2, BODY_Y0 + 1, x0 + cw - 3, BODY_Y1 - 1], radius=4, outline=(110, 110, 115))
        num, numcol = app.song_tag(k)
        d.text((x0 + 10, BODY_Y0 + 8), num, font=font(11, "semibold"), fill=numcol)
        f = font(16, "bold")
        for j, ln in enumerate(wrap2(d, it["name"], f, cw - 20)):
            d.text((x0 + 10, BODY_Y0 + 28 + j * 21), ln, font=f, fill=WHITE)
        sub = wrap2(d, it.get("sub", ""), font(12), cw - 20)
        for j, ln in enumerate(sub):
            d.text((x0 + 10, BODY_Y0 + 80 + j * 16), ln, font=font(12), fill=(168, 168, 168))
        if i < 7:
            d.line([(x0 + cw - 1, BODY_Y0 + 4), (x0 + cw - 1, BODY_Y1 - 4)], fill=(26, 26, 26))
    if not items:
        ctext(d, W / 2, 68, app.empty_text(), font(15), GREY)


def _devices(img, d, app):
    devs = app.devices[:4]
    cw = W / 4
    for i, dv in enumerate(devs):
        x0 = i * cw + 16
        d.text((x0, BODY_Y0 + 14), fit(d, dv["name"], font(20, "bold"), cw - 30), font=font(20, "bold"),
               fill=WHITE if dv["active"] else (208, 208, 208))
        d.text((x0, BODY_Y0 + 44), dv.get("type", ""), font=font(13), fill=(168, 168, 168))
        state = ("PLAYING HERE" if app.state["is_playing"] else "PAUSED HERE") if dv["active"] else "AVAILABLE"
        d.text((x0, BODY_Y0 + 66), state, font=font(12, "semibold"), fill=GREEN if dv["active"] else (140, 140, 140))
        if dv.get("supports_volume", True):
            bar(d, x0, BODY_Y1 - 16, i * cw + cw - 16, dv["volume"] / 100, GREEN if dv["active"] else (107, 107, 107),
                h=5)
        if i < 3:
            d.line([(i * cw + cw - 1, BODY_Y0 + 4), (i * cw + cw - 1, BODY_Y1 - 4)], fill=(26, 26, 26))
    if not devs:
        ctext(d, W / 2, 56, "No Spotify devices found", font(18, "bold"), WHITE)
        ctext(d, W / 2, 86, "Open Spotify on this PC, your phone or a speaker", font(14), GREY)


KEY_LABELS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T',
              'U', 'V', 'W', 'X', 'Y', 'Z', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', "'", '-', '&', '.',
              'Space', 'Erase', 'Clear', 'All', 'Artists', 'Songs', 'Albums', 'Lists']
BLUE_A, BLUE_B = (22, 58, 120), (50, 125, 205)     # letters: checkerboard of two blues
GREY_A, GREY_B = (48, 48, 52), (92, 92, 98)        # digits and punctuation: two greys


# Pad LEDs render green strongly, so the dark blue needs almost no green to read as navy, not cyan.
LED_BLUE_A = (0, 4, 110)


def key_colors(r, c, filt, led=False):
    """(bg, fg) for keyboard pad r,c: shared by the screen map and the real pads."""
    alt = (r + c) % 2
    if r < 3 or (r == 3 and c < 2):
        if led and not alt:
            return LED_BLUE_A, (244, 244, 244)
        return (BLUE_B if alt else BLUE_A), (244, 244, 244)
    if r < 5:
        return (GREY_B if alt else GREY_A), (244, 244, 244)
    if c < 3:
        return (122, 84, 20), (244, 244, 244)
    if filt == c - 3:
        return (233, 233, 233), (17, 17, 17)
    return (58, 58, 61), (244, 244, 244)


def _search(img, d, app):
    # left: map of the 48 keyboard pads, same colours as the pads
    gx, gy, gw, gh = 6, BODY_Y0 + 2, 466, BODY_Y1 - BODY_Y0 - 4
    gap = 2
    cw, ch = (gw - 7 * gap) / 8, (gh - 5 * gap) / 6
    for i, k in enumerate(KEY_LABELS):
        r, c = divmod(i, 8)
        bg, fg = key_colors(r, c, app.search_filter)
        x0, y0 = gx + c * (cw + gap), gy + r * (ch + gap)
        d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=3, fill=bg)
        fs = 10 if r == 5 else 14
        f = font(fs, "bold")
        tw = d.textlength(k, font=f)
        d.text((x0 + (cw - tw) / 2, y0 + (ch - fs) / 2 - 3), k, font=f, fill=fg)
    d.line([(480, BODY_Y0 + 2), (480, BODY_Y1 - 2)], fill=LINE)
    # right: query box + results
    d.rounded_rectangle([490, BODY_Y0 + 3, 836, BODY_Y0 + 33], radius=6, fill=(28, 28, 30), outline=(58, 58, 61))
    q = app.query
    f = font(19, "bold")
    shown = fit(d, q, f, 320) if q else "Search"
    d.text((500, BODY_Y0 + 5), shown, font=f, fill=WHITE if q else (111, 111, 111))
    cx = 500 + (d.textlength(shown, font=f) if q else 0) + 2
    if int(time.time() * 2) % 2 == 0:
        d.rectangle([cx, BODY_Y0 + 8, cx + 1, BODY_Y0 + 28], fill=GREEN)
    fname = app.FILTERS[app.search_filter][1].upper()
    d.text((846, BODY_Y0 + 11), fname, font=font(11, "semibold"), fill=GREY)
    res = app.search_results
    mid = 720
    if not q:
        ctext(d, mid, 72, "Type with the pads. The map on the", font(14), (140, 140, 140))
        ctext(d, mid, 92, "left shows what each pad types.", font(14), (140, 140, 140))
        return
    if app.search_busy and not res:
        ctext(d, mid, 80, "Searching…", font(14), GREY)
        return
    if not res:
        ctext(d, mid, 80, "No results", font(14), GREY)
        return
    off = app.search_offset
    col = 480 / 4
    size = 54
    for i in range(4):
        k = off + i
        if k >= len(res):
            break
        it = res[k]
        cx = int(480 + i * col + col / 2)
        y = BODY_Y0 + 40
        if it["kind"] == "artist":
            paste_round(img, app, it.get("image"), cx - size // 2, y, size)
        else:
            paste_cover(img, app, it.get("image"), cx - size // 2, y, size)
        ctext(d, cx, y + size + 1, it["name"], font(12, "semibold"), WHITE, width=col - 8)
        ctext(d, cx, y + size + 17, it.get("sub", ""), font(10), GREY, width=col - 8)


def _setup(img, d, app):
    cols = [("Pad brightness", f"{app.cfg['pad_brightness']}", app.cfg["pad_brightness"] / 127),
            ("Screen brightness", f"{app.cfg['display_brightness']}", app.cfg["display_brightness"] / 255)]
    cw = W / 8
    for i, (name, val, frac) in enumerate(cols):
        x0 = i * cw + 10
        d.text((x0, BODY_Y0 + 12), name.upper(), font=font(11, "semibold"), fill=GREY)
        d.text((x0, BODY_Y0 + 32), val, font=font(26, "bold"), fill=WHITE)
        bar(d, x0, BODY_Y1 - 30, x0 + cw - 20, frac, GREEN, h=5)
    x0 = 2 * cw + 20
    d.text((x0, BODY_Y0 + 12), "SPOTIFY ACCOUNT", font=font(11, "semibold"), fill=GREY)
    d.text((x0, BODY_Y0 + 30), fit(d, app.account, font(20, "bold"), 420), font=font(20, "bold"), fill=WHITE)
    d.text((x0, BODY_Y0 + 68), "Turn encoders 1 and 2 to change brightness.", font=font(13), fill=(168, 168, 168))
    d.text((x0, BODY_Y0 + 88), "Press User to hand the Push back (Spotify mode pauses until Spotify restarts).",
           font=font(13), fill=(168, 168, 168))

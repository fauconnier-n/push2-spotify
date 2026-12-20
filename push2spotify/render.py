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


def label_row(d, y, labels):
    """8 labels; each is (text, style) with style None|'on'|'dim'|'green'|'red'|'amber'."""
    cw = W / 8
    f = font(11, "semibold")
    for i, (text, style) in enumerate(labels):
        if not text:
            continue
        x0, x1 = i * cw + 4, (i + 1) * cw - 4
        text = text.upper()
        fg = (208, 208, 208)
        if style in ("on", "green", "red", "amber"):
            bg = {"on": WHITE, "green": GREEN, "red": RED, "amber": AMBER}[style]
            d.rounded_rectangle([x0, y + 2, x1, y + 19], radius=3, fill=bg)
            fg = (0, 0, 0)
        elif style == "dim":
            fg = DIM
        ctext(d, (x0 + x1) / 2, y + 3, text, f, fg, width=x1 - x0 - 4)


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


def bar(d, x0, y, x1, frac, color, h=4):
    d.rounded_rectangle([x0, y, x1, y + h - 1], radius=2, fill=(51, 51, 51))
    if frac > 0:
        d.rounded_rectangle([x0, y, x0 + max(h, (x1 - x0) * min(1, frac)), y + h - 1], radius=2, fill=color)


# ------------------------------------------------------------------ screens
def render(app):
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    scr = app.screen
    if app.message:
        _message(img, d, *app.message)
        return img
    top = app.top_labels()
    label_row(d, 0, top)
    body = {"nowplaying": _now, "playlists": _tiles, "albums": _tiles, "addto": _tiles, "artist": _tiles,
            "liked": _songs, "queue": _songs, "list": _songs, "devices": _devices, "search": _search,
            "setup": _setup}[scr]
    body(img, d, app)
    tabs = [(n, "on" if k == scr else "dim") if n else ("", None) for k, n in app.TABS]
    title = app.page_title()
    tabs[7] = (title, "on") if title else (("Back", "dim") if app.history else ("", None))
    label_row(d, H - 22, tabs)
    if app.toast and app.toast[1] > time.time():
        f = font(14, "semibold")
        tw = d.textlength(app.toast[0], font=f)
        x0 = (W - tw) / 2 - 14
        d.rounded_rectangle([x0, 58, x0 + tw + 28, 96], radius=6, fill=(30, 30, 32), outline=(90, 90, 95))
        d.text((x0 + 14, 66), app.toast[0], font=f, fill=WHITE)
    return img


def _message(img, d, title, body, color):
    ctext(d, W / 2, 48, title, font(22, "bold"), color)
    ctext(d, W / 2, 84, body, font(13), (168, 168, 168))


def _now(img, d, app):
    st = app.state
    t = st["track"]
    y0 = 22
    if not t:
        ctext(d, W / 2, y0 + 34, "Nothing playing", font(22, "bold"), WHITE)
        ctext(d, W / 2, y0 + 68, "Tap a playlist pad, or press Play", font(13), GREY)
        return
    paste_cover(img, app, t.get("image"), 68, y0 + 6, 104, radius=4)
    x = 256
    src = f" · from {st['context_name']}" if st.get("context_name") else ""
    status = ("Playing" if st["is_playing"] else "Paused") + src
    d.text((x, y0 + 10), fit(d, status.upper(), font(11, "semibold"), 450), font=font(11, "semibold"),
           fill=GREEN if st["is_playing"] else GREY)
    d.text((x, y0 + 26), fit(d, t["name"], font(24, "bold"), 450), font=font(24, "bold"), fill=WHITE)
    d.text((x, y0 + 60), fit(d, f"{t['sub']} · {t['album']}", font(15), 450), font=font(15), fill=(207, 207, 207))
    p = progress_now(st)
    dur = t.get("duration_ms") or 1
    f = font(12)
    d.text((x, y0 + 86), fmt_ms(p), font=f, fill=(189, 189, 189))
    tw = d.textlength(fmt_ms(dur), font=f)
    d.text((x + 448 - tw, y0 + 86), fmt_ms(dur), font=f, fill=(189, 189, 189))
    bar(d, x + 40, y0 + 94, x + 448 - tw - 10, p / dur, WHITE)
    # right column
    d.line([(720, y0), (720, y0 + 115)], fill=LINE)
    d.text((734, y0 + 8), "UP NEXT", font=font(11, "semibold"), fill=GREY)
    for i, q in enumerate(app.queue_items[:3]):
        d.text((734, y0 + 25 + i * 18), fit(d, q["name"], font(12), 212), font=font(12), fill=WHITE)
    vol = st.get("volume") or 0
    muted = app.muted
    d.text((734, y0 + 90), "Muted" if muted else f"Vol {vol}%", font=font(11), fill=(189, 189, 189))
    bar(d, 794, y0 + 96, 946, (app.unmute_volume if muted else vol) / 100, (85, 85, 85) if muted else GREEN)


def _tiles(img, d, app):
    items, off, sel = app.list_view()
    cw = W / 8
    playing = app.state.get("context_uri")
    for i in range(8):
        k = off + i
        if k >= len(items):
            break
        it = items[k]
        cx = int(i * cw + cw / 2)
        if k == sel:
            d.rounded_rectangle([i * cw + 3, 24, (i + 1) * cw - 3, 135], radius=4, outline=(110, 110, 115))
        paste_cover(img, app, it.get("image"), cx - 30, 28, 60)
        col = GREEN if it.get("uri") == playing else WHITE
        ctext(d, cx, 92, it["name"], font(12, "semibold"), col, width=cw - 10)
        ctext(d, cx, 110, it.get("sub", ""), font(11), GREY, width=cw - 10)
    if not items:
        ctext(d, W / 2, 70, app.empty_text(), font(14), GREY)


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
            d.rounded_rectangle([x0 + 2, 24, x0 + cw - 3, 135], radius=4, outline=(110, 110, 115))
        num, numcol = app.song_tag(k)
        d.text((x0 + 10, 32), num, font=font(11, "semibold"), fill=numcol)
        # title on up to 2 lines
        words, lines, cur = it["name"].split(), [], ""
        f = font(14, "bold")
        for w in words:
            trial = (cur + " " + w).strip()
            if d.textlength(trial, font=f) <= cw - 20 or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) > 2:
            lines = [lines[0], fit(d, " ".join(lines[1:]), f, cw - 20)]
        for j, ln in enumerate(lines[:2]):
            d.text((x0 + 10, 50 + j * 18), fit(d, ln, f, cw - 20), font=f, fill=WHITE)
        d.text((x0 + 10, 92), fit(d, it.get("sub", ""), font(12), cw - 20), font=font(12), fill=(168, 168, 168))
        if i < 7:
            d.line([(x0 + cw - 1, 26), (x0 + cw - 1, 134)], fill=(26, 26, 26))
    if not items:
        ctext(d, W / 2, 70, app.empty_text(), font(14), GREY)


def _devices(img, d, app):
    devs = app.devices[:4]
    cw = W / 4
    for i, dv in enumerate(devs):
        x0 = i * cw + 16
        d.text((x0, 36), fit(d, dv["name"], font(17, "bold"), cw - 30), font=font(17, "bold"),
               fill=WHITE if dv["active"] else (208, 208, 208))
        d.text((x0, 60), dv.get("type", ""), font=font(12), fill=(168, 168, 168))
        state = ("PLAYING HERE" if app.state["is_playing"] else "PAUSED HERE") if dv["active"] else "AVAILABLE"
        d.text((x0, 80), state, font=font(11, "semibold"), fill=GREEN if dv["active"] else (140, 140, 140))
        if dv.get("supports_volume", True):
            bar(d, x0, 120, i * cw + cw - 16, dv["volume"] / 100, GREEN if dv["active"] else (107, 107, 107))
        if i < 3:
            d.line([(i * cw + cw - 1, 26), (i * cw + cw - 1, 134)], fill=(26, 26, 26))
    if not devs:
        ctext(d, W / 2, 62, "No Spotify devices found", font(16, "bold"), WHITE)
        ctext(d, W / 2, 88, "Open Spotify on this PC, your phone or a speaker", font(13), GREY)


KEY_LABELS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P', 'Q', 'R', 'S', 'T',
              'U', 'V', 'W', 'X', 'Y', 'Z', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9', "'", '-', '&', '.',
              'Space', 'Erase', 'Clear', 'All', 'Artists', 'Songs', 'Albums', 'Lists']


def key_colors(r, c, filt):
    """(bg, fg) for keyboard pad r,c: shared by the screen map and the real pads."""
    if r < 3 or (r == 3 and c < 2):
        return (31, 79, 122), (244, 244, 244)
    if r < 5:
        return (58, 58, 61), (244, 244, 244)
    if c < 3:
        return (122, 84, 20), (244, 244, 244)
    if filt == c - 3:
        return (233, 233, 233), (17, 17, 17)
    return (58, 58, 61), (244, 244, 244)


def _search(img, d, app):
    # left: map of the 48 keyboard pads
    gx, gy, gw, gh = 8, 25, 464, 110
    cw, ch = (gw - 7 * 2) / 8, (gh - 5 * 2) / 6
    for i, k in enumerate(KEY_LABELS):
        r, c = divmod(i, 8)
        bg, fg = key_colors(r, c, app.search_filter)
        x0, y0 = gx + c * (cw + 2), gy + r * (ch + 2)
        d.rounded_rectangle([x0, y0, x0 + cw, y0 + ch], radius=3, fill=bg)
        f = font(10, "bold") if r == 5 else font(13, "bold")
        tw = d.textlength(k, font=f)
        d.text((x0 + (cw - tw) / 2, y0 + (ch - (10 if r == 5 else 13)) / 2 - 2), k, font=f, fill=fg)
    d.line([(480, 24), (480, 136)], fill=LINE)
    # right: query box + results
    d.rounded_rectangle([492, 28, 830, 58], radius=6, fill=(28, 28, 30), outline=(58, 58, 61))
    q = app.query
    f = font(18, "bold")
    shown = fit(d, q, f, 320) if q else "Search"
    d.text((502, 31), shown, font=f, fill=WHITE if q else (111, 111, 111))
    cx = 502 + (d.textlength(shown, font=f) if q else 0) + 2
    if int(time.time() * 2) % 2 == 0:
        d.rectangle([cx, 33, cx + 1, 53], fill=GREEN)
    fname = app.FILTERS[app.search_filter][1].upper()
    d.text((842, 36), fname, font=font(11, "semibold"), fill=GREY)
    res = app.search_results
    if not q:
        ctext(d, 720, 84, "Type with the pads. The map on the", font(13), (140, 140, 140))
        ctext(d, 720, 102, "left shows what each pad types.", font(13), (140, 140, 140))
        return
    if app.search_busy and not res:
        ctext(d, 720, 90, "Searching…", font(13), GREY)
        return
    if not res:
        ctext(d, 720, 90, "No results", font(13), GREY)
        return
    off = app.search_offset
    col = 480 / 4
    for i in range(4):
        k = off + i
        if k >= len(res):
            break
        it = res[k]
        cx = int(480 + i * col + col / 2)
        size = 38
        if it["kind"] == "artist":
            c = app.images.get(it.get("image"), size) if it.get("image") else None
            if c is None:
                d.ellipse([cx - 19, 66, cx + 19, 104], fill=(60, 60, 64))
                if it.get("image"):
                    app.want_image(it["image"])
            else:
                mask = Image.new("L", (size, size), 0)
                ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
                img.paste(c, (cx - 19, 66), mask)
        else:
            paste_cover(img, app, it.get("image"), cx - 19, 66, size)
        ctext(d, cx, 105, it["name"], font(12, "semibold"), WHITE, width=col - 8)
        ctext(d, cx, 120, it.get("sub", ""), font(11), GREY, width=col - 8)


def _setup(img, d, app):
    cols = [("Pad brightness", f"{app.cfg['pad_brightness']}", app.cfg["pad_brightness"] / 127),
            ("Screen brightness", f"{app.cfg['display_brightness']}", app.cfg["display_brightness"] / 255)]
    cw = W / 8
    for i, (name, val, frac) in enumerate(cols):
        x0 = i * cw + 10
        d.text((x0, 34), name.upper(), font=font(11, "semibold"), fill=GREY)
        d.text((x0, 54), val, font=font(22, "bold"), fill=WHITE)
        bar(d, x0, 96, x0 + cw - 20, frac, GREEN)
    x0 = 2 * cw + 20
    d.text((x0, 34), "SPOTIFY ACCOUNT", font=font(11, "semibold"), fill=GREY)
    d.text((x0, 54), fit(d, app.account, font(18, "bold"), 420), font=font(18, "bold"), fill=WHITE)
    d.text((x0, 86), "Turn encoders 1 and 2 to change brightness.", font=font(12), fill=(168, 168, 168))
    d.text((x0, 104), "Press User to hand the Push back (Spotify mode pauses until Spotify restarts).",
           font=font(12), fill=(168, 168, 168))

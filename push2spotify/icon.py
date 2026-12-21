"""The app icon, drawn with Pillow: a dark rounded square with a 3x3 pad grid, Spotify-ish green pads."""
from __future__ import annotations

from PIL import Image, ImageDraw

GREEN = (43, 217, 138)


def make_icon(size=64, active=True) -> Image.Image:
    s = 4  # draw big, scale down for smooth edges
    big = size * s
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, big - 1, big - 1], radius=big // 5, fill=(22, 22, 24, 255))
    lit = {(0, 2), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)}
    gap = big * 0.06
    cell = (big - 2 * big * 0.14 - 2 * gap) / 3
    for r in range(3):
        for c in range(3):
            x = big * 0.14 + c * (cell + gap)
            y = big * 0.14 + r * (cell + gap)
            on = (r, c) in lit
            color = (GREEN if active else (150, 150, 150)) if on else (70, 70, 74)
            d.rounded_rectangle([x, y, x + cell, y + cell], radius=cell * 0.18, fill=color + (255,))
    return img.resize((size, size), Image.LANCZOS)


def save_ico(path):
    sizes = [16, 24, 32, 48, 64, 128, 256]
    make_icon(256).save(path, format="ICO", sizes=[(n, n) for n in sizes])

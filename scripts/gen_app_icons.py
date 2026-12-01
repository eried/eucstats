#!/usr/bin/env python
"""App icons for installing the site, made from web/static/logo.png.

Writes web/static/icons/:
  icon-192.png, icon-512.png    the logo on a transparent background ("any" purpose)
  icon-maskable-512.png         the logo inside the 80% safe zone on the page background, opaque
  apple-touch-icon-180.png      the same, opaque: iOS shows transparency as black

Run it: python scripts/gen_app_icons.py   (after changing logo.png)
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web" / "static" / "logo.png"
OUT = ROOT / "web" / "static" / "icons"
BG = (7, 10, 22, 255)          # #070a16, the page background and the manifest theme colour


def _fit(logo: Image.Image, size: int, scale: float, bg) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), bg)
    inner = max(1, round(size * scale))
    canvas.alpha_composite(logo.resize((inner, inner), Image.LANCZOS),
                           ((size - inner) // 2, (size - inner) // 2))
    return canvas


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    logo = Image.open(SRC).convert("RGBA")
    _fit(logo, 192, 1.0, (0, 0, 0, 0)).save(OUT / "icon-192.png", optimize=True)
    _fit(logo, 512, 1.0, (0, 0, 0, 0)).save(OUT / "icon-512.png", optimize=True)
    _fit(logo, 512, 0.8, BG).save(OUT / "icon-maskable-512.png", optimize=True)
    _fit(logo, 180, 0.86, BG).save(OUT / "apple-touch-icon-180.png", optimize=True)


if __name__ == "__main__":
    main()

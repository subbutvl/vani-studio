"""Make assets/icons/vani.ico and vani.png from the artwork in assets/icons/vani_source.png.

    python scripts\\make_icon.py

The source is trimmed to its visible edges, centred on a transparent square and
saved at every size Windows uses (16 to 256 px). All three files are in Git.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parent.parent
ICONS = REPO / "assets" / "icons"
SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def square_icon(src: Path, size: int = 512) -> Image.Image:
    img = Image.open(src).convert("RGBA")
    bbox = img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if bbox:
        img = img.crop(bbox)
    side = max(img.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img, ((side - img.width) // 2, (side - img.height) // 2), img)
    return canvas.resize((size, size), Image.Resampling.LANCZOS)


def main() -> int:
    src = ICONS / "vani_source.png"
    if not src.is_file():
        print(f"Missing {src}")
        return 1
    img = square_icon(src)
    img.save(ICONS / "vani.png")
    img.save(ICONS / "vani.ico", sizes=SIZES)
    print(ICONS / "vani.ico")
    return 0


if __name__ == "__main__":
    sys.exit(main())

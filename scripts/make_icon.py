"""Draw assets/icons/vani.ico and vani.png from the theme tokens (run once; both are in Git).

    python scripts\\make_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from vani.ui.theme import PALETTE  # noqa: E402


def draw(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size // 16
    d.rounded_rectangle((pad, pad, size - pad, size - pad), radius=size // 5, fill=PALETTE.bg_window,
                        outline=PALETTE.border, width=max(2, size // 64))
    cx, cy = size / 2, size * 0.47
    for i, r in enumerate((0.34, 0.26, 0.18)):  # sound rings
        rr = size * r
        d.arc((cx - rr, cy - rr, cx + rr, cy + rr), 200, 340, fill=PALETTE.accent_secondary if i else
              PALETTE.accent_primary, width=max(2, size // 40))
    font_path = REPO / "assets/fonts/Fraunces/static/Fraunces_72pt-SemiBold.ttf"
    try:
        font = ImageFont.truetype(str(font_path), int(size * 0.42))
    except OSError:
        font = ImageFont.load_default()
    d.text((cx, size * 0.62), "V", font=font, fill=PALETTE.text_primary, anchor="mm")
    return img


def main() -> int:
    out = REPO / "assets" / "icons"
    out.mkdir(parents=True, exist_ok=True)
    img = draw()
    img.save(out / "vani.png")
    img.save(out / "vani.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(out / "vani.ico")
    return 0


if __name__ == "__main__":
    sys.exit(main())

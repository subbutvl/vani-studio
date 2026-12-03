"""Make a test clip and a cover image, so the loop extender can be tried without AI models.

    python -m vani.tools.make_test_audio            -> soundscapes/test_rain.wav + soundscapes/test_cover.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw

from vani.core import paths
from vani.ui.theme import PALETTE

SR = 44100


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Approximate pink (1/f) noise by shaping white noise in the frequency domain."""
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    freqs[0] = freqs[1]
    noise = np.fft.irfft(spectrum / np.sqrt(freqs), n)
    return noise / np.max(np.abs(noise))


def make_clip(dst: Path, seconds: float = 20.0, seed: int = 7, tone: bool = True) -> Path:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    left, right = pink_noise(n, rng), pink_noise(n, rng)
    # A soft, steady 220 Hz drone under the noise makes any click or dip at a loop seam
    # easy to hear. tone=False (--no-tone) leaves pure noise.
    tone = 0.08 * np.sin(2 * np.pi * 220 * t) if tone else 0.0
    audio = np.stack([0.4 * left + tone, 0.4 * right + tone], axis=1).astype(np.float32)
    dst.parent.mkdir(parents=True, exist_ok=True)
    sf.write(dst, audio, SR, subtype="PCM_16")
    return dst


def make_cover(dst: Path, size: int = 1400, text: str = "Vani Studio") -> Path:
    img = Image.new("RGB", (size, size), PALETTE.bg_window)
    draw = ImageDraw.Draw(img)
    for i in range(0, size, 4):  # soft olive vertical gradient
        a = i / size
        c1, c2 = PALETTE.bg_window.lstrip("#"), PALETTE.accent_secondary.lstrip("#")
        rgb = tuple(int(int(c1[k:k + 2], 16) * (1 - a) + int(c2[k:k + 2], 16) * a) for k in (0, 2, 4))
        draw.rectangle([0, i, size, i + 4], fill=rgb)
    draw.ellipse([size * 0.3, size * 0.3, size * 0.7, size * 0.7], outline=PALETTE.accent_primary, width=12)
    draw.text((size * 0.5, size * 0.85), text, fill=PALETTE.text_primary, anchor="mm", font_size=72)
    dst.parent.mkdir(parents=True, exist_ok=True)
    img.save(dst)
    return dst


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.tools.make_test_audio")
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--folder", type=Path, default=None)
    parser.add_argument("--no-tone", action="store_true", help="noise only, without the 220 Hz test tone")
    args = parser.parse_args(argv)
    folder = args.folder or paths.runtime_dir("soundscapes")
    print(f"Clip:  {make_clip(folder / 'test_rain.wav', args.seconds, tone=not args.no_tone)}")
    print(f"Cover: {make_cover(folder / 'test_cover.png')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

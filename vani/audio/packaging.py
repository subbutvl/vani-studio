"""Module 1.5: cover art, MP3 tags and a still-image MP4 for YouTube.

CLI:
    python -m vani.audio.packaging out.mp3 --cover cover.png --title "Rain" --mp4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mutagen.id3 import APIC, ID3, TALB, TIT2, TPE1, ID3NoHeaderError
from PIL import Image, ImageOps

from vani.audio import ffmpeg_tools
from vani.core.cancel import CancelToken, ProgressFn, no_progress
from vani.ui.theme import PALETTE

COVER_SIZE = 1400  # px, square; well inside what phones and Explorer show


def prepare_cover(src: Path, dst: Path, size: int = COVER_SIZE) -> Path:
    """Centre-crop to a square, resize, save as JPEG (small, universally supported)."""
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = ImageOps.fit(img, (size, size), Image.Resampling.LANCZOS)
        dst = Path(dst).with_suffix(".jpg")
        img.save(dst, "JPEG", quality=90, optimize=True)
    return dst


def tag_mp3(path: Path, title: str, artist: str = "Vani Studio", album: str = "Vani Studio Soundscapes",
            cover: Path | None = None) -> None:
    """Write ID3v2.4 title/artist/album and, if given, the front cover image."""
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.setall("TIT2", [TIT2(encoding=3, text=title)])
    tags.setall("TPE1", [TPE1(encoding=3, text=artist)])
    tags.setall("TALB", [TALB(encoding=3, text=album)])
    if cover is not None:
        jpg = prepare_cover(Path(cover), Path(path).with_suffix(".cover.jpg"))
        try:
            tags.setall("APIC", [APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover",
                                      data=jpg.read_bytes())])
        finally:
            jpg.unlink(missing_ok=True)
    tags.save(path, v2_version=4)


def export_still_mp4(audio: Path, cover: Path, dst: Path, progress: ProgressFn = no_progress,
                     cancel: CancelToken | None = None) -> Path:
    """1080p MP4: the cover as a still image (padded with the window colour), AAC 192k audio."""
    dst = Path(dst)
    duration = ffmpeg_tools.probe_duration(audio)
    pad = PALETTE.bg_window.lstrip("#")
    partial = dst.with_name(dst.stem + ".partial" + dst.suffix)
    try:
        ffmpeg_tools.run_ffmpeg(
            ["-loop", "1", "-framerate", "1", "-i", cover, "-i", audio,
             "-map", "0:v", "-map", "1:a",
             "-vf", f"scale=1920:1080:force_original_aspect_ratio=decrease,"
                    f"pad=1920:1080:(ow-iw)/2:(oh-ih)/2:color=0x{pad},format=yuv420p",
             "-c:v", "libx264", "-tune", "stillimage", "-preset", "veryfast", "-r", "1",
             "-c:a", "aac", "-b:a", "192k", "-shortest", "-t", f"{duration:.3f}",
             "-movflags", "+faststart", partial],
            progress=progress, cancel=cancel, duration_s=duration, label="Making the video")
        partial.replace(dst)
    finally:
        partial.unlink(missing_ok=True)
    return dst


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.audio.packaging")
    parser.add_argument("audio", type=Path, help="an MP3 to tag (and turn into an MP4)")
    parser.add_argument("--cover", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--artist", default="Vani Studio")
    parser.add_argument("--album", default="Vani Studio Soundscapes")
    parser.add_argument("--mp4", action="store_true")
    args = parser.parse_args(argv)
    if args.audio.suffix.lower() == ".mp3":
        tag_mp3(args.audio, args.title or args.audio.stem, args.artist, args.album, args.cover)
        print(f"Tagged {args.audio}")
    if args.mp4:
        if not args.cover:
            parser.error("--mp4 needs --cover")
        print(f"Video: {export_still_mp4(args.audio, args.cover, args.audio.with_suffix('.mp4'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

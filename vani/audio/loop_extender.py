"""Module 1.4: turn 1-N short clips into one seamless 10-120 minute track.

How it works (fast and light on memory, even at 120 minutes):
1. Each clip is converted to 44.1 kHz stereo and made into a *seamless tile*:
   its tail is folded into its head with an equal-power (sin/cos) crossfade,
   so the tile can repeat with no click.
2. Tiles are shuffled (no clip twice in a row) and joined with equal-power
   crossfades into a ~5 minute *chunk*, which is folded seamless the same way.
3. FFmpeg repeats the chunk (-stream_loop) to the target length, adds the fade
   in/out, applies two-pass loudness normalisation and encodes MP3/FLAC/WAV.

CLI:
    python -m vani.audio.loop_extender clip.wav --minutes 60
    python -m vani.audio.loop_extender a.wav b.wav --minutes 2 --cover cover.png --title "Rain"
"""

from __future__ import annotations

import argparse
import math
import random
import shutil
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import soundfile as sf

from vani.audio import ffmpeg_tools
from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress, scaled

SAMPLE_RATE = 44100
CHUNK_SECONDS = 300.0  # ~5 min chunk that FFmpeg repeats
MAX_MINUTES = 120.0


@dataclass
class LoopSpec:
    sources: list[Path]
    target_minutes: float
    crossfade_s: float = 3.0
    shuffle: bool = True
    seed: int | None = None
    fade_in_s: float = 5.0
    fade_out_s: float = 10.0
    out_format: Literal["wav", "mp3", "flac"] = "mp3"
    loudness_lufs: float = -16.0
    true_peak_db: float = -1.5

    def validate(self) -> None:
        if not self.sources:
            raise ValueError("Pick at least one clip.")
        for src in self.sources:
            if not Path(src).is_file():
                raise FileNotFoundError(2, "Clip not found", str(src))
        if not 0 < self.target_minutes <= MAX_MINUTES:
            raise ValueError(f"Length must be between 0 and {MAX_MINUTES:g} minutes.")
        if not 1 <= self.crossfade_s <= 10:
            raise ValueError("Crossfade must be 1 to 10 seconds.")
        if self.fade_in_s < 0 or self.fade_out_s < 0:
            raise ValueError("Fades cannot be negative.")


def _equal_power(n: int) -> tuple[np.ndarray, np.ndarray]:
    """(fade_in, fade_out) curves of n samples; fade_in**2 + fade_out**2 == 1."""
    t = (np.arange(n, dtype=np.float32) + 0.5) / n
    return np.sin(t * np.pi / 2).astype(np.float32), np.cos(t * np.pi / 2).astype(np.float32)


def _cf_samples(n_total: int, crossfade_s: float, sr: int) -> int:
    return max(1, min(int(crossfade_s * sr), n_total // 3))


def make_seamless_tile(audio: np.ndarray, sr: int, crossfade_s: float) -> np.ndarray:
    """Fold the tail into the head so the result loops with no click.

    audio: (samples, channels) float32. Returns a tile crossfade_s shorter.
    The tile's last sample runs straight into audio[n-cf], which is where its
    first sample starts, so tile + tile is continuous.
    """
    n = audio.shape[0]
    cf = _cf_samples(n, crossfade_s, sr)
    fade_in, fade_out = _equal_power(cf)
    tile = audio[: n - cf].copy()
    tile[:cf] = audio[:cf] * fade_in[:, None] + audio[n - cf:] * fade_out[:, None]
    return tile


def crossfade_join(a: np.ndarray, b: np.ndarray, sr: int, crossfade_s: float) -> np.ndarray:
    cf = min(_cf_samples(a.shape[0], crossfade_s, sr), _cf_samples(b.shape[0], crossfade_s, sr))
    fade_in, fade_out = _equal_power(cf)
    mid = a[-cf:] * fade_out[:, None] + b[:cf] * fade_in[:, None]
    return np.concatenate([a[:-cf], mid, b[cf:]])


def tile_order(count: int, length: int, shuffle: bool, rng: random.Random) -> list[int]:
    """Indices of `length` tiles, never the same tile twice in a row (when count > 1),
    and the last differs from the first so the chunk can loop."""
    if count == 1:
        return [0] * length
    if not shuffle:
        return [i % count for i in range(length)]
    order: list[int] = []
    for _ in range(length):
        choices = [i for i in range(count) if not order or i != order[-1]]
        order.append(rng.choice(choices))
    if count >= 3 and length > 2 and order[-1] == order[0]:
        order[-1] = next(i for i in range(count) if i not in (order[0], order[-2]))
    return order


def _load_stereo(src: Path, work: Path, idx: int, cancel: CancelToken | None) -> np.ndarray:
    wav = work / f"src_{idx:02d}.wav"
    ffmpeg_tools.resample(src, wav, SAMPLE_RATE, 2, cancel=cancel)
    data, sr = sf.read(wav, dtype="float32", always_2d=True)
    assert sr == SAMPLE_RATE
    return data


def build_chunk(spec: LoopSpec, work: Path, progress: ProgressFn = no_progress,
                cancel: CancelToken | None = None) -> Path:
    """Steps 1-2: return a seamless WAV chunk (about CHUNK_SECONDS long, or the target if shorter)."""
    tiles = []
    for i, src in enumerate(spec.sources):
        if cancel:
            cancel.check()
        progress(int(i / len(spec.sources) * 60), f"Preparing clip {i + 1} of {len(spec.sources)}")
        audio = _load_stereo(Path(src), work, i, cancel)
        if audio.shape[0] < SAMPLE_RATE * spec.crossfade_s * 3:
            raise ValueError(f"{Path(src).name} is too short for a {spec.crossfade_s:g} s crossfade "
                             f"(needs at least {spec.crossfade_s * 3:g} s).")
        tiles.append(make_seamless_tile(audio, SAMPLE_RATE, spec.crossfade_s))

    progress(60, "Joining clips")
    target_s = spec.target_minutes * 60
    goal_s = min(CHUNK_SECONDS, target_s + spec.crossfade_s)
    avg_tile_s = float(np.mean([t.shape[0] for t in tiles])) / SAMPLE_RATE
    count = max(len(tiles), math.ceil(goal_s / max(avg_tile_s - spec.crossfade_s, 0.5)) + 1)
    if len(tiles) > 1 and count % len(tiles) == 1 and not spec.shuffle:
        count += 1  # keep the ends different when cycling in order
    order = tile_order(len(tiles), count, spec.shuffle, random.Random(spec.seed))

    chunk = tiles[order[0]]
    for idx in order[1:]:
        if cancel:
            cancel.check()
        chunk = crossfade_join(chunk, tiles[idx], SAMPLE_RATE, spec.crossfade_s)
    chunk = make_seamless_tile(chunk, SAMPLE_RATE, spec.crossfade_s)
    progress(90, "Writing loop chunk")
    out = work / "chunk.wav"
    sf.write(out, chunk, SAMPLE_RATE, subtype="FLOAT")
    progress(100, "Loop chunk ready")
    return out


def extend_loop(spec: LoopSpec, dst: Path, progress: ProgressFn = no_progress,
                cancel: CancelToken | None = None, job_id: str | None = None,
                keep_temp: bool = False) -> Path:
    """Build the full-length track at dst. Temp files go in temp/<job_id>/ and are
    deleted afterwards (unless keep_temp); a half-written dst is never left behind."""
    spec.validate()
    dst = Path(dst).with_suffix("." + spec.out_format)
    dst.parent.mkdir(parents=True, exist_ok=True)
    job_id = job_id or f"loop-{uuid.uuid4().hex[:8]}"
    work = paths.job_temp_dir(job_id)
    partial = dst.with_name(dst.stem + ".partial" + dst.suffix)
    try:
        chunk = build_chunk(spec, work, scaled(progress, 0, 35), cancel)
        chunk_s = sf.info(str(chunk)).duration
        target_s = spec.target_minutes * 60
        loops = max(0, math.ceil(target_s / chunk_s) - 1)

        progress(35, "Measuring loudness")
        measured = ffmpeg_tools.loudnorm_measure(chunk, spec.loudness_lufs, spec.true_peak_db, cancel=cancel)

        filters = []
        if spec.fade_in_s > 0:
            filters.append(f"afade=t=in:st=0:d={spec.fade_in_s}")
        if spec.fade_out_s > 0:
            filters.append(f"afade=t=out:st={max(0.0, target_s - spec.fade_out_s):.3f}:d={spec.fade_out_s}")
        filters.append(ffmpeg_tools.loudnorm_filter(measured, spec.loudness_lufs, spec.true_peak_db))
        filters.append("alimiter=limit=0.84:level=false")  # hard ceiling ~ -1.5 dBTP after loudnorm
        ffmpeg_tools.run_ffmpeg(
            ["-stream_loop", str(loops), "-i", chunk, "-t", f"{target_s:.3f}",
             "-af", ",".join(filters), "-ar", str(SAMPLE_RATE), "-ac", "2",
             *ffmpeg_tools.codec_args(partial), partial],
            progress=scaled(progress, 40, 100), cancel=cancel, duration_s=target_s,
            label="Building the long track")
        partial.replace(dst)
        progress(100, "Done")
        return dst
    finally:
        partial.unlink(missing_ok=True)
        if not keep_temp:
            shutil.rmtree(work, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vani.audio.loop_extender",
                                     description="Make a seamless long track from short clips.")
    parser.add_argument("sources", nargs="+", type=Path, help="one or more audio clips")
    parser.add_argument("--minutes", type=float, default=60)
    parser.add_argument("--crossfade", type=float, default=3.0)
    parser.add_argument("--no-shuffle", action="store_true")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--format", choices=["mp3", "flac", "wav"], default="mp3")
    parser.add_argument("-o", "--output", type=Path, help="output file (default: outputs/<name>_<N>min.mp3)")
    parser.add_argument("--cover", type=Path, help="cover image to embed (MP3 only)")
    parser.add_argument("--title")
    parser.add_argument("--artist", default="Vani Studio")
    parser.add_argument("--album", default="Vani Studio Soundscapes")
    parser.add_argument("--mp4", action="store_true", help="also export a 1080p still-image MP4 (needs --cover)")
    args = parser.parse_args(argv)

    from vani.audio import packaging  # noqa: PLC0415

    stem = args.sources[0].stem
    out = args.output or paths.runtime_dir("outputs") / f"{stem}_{args.minutes:g}min.{args.format}"
    spec = LoopSpec(sources=args.sources, target_minutes=args.minutes, crossfade_s=args.crossfade,
                    shuffle=not args.no_shuffle, seed=args.seed, out_format=args.format)

    def show(pct: int, label: str = "") -> None:
        print(f"\r{pct:3d}%  {label:<40}", end="", flush=True)

    out = extend_loop(spec, out, progress=show)
    print()
    if args.format == "mp3":
        packaging.tag_mp3(out, title=args.title or stem, artist=args.artist, album=args.album,
                          cover=args.cover)
    if args.mp4:
        if not args.cover:
            parser.error("--mp4 needs --cover")
        mp4 = packaging.export_still_mp4(out, args.cover, out.with_suffix(".mp4"), progress=show)
        print(f"\nVideo: {mp4}")
    print(f"Done: {out}  ({ffmpeg_tools.probe_duration(out):.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""--recite: speak a verse with a Phase 2 voice and save it as a WAV.

    VaniStudioCLI.exe --recite "Gayatri mantra" --lang sa
    python -m vani.app --recite "ॐ नमः शिवाय ॥" --lang sa --style chant --takes 3
    python -m vani.app --recite verse.txt --lang ta --engine indicf5 --voice parler-jaya --whole-verse

The text can be a preset name, a .txt file, or the verse itself. Each take is
one full recitation with its own seed, so you can keep the best. With one
take, the round also becomes a finished japa track (vani/audio/recitation.py):
    --repeats 108 --gap 2 --speed 0.85 --bed soundscapesain.wav --mp4
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from vani.core import paths
from vani.core.cancel import CancelToken, ProgressFn, no_progress
from vani.engines._hf_common import OUTPUT_SR, pick_seed
from vani.engines.base_engine import TtsRequest
from vani.text import indic, presets, pronounce

PAUSE_S = {"danda": 0.6, "line": 0.6, "double": 1.2}
FADE_S = 0.008  # a few ms fade at each cut, so no click is heard
TTS_ENGINES = ("indic-parler-tts", "indicf5")


@dataclass
class ReciteOptions:
    text: str
    lang: str
    engine: str = "indic-parler-tts"
    voice: str | None = None
    style: str = "calm"
    seed: int | None = None
    takes: int = 1
    whole_verse: bool = False
    speed: float = 1.0  # IndicF5 native pace
    pause_danda_s: float = PAUSE_S["danda"]
    pause_double_s: float = PAUSE_S["double"]
    out_dir: Path | None = None
    name: str | None = None
    description: str | None = None  # Parler: a voice profile's own words
    profile: str | None = None      # voice profile id (names the takes)


@dataclass
class ReciteResult:
    wav_paths: list[Path]
    seeds: list[int]
    seconds: list[float]
    warning: str | None = None
    meta: dict = field(default_factory=dict)


def resolve_text(arg: str) -> tuple[str, str | None]:
    """(verse text, preset name or None) for a preset name, a .txt path or literal text."""
    for v in presets.PRESETS + (presets.HINDI_SAMPLE,):
        if arg.strip().lower() == v.name.lower():
            return v.text, v.name
    p = Path(arg)
    if p.suffix.lower() == ".txt" and p.is_file():
        return p.read_text(encoding="utf-8"), p.stem
    return arg, None


def file_stem(text: str) -> str:
    """A file name from a verse: letters and vowel signs kept (Devanagari, Tamil), the rest "_"."""
    import re  # noqa: PLC0415
    import unicodedata  # noqa: PLC0415

    keep = "".join(c if unicodedata.category(c)[0] in "LMN" else "_" for c in text.lower())
    return re.sub(r"_+", "_", keep)[:40].strip("_") or "recitation"


def take_name(stem: str, opts: ReciteOptions, seed: int) -> str:
    """Parler takes carry their style, IndicF5 takes their voice, so different
    takes with the same seed never overwrite each other."""
    if opts.profile:
        extra = opts.profile
    else:
        extra = opts.style if opts.engine == "indic-parler-tts" else (opts.voice or "default")
    return f"{stem}_{opts.engine}_{opts.lang}_{file_stem(extra)}_s{seed}"


def units(text: str, lang: str, whole_verse: bool) -> list[indic.Segment]:
    """What is spoken in one call each: half-lines, or whole verses."""
    segs = indic.split_segments(pronounce.apply(text, lang), lang)
    return indic.verses(segs) if whole_verse else segs


def _fade(a: np.ndarray) -> np.ndarray:
    n = min(int(FADE_S * OUTPUT_SR), len(a) // 2)
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n, dtype=np.float32)[:, None]
        a = a.copy()
        a[:n] *= ramp
        a[-n:] *= ramp[::-1]
    return a


def join(pieces: list[tuple[np.ndarray, str]], pause_danda_s: float, pause_double_s: float) -> np.ndarray:
    """Speech pieces (samples, 2) joined with breath pauses; the last pause is kept off."""
    out = []
    for i, (audio, end) in enumerate(pieces):
        out.append(_fade(audio.astype(np.float32)))
        if i < len(pieces) - 1:
            pause = pause_double_s if end == "double" else pause_danda_s
            out.append(np.zeros((int(pause * OUTPUT_SR), 2), np.float32))
    return np.concatenate(out) if out else np.zeros((0, 2), np.float32)


def recite(opts: ReciteOptions, engine, progress: ProgressFn = no_progress,
           cancel: CancelToken | None = None) -> ReciteResult:
    """Speak opts.text with a loaded TTS engine (from ModelManager), once per take."""
    cancel = cancel or CancelToken()
    if not 1 <= opts.takes <= 5:
        raise ValueError("Takes must be 1 to 5.")
    warning = indic.check_language(opts.text, opts.lang)
    parts = units(opts.text, opts.lang, opts.whole_verse)
    if not parts:
        raise ValueError("There is no text to recite.")
    out_dir = opts.out_dir or paths.runtime_dir("outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = file_stem(opts.name or parts[0].text)
    base_seed = pick_seed(opts.seed)
    total = opts.takes * len(parts)
    result = ReciteResult([], [], [], warning, {"engine": opts.engine, "lang": opts.lang, "voice": opts.voice,
                                                 "style": opts.style, "profile": opts.profile, "units": len(parts),
                                                 "whole_verse": opts.whole_verse})
    start = time.monotonic()
    for take in range(opts.takes):
        seed = base_seed + take * 1000
        pieces = []
        for i, part in enumerate(parts):
            cancel.check()
            done = take * len(parts) + i
            progress(int(done / total * 95), f"Take {take + 1}: line {i + 1} of {len(parts)}")
            res = engine.synthesize(TtsRequest(part.text, opts.lang, opts.voice, opts.style, seed + i, opts.speed,
                                               opts.description),
                                    cancel=cancel)
            audio, _ = sf.read(res.wav_path, dtype="float32", always_2d=True)
            if audio.shape[1] == 1:
                audio = np.repeat(audio, 2, axis=1)
            pieces.append((audio, part.end))
            result.meta["peak_vram_gb"] = max(result.meta.get("peak_vram_gb") or 0, res.meta.get("peak_vram_gb") or 0)
        wav = join(pieces, opts.pause_danda_s, opts.pause_double_s)
        name = take_name(stem, opts, seed)
        dst = out_dir / (f"{name}.wav" if opts.takes == 1 else f"{name}_take{take + 1}.wav")
        tmp = dst.with_name(dst.name + ".partial")
        sf.write(tmp, wav, OUTPUT_SR, subtype="PCM_16", format="WAV")
        tmp.replace(dst)
        result.wav_paths.append(dst)
        result.seeds.append(seed)
        result.seconds.append(round(len(wav) / OUTPUT_SR, 2))
    result.meta["seconds_taken"] = round(time.monotonic() - start, 1)
    progress(100, "Done")
    return result


def recite_cli(text_arg: str, lang: str, engine_id: str | None = None, voice: str | None = None,
               style: str = "calm", seed: int | None = None, takes: int = 1,
               whole_verse: bool = False, speed: float | None = None, repeats: int = 1, gap: float = 2.0,
               bed: Path | None = None, bed_db: float = -22.0, cover: Path | None = None,
               title: str | None = None, mp4: bool = False, out_format: str = "mp3",
               profile: str | None = None) -> int:
    from vani.core import config  # noqa: PLC0415
    from vani.core.logging_setup import friendly_error, setup_logging  # noqa: PLC0415
    from vani.core.model_manager import get_model_manager  # noqa: PLC0415

    paths.ensure_dirs()
    setup_logging()
    config.apply_cache_env()
    pronounce.write_example()
    description = None
    if profile:
        from vani.voice import profiles as vp  # noqa: PLC0415

        try:
            prof = vp.find(profile, lang)
        except KeyError as exc:
            print(exc.args[0])
            return 2
        engine_id, description = prof.engine, prof.tts_fields()["description"]
        voice, style = prof.tts_fields()["voice"], prof.tts_fields()["style"]
        speed = prof.speed if speed is None else speed
        profile = prof.id
    speed = 1.0 if speed is None else speed
    engine_id = engine_id or "indic-parler-tts"
    from vani.engines import registry  # noqa: PLC0415

    voices = [s.id for s in registry.list_specs() if s.domain == "tts"]
    if engine_id not in voices:
        print(f"--recite works with {', '.join(voices)}, not {engine_id!r}.")
        return 2
    if lang not in indic.LANGS:
        print(f"--lang must be one of: {', '.join(indic.LANGS)} (Sanskrit, Hindi, Tamil).")
        return 2
    if not 0.75 <= speed <= 1.0:
        print("--speed must be 0.75 to 1.0 (0.85 = a little slower).")
        return 2
    from vani.audio.recitation import RecitationSpec, make_track  # noqa: PLC0415

    text, name = resolve_text(text_arg)
    # IndicF5 can speak slower itself (more natural); Parler's take is stretched afterwards.
    voice_speed, track_speed = (speed, 1.0) if engine_id == "indicf5" else (1.0, speed)
    opts = ReciteOptions(text, lang, engine_id, voice, style, seed, takes, whole_verse, voice_speed, name=name,
                         description=description, profile=profile)
    track = None
    if takes == 1:
        track = RecitationSpec(Path("."), track_speed, repeats, gap, Path(bed) if bed else None, bed_db,
                               out_format=out_format)
        try:  # check the track settings before the voice spends a minute loading
            track.validate(need_round=False)
        except (ValueError, OSError) as exc:
            print(f"Cannot build the track: {exc}")
            return 2
    elif repeats > 1 or bed or mp4:
        print("Note: with several takes only the takes are saved. Pick one, then run again with its --seed.")
    print(f"Reciting {len(units(text, lang, whole_verse))} piece(s) in {indic.LANGS[lang]} with {engine_id}"
          f" ({'whole verses' if whole_verse else 'half-lines'}, "
          + (f"profile {profile}" if profile else f"style {style}") + f", {takes} take(s)).")
    mm = get_model_manager()
    t0 = time.monotonic()
    try:
        engine = mm.acquire(engine_id)
        load_s = time.monotonic() - t0
        last = {"pct": -10}

        def progress(pct: int, label: str = "") -> None:
            if pct >= last["pct"] + 10 or pct == 100:
                last["pct"] = pct
                print(f"  {pct:3d}%  {label}", flush=True)

        res = recite(opts, engine, progress)
        mm.release_all()  # hand the GPU back before the FFmpeg work
        if track is not None:
            track.round_wav = res.wav_paths[0]
            verse_title = title or name or indic.split_segments(text, lang)[0].text
            subtitle = f"{repeats}× · {indic.LANGS[lang]}" if repeats > 1 else indic.LANGS[lang]
            last["pct"] = -10
            print(f"Building the track ({repeats}x, speed {speed:g}x"
                  + (f", soundscape {Path(bed).name}" if bed else "") + ")...")
            done = make_track(track, res.wav_paths[0].with_name(f"{res.wav_paths[0].stem}_{repeats}x"),
                              verse_title, Path(cover) if cover else None, subtitle, mp4, progress)
    except Exception as exc:  # noqa: BLE001 - CLI: one clear message, details in the log
        import logging  # noqa: PLC0415

        title, detail = friendly_error(exc)
        logging.getLogger(__name__).error("Recite failed:\n%s", detail)
        print(f"Failed: {title}\n(Details are in the log: {paths.runtime_dir('logs')})")
        return 1
    finally:
        mm.release_all()
    if res.warning:
        print(f"Note: {res.warning}")
    peak = res.meta.get("peak_vram_gb")
    print(f"Loaded in {load_s:.0f} s, spoke in {res.meta['seconds_taken']:.0f} s"
          + (f", GPU memory peak {peak:.2f} GB" if peak else "") + ".")
    for p, s, secs in zip(res.wav_paths, res.seeds, res.seconds):
        print(f"  {p}  ({secs:.1f} s, seed {s})")
    if track is not None:
        print(f"Track: {done.audio}  ({done.seconds / 60:.1f} min)")
        print(f"Cover: {done.cover}")
        if done.mp4:
            print(f"Video: {done.mp4}")
    return 0

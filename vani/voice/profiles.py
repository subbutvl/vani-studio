"""Module 3.3: voice profiles, the named voices the Mantras page offers.

A profile is a recipe for one voice:
  - Parler-TTS: a speaker, plus a style preset or your own description, and a speed.
  - IndicF5: a cloned voice, i.e. a 6-15 s clip of one person plus exactly what
    they say in it, and a speed (IndicF5 slows its own speech).

The built-in speakers and styles are ready-made profiles. Yours are kept in
models/custom/voices/profiles.json, next to each cloned voice's <id>.wav and
<id>.txt, so the folder can be copied to another PC. A cloned voice needs a
consent tick: IndicF5's terms allow copying only voices you have permission for.

    python -m vani.voice.profiles                 # list them
    python -m vani.voice.profiles --check clip.wav
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import unicodedata
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from vani.core import paths

PARLER, INDICF5 = "indic-parler-tts", "indicf5"
ENGINE_NAMES = {PARLER: "Parler-TTS", INDICF5: "IndicF5"}
DEFAULT_SPEED = 0.85
CLIP_MIN_S, CLIP_MAX_S = 6.0, 15.0
CLIP_SR = 24000           # IndicF5's own rate: clips are kept as 24 kHz mono WAV
MAX_DESCRIPTION = 600
PROFILES_FILE = "profiles.json"


@dataclass
class VoiceProfile:
    id: str
    name: str
    engine: str                    # PARLER | INDICF5
    lang: str = ""                 # "sa" | "ta" | "hi"; "" = any language (a cloned voice)
    speaker: str | None = None     # Parler speaker
    style: str | None = None       # Parler style preset, when no own description
    description: str | None = None  # Parler: your own words; {speaker} is filled in
    voice: str | None = None       # IndicF5: the voice file id in models/custom/voices
    speed: float = DEFAULT_SPEED
    consent: bool = False
    builtin: bool = False
    created: str = ""

    @property
    def engine_name(self) -> str:
        if self.engine in ENGINE_NAMES:
            return ENGINE_NAMES[self.engine]
        try:
            from vani.engines import registry  # noqa: PLC0415

            return registry.get_spec(self.engine).display_name or self.engine
        except Exception:  # noqa: BLE001
            return self.engine

    @property
    def label(self) -> str:
        """How the Mantras page lists it."""
        return f"{self.name}  ({self.engine_name}{'' if self.builtin else ', yours'})"

    def speaks(self, lang: str) -> bool:
        return self.lang in ("", lang)

    def key(self) -> tuple:
        """Everything about the profile that changes how it sounds."""
        return (self.engine, self.speaker, self.style, self.description, self.voice, self.speed)

    def tts_fields(self) -> dict:
        """voice, style and description for TtsRequest / ReciteOptions."""
        if self.engine != INDICF5:  # Parler, built-in or your own Parler model
            return {"voice": self.speaker, "style": self.style or "calm", "description": self.description}
        return {"voice": self.voice, "style": "calm", "description": None}


# ---------- built-in profiles ----------

def _builtin() -> list[VoiceProfile]:
    from vani.engines.indicf5_engine import builtin_voices  # noqa: PLC0415
    from vani.engines.parler_engine import SPEAKERS, STYLES  # noqa: PLC0415

    out = []
    for lang, speakers in SPEAKERS.items():
        for sp in speakers:
            for style in STYLES:
                out.append(VoiceProfile(f"parler-{sp.lower()}-{style}", f"{sp}, {style}", PARLER, lang,
                                        speaker=sp, style=style, builtin=True))
    for spec in own_parler_models():  # your own Parler models: every speaker and style too
        for lang in spec.languages:
            for sp in SPEAKERS.get(lang, ()):
                for style in STYLES:
                    out.append(VoiceProfile(f"{spec.id}-{sp.lower()}-{style}", f"{sp}, {style}", spec.id, lang,
                                            speaker=sp, style=style, builtin=True))
    for v in builtin_voices():
        sp = v.removeprefix("parler-").capitalize()
        lang = next(lg for lg, names in SPEAKERS.items() if sp in names)
        langs = (lang, "sa") if lang == "hi" else (lang,)  # IndicF5 Sanskrit is an experiment
        for lg in langs:
            out.append(VoiceProfile(f"indicf5-{v}" + ("" if lg == lang else f"-{lg}"), f"{sp}, copied voice",
                                    INDICF5, lg, voice=v, builtin=True))
    return out


def own_parler_models() -> list:
    """Parler-TTS models you added (BYOM), turned on."""
    from vani.engines import registry  # noqa: PLC0415

    return [s for s in registry.list_specs() if s.domain == "tts" and not registry.is_builtin(s.id)
            and s.class_path.endswith(":ParlerTtsEngine")]


def is_parler(engine: str) -> bool:
    return engine == PARLER or engine in {s.id for s in own_parler_models()}


# ---------- your profiles ----------

def profiles_path() -> Path:
    return paths.voices_dir() / PROFILES_FILE


def _load_own() -> list[VoiceProfile]:
    p = profiles_path()
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8")).get("profiles", [])
    except (OSError, ValueError, AttributeError):
        return []
    names = {f.name for f in fields(VoiceProfile)}
    out = []
    for d in raw:
        if isinstance(d, dict) and d.get("id") and (d.get("engine") in ENGINE_NAMES or is_parler(d.get("engine"))):
            out.append(VoiceProfile(**{k: v for k, v in d.items() if k in names and k != "builtin"}))
    return out


def _write_own(profiles: list[VoiceProfile]) -> None:
    p = profiles_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": 1, "profiles": [{k: v for k, v in asdict(x).items() if k != "builtin"} for x in profiles]}
    tmp = p.with_name(p.name + ".partial")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if p.is_file():
        shutil.copy2(p, p.with_name(p.name + ".bak"))
    tmp.replace(p)


def _hand_made(own: list[VoiceProfile]) -> list[VoiceProfile]:
    """A .wav + .txt pair dropped into the voices folder by hand (before Phase 3)."""
    from vani.engines.indicf5_engine import builtin_voices  # noqa: PLC0415

    d = paths.voices_dir()
    if not d.is_dir():
        return []
    taken = {p.voice for p in own} | set(builtin_voices())
    return [VoiceProfile(f"indicf5-{w.stem}", w.stem, INDICF5, "", voice=w.stem, consent=True)
            for w in sorted(d.glob("*.wav")) if w.with_suffix(".txt").is_file() and w.stem not in taken]


def list_profiles(lang: str | None = None) -> list[VoiceProfile]:
    """Built-in profiles first, then yours (profiles.json, then hand-made voice files)."""
    own = _load_own()
    every = _builtin() + own + _hand_made(own)
    return [p for p in every if lang is None or p.speaks(lang)]


def get(profile_id: str) -> VoiceProfile:
    for p in list_profiles():
        if p.id == profile_id:
            return p
    raise KeyError(f"No voice profile {profile_id!r}.")


def find(name_or_id: str, lang: str | None = None) -> VoiceProfile:
    """By id, or by name (case ignored); used by --recite --profile."""
    cands = list_profiles(lang)
    for p in cands:
        if p.id == name_or_id:
            return p
    for p in cands:
        if p.name.lower() == name_or_id.strip().lower():
            return p
    raise KeyError(f"No voice profile {name_or_id!r}"
                   + (f" for {lang}" if lang else "") + ". See:  python -m vani.voice.profiles")


def slug(name: str) -> str:
    s = "".join(c if unicodedata.category(c)[0] in "LN" else "-" for c in name.strip().lower())
    s = re.sub(r"-+", "-", s).strip("-")
    return (s or "voice")[:40]


def new_id(name: str) -> str:
    base = "my-" + slug(name)
    taken = {p.id for p in list_profiles()} | {p.voice for p in list_profiles() if p.voice}
    taken |= {w.stem for w in paths.voices_dir().glob("*.wav")} if paths.voices_dir().is_dir() else set()
    i, out = 2, base
    while out in taken:
        out, i = f"{base}-{i}", i + 1
    return out


def validate(p: VoiceProfile) -> None:
    from vani.engines.parler_engine import SPEAKERS, STYLES  # noqa: PLC0415
    from vani.text import indic  # noqa: PLC0415

    if p.builtin:
        raise ValueError("Built-in profiles cannot be changed. Make a copy and change that.")
    if not p.name.strip():
        raise ValueError("Give the voice a name.")
    if not 0.75 <= p.speed <= 1.0:
        raise ValueError("Speed must be 0.75 to 1.0.")
    if is_parler(p.engine):
        if p.lang not in SPEAKERS or p.speaker not in SPEAKERS[p.lang]:
            raise ValueError(f"Pick a Parler speaker for {indic.LANGS.get(p.lang, p.lang)}.")
        if p.description:
            if len(p.description) > MAX_DESCRIPTION:
                raise ValueError(f"The description is too long (keep it under {MAX_DESCRIPTION} letters).")
        elif p.style not in STYLES:
            raise ValueError("Pick a style, or describe the delivery in your own words.")
    elif p.engine == INDICF5:
        if not p.consent:
            raise ValueError("Tick \"This is my voice, or I have the speaker's permission\" first. "
                             "IndicF5's terms allow copying only voices you have permission for.")
        if p.lang and p.lang not in indic.LANGS:
            raise ValueError(f"Unknown language {p.lang!r}.")
    else:
        raise ValueError(f"Unknown engine {p.engine!r}.")


def save(p: VoiceProfile, clip: Path | None = None, transcript: str | None = None) -> VoiceProfile:
    """Add or replace one of your profiles. For a cloned voice, clip (a prepared
    24 kHz WAV, see prepare_clip) and transcript write its two voice files."""
    validate(p)
    if p.engine == INDICF5:
        p.voice = p.voice or p.id
        wav, txt = paths.voices_dir() / f"{p.voice}.wav", paths.voices_dir() / f"{p.voice}.txt"
        if clip is not None:
            check = check_clip(clip)
            if not check.ok:
                raise ValueError(" ".join(check.problems))
        elif not wav.is_file():
            raise ValueError("Import or record a clip of the voice first.")
        text = (transcript if transcript is not None else
                (txt.read_text(encoding="utf-8") if txt.is_file() else "")).strip()
        if not text:
            raise ValueError("Type exactly what is said in the clip. IndicF5 copies the voice from the clip "
                             "and its words together, so a missing or wrong transcript gives a wrong voice.")
        wav.parent.mkdir(parents=True, exist_ok=True)
        if clip is not None and Path(clip).resolve() != wav.resolve():
            tmp = wav.with_name(wav.name + ".partial")
            shutil.copyfile(clip, tmp)
            tmp.replace(wav)
        txt.write_text(text + "\n", encoding="utf-8")
    p.created = p.created or time.strftime("%Y-%m-%d %H:%M")
    own = [x for x in _load_own() if x.id != p.id]
    _write_own(own + [p])
    return p


def transcript_of(p: VoiceProfile) -> str:
    if p.engine != INDICF5 or not p.voice:
        return ""
    txt = paths.voices_dir() / f"{p.voice}.txt"
    return txt.read_text(encoding="utf-8").strip() if txt.is_file() else ""


def clip_of(p: VoiceProfile) -> Path | None:
    if p.engine != INDICF5 or not p.voice:
        return None
    wav = paths.voices_dir() / f"{p.voice}.wav"
    return wav if wav.is_file() else None


def delete(profile_id: str) -> list[Path]:
    """Remove one of your profiles; a cloned voice's files go to the Recycle Bin."""
    p = get(profile_id)
    if p.builtin:
        raise ValueError("Built-in profiles cannot be deleted.")
    files = []
    if p.engine == INDICF5 and p.voice:
        others = [x for x in list_profiles() if x.voice == p.voice and x.id != p.id]
        if not others:
            files = [f for f in (paths.voices_dir() / f"{p.voice}.wav", paths.voices_dir() / f"{p.voice}.txt")
                     if f.is_file()]
    if files:
        recycle(files)
    _write_own([x for x in _load_own() if x.id != profile_id])
    return files


def recycle(files: list[Path]) -> None:
    """Move files to the Windows Recycle Bin (elsewhere: a .deleted folder beside them)."""
    if os.name == "nt":
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                        ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted",
                        wintypes.BOOL), ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle",
                        wintypes.LPCWSTR)]

        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 16, 64, 1024
        op = SHFILEOPSTRUCTW(None, FO_DELETE, "\0".join(str(Path(f).resolve()) for f in files) + "\0\0", None,
                             FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
        if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0:
            return
    for f in files:  # no Recycle Bin: keep the files out of the way instead
        dst = Path(f).parent / ".deleted"
        dst.mkdir(exist_ok=True)
        shutil.move(str(f), dst / Path(f).name)


# ---------- clips ----------

@dataclass
class ClipCheck:
    seconds: float
    peak_db: float
    rms_db: float
    noise_db: float
    problems: list[str] = field(default_factory=list)   # any problem = the clip cannot be used
    warnings: list[str] = field(default_factory=list)   # it can be used, but may sound worse

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        return (f"{self.seconds:.1f} s, peak {self.peak_db:.1f} dB, level {self.rms_db:.0f} dB, "
                f"background {self.noise_db:.0f} dB")


def _db(x: float) -> float:
    import math  # noqa: PLC0415

    return 20 * math.log10(max(x, 1e-9))


def check_clip(wav: Path) -> ClipCheck:
    """Is this clip good enough for IndicF5 to copy the voice? Each problem says what to change."""
    import numpy as np  # noqa: PLC0415
    import soundfile as sf  # noqa: PLC0415

    audio, sr = sf.read(wav, dtype="float32", always_2d=True)
    mono = audio.mean(axis=1) if audio.size else np.zeros(1, np.float32)
    secs = len(mono) / sr
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    rms = float(np.sqrt(np.mean(mono ** 2))) if mono.size else 0.0
    frame = max(1, int(0.05 * sr))
    n = len(mono) // frame
    frames = np.sqrt(np.mean(mono[: n * frame].reshape(n, frame) ** 2, axis=1)) if n else np.array([rms])
    noise = float(np.percentile(frames, 5))  # the pauses between words
    c = ClipCheck(round(secs, 2), round(_db(peak), 1), round(_db(rms), 1), round(_db(noise), 1))
    if peak < 10 ** (-40 / 20):
        c.problems.append("Silent: nothing was recorded. Check that the right microphone is on.")
    elif c.rms_db < -35:
        c.problems.append("Too quiet: move closer to the microphone, or speak up.")
    if secs < CLIP_MIN_S:
        c.problems.append(f"Too short ({secs:.1f} s): record {CLIP_MIN_S:.0f} to {CLIP_MAX_S:.0f} s of speech.")
    elif secs > CLIP_MAX_S:
        c.problems.append(f"Too long ({secs:.1f} s): keep it to {CLIP_MAX_S:.0f} s or less, about one verse.")
    clipped = float(np.mean(np.abs(audio) >= 0.999)) if audio.size else 0.0
    if clipped > 0.0005:
        c.problems.append("Clipped: the recording is too loud and distorted. Record again a little further "
                          "from the microphone.")
    if not c.problems:
        if c.noise_db > -45 and c.rms_db - c.noise_db < 25:
            c.warnings.append("Background noise: IndicF5 copies the noise too. Record in a quieter room, or "
                              "import a clip made on a phone.")
        if c.peak_db > -1.0:
            c.warnings.append("Very loud: a little quieter would be safer.")
    return c


def prepare_clip(src: Path, dst: Path) -> ClipCheck:
    """Any audio file -> a 24 kHz mono WAV with the silence at both ends trimmed. Returns its check."""
    import numpy as np  # noqa: PLC0415
    import soundfile as sf  # noqa: PLC0415

    from vani.audio import ffmpeg_tools  # noqa: PLC0415

    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    raw = dst.with_name(dst.stem + "_raw.wav")
    ffmpeg_tools.resample(Path(src), raw, sr=CLIP_SR, channels=1)
    audio, sr = sf.read(raw, dtype="float32")
    raw.unlink(missing_ok=True)
    audio = trim(audio, sr)
    sf.write(dst, audio, sr, subtype="PCM_16")
    return check_clip(dst)


def trim(audio, sr: int, threshold_db: float = -45.0, margin_s: float = 0.15):
    """Drop the quiet start and end (keeps 150 ms of each). Quiet = 50 ms frames below threshold."""
    import numpy as np  # noqa: PLC0415

    frame = max(1, int(0.05 * sr))
    n = len(audio) // frame
    if n == 0:
        return audio
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    loud = np.flatnonzero(rms > 10 ** (threshold_db / 20))
    if loud.size == 0:
        return audio
    m = int(margin_s * sr)
    return audio[max(0, loud[0] * frame - m): min(len(audio), (loud[-1] + 1) * frame + m)]


def main(argv: list[str] | None = None) -> int:
    import argparse  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="python -m vani.voice.profiles", description=__doc__.split("\n")[0])
    ap.add_argument("--lang", choices=("sa", "ta", "hi"))
    ap.add_argument("--check", type=Path, help="check a clip for a cloned voice")
    a = ap.parse_args(argv)
    if a.check:
        c = prepare_clip(a.check, paths.job_temp_dir("clip-check") / "clip.wav")
        print(c.summary())
        for line in c.problems + c.warnings:
            print(" -", line)
        print("OK" if c.ok else "Not usable")
        return 0 if c.ok else 1
    for p in list_profiles(a.lang):
        print(f"{p.id:<28} {p.name:<24} {p.engine_name:<11} {p.lang or 'any':<4} "
              f"{'built-in' if p.builtin else 'yours'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

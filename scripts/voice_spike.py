"""P2-1 voice spike: speak the starter verses with both Indic voice engines.

Runs in the voice helper environment (build/sb-parler), NOT the app's .venv,
because Parler-TTS and IndicF5 need transformers 4.46 while the app uses 5.x:

    build\\sb-parler\\Scripts\\python.exe scripts\\voice_spike.py [--out outputs\\voice-spike]

For each engine it loads the model once, speaks each verse segment by segment
(split with vani.text.indic), joins the pieces with breath pauses, and writes a
WAV plus a line of timing and peak GPU memory to results.json. Models must
already be in models/hf (python -m vani.tools.download_models phase2).
"""

from __future__ import annotations

import argparse
import gc
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "models" / "hf" / "hub"
os.environ.update(HF_HOME=str(ROOT / "models" / "hf"), HF_HUB_CACHE=str(HUB), HF_HUB_OFFLINE="1",
                  TRANSFORMERS_OFFLINE="1", TORCH_HOME=str(ROOT / "models" / "torch"),
                  # IndicF5 wraps its vocoder in torch.compile, which needs Triton (not on
                  # Windows). Disabling dynamo makes torch.compile a no-op.
                  TORCHDYNAMO_DISABLE="1")


def _load(name: str):
    """Import a pure-Python vani module by path (the helper env has no app packages)."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "vani" / "text" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


indic = _load("indic")
presets = _load("presets")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
PAUSE_S = {"short": 0.6, "long": 1.4}  # half-verse / full verse breath

VERSES = {
    "sa": presets.by_name("Gayatri mantra"),
    "ta": presets.by_name("Thirukkural 1"),
    "hi": presets.HINDI_SAMPLE,
}
PARLER_SPEAKER = {"sa": "Aryan", "ta": "Jaya", "hi": "Divya"}


def join(pieces: list[tuple[np.ndarray, str]], sr: int) -> np.ndarray:
    out = []
    for audio, pause in pieces:
        out.append(audio.astype(np.float32))
        out.append(np.zeros(int(PAUSE_S[pause] * sr), np.float32))
    wav = np.concatenate(out)
    peak = float(np.abs(wav).max())
    return wav * (0.89 / peak) if peak > 0 else wav  # -1 dBFS peak, so clips compare fairly by ear


def gpu_reset():
    gc.collect()
    if DEVICE == "cuda":
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()


def gpu_peak_gb() -> float:
    return round(torch.cuda.max_memory_allocated() / 1e9, 2) if DEVICE == "cuda" else 0.0


def run_parler(out: Path, results: list) -> dict[str, tuple[Path, str]]:
    """Returns {lang: (first segment wav, its text)}: reference clips for IndicF5."""
    from parler_tts import ParlerTTSForConditionalGeneration  # noqa: PLC0415
    from transformers import AutoTokenizer  # noqa: PLC0415

    gpu_reset()
    t0 = time.perf_counter()
    model = ParlerTTSForConditionalGeneration.from_pretrained(
        "ai4bharat/indic-parler-tts", torch_dtype=torch.float16 if DEVICE == "cuda" else torch.float32).to(DEVICE)
    tok = AutoTokenizer.from_pretrained("ai4bharat/indic-parler-tts")
    desc_tok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    sr = model.config.sampling_rate
    load_s = time.perf_counter() - t0
    refs = {}
    for lang, verse in VERSES.items():
        speaker = PARLER_SPEAKER[lang]
        desc = (f"{speaker} speaks slowly and calmly in a devotional, reverent tone. "
                "The recording is very clear and close-up, with no background noise.")
        d = desc_tok(desc, return_tensors="pt").to(DEVICE)
        segs = indic.split_segments(verse.text, lang)
        t1 = time.perf_counter()
        pieces = []
        for i, seg in enumerate(segs):
            p = tok(seg.text, return_tensors="pt").to(DEVICE)
            torch.manual_seed(1234 + i)
            gen = model.generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                                 prompt_input_ids=p.input_ids, prompt_attention_mask=p.attention_mask)
            audio = gen.to(torch.float32).cpu().numpy().squeeze()
            pieces.append((audio, seg.pause_kind))
            if i == 0:
                ref = out / f"_ref_{lang}.wav"
                sf.write(ref, audio, sr)
                refs[lang] = (ref, seg.text)
        wav = join(pieces, sr)
        path = out / f"parler_{lang}_{speaker.lower()}.wav"
        sf.write(path, wav, sr)
        gen_s = time.perf_counter() - t1
        results.append(dict(engine="indic-parler-tts", lang=lang, speaker=speaker, file=path.name,
                            segments=len(segs), audio_s=round(len(wav) / sr, 1), gen_s=round(gen_s, 1),
                            load_s=round(load_s, 1), peak_vram_gb=gpu_peak_gb()))
        print(results[-1], flush=True)
    del model
    gpu_reset()
    return refs


def _soundfile_load(path, *args, **kwargs):
    """torchaudio 2.9+ reads files only through TorchCodec (an extra native
    package). IndicF5 only loads its reference WAV, so soundfile does the job."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return torch.from_numpy(data.T.copy()), sr


def run_indicf5(out: Path, results: list, refs: dict[str, tuple[Path, str]]) -> None:
    import torchaudio  # noqa: PLC0415
    from transformers import AutoModel  # noqa: PLC0415

    torchaudio.load = _soundfile_load

    gpu_reset()
    t0 = time.perf_counter()
    model = AutoModel.from_pretrained("ai4bharat/IndicF5", trust_remote_code=True)
    model = model.to(DEVICE)
    load_s = time.perf_counter() - t0
    sr = 24000
    # IndicF5 has no Sanskrit. "sa" is tried anyway with the Hindi reference
    # voice (same script), to hear how far it is from usable.
    plan = [("ta", "ta"), ("hi", "hi"), ("sa", "hi")]
    for lang, ref_lang in plan:
        if ref_lang not in refs:
            continue
        ref_wav, ref_text = refs[ref_lang]
        segs = indic.split_segments(VERSES[lang].text, lang)
        t1 = time.perf_counter()
        pieces = []
        for seg in segs:
            audio = model(seg.text, ref_audio_path=str(ref_wav), ref_text=ref_text)
            audio = np.asarray(audio)
            if audio.dtype == np.int16:
                audio = audio.astype(np.float32) / 32768.0
            pieces.append((audio, seg.pause_kind))
        wav = join(pieces, sr)
        tag = "_experimental" if lang == "sa" else ""
        path = out / f"indicf5_{lang}{tag}.wav"
        sf.write(path, wav, sr)
        results.append(dict(engine="indicf5", lang=lang, ref_voice=f"parler {PARLER_SPEAKER[ref_lang]}",
                            file=path.name, segments=len(segs), audio_s=round(len(wav) / sr, 1),
                            gen_s=round(time.perf_counter() - t1, 1), load_s=round(load_s, 1),
                            peak_vram_gb=gpu_peak_gb()))
        print(results[-1], flush=True)
    del model
    gpu_reset()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "outputs" / "voice-spike"))
    ap.add_argument("--only", choices=["parler", "indicf5"])
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results: list = []
    refs: dict = {}
    if args.only != "indicf5":
        refs = run_parler(out, results)
    else:
        refs = {lang: (out / f"_ref_{lang}.wav", indic.split_segments(VERSES[lang].text, lang)[0].text)
                for lang in ("ta", "hi") if (out / f"_ref_{lang}.wav").exists()}
    if args.only != "parler":
        run_indicf5(out, results, refs)
    (out / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(results)} clips to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

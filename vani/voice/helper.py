"""The voice helper process: loads one Indic voice model and speaks on request.

Started by vani.voice.client (never by hand, except for debugging):
    python -m vani.voice.helper            (from source)
    VaniStudioCLI.exe --voice-helper       (built app)

Protocol: one JSON object per line. Requests arrive on stdin, replies leave on
stdout. Everything the libraries print is sent to stderr, so stdout carries
only replies. Each reply has "ok": true/false; errors add "error" (plain
English) and "kind".

    {"cmd": "ping"}
    {"cmd": "load", "engine": "parler"|"indicf5", "device": "cuda", "dtype": "float16"}
    {"cmd": "speak", "text": ..., "lang": ..., "voice": ..., "style": ..., "seed": 1, "out": "x.wav",
     "ref_wav": ..., "ref_text": ...}          (ref_* for IndicF5 only)
    {"cmd": "unload"}
    {"cmd": "quit"}

Quitting the process is what guarantees the GPU memory is given back.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback

# GPU memory each model needs on the RTX 4050 (measured peak + headroom), in GB.
EST_VRAM_GB = {"parler": 2.6, "indicf5": 1.9}
PARLER_REPO = "ai4bharat/indic-parler-tts"
INDICF5_REPO = "ai4bharat/IndicF5"
INDICF5_SR = 24000


class HelperError(Exception):
    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def _prepare_environment() -> None:
    """Before any AI import: voice packages first on sys.path, model cache, offline mode."""
    from vani.core import config, paths  # noqa: PLC0415 - stdlib only

    libs = paths.voice_libs_dir()
    if not libs.is_dir():
        raise HelperError(f"The voice packages are missing ({libs}). Build them with "
                          r"scripts\build_voice_libs.ps1 (see docs/MODELS.md).", "missing_libs")
    sys.path.insert(0, str(libs))
    cfg = config.load_config()
    config.apply_cache_env(offline=cfg.offline)
    if cfg.offline:
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
    # IndicF5 wraps its vocoder in torch.compile, which needs Triton (not on Windows).
    os.environ["TORCHDYNAMO_DISABLE"] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")


def _soundfile_load(path, *args, **kwargs):
    """torchaudio 2.9+ reads files only through TorchCodec; IndicF5 only reads its
    reference WAV, so soundfile does the job."""
    import soundfile as sf  # noqa: PLC0415
    import torch  # noqa: PLC0415

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return torch.from_numpy(data.T.copy()), sr


class Voices:
    """Holds at most one loaded model."""

    def __init__(self) -> None:
        self.name: str | None = None
        self.model: str | None = None
        self.device = "cuda"
        self.dtype = "float16"
        self.objs: dict = {}

    # ------------------------------------------------------------------ load
    def load(self, engine: str, device: str = "cuda", dtype: str = "float16", model: str | None = None) -> dict:
        """model: your own Parler-TTS model (a folder or repo id), else the built-in one."""
        if engine not in EST_VRAM_GB:
            raise HelperError(f"Unknown voice engine {engine!r}.", "bad_request")
        if model and engine != "parler":
            raise HelperError("Only Parler-TTS models can be your own.", "bad_request")
        if self.name == engine and self.model == model:
            return {"engine": engine, "already_loaded": True}
        self.unload()
        import torch  # noqa: PLC0415

        if device.startswith("cuda"):
            if not torch.cuda.is_available():
                raise HelperError("No CUDA GPU is visible. Check the NVIDIA driver.", "no_gpu")
            free = torch.cuda.mem_get_info(0)[0] / 2**30
            if free < EST_VRAM_GB[engine]:
                raise HelperError(f"This voice needs about {EST_VRAM_GB[engine]:.1f} GB of GPU memory but only "
                                  f"{free:.1f} GB is free. Close other GPU programs and try again.", "vram")
            torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        from vani.core import config, paths  # noqa: PLC0415

        kw = {"cache_dir": str(paths.hf_home() / "hub"), "local_files_only": config.load_config().offline}
        try:
            if engine == "parler":
                self._load_parler(device, dtype, kw, model or PARLER_REPO)
            else:
                self._load_indicf5(device, kw)
        except OSError as exc:  # transformers' "couldn't find ... in the cached files"
            raise HelperError(f"The {engine} model is not fully downloaded. Run:  python -m "
                              f"vani.tools.download_models phase2   ({exc.__class__.__name__}: "
                              f"{str(exc)[:200]})", "not_downloaded") from exc
        self.name, self.device, self.dtype, self.model = engine, device, dtype, model
        return {"engine": engine, "load_s": round(time.perf_counter() - t0, 1), "vram": _vram()}

    def _load_parler(self, device: str, dtype: str, kw: dict, repo: str = PARLER_REPO) -> None:
        import torch  # noqa: PLC0415
        from parler_tts import ParlerTTSForConditionalGeneration  # noqa: PLC0415
        from transformers import AutoTokenizer  # noqa: PLC0415

        tdtype = torch.float16 if (device.startswith("cuda") and dtype == "float16") else torch.float32
        model = ParlerTTSForConditionalGeneration.from_pretrained(repo, torch_dtype=tdtype, use_safetensors=True,
                                                                  **kw).to(device)
        model.eval()
        self.objs = {
            "model": model,
            "tok": AutoTokenizer.from_pretrained(repo, **kw),
            "desc_tok": AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path, **kw),
            "sr": int(model.config.sampling_rate),
        }

    def _load_indicf5(self, device: str, kw: dict) -> None:
        import torchaudio  # noqa: PLC0415
        from transformers import AutoModel  # noqa: PLC0415

        torchaudio.load = _soundfile_load
        model = AutoModel.from_pretrained(INDICF5_REPO, trust_remote_code=True, **kw)
        _load_indicf5_weights(model, kw)
        model = model.to(device)
        model.eval()
        self.objs = {"model": model, "sr": INDICF5_SR}

    def unload(self) -> dict:
        was, self.name = self.name, None
        self.objs.clear()
        import gc  # noqa: PLC0415

        gc.collect()
        if "torch" in sys.modules:
            torch = sys.modules["torch"]
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        return {"unloaded": was}

    # ----------------------------------------------------------------- speak
    def speak(self, req: dict) -> dict:
        import numpy as np  # noqa: PLC0415
        import soundfile as sf  # noqa: PLC0415
        import torch  # noqa: PLC0415

        from vani.engines._hf_common import OUTPUT_SR, to_44k_stereo  # noqa: PLC0415

        if self.name is None:
            raise HelperError("No voice is loaded.", "bad_request")
        text = (req.get("text") or "").strip()
        if not text:
            raise HelperError("There is no text to speak.", "bad_request")
        seed = int(req.get("seed") or 0)
        if self.device.startswith("cuda"):
            torch.cuda.reset_peak_memory_stats()
        t0 = time.perf_counter()
        torch.manual_seed(seed)
        with torch.inference_mode():
            if self.name == "parler":
                audio = self._speak_parler(text, req.get("description") or "")
            else:
                audio = self._speak_indicf5(text, req)
        audio = np.nan_to_num(np.asarray(audio, dtype=np.float32).squeeze())
        if audio.size == 0 or float(np.abs(audio).max()) < 1e-4:
            raise HelperError("The voice produced silence for this text.", "silent")
        out = req["out"]
        tmp = out + ".partial"
        sf.write(tmp, to_44k_stereo(audio, self.objs["sr"]), OUTPUT_SR, subtype="PCM_16", format="WAV")
        os.replace(tmp, out)
        return {"path": out, "seconds": round(audio.size / self.objs["sr"], 2),
                "gen_s": round(time.perf_counter() - t0, 2), "seed": seed, "vram": _vram()}

    def _speak_parler(self, text: str, description: str):
        o = self.objs
        d = o["desc_tok"](description, return_tensors="pt").to(self.device)
        p = o["tok"](text, return_tensors="pt").to(self.device)
        gen = o["model"].generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                                  prompt_input_ids=p.input_ids, prompt_attention_mask=p.attention_mask)
        return gen.to(dtype=__import__("torch").float32).cpu().numpy()

    def _speak_indicf5(self, text: str, req: dict):
        import numpy as np  # noqa: PLC0415

        ref_wav, ref_text = req.get("ref_wav"), req.get("ref_text")
        if not ref_wav or not os.path.isfile(ref_wav) or not ref_text:
            raise HelperError("IndicF5 needs a reference voice clip and what it says.", "bad_request")
        model = self.objs["model"]
        model.config.speed = min(1.5, max(0.5, float(req.get("speed") or 1.0)))  # forward() reads it
        audio = np.asarray(model(text, ref_audio_path=ref_wav, ref_text=ref_text))
        if audio.dtype == np.int16:
            audio = audio.astype(np.float32) / 32768.0
        return audio


def _load_indicf5_weights(model, kw: dict) -> None:
    """IndicF5's weights are saved under torch.compile's wrapper names
    ("ema_model._orig_mod.…"). Whether from_pretrained matches them depends on
    whether torch.compile wrapped the parts (it may not when compiling is off),
    and a mismatch leaves random weights that speak silence. So load them
    explicitly, matching names with or without "_orig_mod.", and require all."""
    from huggingface_hub import hf_hub_download  # noqa: PLC0415
    from safetensors.torch import load_file  # noqa: PLC0415

    path = hf_hub_download(INDICF5_REPO, "model.safetensors", cache_dir=kw["cache_dir"],
                           local_files_only=kw["local_files_only"])
    saved = load_file(path)
    own = model.state_dict()

    def plain(name: str) -> str:
        return name.replace("._orig_mod.", ".")

    by_plain = {plain(k): v for k, v in saved.items()}
    fixed = {k: by_plain[plain(k)] for k in own if plain(k) in by_plain}
    missing = [k for k in own if plain(k) not in by_plain]
    if missing:
        raise HelperError(f"IndicF5's weights do not match the model ({len(missing)} missing, e.g. {missing[0]}).",
                          "bad_model")
    model.load_state_dict(fixed, strict=True)


def _vram() -> dict:
    torch = sys.modules.get("torch")
    if torch is None or not torch.cuda.is_available():
        return {}
    free, total = torch.cuda.mem_get_info(0)
    return {"peak_gb": round(torch.cuda.max_memory_allocated(0) / 2**30, 2),
            "free_gb": round(free / 2**30, 2), "total_gb": round(total / 2**30, 2)}


def _versions() -> dict:
    import importlib.metadata as md  # noqa: PLC0415

    out = {"python": sys.version.split()[0], "pid": os.getpid()}
    for dist in ("torch", "transformers", "parler_tts", "f5_tts", "numpy"):
        try:
            out[dist] = md.version(dist)
        except md.PackageNotFoundError:
            out[dist] = None
    return out


def serve(stdin, reply) -> int:
    voices = Voices()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            cmd = req.get("cmd")
            if cmd == "ping":
                result = _versions()
            elif cmd == "load":
                result = voices.load(req.get("engine", ""), req.get("device", "cuda"), req.get("dtype", "float16"),
                                     req.get("model"))
            elif cmd == "speak":
                result = voices.speak(req)
            elif cmd == "unload":
                result = voices.unload()
            elif cmd == "quit":
                voices.unload()
                reply({"ok": True, "bye": True})
                return 0
            else:
                raise HelperError(f"Unknown command {cmd!r}.", "bad_request")
            reply({"ok": True, **result})
        except HelperError as exc:
            reply({"ok": False, "error": str(exc), "kind": exc.kind})
        except Exception as exc:  # noqa: BLE001 - report every failure instead of dying
            traceback.print_exc()
            kind = "cuda_oom" if "out of memory" in str(exc).lower() else "crash"
            reply({"ok": False, "error": f"{type(exc).__name__}: {exc}", "kind": kind})
    return 0


def main() -> int:
    # Replies go to the real stdout; anything printed by libraries goes to stderr.
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def reply(obj: dict) -> None:
        proto.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proto.flush()

    try:
        _prepare_environment()
    except HelperError as exc:
        reply({"ok": False, "error": str(exc), "kind": exc.kind, "fatal": True})
        return 2
    reply({"ok": True, "ready": True})
    stdin = open(sys.stdin.fileno(), encoding="utf-8", closefd=False)  # noqa: SIM115 - UTF-8 on Windows
    return serve(stdin, reply)


if __name__ == "__main__":
    sys.exit(main())

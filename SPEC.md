# Vani Studio – Module contracts (Phase 1)

One section per module. A section marked **Frozen** is the agreed interface;
changing it needs a note in the PR. **Stub** means the file exists but the
code arrives in the PR named. Source of truth for intent: the Phase 1 Module
Plan and the PRD.

## Global rules

- Windows 11 x64, Python 3.12, PyTorch with CUDA 12.x (from PR 2).
- One AI model in GPU memory at a time, FP16 on CUDA; peak VRAM ≤ 5.5 GB.
- The GUI never imports `torch` at startup; engines import it lazily in workers.
- One central models folder. Only `paths.models_dir()` decides where it is.
  `HF_HOME`, `HF_HUB_CACHE`, `TORCH_HOME` are set from it before any HF or
  torch import. After the one-time download the app sets `HF_HUB_OFFLINE=1`.
- AI clips are 5–30 s (default 20 s); anything longer comes from the loop extender.
- The `.exe` (PyInstaller onedir, ~3 GB with torch) never contains model weights.
- No colour or font is hard-coded in a widget; use `vani.ui.theme`.

## 1.1 Paths, config, logging — PR 0 (partial), completed in PR 1

Files: `vani/core/paths.py`, `vani/core/config.py`, `vani/core/logging_setup.py`,
`vani/core/selftest.py`. Stdlib only.

**Frozen (shipped in PR 0):**

```python
# paths.py
def is_frozen() -> bool
def app_root() -> Path            # dirname(sys.executable) if frozen, else repo root
def config_path() -> Path         # <app_root>/config.json
def models_dir() -> Path          # config.json "models_dir" (abs or relative to app_root), default <app_root>/models
def hf_home() -> Path             # models_dir()/hf     -> HF_HOME (hub cache in hf/hub)
def torch_home() -> Path          # models_dir()/torch  -> TORCH_HOME
def custom_models_dir() -> Path   # models_dir()/custom (BYOM)
def registry_path() -> Path       # models_dir()/models_registry.json
RUNTIME_DIRS = ("soundscapes", "outputs", "temp", "logs", "bin")
def runtime_dir(name) -> Path     # outputs/temp may be overridden by config "outputs_dir"/"temp_dir"
def all_dirs() -> dict[str, Path]
def ensure_dirs() -> None         # creates missing folders, never deletes
def ffmpeg_exe() -> Path          # bin/ffmpeg.exe, else PATH, else FfmpegMissingError
def default_hf_cache() -> Path    # ~/.cache/huggingface, for the duplicate-cache warning

# config.py
def apply_cache_env(offline: bool | None = None) -> dict[str, str]
    # sets HF_HOME, HF_HUB_CACHE, TORCH_HOME (+ HF_HUB_OFFLINE=1 when offline)

# selftest.py
def run(out=print) -> int         # 0 = passed; [OK]/[WARN]/[FAIL] lines; never loads a model
```

**Planned for PR 1:**

```python
@dataclass
class AppConfig:
    models_dir: Path; outputs_dir: Path; temp_dir: Path
    vram_limit_gb: float = 5.5; default_sample_rate: int = 44100
    auto_purge_temp: bool = True; offline: bool = False
def load_config() -> AppConfig    # config.json beside the exe, defaults if absent
def save_config(cfg: AppConfig) -> None
# logging_setup.py: rotating logs/vani.log; plain-English message + "Copy details"
```

Tests: `tests/test_paths.py`, `tests/test_scaffold.py`.

## 1.2 BaseEngine, registry, ModelManager — Stub (PR 1)

Files: `vani/engines/base_engine.py`, `vani/engines/registry.py`,
`vani/core/model_manager.py`. Deps: torch (lazy), psutil.

```python
@dataclass
class EngineMetadata: id: str; display_name: str; domain: str  # "soundscape" | "tts"
    sample_rate: int; max_seconds: float; est_vram_gb: float; license: str
@dataclass
class GenerationRequest: prompt: str; seconds: float; variations: int = 1
    seed: int | None = None; negative_prompt: str = "Low quality."; steps: int | None = None
@dataclass
class GenerationResult: wav_paths: list[Path]; sample_rate: int; seconds: float; meta: dict
class BaseEngine(ABC):
    def load(self, device: str = "cuda", dtype: str = "float16") -> None
    def synthesize(self, req, progress, cancel) -> GenerationResult
    def unload(self) -> None
    def get_metadata(self) -> EngineMetadata
    is_loaded: bool  # property

def list_engines() -> list[EngineMetadata]       # built-ins + models_registry.json
def create_engine(engine_id: str) -> BaseEngine  # imports "module:Class"

class ModelManager:  # process-wide singleton, threading.Lock
    def acquire(self, engine_id: str) -> BaseEngine  # unloads current first, checks free VRAM
    def release_all(self) -> None   # del, gc.collect(), torch.cuda.empty_cache(), ipc_collect()
    def vram_status(self) -> VramStatus
    current_engine_id: str | None
```

Registry entry (`models/models_registry.json`; Git tracks only
`models/models_registry.example.json`):
`{"id", "class": "module:Class", "source": "<hf repo id>|null", "local_path": "custom/<folder>|null", "domain"}`.

## 1.3 QThread worker framework — Stub (PR 1)

File: `vani/core/workers.py`. `CancelToken` (cancel, pause, resume,
is_cancelled, wait_if_paused), `JobSignals` (progress(int, str), log(str),
finished(object), failed(str), cancelled()), `Job`, `JobRunner` (one GPU job at
a time; submit/cancel/pause/resume). Pause at safe points only.

## 1.4 FFmpeg tools + loop extender — Stub (PR 1)

Files: `vani/audio/ffmpeg_tools.py`, `vani/audio/loop_extender.py`.
`run_ffmpeg` (progress via `-progress pipe:1`, kill on cancel), `probe_duration`,
`loudnorm_two_pass` (−16 LUFS, −1.5 dBTP, LRA 11), `resample`;
`LoopSpec` (sources, target_minutes ≤ 120, crossfade_s 3, shuffle, seed,
fade_in_s 5, fade_out_s 10, out_format), `make_seamless_tile`, `extend_loop`.

## 1.5 Cover art + MP3/MP4 packaging — Stub (PR 1)

File: `vani/audio/packaging.py`. Square-crop cover, ID3v2.4 tags + APIC,
`export_still_mp4` (1080p, `-loop 1 -tune stillimage`, AAC 192k, `-shortest`).

## 1.6 AudioLDM 2 + MusicGen engines — Stub (PR 2)

Files: `vani/engines/audioldm2_engine.py`, `vani/engines/musicgen_engine.py`.
Ids `audioldm2-base` (cvssp/audioldm2), `audioldm2-music` (cvssp/audioldm2-music),
`musicgen-small` (facebook/musicgen-small). `max_seconds = 30`, default 20 s.
Output 44.1 kHz stereo WAVs in `temp/<job_id>/`. GPU tests use `@pytest.mark.gpu`.

## 1.7 Storage & cache manager + model download — Stub (PR 1 / PR 2)

Files: `vani/audio/storage.py` (PR 1), `vani/tools/download_models.py` (PR 2).
`scan_models`, `delete_model`, `temp_usage`, `purge_job_temp` (only after the
output is verified), `disk_free`; `python -m vani.tools.download_models` fills
only `models/hf`, skips models already present.

## 1.8 Dark shell + main window — PR 0 (tokens), PR 3

Files: `vani/app.py`, `vani/ui/theme.py`, `vani/ui/main_window.py`.

- `app.py` (PR 0): `--selftest`, `--version`. PR 3 adds the window and `--smoke`.
- `theme.py` (PR 0): `Palette` dataclass, `PALETTE`, `RADIUS_PX = 4`,
  `PROGRESS_RADIUS_PX = 2`, `BORDER_PX = 1`. PR 3 adds `load_fonts()` and
  `apply_dark(app)` (Fusion + QPalette + generated QSS).

Olive Garden tokens: bg.editor `#1F2218`, bg.window `#2C3022`, bg.surface
`#363A2B`, border `#675B47`, accent.secondary `#848D70`, accent.primary
`#B3C09A`, text.secondary `#D5C3A8`, text.primary `#EEE9DC`, warning `#E09F3E`,
danger `#D9822B`. Fonts: Fraunces, Plus Jakarta Sans, Noto Serif Tamil,
Noto Serif Devanagari, JetBrains Mono (static .ttf in `assets/fonts/`).

## 1.9 Soundscape, Loop and Settings tabs — Stub (PR 3)

Files: `vani/ui/soundscape_tab.py`, `vani/ui/loop_tab.py`, `vani/ui/settings_dialog.py`.

## 1.10 PyInstaller build — PR 0 (skeleton), completed in PR 3

Files: `packaging/vani.spec`, `packaging/launcher.py`, `scripts/build_exe.ps1`.
Onedir, name `VaniStudio`. Excludes tkinter, matplotlib, test packages,
QtWebEngine, Qt3D, QtQuick/QML. `datas` never includes `models/`. Post-build
writes `dist/VaniStudio/config.json` (`models_dir` → repo `models/`), creates
runtime folders, copies `bin/ffmpeg.exe` + `ffprobe.exe`, runs `--selftest`.
PR 0 builds a console app; PR 3 switches to windowed and adds `--smoke`.

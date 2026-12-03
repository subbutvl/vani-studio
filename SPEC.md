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

## 1.1 Paths, config, logging — Frozen (PR 0 + PR 1)

Files: `vani/core/paths.py`, `vani/core/config.py`, `vani/core/logging_setup.py`,
`vani/core/selftest.py`, `vani/core/cancel.py`. Stdlib only.

```python
# paths.py
def is_frozen() -> bool
def app_root() -> Path            # dirname(sys.executable) if frozen, else repo root
def config_path() -> Path         # <app_root>/config.json
def models_dir() -> Path          # config "models_dir" (abs or relative to app_root), default <app_root>/models
def hf_home() / torch_home() / custom_models_dir() / registry_path() -> Path
RUNTIME_DIRS = ("soundscapes", "outputs", "books", "temp", "logs", "bin")   # books: P4-1; books_dir()
def runtime_dir(name) -> Path     # outputs/temp may be overridden by config "outputs_dir"/"temp_dir"
def all_dirs() -> dict[str, Path]; def ensure_dirs() -> None
def ffmpeg_exe() -> Path; def ffprobe_exe() -> Path   # bin/ first, then PATH, else FfmpegMissingError
def fonts_dir() -> Path           # <app_root>/assets/fonts
def job_temp_dir(job_id) -> Path  # temp/<job_id>/, created; rejects ids with / \ : or ..
def default_hf_cache() -> Path    # ~/.cache/huggingface, for the duplicate-cache warning

# config.py
@dataclass
class AppConfig:
    models_dir: Path; outputs_dir: Path; temp_dir: Path
    vram_limit_gb: float = 5.5; default_sample_rate: int = 44100
    auto_purge_temp: bool = True; offline: bool = False
def load_config() -> AppConfig    # defaults for anything missing or invalid
def save_config(cfg) -> Path      # atomic write; keeps unknown keys; in-app folders stored relative
def apply_cache_env(offline: bool | None = None) -> dict[str, str]
    # HF_HOME, HF_HUB_CACHE, TORCH_HOME (+ HF_HUB_OFFLINE=1); None reads config "offline"

# logging_setup.py
def setup_logging(level=INFO, console=True) -> Path   # logs/vani.log, 1 MB x 5
def friendly_error(exc) -> tuple[str, str]            # (plain-English message, traceback)

# cancel.py  (no Qt; shared by engines, audio tools and workers)
class JobCancelled(Exception)
class CancelToken: cancel(); pause(); resume(); is_cancelled; is_paused; wait_if_paused(); check()
    # check(): block while paused, raise JobCancelled if cancelled — the safe point
ProgressFn = (percent: int, label: str = "") -> None;  no_progress;  scaled(progress, start, end)

# selftest.py
def run(out=print) -> int         # 0 = passed; FFmpeg/ffprobe missing is FAIL; fonts/CUDA are WARN
```

Tests: `tests/test_paths.py`, `tests/test_config.py`, `tests/test_scaffold.py`.

## 1.2 BaseEngine, registry, ModelManager — Frozen (PR 1)

Files: `vani/engines/base_engine.py`, `vani/engines/registry.py`,
`vani/core/model_manager.py`. torch is never imported here; ModelManager only
uses it if an engine already imported it (or the `--vram` CLI asks).

```python
@dataclass(frozen=True)
class EngineSpec: id; class_path  # "module:Class"; domain="soundscape"; source=None; local_path=None; display_name=None
@dataclass
class EngineMetadata: id; display_name; domain; sample_rate; max_seconds; est_vram_gb; license
@dataclass
class GenerationRequest: prompt; seconds; variations=1; seed=None; negative_prompt="Low quality."; steps=None
@dataclass
class GenerationResult: wav_paths: list[Path]; sample_rate; seconds; meta: dict
class BaseEngine(ABC):
    def __init__(self, spec: EngineSpec)
    is_loaded: bool  # property, backed by self._loaded
    def get_metadata(self) -> EngineMetadata        # must work without loading
    def load(self, device="cuda", dtype="float16") -> None
    def synthesize(self, req, progress, cancel) -> GenerationResult
    def unload(self) -> None
    def validate(self, req) -> None                 # prompt, 0 < seconds <= max_seconds, 1-3 variations

# registry.py
BUILTIN_SPECS = audioldm2-base, audioldm2-music, musicgen-small
def list_specs() -> list[EngineSpec]   # built-ins, then models/models_registry.json, then register()ed
def get_spec(id) -> EngineSpec; def create_engine(id) -> BaseEngine   # EngineNotAvailable on failure
def register(spec) / unregister(id)

# model_manager.py
class InsufficientVramError(RuntimeError)
@dataclass class VramStatus: available; device_name; total_gb; free_gb; used_gb; peak_gb
class ModelManager(vram_limit_gb=5.5):   # threading.RLock
    def acquire(self, engine_id, device=None) -> BaseEngine
        # same id loaded -> reuse; else release_all(), refuse if est_vram_gb > limit or > free VRAM, load
    def release_all(self) -> None        # unload, del, gc.collect(), empty_cache(), ipc_collect()
    def vram_status(self) -> VramStatus
    current_engine_id: str | None
def get_model_manager() -> ModelManager  # process-wide, limit from config
# CLI: python -m vani.core.model_manager --vram | --list
```

Registry file entry (`models/models_registry.json`; Git tracks only
`models/models_registry.example.json`):
`{"id", "class": "module:Class", "source": "<hf repo id>|null", "local_path": "custom/<folder>|null", "domain", "display_name"?}`.
An entry with a built-in's id replaces it. A broken file is logged and ignored.

Tests: `tests/test_model_manager.py` (CPU FakeEngine; real VRAM checks are PR 2's `gpu` tests).

## 1.3 QThread worker framework — Frozen (PR 1)

File: `vani/core/workers.py`. Deps: PySide6.

```python
class JobSignals(QObject):
    progress = Signal(int, str); log = Signal(str); finished = Signal(object)
    failed = Signal(str)  # traceback text; cancelled = Signal(); done = Signal(str)  # job id, always last
class Progress:  __call__(percent, label=""); log(text)
class Job: id; name; gpu; signals; cancel_token; state  # queued|running|finished|failed|cancelled; result; error
class JobRunner(QObject):
    job_started = Signal(str); job_done = Signal(str)
    def submit(self, fn, name="job", gpu=False) -> Job   # fn(progress: Progress, cancel: CancelToken)
    def cancel(job_id); pause(job_id); resume(job_id); cancel_all(); get(job_id); running()
```

One QThread per job; signals reach the UI thread queued. At most one GPU job
runs; later GPU jobs wait in order. Pause and cancel take effect at the job's
next `cancel.check()`; FFmpeg subprocesses are killed at once on cancel.

Tests: `tests/test_workers.py` (pytest-qt): progress on the main thread, pause
holds, cancel < 1 s (also while paused), exceptions emit `failed`, GPU jobs serialised.

## 1.4 FFmpeg tools + loop extender — Frozen (PR 1)

Files: `vani/audio/ffmpeg_tools.py`, `vani/audio/loop_extender.py`. Deps: numpy, soundfile, FFmpeg.

```python
# ffmpeg_tools.py
class FfmpegError(RuntimeError)   # message + last 15 lines of FFmpeg's stderr
def run_ffmpeg(args, progress=no_progress, cancel=None, duration_s=None, label="FFmpeg") -> str  # stderr
def probe(path) -> dict; def probe_duration(path) -> float
def resample(src, dst, sr=44100, channels=2, cancel=None) -> Path
def loudnorm_measure(src, I=-16, TP=-1.5, LRA=11, cancel=None) -> dict
def loudnorm_filter(measured, I=-16, TP=-1.5, LRA=11) -> str        # second-pass filter, linear=true
def loudnorm_two_pass(src, dst, I=-16, TP=-1.5, LRA=11, progress, cancel) -> dict
def codec_args(dst, mp3_kbps=192) -> list[str]                       # by extension: mp3/flac/wav/m4a

# loop_extender.py
@dataclass
class LoopSpec: sources; target_minutes  # <= 120
    crossfade_s=3.0  # 1-10; shuffle=True; seed=None; fade_in_s=5.0; fade_out_s=10.0
    out_format="mp3"; loudness_lufs=-16.0; true_peak_db=-1.5
def make_seamless_tile(audio, sr, crossfade_s) -> ndarray   # equal-power tail-into-head fold
def crossfade_join(a, b, sr, crossfade_s) -> ndarray        # equal-power join
def tile_order(count, length, shuffle, rng) -> list[int]    # no back-to-back repeats
def build_chunk(spec, work, progress, cancel) -> Path       # seamless ~5 min WAV
def extend_loop(spec, dst, progress, cancel, job_id=None, keep_temp=False) -> Path
# CLI: python -m vani.audio.loop_extender clip.wav [more.wav] --minutes 60 [--cover c.png --title T --mp4]
```

Pipeline: clips -> 44.1 kHz stereo -> seamless tiles -> shuffled equal-power
joins -> seamless ~5 min chunk -> loudnorm measured on the chunk -> FFmpeg
`-stream_loop` to the target with afade in/out, loudnorm (linear) and a
-1.5 dB limiter -> `<name>.partial.<ext>` renamed to the output only on
success. Temp files in `temp/<job_id>/` are always removed. Measured: 60 min
MP3 in ~65 s on the target laptop.

Tests (`tests/test_audio.py`): 2-min output within ±0.5 s, no sample above
−1 dBFS, no 0.5 s RMS window more than 1.5 dB under the median; −16 LUFS ±1.5;
two clips to MP3; cancel leaves no partial file or temp folder.

## 1.5 Cover art + MP3/MP4 packaging — Frozen (PR 1)

File: `vani/audio/packaging.py`. Deps: mutagen, Pillow, FFmpeg.

```python
def prepare_cover(src, dst, size=1400) -> Path   # EXIF-rotate, centre-crop square, JPEG q90
def tag_mp3(path, title, artist="Vani Studio", album="Vani Studio Soundscapes", cover=None) -> None
    # ID3v2.4 TIT2/TPE1/TALB + APIC type 3 (front cover), image/jpeg
def export_still_mp4(audio, cover, dst, progress, cancel) -> Path
    # 1920x1080, cover scaled + padded with bg.window, libx264 -tune stillimage at 1 fps, AAC 192k
# CLI: python -m vani.audio.packaging out.mp3 --cover c.png --title T [--mp4]
```

Helper for testing without AI: `python -m vani.tools.make_test_audio`
(writes `soundscapes/test_rain.wav` and `soundscapes/test_cover.png`).

## 1.6 AudioLDM 2 + MusicGen engines — Frozen (PR 2)

Files: `vani/engines/audioldm2_engine.py`, `vani/engines/musicgen_engine.py`,
`vani/engines/_hf_common.py`. Deps: the `[gpu]` extra (torch CUDA wheel,
diffusers, transformers, accelerate, scipy, huggingface_hub).

| Id | Class | Source | Native | est_vram_gb | Measured peak (RTX 4050, 2 x 20 s) |
| --- | --- | --- | --- | --- | --- |
| `audioldm2-base` | `AudioLDM2Engine` | cvssp/audioldm2 | 16 kHz mono | 3.5 | 2.8 GB, 16 s |
| `audioldm2-music` | `AudioLDM2Engine` | cvssp/audioldm2-music | 16 kHz mono | 3.5 | 2.6 GB (1 clip), 9 s |
| `musicgen-small` | `MusicGenEngine` | facebook/musicgen-small | 32 kHz mono | 2.5 | 1.9 GB, 17 s |

```python
class AudioLDM2Engine(BaseEngine) / MusicGenEngine(BaseEngine):
    def load(self, device="cuda", dtype="float16")   # FP16 on CUDA, FP32 on CPU; safetensors only
    def synthesize(self, req, progress, cancel, job_id=None) -> GenerationResult
        # writes temp/<job_id>/<prompt>_v<N>.wav, 44.1 kHz stereo PCM16, peak <= 0.98
        # meta: engine, prompt, seed, steps|tokens, seconds_taken, peak_vram_gb, job_id
    def unload(self)                                 # drop refs, gc, empty_cache, ipc_collect
def generate_cli(engine_id, prompt, seconds=10, variations=1, seed=None, steps=None) -> int
    # used by the module CLIs and VaniStudio.exe --generate; copies clips to soundscapes/

# _hf_common.py
def prepare_hf() -> dict   # apply_cache_env(offline from config) + {"cache_dir": models/hf/hub, "local_files_only": offline}
def model_source(spec) -> str   # BYOM local_path under models/, else the HF repo id
def to_44k_stereo(audio, sr) -> ndarray; def write_wavs(clips, sr, job_id, stem) -> list[Path]
```

- `max_seconds = 30`, default 20 s; 1–3 variations. AudioLDM 2: 100 steps by
  default (`steps=200` = high quality), guidance 3.5, negative prompt
  "Low quality.", variations via `num_waveforms_per_prompt`. MusicGen:
  `max_new_tokens = seconds * 50`, guidance 3, sampling on, variations batched.
- Pause/cancel: AudioLDM 2 checks `cancel.check()` in the per-step callback;
  MusicGen in a `StoppingCriteria` called once per token.
- Compatibility: diffusers 0.43's AudioLDM2Pipeline calls
  `GPT2Model._update_model_kwargs_for_generation`, which transformers 5 moved
  to `GenerationMixin`; `_patch_language_model()` binds it onto the instance.
- Tests: `tests/test_engines.py` (CPU always; `@pytest.mark.gpu`, run with
  `pytest -m gpu`: 2 x 5 s clips per engine, peak < 5.5 GB, VRAM back to
  baseline within ~150 MB, cancel raises JobCancelled).

## 1.7 Storage & cache manager — Frozen (PR 1); model download in PR 2

Files: `vani/audio/storage.py` (PR 1), `vani/tools/download_models.py` (PR 2). Stdlib only.

```python
@dataclass class CacheEntry: repo_id; kind  # "hf" | "custom"; path; size_bytes
def scan_models() -> list[CacheEntry]       # models/hf/hub/models--*  and  models/custom/*
def delete_model(repo_id) -> int            # bytes freed; refuses paths outside the models folder
def temp_usage() -> int; def disk_free(path=None) -> int; def dir_size(path) -> int
def purge_job_temp(job_id, verified_output, verify=probe ok) -> int
    # raises (keeps temp) if the output is missing, empty or unreadable
def report() -> str
# CLI: python -m vani.audio.storage --report | --delete REPO_ID
```

`python -m vani.tools.download_models [ids] [--list]` (PR 2) fills only
`models/hf/hub`, fetches `.safetensors` only (the repos also carry `.bin`
duplicates), downloads file by file with 10 retries each (HF Xet disabled, it
dropped connections on the target network), records finished models in
`models/hf/vani_downloads.json`, and sets `"offline": true` once all three are
present. `storage.adopt_default_cache()` / `--adopt-default-cache` moves models
from `~/.cache/huggingface/hub` into `models/hf/hub`.

## 1.8 Dark shell + main window — Frozen (PR 3)

Files: `vani/app.py`, `vani/ui/theme.py`, `vani/ui/main_window.py`, `vani/ui/widgets.py`.

```python
# app.py
main(argv=None) -> int
#   no flags: paths.ensure_dirs(); setup_logging(); config.apply_cache_env(); run_app()
#   --selftest | --generate PROMPT [--engine --seconds --variations --seed --steps] | --smoke | --version
#   The windowed exe has no stdout: CLI flags attach to the parent console, else streams go to devnull.

# theme.py  (no Qt import at module level)
Palette, PALETTE, RADIUS_PX = 4, PROGRESS_RADIUS_PX = 2, BORDER_PX = 1, FONT_FILES
FONT_UI, FONT_HEADING, FONT_MONO, FONT_TAMIL, FONT_DEVANAGARI   # family tuples, Windows fallback last
UI_PX = 13, SMALL_PX = 12, HEADING_PX = 24, SUBHEADING_PX = 17, MONO_PX = 12, SCRIPT_PX = 16
load_fonts(scripts=False) -> list[str]   # missing files; Tamil/Devanagari only with scripts=True,
                                         # Inter only if Plus Jakarta Sans is missing (start-up RAM)
build_qss(palette=PALETTE) -> str        # every colour comes from the palette (tested)
apply_dark(app) -> list[str]             # Fusion + QPalette + QSS + app font
ui_font(px, weight), heading_font(px), mono_font(px), set_line_height(edit, 165), add_shadow(widget)
# Variants by property: QPushButton[role=primary|secondary|danger|preset],
# QLabel[role=heading|subheading|muted|mono|warning|error], QFrame[role=card];
# objectNames: nav, brand, brandSub, page, log.

# widgets.py
set_role(w, role), label(text, role, wrap), button(text, role, tooltip), card() -> (QFrame, layout)
ErrorDialog(title, message, details)     # Show details / Copy details
show_error(parent, title, exc=None, message="", details="") -> ErrorDialog   # uses friendly_error, non-blocking
JobPanel(pausable=True)                  # bar, stage, elapsed; signals pause_clicked, cancel_clicked
QtLogBridge()                            # logging.Handler -> .signal.message(str) on the UI thread

# main_window.py
PAGES = ("Soundscapes", "Loop Extender", "Mantras", "Voices", "Models", "Settings")   # Mantras P2-4,
                                                                                    # Models P3-1, Voices P3-2
MainWindow(runner=None, model_manager_factory=None)
  .nav, .stack, .page(i), .soundscape, .loop, .settings   # pages built on first show
  .log_view (dock, Ctrl+L), status bar: job_label, engine_label, vram_label, disk_label (every 2 s)
  closeEvent: asks before cancelling running jobs; releases the loaded model
run_app(argv, smoke_seconds=None) -> int  # smoke: private memory < 120 MB (Task Manager) and torch not imported -> 0; prints working set too
```

Rules: the window never imports torch (VRAM is read with `read_vram()` and shows
"GPU: idle" until a worker has loaded a model). Ctrl+1/2/3 switch pages.

Olive Garden tokens: bg.editor `#1F2218`, bg.window `#2C3022`, bg.surface
`#363A2B`, border `#675B47`, accent.secondary `#848D70`, accent.primary
`#B3C09A`, text.secondary `#D5C3A8`, text.primary `#EEE9DC`, warning `#E09F3E`,
danger `#D9822B`. Fonts: Fraunces, Plus Jakarta Sans, Noto Serif Tamil,
Noto Serif Devanagari, JetBrains Mono (static .ttf in `assets/fonts/`).

## 1.9 Soundscape, Loop and Settings tabs — Frozen (PR 3)

Files: `vani/ui/soundscape_tab.py`, `vani/ui/loop_tab.py`, `vani/ui/settings_dialog.py`.

```python
# soundscape_tab.py
PRESETS: tuple[Preset(name, prompt, engine), ...]   # Rain, Flowing stream, Forest wind, Tanpura, Flute, Singing bowl
SoundscapeTab(runner, model_manager_factory=None)
  signals: send_to_loop(list[Path]), engine_in_use(str)
  generate()      # GPU job: ModelManager.acquire inside the worker, synthesize(..., job_id) -> temp/<job>/
  cancel(), save_row(row) -> Path, save_all() -> list[Path]   # copies to soundscapes/{engine}_{seed}_{name}
  toggle_play(path), stop_playback(), shutdown()              # QtMultimedia, loaded on first Play
  # unsaved clips in temp/ are removed on the next Generate, on cancel and on close (auto_purge_temp)

# loop_tab.py
LoopTab(runner)
  add_clips(paths), clips(), clear_clips(), set_cover(path|None), output_path(), build(), cancel()
  # CPU job: extend_loop -> tag_mp3 (title, cover) -> export_still_mp4 when "Also export MP4"
  # outputs/<Title>_<N>min.mp3, then _2, _3 ...: a finished file is never overwritten
safe_stem(text), unique_path(path)

# settings_dialog.py
SettingsPage(runner)   # signal saved()
  load(), save() -> bool        # models_dir (restart needed), outputs_dir, vram_limit_gb, auto_purge_temp, offline
  refresh_storage()             # PHASE1_MODELS status, sizes, other models, temp use, free disk
  download_missing(), cancel_download(), clear_temp()
```

Every failure reaches the user through `show_error` (plain message + Copy details).
Buttons that would start a second job of the same kind are disabled while one runs.

## 1.10 PyInstaller build — Frozen (PR 3)

Files: `packaging/vani.spec`, `packaging/launcher.py`, `scripts/build_exe.ps1`.
Onedir `dist/VaniStudio/` with two launchers sharing `_internal/`:
`VaniStudio.exe` (windowed) and `VaniStudioCLI.exe` (console, for `--selftest`,
`--generate`, `--smoke`). Excludes tkinter, matplotlib, test packages,
QtWebEngine, Qt3D, QtQuick/QML, QtPdf, QtCharts, QtSql and more. `datas` never
includes `models/`. Post-build writes `config.json` (`models_dir` → repo
`models/`), creates runtime folders, copies FFmpeg, `FONT_FILES` (+ OFL) and
`assets/icons/vani.png`, then runs `VaniStudioCLI.exe --selftest` and `--smoke`.
A rebuild keeps `soundscapes/`, `outputs/` and `logs/` (copied to `dist/_kept/`, copied back and size-checked; the backup is deleted only when all files are back).

# Phase 2 — Mantra & shloka generator

## 2.1 Verse text — Frozen (P2-1, P2-2)

`vani/text/indic.py`: `normalize`, `split_segments(text, lang) -> list[Segment(text, end)]`
(end: "danda" | "double" | "line"), `verses(segments)` (half-lines joined by commas,
one per double danda), `detect_script`, `check_language`, `summary`.
`vani/text/presets.py`: `Verse(name, lang, text)`, `PRESETS`, `by_name`.
`vani/text/pronounce.py`: `apply(text, lang, table=None)` replaces whole words from
`pronunciations.json` (beside config.json; tables per language plus "all").

## 2.2 Voice helper and engines — Frozen (P2-2)

The voices need transformers 4.46 (the soundscape engines need 5.x), so they run in a
helper process: the same Python or `VaniStudioCLI.exe --voice-helper`, with
`paths.voice_libs_dir()` (`<app_root>/voice_libs`, from `packaging/voice-libs.txt` via
`scripts/build_voice_libs.ps1`) first on `sys.path`. torch and numpy are shared.

```python
# vani/voice/helper.py  JSON lines: stdin requests, stdout replies {"ok": bool, ...}
#   ping | load {engine: parler|indicf5, device, dtype} | speak {text, lang, seed, out,
#   description (parler) | ref_wav, ref_text, speed (indicf5)} | unload | quit
#   Library prints go to stderr. Writes 44.1 kHz stereo PCM_16 via .partial.
# vani/voice/client.py
VoiceHelper(command=None, env=None): start() request(cmd, cancel=None, timeout) stop() kill()
VoiceHelperError(message, kind)   # kind: missing_libs | not_downloaded | vram | silent | dead | timeout | ...
# Cancel during a request kills the helper and raises JobCancelled.

# vani/engines/base_engine.py
TtsRequest(text, lang, voice=None, style="calm", seed=None, speed=1.0)
TtsResult(wav_path, seconds, meta)
# vani/engines/_tts_common.py  HelperTtsEngine(BaseEngine): out_of_process = True
#   load() starts the helper and loads the model; unload() stops the helper (GPU memory
#   back to baseline). synthesize(TtsRequest, progress, cancel) -> TtsResult.
#   ModelManager does not import torch for out_of_process engines.
# vani/engines/parler_engine.py  ParlerTtsEngine  id indic-parler-tts  sa/ta/hi
#   SPEAKERS {sa: Aryan; ta: Jaya, Kavitha; hi: Divya, Rohit, Aman, Rani}
#   STYLES calm | chant | expressive | clear  (descriptions with {speaker})
# vani/engines/indicf5_engine.py  IndicF5Engine  id indicf5  ta/hi (+ sa experimental)
#   voices: models/custom/voices/<id>.wav + <id>.txt; built-in parler-<speaker> made on
#   first use by Parler in the same helper (one model at a time). speed 0.5-1.5.
```

`vani/voice/recite.py`: `recite(ReciteOptions, engine, progress, cancel) -> ReciteResult`
(takes 1-5, seeds base + 1000 x take, simple pauses 0.6 / 1.2 s with 8 ms fades) and
`recite_cli`, behind `--recite TEXT --lang sa|hi|ta [--engine --voice --style --speed
--takes --whole-verse --seed]`.

File names: `{verse}_{engine}_{lang}_{style (Parler) | voice (IndicF5)}_s{seed}.wav`.

Exe: `voice_libs/` is copied beside the exe. `packaging/voice_modules.txt` and
`voice_dists.txt` (from `scripts/trace_voice_modules.py`) list the stdlib/app modules
and package metadata the helper imports from outside voice_libs; `vani.spec` adds them.

## 2.3 Japa track — Frozen (P2-3)

```python
# vani/audio/recitation.py   FFmpeg only, no AI: 108 rounds cost one recitation
RecitationSpec(round_wav, speed=0.85, repeats=1, gap_s=2.0, bed=None, bed_db=-22.0,
               lead_in_s=3.0, tail_s=6.0, out_format="mp3", loudness_lufs=-16.0,
               true_peak_db=-1.5, mp3_kbps=320)        # speed 0.75-1.0, repeats 1-108
build_recitation(spec, dst, progress, cancel) -> Path
make_track(spec, dst, title, cover=None, subtitle="", mp4=False, ...) -> TrackResult(audio, cover, mp4, seconds)
default_cover(title, dst, subtitle="") -> Path   # Qt, so Devanagari and Tamil are shaped
```

1. atempo (pitch kept) when speed < 1, then the round is trimmed to the voice (20 ms margin)
   and a gap of silence added. 2. `-stream_loop` repeats round+gap sample-exactly; the last
   gap is dropped, lead-in and tail added. 3. The bed is made by `extend_loop` to the full
   length (fades in over the lead-in, out over the tail) and set to voice LUFS + bed_db.
4. One loudness measurement of the mix, then a linear gain to -16 LUFS and a limiter at
   -1.5 dB (not loudnorm's second pass, which turns dynamic and lifts the bed). MP3 gets
   ID3 title and cover. `--recite` builds the track when `--takes` is 1; for IndicF5 the
   speed is the voice's own pace and no atempo is used.

## 2.4 Mantras page — Frozen (P2-4)

```python
# vani/ui/mantra_tab.py   built on first visit (Ctrl+3); loads the script fonts once
MantraTab(runner, model_manager_factory=None)
    preview(new_take=False)   # GPU job: speak one round (recite, takes=1), then a 1-round WAV at speed
    build()                   # reuses the last round when voice_key() is unchanged (CPU job), else speaks first
    voice_key() -> tuple      # text, lang, engine, voice, style (Parler), whole verse, pauses, speed (IndicF5)
    cancel(); shutdown()
# vani/ui/theme.py  load_script_fonts() (once), script_font(lang, px=16)
```

Rounds live in temp/<job>/; the track goes to outputs/<title>_<N>x.<fmt> (never overwritten,
`_2`, `_3`...), with `<title>_<N>x.cover.png` when no cover is chosen. Build releases the GPU
before the FFmpeg work. UI tests use the fake voice helper (tests/fake_voice_helper.py).

## 3.1 Model catalog and Models page — Frozen (P3-1)

```python
# vani/models/catalog.py   no torch, no network (except download)
ModelRow(engine_id, name, kind, status, size_bytes, download_gb, est_vram_gb, licence, builtin,
         source, folders, gated, problem)       # status: Ready | Not downloaded | Partly downloaded |
                                                #   Needs sign-in | Broken | Folder missing
catalog() -> list[ModelRow]; row(engine_id)     # built-ins (ENGINE_DOWNLOADS) then registry entries
download(engine_id, progress, cancel, log)      # the engine's missing parts; offline mode restored after
delete(engine_id, loaded_engine_id=None) -> int # unmarks the download record; never outside models/
hf_signed_in() -> bool                          # ~/.cache/huggingface/token exists; never read
open_hf_login()                                 # new console: VaniStudioCLI.exe --hf-login (huggingface_hub.login)
duplicate_cache() -> list[str]                  # repos in the default cache not in models/hf
# vani/ui/models_tab.py  ModelsTab(runner, model_manager_factory=None): refresh, select(engine_id),
#   download_selected, test_selected (GPU job; release_all after), delete_selected (confirm), sign_in
```

Settings keeps folders, GPU limit, temp purge and offline mode. `--e2e-models` deletes IndicF5,
downloads it again and tests it through the window.

## 3.2 Bring your own model — Frozen (P3-3)

```python
# vani/models/byom.py   no torch; reads config.json / model_index.json and .safetensors headers only
KINDS: audioldm2 (AudioLDM2Pipeline), musicgen (model_type musicgen), parler (model_type parler_tts)
Detected(source, folder, repo, kind, licence, weights_bytes, params, est_vram_gb, problems, warnings)
  .ok .kind_name .domain .class_path
inspect(folder) -> Detected     # refuses: pickled-only weights, auto_map (trust_remote_code), other
                                #   types, est_vram_gb (params*2 B*1.25 + 0.6 GB) > Settings limit
detect(folder_or_repo, progress, cancel, log)   # a repo id is downloaded first (download_repo)
download_repo(repo) -> snapshot  # dm.download; skips pickles and a .fp32. twin of a smaller file
add(detected, name, languages=()) -> EngineSpec # models_registry.json (+ .bak); id "my-<slug>"
edit(id, display_name=None, languages=None); set_enabled(id, bool); remove(id)  # files stay
# EngineSpec gains languages, license, est_vram_gb, enabled; registry.list_specs(include_disabled=False),
#   registry.is_builtin(id), spec_from_entry(dict). catalog: TURNED_OFF status, ModelRow.enabled/.languages
# A Parler BYOM model runs in the voice helper: {"cmd": "load", "engine": "parler", "model": <path|repo>};
#   profiles.own_parler_models() gives it built-in profiles (speaker x style) in its languages.
# MusicGen keeps every channel (stereo variants stay stereo).
# vani/ui/add_model_dialog.py  AddModelDialog(runner, parent) -> .spec; EditModelDialog(row, parent)
# ModelsTab: add_model (then test_selected), edit_selected, toggle_selected, remove_selected;
#   signal models_changed -> Soundscapes.refresh_engines, Mantras/Voices profiles
```

`--e2e-byom` adds MusicGen Stereo Small from its repo id, tests it, makes a stereo clip on the
Soundscapes page, and checks that a .bin-only and an unknown model are refused.

## 3.3 Voice profiles and Voices page — Frozen (P3-2)

```python
# vani/voice/profiles.py   models/custom/voices/profiles.json (+ <voice>.wav / .txt per copied voice)
VoiceProfile(id, name, engine, lang="", speaker=None, style=None, description=None, voice=None,
             speed=0.85, consent=False, builtin=False, created="")   # lang "" = any (copied voices)
  .tts_fields() -> {voice, style, description}; .key(); .label; .speaks(lang)
list_profiles(lang=None)        # built-in (Parler speaker x style, IndicF5 parler-*), yours, hand-made pairs
get(id); find(name_or_id, lang=None); new_id(name) -> "my-<slug>"
save(profile, clip=None, transcript=None)   # validate(); IndicF5 needs consent, a usable clip, words
delete(id) -> files             # a copied voice's files go to the Recycle Bin (recycle())
check_clip(wav) -> ClipCheck(seconds, peak_db, rms_db, noise_db, problems, warnings)
                                # 6-15 s; silent / too quiet (< -35 dB) / clipped refuse; noise warns
prepare_clip(src, dst) -> ClipCheck   # FFmpeg -> 24 kHz mono, trim quiet ends (-45 dB, 150 ms kept)
# TtsRequest.description (Parler: own words, {speaker} filled in); ReciteOptions.description, .profile
# IndicF5Engine.ensure_voice accepts a full path to an unsaved .wav with its .txt (Try it)
# vani/ui/voices_tab.py  VoicesTab(runner, model_manager_factory=None), signal profiles_changed;
#   new_profile(engine), copy_profile, save, delete_profile, use_clip(path), toggle_record, try_it
#   Recorder(QObject): QAudioSource 24 kHz mono int16 (or the device's format), stops at 15 s
# vani/ui/mantra_tab.py  one Voice profile box (yours first), refresh_profiles(), engine_id()
```

`--recite --profile NAME` uses a profile. `--e2e-voices` makes a Parler profile in own words, checks
that a silent recording is refused, copies a voice from a clip with IndicF5, uses each on the
Mantras page, then deletes them.

## 4.1 Book extraction — Frozen (P4-1)

```python
# vani/books/extract.py   pypdfium2 (Apache-2.0/BSD-3) + BeautifulSoup (MIT); CPU only
BOOK_LANGS = {"en", "ta", "hi", "sa"}
TocEntry(id, title, level=1, page=None)        # EPUB "c001"..; PDF bookmark "b001".. (1-based page)
Part(id, title, level, text, source, pages=None, needs_ocr=(), notes=[])   .words
Extracted(kind, title, author, lang, parts, notes, page_count=None)        .needs_ocr
toc(path) -> list[TocEntry]                    # EPUB chapters (nav.xhtml, else toc.ncx) / PDF bookmarks
extract_epub(path, ids=None, progress, cancel) # spine order; a part runs from its TOC anchor to the next;
                                               #   "front" = text before the first chapter; <br> = "\n"
extract_pdf(path, pages=(first, last) | None, progress, cancel)   # 1-based, inclusive
extract(path, ids=None, pages=None, ...)       # by file type; ExtractError (message for the user)
garbled_score(text) -> (share, indic_words); is_garbled(text)     # >= 5 words and > 15% impossible
clean_chars(text); guess_lang(text); parse_range("12-80"); kind_of(path); pdf_page_count(path)
```

A part's text is paragraphs joined by a blank line. EPUB: footnote markers, `<aside>` footnotes,
images, scripts and the nav page are dropped; a one-letter `alt` (drop capital) is kept; tables are
read row by row (`cell; cell`). PDF: lines come from pdfium's characters; a line in the top or
bottom 8% that repeats on at least 40% of the pages (digits equal), and a bare page number, is
dropped; paragraphs break at a gap over 1.6 lines, an indent, a short line that ends a sentence, or
a change of type size; `word-`/`next` is joined. Tamil fixes: a tiny copy of a letter drawn over
it is dropped, an invented space between touching glyphs is dropped, a letter drawn twice in one
place (fake bold) is kept once. A page with under 20 letters and a picture, or garbled text, is
listed in `needs_ocr` and becomes `[Page N needs OCR]` in the text. Parts split at bookmarks (page
boundaries), else the range is one part (`p0012`, "Pages 12-30").

## 4.2 Book folder — Frozen (P4-1)

```python
# vani/books/project.py   books/<book>/book.json (+ .bak) and chapters/<NNN_name>[.raw].txt
Book.create(source, lang=None, ids=None, pages=None, title=None, root=None, progress, cancel) -> Book
Book.open(folder); list_books(root=None)
book.title .author .lang .source{path,name,kind,size,sha256,pages,page_count} .notes .chapters
Chapter(id, title, file, level, source, pages, needs_ocr, status, kept, ready_sha, notes)
book.chapter(id) path(ch, raw=False) read(ch, raw=False)
book.save(ch, text, status=None)     # your edit -> "review"; a Ready chapter whose text changed -> "review"
book.set_status(ch, s); keep(ch, key, on=True); set_lang(lang)
book.mark_ready(ch, open_warnings=())   # NotReady while warnings are open or pages need OCR; stores sha256
book.is_ready(ch)                     # status ready AND the file still hashes to ready_sha
book.split(ch, at) -> Chapter; merge(ch)   # files are numbered by creation; book.json holds the order
book.source_changed(); summary(); text_sha(text)
extract_cli(source, pages, chapters, lang, title)   # --extract BOOK [--pages 12-80 | --chapters 2-5]
                                                    #   [--book-lang ta] [--title NAME]
```

Statuses: extracted -> cleaned -> review -> ready. The source file is never copied.

## 4.3 Numbers to words — Frozen (P4-2)

```python
# vani/text/numbers.py   num2words (LGPL, English) + indic-numtowords (MIT, AI4Bharat: ta, hi, sa)
LANGS = ("en", "ta", "hi", "sa"); DIGITS   # ASCII, Devanagari and Tamil digits
to_words(token, lang, suffix="") -> str | None   # "2,345" -> "two thousand three hundred and forty-five"
                                                 # 1,00,000 -> ஒரு லட்சம் / एक लाख; 3.5 -> three point five
                                                 # en 1100-2099 as a year; 21st, 10ஆம் as ordinals
find_numbers(text, lang) -> list[NumberMatch(start, end, text, words | None)]
expand(text, lang) -> (text, [(start, end, before, after)])
```

`words` is None (left for the scanner) for ranges (1990-95), references (1.2.3, 1.E.8), times
(10:30), fractions, leading zeros (007), more than 12 digits, and numbers glued to letters (4G).

## 4.4 Old Tamil fonts — Frozen (P4-2)

```python
# vani/text/legacy_tamil.py   open-tamil (MIT) converters
candidates(text) -> bool        # no Tamil letters, and >= 25% words with signs inside or >= 30% accented Latin
convert(text) -> (text, name)   # every encoding tried (Bamini, TSCII, TAB, TAM, Anjal...); the most
                                #   plausible Tamil wins; ValueError under 0.8
looks_legacy(text) -> float
```

## 4.5 Auto-cleaner — Frozen (P4-2)

```python
# vani/text/clean.py
CleanOptions(unwrap=True, numbers=True, symbols=True, spaces=True)
clean(text, lang, opts) -> CleanResult(text, changes: [Change(start, end, before, after, rule)])
                                # positions in the cleaned text; .count(rule), .summary()
```

Order: NFC, invisible characters, unwrap (a single line break after a line of 60+ characters
that does not end a sentence, before a line of 20+; `chil-`/`dren` joined), scene breaks
(`* * *`) and bullets removed, ₹/Rs/INR amounts, %, °, & in words, numbers, spaces. Running
headers and page numbers were already removed by the extractor (4.1). `[Page N needs OCR]`
marks, web and e-mail addresses are never changed.

## 4.6 Warning scanner — Frozen (P4-2)

```python
# vani/text/scan.py
MAX_SENTENCE = 250
KINDS = ("number", "roman", "mixed_script", "legacy_tamil", "long_sentence", "symbol", "no_text")
scan(text, lang, kept=()) -> list[TextWarning(kind, start, end, text, message, fix, key)]   # by position
TextWarning.key = "kind:<sha1 of its sentence, 10>:text"; .keep_all_key = "kind:*:text"
sentences(text); line_col(text, pos); counts(warnings); roman_value("XIV"); Spans
```

number: any token with a digit (fix = words when it can be read safely). roman: two or more
capitals that form a numeral, or one after Chapter/Part/Book... or a ruler's name (Henry VIII ->
"the eighth"); I'm, MIX, CD... are not. mixed_script: letters of another script (Latin in a Tamil
book, Devanagari in an English one). legacy_tamil (Tamil books): a paragraph that converts from an
old font (fix = the Unicode text). long_sentence: over 250 characters (Mr./Mrs./initials do not end
a sentence; a line break does). symbol: web and e-mail addresses, signs that are not ordinary
punctuation. no_text: `[Page N needs OCR]`. A kept key hides the warning.

## 4.7 AI cleanup round trip — Frozen (P4-2)

```python
# vani/text/ai_prompt.py   the app never calls an AI: the user copies and pastes
cleanup_prompt(text, warnings, lang) -> (prompt, Ticket(passages, lang))
                                # each flagged sentence (paragraph for old fonts) as [[n]]...[[/n]]
apply_answer(text, ticket, answer) -> (text, Applied(replaced, unchanged, skipped))
                                # AnswerError: no markers, a passage missing or empty (nothing replaced)
                                # a passage edited since the copy is skipped; one that moved is found
parse_answer(answer); apply_replacements(text, [(start, end, new)])
```

## 4.8 Chapter review — Frozen (P4-2)

```python
# vani/books/review.py
clean_chapter(book, ch, opts=None, force=False) -> CleanResult   # raw -> clean -> save(status="cleaned")
                                # ChapterEdited for a chapter in review/ready unless force
scan_chapter(book, ch) -> list[TextWarning]                      # with the chapter's kept keys
scan_cli(folder, chapter=None, do_clean=False)                   # --scan BOOK_FOLDER [--chapter N] [--clean]
```

`--scan` prints `file.txt:line:col  Kind: 'text'  -> fix`, at most 50 per chapter, and a total.
A folder name alone is looked up in `books\`. `Book.save` drops a page from `needs_ocr` when its
`[Page N needs OCR]` mark is gone from the text.

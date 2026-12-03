# Troubleshooting

Find the message you see, then follow the fix. Run `python -m vani.app --selftest`
(or `VaniStudio.exe --selftest`) first: it checks most of these for you.

This page grows with every PR.

## Setup problems

### "this Python ... does not have the app's packages" (or `No module named 'soundfile'`)

The project's environment is not turned on, so Windows used another Python.
Run, in the project folder:

```powershell
.\.venv\Scripts\Activate.ps1
```

Your prompt should start with `(.venv)`. Do this in every new PowerShell window.

### "running scripts is disabled on this system"

PowerShell blocks the venv activation script. Run once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then run `.\.venv\Scripts\Activate.ps1` again.

### "py is not recognized" or "No suitable Python runtime found"

Python 3.12 is not installed, or was installed without the launcher. Reinstall
it from python.org (SETUP step 2) and keep **py launcher** ticked.

### Self-test says `[WARN] Python 3.13...` (or another version)

You are running a Python that is not 3.12, usually because the venv is not
turned on. Run `.\.venv\Scripts\Activate.ps1` and try again. If the venv
itself was made with another version, delete the `.venv` folder and redo
SETUP step 5 with `py -3.12`.

### "No module named vani"

The venv is not active, or the install step was skipped. Run:

```powershell
.\.venv\Scripts\Activate.ps1
```

```powershell
python -m pip install -e ".[dev]"
```

## FFmpeg

### `[FAIL] FFmpeg  FFmpeg not found` (or `ffprobe not found`)

Copy **both** `ffmpeg.exe` and `ffprobe.exe` into the project's `bin\` folder
(SETUP step 6). The loop extender and every export need them.

### The source finds FFmpeg but `VaniStudio.exe` does not

The `.exe` looks in its own `dist\VaniStudio\bin\` folder (then PATH). The
build script copies FFmpeg there only while building, so if you added FFmpeg
after building, run `.\scripts\build_exe.ps1` again.

### "FFmpeg failed (exit code 1)" while building a loop

The lines under `--- ffmpeg said ---` explain why. Common causes: the clip is
not an audio file, or the output file is open in a player. Close the player
and try again.

## Loop extender

### "is too short for a 3 s crossfade"

Each clip must be at least three times the crossfade (for 3 s, at least 9 s).
Use a longer clip or a shorter `--crossfade`.

### Building a 60 or 120 minute track seems slow

That is expected: a 60-minute MP3 takes about a minute on an i7 laptop,
120 minutes about two. The percentage moves once the long track starts
encoding.

### Leftover `.partial.mp3` files or folders in `temp\`

A job that crashed (not cancelled) can leave these. Delete them while the app
is closed. `python -m vani.audio.storage --report` shows how much temp space is used.

## Models and caches

### Duplicate cache warning

`[WARN] Duplicate cache  C:\Users\<you>\.cache\huggingface exists`

Some other program (or an earlier experiment) downloaded Hugging Face models to
the default place. Vani Studio never reads from there; it only uses
`models\hf\`. You can:

- leave it (it only wastes disk space), or
- if it holds models Vani Studio uses, move its `hub` folder into
  `models\hf\` so they are not downloaded again:

  ```powershell
  robocopy "$env:USERPROFILE\.cache\huggingface\hub" ".\models\hf\hub" /E /MOVE
  ```

  Only do this if no other app on your PC still needs those files.

Or let the app move them for you:

```powershell
python -m vani.audio.storage --adopt-default-cache
```

### `[WARN] Fonts  N of 16 found`

A font file the app uses is missing from `assets\fonts\`. Run `git pull`
(they are in Git), or see `assets\fonts\README.md`. Extra font families you
add yourself are fine: Git ignores them.

### `[WARN] CUDA  PyTorch not installed`

Install it (SETUP step 5, item 4):

```powershell
python -m pip install torch --index-url https://download.pytorch.org/whl/cu128
```

### PyTorch says CUDA is not available

`torch.cuda.is_available()` is `False`, or the version ends in `+cpu`:

1. Check the driver: `nvidia-smi` must show your GPU and `CUDA Version` 12.8 or higher.
   If not, update the NVIDIA driver (SETUP step 1).
2. You may have the CPU build. Reinstall the CUDA build:

   ```powershell
   python -m pip uninstall -y torch
   ```

   ```powershell
   python -m pip install torch --index-url https://download.pytorch.org/whl/cu128
   ```

### Model download keeps stopping ("connection was forcibly closed")

Some networks drop long downloads. The command retries up to eight times by itself
and keeps every finished file, so just run it again until it says `Done.`
Each run continues where the last one stopped.

### "Model not found" or "offline" error when generating

The model has not been downloaded, or the download did not finish. Run
`python -m vani.tools.download_models --list`, then
`python -m vani.tools.download_models` for any model that says
`not downloaded`. (With `"offline": true` the app never downloads by itself.)

### "Not enough free GPU memory to load this model"

Another program is using the GPU (a game, a browser with video, another AI
app). Close it and try again. `nvidia-smi` shows what is using GPU memory.

### "The GPU ran out of memory"

Use fewer variations (1 instead of 3) or a shorter clip, then try again. The
model is unloaded after the error, so you do not need to restart.

### Generation is slow

A 20 s AudioLDM 2 clip at 100 steps takes about a minute on an RTX 4050 Laptop.
Plug the laptop in: on battery, Windows slows the GPU down a lot. Use fewer
`--steps` (for example 50) for quick drafts.

## The .exe

### `VaniStudio.exe` is not found after the build

The build failed. Scroll up in the build window for the first red line. Most
often the venv is not active or `pyinstaller` is missing: rerun
`python -m pip install -e ".[dev]"`.

### Windows SmartScreen says "Windows protected your PC"

The `.exe` is not code-signed. Click **More info**, then **Run anyway**. It is
your own build.

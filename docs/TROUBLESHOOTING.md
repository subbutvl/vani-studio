# Troubleshooting

Find the message you see, then follow the fix. Run `python -m vani.app --selftest`
(or `VaniStudio.exe --selftest`) first: it checks most of these for you.

This page grows with every PR.

## Setup problems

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

PR 2 adds an automatic "move it for me" option to the self-test.

### `[WARN] Fonts  N of 16 found`

A font file the app uses is missing from `assets\fonts\`. Run `git pull`
(they are in Git), or see `assets\fonts\README.md`. Extra font families you
add yourself are fine: Git ignores them.

### `[WARN] CUDA  PyTorch not installed yet`

Expected until PR 2, which installs PyTorch with CUDA.

## The .exe

### `VaniStudio.exe` is not found after the build

The build failed. Scroll up in the build window for the first red line. Most
often the venv is not active or `pyinstaller` is missing: rerun
`python -m pip install -e ".[dev]"`.

### Windows SmartScreen says "Windows protected your PC"

The `.exe` is not code-signed. Click **More info**, then **Run anyway**. It is
your own build.

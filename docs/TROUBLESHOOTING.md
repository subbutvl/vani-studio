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

### `[WARN] FFmpeg  FFmpeg not found`

Copy `ffmpeg.exe` and `ffprobe.exe` into the project's `bin\` folder
(SETUP step 6). From PR 1 on this becomes an error, because the loop extender
needs FFmpeg.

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

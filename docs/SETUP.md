# Setup: from a fresh Windows PC to a working Vani Studio

Follow the steps in order. Each step shows the exact command to copy and what
you should see afterwards. Run commands in **PowerShell** (press Start, type
`PowerShell`, press Enter).

## What you need

| Item | Why | Size |
| --- | --- | --- |
| Windows 11, 64-bit | The app is built for it | — |
| NVIDIA GPU driver (2024 or newer) | Runs the AI models on the GPU (needed from PR 2) | ~700 MB |
| Python 3.12 (64-bit) | Runs the app from source | ~100 MB |
| Git | Downloads the project and its updates | ~300 MB |
| FFmpeg (essentials build) | Joins, converts and tags audio (required) | ~100 MB |
| Free disk space | Python packages ~4 GB, AI models ~8–10 GB | 15 GB or more |

> **Why exactly Python 3.12?** PyTorch and the audio libraries are tested on
> it. Python 3.13 may be installed too; the commands below pick 3.12 with
> `py -3.12`.

## Step 1. Install the NVIDIA driver

1. Open <https://www.nvidia.com/en-us/drivers/> and pick your GPU (for example
   GeForce RTX 4050 Laptop GPU).
2. Install it and restart.
3. Check it:

   ```powershell
   nvidia-smi
   ```

   Expected: a table that shows your GPU name and a `CUDA Version` of 12.0 or
   higher.

## Step 2. Install Python 3.12

1. Open <https://www.python.org/downloads/windows/> and download the latest
   **Python 3.12.x Windows installer (64-bit)**.
2. In the installer, tick **Add python.exe to PATH**, then click **Install Now**.
3. Check it:

   ```powershell
   py -3.12 --version
   ```

   Expected: `Python 3.12.x`.

## Step 3. Install Git

1. Download it from <https://git-scm.com/download/win> and install with the
   default options.
2. Check it:

   ```powershell
   git --version
   ```

## Step 4. Get the project

Skip this if the folder `D:\OrganizedProjects\AI-Experiments\vani-studio`
already exists.

```powershell
cd D:\OrganizedProjects\AI-Experiments
```

```powershell
git clone https://github.com/subbutvl/vani-studio.git
```

```powershell
cd vani-studio
```

## Step 5. Create the Python environment and install packages

A "venv" is a private folder of Python packages just for this project, so
nothing clashes with other projects.

1. Create it (only once):

   ```powershell
   py -3.12 -m venv .venv
   ```

2. Turn it on. Do this every time you open a new PowerShell window:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   Your prompt now starts with `(.venv)`.

   If you see *"running scripts is disabled on this system"*, run this once and
   try again:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

3. Install the app and its developer tools:

   ```powershell
   python -m pip install --upgrade pip
   ```

   ```powershell
   python -m pip install -e ".[dev]"
   ```

   Expected last line: `Successfully installed ... vani-studio-0.0.1 ...`.
   This takes a few minutes (PySide6 is about 200 MB).

> PR 2 adds one more install here: PyTorch with CUDA and the AI libraries
> (`.[gpu]`). It is not needed yet.

## Step 6. Put FFmpeg in the `bin` folder

The loop extender and every export need FFmpeg, so the self-test fails without it.

1. Open <https://www.gyan.dev/ffmpeg/builds/> and download
   **ffmpeg-release-essentials.zip**.
2. Open the zip, go into its `bin` folder, and copy **ffmpeg.exe** and
   **ffprobe.exe** into the project's `bin\` folder.
3. Check it:

   ```powershell
   .\bin\ffmpeg.exe -version
   ```

If FFmpeg is already on your PATH (for example in `C:\ffmpeg\bin`), the app
uses that too, but a copy in `bin\` is preferred because the `.exe` build takes
it from there.

## Step 7. Fonts

The fonts the app needs are already in Git, so a fresh clone has them. If the
self-test says some are missing, see [assets/fonts/README.md](../assets/fonts/README.md).

## Step 8. Run the self-test

```powershell
python -m vani.app --selftest
```

Expected output (your paths may differ):

```text
Vani Studio 0.0.1 self-test
------------------------------------------------------------
[OK  ] Python           3.12.2 (...\vani-studio\.venv\Scripts\python.exe)
[OK  ] App folder       D:\OrganizedProjects\AI-Experiments\vani-studio
[OK  ] config.json      ...\config.json (not created yet, using defaults)
[OK  ] models           ...\vani-studio\models
[OK  ] models/hf        ...\vani-studio\models\hf
[OK  ] models/torch     ...\vani-studio\models\torch
[OK  ] models/custom    ...\vani-studio\models\custom
[OK  ] soundscapes      ...\vani-studio\soundscapes
[OK  ] outputs          ...\vani-studio\outputs
[OK  ] temp             ...\vani-studio\temp
[OK  ] logs             ...\vani-studio\logs
[OK  ] bin              ...\vani-studio\bin
[OK  ] FFmpeg           ...\vani-studio\bin\ffmpeg.exe
[OK  ] ffprobe          ...\vani-studio\bin\ffprobe.exe
[OK  ] Fonts            16 of 16 found in ...\vani-studio\assets\fonts
[OK  ] HF_HOME          ...\vani-studio\models\hf
[WARN] CUDA             PyTorch not installed yet (it arrives with the AI engines in PR 2)
[OK  ] Duplicate cache  none found
------------------------------------------------------------
Self-test passed.
```

`[WARN]` lines are information, not errors. `[FAIL]` lines are errors; look
them up in [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

The self-test also creates any missing folders, so it is safe to run any time.

## Step 9. Run the tests

```powershell
python -m pytest
```

Expected: the last line says `passed` with no `failed` (about 50 tests, under a
minute; the audio tests need FFmpeg). Tests marked `gpu` (from PR 2) are skipped unless you
ask for them with `python -m pytest -m gpu`.

## Step 10. Try the loop extender

```powershell
python -m vani.tools.make_test_audio
```

```powershell
python -m vani.audio.loop_extender soundscapes\test_rain.wav --minutes 2 --cover soundscapes\test_cover.png --title "Test Rain"
```

Expected last line: `Done: ...\outputs\test_rain_2min.mp3  (120.0 s)`.

## Step 11. Build the .exe (optional)

See [BUILD.md](BUILD.md).

## Getting updates later

```powershell
git pull
```

```powershell
python -m pip install -e ".[dev]"
```

Then run the self-test again.

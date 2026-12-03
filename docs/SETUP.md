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

4. Install PyTorch with CUDA (the GPU version, about 3 GB). It comes from
   PyTorch's own download site, so it is a separate command:

   ```powershell
   python -m pip install torch --index-url https://download.pytorch.org/whl/cu128
   ```

5. Install the other AI libraries:

   ```powershell
   python -m pip install -e ".[gpu,dev]"
   ```

6. Check that PyTorch sees your GPU:

   ```powershell
   python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
   ```

   Expected: something like `2.11.0+cu128 True`. If it says `+cpu` or `False`,
   see [TROUBLESHOOTING.md](TROUBLESHOOTING.md#pytorch-says-cuda-is-not-available).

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
Vani Studio 0.2.0 self-test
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
[OK  ] CUDA             NVIDIA GeForce RTX 4050 Laptop GPU, 5.0 of 6.0 GB VRAM free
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
minute; the audio tests need FFmpeg). Tests marked `gpu` are skipped unless you ask for them.
After downloading the models (step 10), run the GPU tests too:

```powershell
python -m pytest -m gpu
```

They load each model, make two 5 s clips, and check GPU memory stays under 5.5 GB
and returns to normal after unloading (about 3–5 minutes).

## Step 10. Download the AI models (one time, ~10.7 GB)

```powershell
python -m vani.tools.download_models
```

Then try one:

```powershell
python -m vani.engines.audioldm2_engine "gentle rain on leaves" --seconds 10
```

Details, sizes, licences and tips: [MODELS.md](MODELS.md).

## Step 11. Try the loop extender

```powershell
python -m vani.tools.make_test_audio
```

```powershell
python -m vani.audio.loop_extender soundscapes\test_rain.wav --minutes 2 --cover soundscapes\test_cover.png --title "Test Rain"
```

Expected last line: `Done: ...\outputs\test_rain_2min.mp3  (120.0 s)`.

## Step 12. Open the app window

```powershell
python -m vani.app
```

The Soundscapes page opens. Follow [USER_GUIDE.md](USER_GUIDE.md) to make a
clip and a 60-minute track.

## Step 13. Build the .exe (optional)

See [BUILD.md](BUILD.md). It makes `dist\VaniStudio\VaniStudio.exe`, which
runs without Python and can be copied to another PC.

## Getting updates later

```powershell
git pull
```

```powershell
python -m pip install -e ".[dev]"
```

Then run the self-test again.

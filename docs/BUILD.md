# Building VaniStudio.exe

> Draft. The full guide (window app, fonts, moving to another PC with
> screenshots) is completed in PR 3. Every PR builds the `.exe` once so the
> build never breaks unnoticed.

## Build it

1. Open PowerShell in the project folder and turn on the venv:

   ```powershell
   cd D:\OrganizedProjects\AI-Experiments\vani-studio
   ```

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

2. Run the build script:

   ```powershell
   .\scripts\build_exe.ps1
   ```

   It takes about a minute today (several minutes once PyTorch is added in
   PR 2). The last lines are the `.exe`'s own self-test and end with
   `Self-test passed.`

3. Run it yourself any time:

   ```powershell
   .\dist\VaniStudio\VaniStudio.exe --selftest
   ```

## What the build does

1. Runs PyInstaller with `packaging\vani.spec` in **onedir** mode: one folder,
   `dist\VaniStudio\`, holding `VaniStudio.exe` and everything it needs.
   (Not onefile: a single-file `.exe` unpacks itself to `%TEMP%` on every
   start, which is slow and breaks the "folders beside the exe" rule.)
2. Writes `dist\VaniStudio\config.json` so `models_dir` points at the repo's
   `models\` folder. The `.exe` and the source share one copy of the models.
3. Creates `bin\`, `soundscapes\`, `outputs\`, `temp\`, `logs\` beside the
   `.exe`, copies `bin\ffmpeg.exe` and `bin\ffprobe.exe`, and copies the 16 app
   fonts (with licences) into `assets\fonts\`. Rebuild after changing FFmpeg.
4. Runs `VaniStudio.exe --selftest`.

## What is inside, and how big

| Stage | Inside `dist\VaniStudio\` | Size |
| --- | --- | --- |
| PR 0–1 (now) | Python runtime, app code, fonts, and FFmpeg (about 220 MB of it) | ~240 MB |
| PR 2 onward | + PyTorch with CUDA libraries, diffusers, transformers | ~3 GB |
| PR 3 onward | + PySide6 window libraries and fonts | ~3 GB |

**Models are never inside the `.exe` folder.** They stay in `models\`.

## Clean rebuild

Delete `build\` and `dist\`, then run `.\scripts\build_exe.ps1` again. The
script already passes `--clean`, so this is rarely needed.

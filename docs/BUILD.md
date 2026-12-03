# Building VaniStudio.exe

The build makes one folder, `dist\VaniStudio\`, that runs on any Windows 11
PC with an NVIDIA GPU, with no Python installed. The AI models are **not**
inside it: they stay in the central `models\` folder.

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

   It takes about 5 to 10 minutes (PyTorch is large). At the end it runs two
   checks by itself: the self-test (last line `Self-test passed.`) and a
   start-up check that opens the window for 3 seconds (last line ends in
   `PASS`).

3. Start the app: double-click `dist\VaniStudio\VaniStudio.exe`, or:

   ```powershell
   .\dist\VaniStudio\VaniStudio.exe
   ```

## The two .exe files

| File | What it is for |
| --- | --- |
| `VaniStudio.exe` | The app window. Double-click this one. |
| `VaniStudioCLI.exe` | The same app for PowerShell: the self-test, quick AI clips, and the start-up check print their results here. |

Both share the `_internal\` folder, so the second one costs no extra disk.

```powershell
.\dist\VaniStudio\VaniStudioCLI.exe --selftest
```

```powershell
.\dist\VaniStudio\VaniStudioCLI.exe --generate "gentle rain on leaves" --seconds 10
```

```powershell
.\dist\VaniStudio\VaniStudioCLI.exe --smoke
```

`--smoke` opens the window, waits 3 seconds, closes it and prints how much RAM
it used (the target is under 120 MB, and PyTorch must not be loaded yet). The
number judged is the memory only Vani Studio uses, which is what Task Manager
shows; the "working set" in brackets also counts Windows and Qt files shared
with other programs, and changes by about 10 MB from one start to the next.

## What the build does

1. Runs PyInstaller with `packaging\vani.spec` in **onedir** mode: one folder
   holding both `.exe` files and everything they need. (Not onefile: a
   single-file `.exe` unpacks itself to `%TEMP%` on every start, which is slow
   and breaks the "folders beside the exe" rule.)
2. Writes `dist\VaniStudio\config.json` so `models_dir` points at the repo's
   `models\` folder (the `.exe` and the source share one copy of the models),
   and copies `"offline": true` from your own `config.json` once the models
   are downloaded.
3. Creates `bin\`, `soundscapes\`, `outputs\`, `temp\` and `logs\` beside the
   `.exe`, copies `bin\ffmpeg.exe` and `bin\ffprobe.exe`, the 16 app fonts
   (with licences) into `assets\fonts\`, and the app icon into
   `assets\icons\`. Rebuild after changing FFmpeg or the fonts.
4. Runs `VaniStudioCLI.exe --selftest` and `VaniStudioCLI.exe --smoke`.

## What is inside, and how big

| Part | Size |
| --- | --- |
| PyTorch with its CUDA libraries | about 4.2 GB |
| Python, PySide6 (window), diffusers, transformers, app code | about 0.3 GB |
| FFmpeg and fonts | about 0.2 GB |
| **Total `dist\VaniStudio\`** | **about 4.7 GB** |

**Models are never inside the `.exe` folder.** They stay in `models\`
(about 10.7 GB).

## Moving the app to another PC

The other PC needs Windows 11, an NVIDIA GPU with a recent driver, and about
16 GB free. It does **not** need Python, Git or FFmpeg.

1. Copy the whole `dist\VaniStudio\` folder (for example to
   `D:\VaniStudio\` on the other PC, by USB drive or network).
2. Copy the `models\` folder too, and put it **inside** the copied folder:
   `D:\VaniStudio\models\`. (Copying `models\hf\` is enough.)
3. On the other PC, open `D:\VaniStudio\config.json` in Notepad and change
   `models_dir` to just `models`, so the app looks beside itself:

   ```json
   {
     "models_dir": "models",
     "offline": true
   }
   ```

   (Or leave it, open the app, and set **Settings > Models folder** to
   `D:\VaniStudio\models`, save, and restart.)
4. Check it in PowerShell:

   ```powershell
   D:\VaniStudio\VaniStudioCLI.exe --selftest
   ```

   Every line should be `[OK]`, and the `CUDA` line should name the GPU.
5. Double-click `D:\VaniStudio\VaniStudio.exe`.

Everything the app makes stays inside its own folder (`soundscapes\`,
`outputs\`, `logs\`), so the whole folder can move again later.

## Clean rebuild

Delete `build\` and `dist\`, then run `.\scripts\build_exe.ps1` again. The
script already passes `--clean`, so this is rarely needed.

A rebuild replaces `dist\VaniStudio\`, but the script keeps what the built app
made: it copies `soundscapes\`, `outputs\` and `logs\` to `dist\_kept\` (checking each file) during
the build, copies them back afterwards, checks every file arrived, and only then deletes the backup. If a build fails, they wait safely in
`dist\_kept\` and come back with the next successful build. Do not delete
`dist\` while `dist\_kept\` holds files you want.

## For developers

- `scripts\screenshots.py` saves the page screenshots used in USER_GUIDE.md.
- `python -m vani.tools.e2e_gui` runs the full flow through the real window on
  the GPU (Rain preset, 20 s clip, 60-minute MP3 and MP4);
  `VaniStudioCLI.exe --e2e` runs the same check with the built app.
  `VaniStudioCLI.exe --e2e-mantra` does the same for the Mantras page: it previews
  Gayatri, then builds 108 rounds at 0.85x over a rain clip as MP3 + MP4.
- `scripts\make_icon.py` makes `assets\icons\vani.ico` and `vani.png` from the artwork in `assets\icons\vani_source.png`. To change the icon, replace that file, run the script, and rebuild.

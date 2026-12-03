# Troubleshooting

Find the message you see, then follow the fix. Run `python -m vani.app --selftest`
(or `VaniStudioCLI.exe --selftest` for the built app) first: it checks most of
these for you. In the app window, every error has a **Copy details** button,
and the full text is also in `logs\vani.log`.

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

## The app window

### The window does not open, or closes at once

Run the console twin, which prints the reason:

```powershell
.\dist\VaniStudio\VaniStudioCLI.exe --smoke
```

From source, run `python -m vani.app --smoke`. The last lines name the error;
`logs\vani.log` has the same text. A missing `PySide6` means the venv is not
turned on (see the first section).

### An engine says "(not downloaded)"

Its model is not in the models folder yet. Open **Models**, pick it, press
**Download**, and wait for it to finish (or see [MODELS.md](MODELS.md)).
A voice model that says **Needs sign-in** needs the Hugging Face sign-in on
the same page first.
If you moved the models folder, check **Settings > Models folder** and restart.

### Generate seems stuck on "Loading the model"

The first load of each model reads about 4 GB from disk and takes 10 to 30
seconds (longer from a slow USB drive). Switching engines loads the other model.
The log at the bottom (`Ctrl+L`) shows each step.

### "Waiting for the GPU (another job is using it)"

Only one AI job runs at a time, so a 6 GB GPU never runs out of memory. The
new one starts by itself when the first ends.

### Play does nothing

Windows needs its media components. On Windows 11 N editions, install the
**Media Feature Pack** (Settings > Apps > Optional features). The clip is still
saved and usable.

### The window looks plain (no Fraunces headings)

The fonts are missing from `assets\fonts\`. The self-test shows
`[WARN] Fonts`; see [assets/fonts/README.md](../assets/fonts/README.md).
For the built app, rebuild after adding them.

### Add model says "Cannot add"

The line says why. "Only pickled weights": the model has only `.bin` or `.pt`
files; see "Converting a model you trust" in [MODELS.md](MODELS.md).
"trust_remote_code": the model needs its own code, which the app never runs.
"not supported": the app has no engine for that type. "above the ... limit":
raise the GPU memory limit in Settings only if the GPU really has that much
free.

### My model is on the Models page but not on the Soundscapes page

It is turned off (status "Turned off"): press **Turn on**. A voice model shows
up on the Mantras page as voice profiles, only for the languages ticked under
**Edit...**.

## Books

### "needs OCR" on some PDF pages

The page has no text the app can read. Either it is a scanned picture of a
page, or (very common for Tamil) the PDF was made with an old font that stores
letters as symbols, so its text comes out like `ஏாி$ உழாஅ'`. No PDF program can
read that text; it has to be read from the picture (OCR, planned for a later
version). Until then: look for an EPUB or a Unicode PDF of the same book (a
PDF whose text you can copy and paste correctly in a PDF reader), or type the
pages in. Those pages show as `[Page 12 needs OCR]` in the chapter text, and a
chapter with such pages cannot be marked ready.

### "is locked (DRM)" or "protected by a password"

A DRM-locked EPUB (most shop-bought e-books) cannot be read. Use a DRM-free
copy. A password-protected PDF: open it in a PDF reader, save a copy without
the password, and use that copy.

### The chapters of a PDF are wrong

A PDF is split into parts at its bookmarks; without bookmarks the page range
is one part. Pick a smaller page range for each chapter, or split the text by
hand. Running headers are found when they repeat on at least 40% of the
pages, so on a range of fewer than 5 pages a header may stay in the text.

### Warnings in a chapter (`--scan`)

`VaniStudio.exe --scan books\<book> --clean` cleans the chapters that are still
as extracted and lists what a voice would read wrongly, by line and column:
numbers that could not be written in words safely (ranges such as 1990-95,
times, verse numbers), Roman numerals, words in another script, Tamil typed in
an old font, sentences over 250 characters, signs and web addresses, and pages
that need OCR. A chapter you edited is never cleaned again, so your edits stay.
The Books page (next version) shows the same warnings with Fix, Keep as is and
"Copy Flagged Text + Cleanup Prompt".

### Old-font Tamil converted to the wrong letters

The app tries every old encoding it knows and keeps the one that reads most
like Tamil. Anjal text is sometimes taken for TSCII; check the converted
paragraph and correct it, or paste it into the cleanup prompt.

## Mantras

### The engine says "(not downloaded)" or "Voice packages missing"

The voice models are a separate download that needs a Hugging Face sign-in
once (see [MODELS.md](MODELS.md), "Phase 2"). The voice packages live in
`voice_libs\` beside the app; from source, build them with
`.\scripts\build_voice_libs.ps1`. `--selftest` shows both lines.

### A recording or clip says "Too quiet", "Silent" or "Too short"

The Voices page checks every clip before it can be used. "Silent" means the
microphone gave nothing: check **Windows Settings > Privacy & security >
Microphone** (allow desktop apps) and that the right microphone is the default
input in **Sound settings**. "Too quiet": speak closer to the microphone.
"Too short": the silence at both ends is trimmed first, so speak for at least
6 s. A clip recorded on a phone, imported with **Import clip...**, often
sounds cleaner than a laptop microphone.

### A copied voice sounds wrong

Check that the transcript matches the clip word for word, in its own script.
Background noise in the clip is copied too; record again in a quieter room.

### Preview takes a minute before anything happens

The first preview starts the voice helper and loads the model (Parler-TTS
about 35 to 60 seconds, IndicF5 about 10). Later previews reuse it until
another AI engine is used.

### A take is cut short, or sounds wrong

These models sometimes stop early or stumble. The app retries a take that is
far too short by itself; for anything else press **Another take**. Speaking
half-line by half-line (untick **Speak each verse in one go**) is the safest
for long verses.

### A word is pronounced wrong

Add a better spelling to `pronunciations.json` beside `config.json` (see
"Pronunciation fixes" in [MODELS.md](MODELS.md)), then make a new take.

## The .exe

### `VaniStudio.exe` is not found after the build

The build failed. Scroll up in the build window for the first red line. Most
often the venv is not active or `pyinstaller` is missing: rerun
`python -m pip install -e ".[dev]"`.

### `VaniStudio.exe --selftest` prints nothing

`VaniStudio.exe` is the window app, and Windows gives window apps no console
text. Use the console twin in the same folder:

```powershell
.\dist\VaniStudio\VaniStudioCLI.exe --selftest
```

### My clips disappeared from `dist\VaniStudio\` after a rebuild

The build keeps `soundscapes\`, `outputs\` and `logs\`. If a build failed
halfway, they are waiting in `dist\_kept\` and come back with the next
successful build.

### Windows SmartScreen says "Windows protected your PC"

The `.exe` is not code-signed. Click **More info**, then **Run anyway**. It is
your own build.

# Vani Studio

Vani Studio is a Windows 11 desktop app that makes ambient soundscapes (rain,
streams, tanpura drones, singing bowls), and later mantra recitations and
audiobooks, using AI models that run **on your own laptop, fully offline**.

It is built for a laptop with an NVIDIA RTX 4050 (6 GB of GPU memory): only one
AI model is loaded at a time, and the app itself stays light (no web browser
inside).

## Where the project is today

| Stage | What it adds | Status |
| --- | --- | --- |
| PR 0 – Scaffolding | Folder layout, settings file, self-test, docs, first `.exe` | Done |
| PR 1 – Headless core | Settings, logging, loop extender, MP3 cover art, MP4 export, cache report | Done |
| PR 2 – AI engines | AudioLDM 2 and MusicGen-Small, model download, `docs/MODELS.md` | Done |
| PR 3 – App window | Dark Olive Garden window, user guide, full windowed `.exe` | **This version** |

Phase 1 is complete: open the window, make AI soundscape clips on your GPU,
listen and keep the best ones, and turn them into a seamless 10 to 120 minute
MP3 (with cover art) and a YouTube-ready MP4. Everything runs offline.

![Soundscapes page](docs/images/soundscapes.png)

## Quick start (about 5 minutes once Python is installed)

Open **PowerShell** and run these lines one at a time.

1. Go to the project folder:

   ```powershell
   cd D:\OrganizedProjects\AI-Experiments\vani-studio
   ```

2. Create a private Python environment (only the first time):

   ```powershell
   py -3.12 -m venv .venv
   ```

3. Turn it on (every time you open a new PowerShell window):

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

4. Install the app and its tools (first time, and after each update):

   ```powershell
   python -m pip install -e ".[dev]"
   ```

5. Check everything:

   ```powershell
   python -m vani.app --selftest
   ```

   The last line should say `Self-test passed.`

6. Run the automated tests:

   ```powershell
   python -m pytest
   ```

   The last line should say `passed` with no `failed`.

7. Open the app window:

   ```powershell
   python -m vani.app
   ```

   [docs/USER_GUIDE.md](docs/USER_GUIDE.md) walks you through making a clip
   and a 60-minute track. The command-line tools below do the same jobs
   without the window.

8. Try the loop extender from the command line (no AI needed). First make a test clip and cover:

   ```powershell
   python -m vani.tools.make_test_audio
   ```

   Then build a 2-minute MP3 with the cover inside, plus a video:

   ```powershell
   python -m vani.audio.loop_extender soundscapes\test_rain.wav --minutes 2 --cover soundscapes\test_cover.png --title "Test Rain" --mp4
   ```

   The files land in `outputs\`. Open the MP3 in Windows Media Player or VLC
   and you should see the cover. Use `--minutes 60` for an hour-long track
   (it takes about a minute).

9. Make AI clips: download the models once (~10.7 GB; Settings in the window
   has a button for this too), then generate:

   ```powershell
   python -m vani.tools.download_models
   ```

   ```powershell
   python -m vani.engines.audioldm2_engine "gentle rain on leaves" --seconds 20
   ```

   See [docs/MODELS.md](docs/MODELS.md) for all three engines and prompt tips.

New to all this? Start with [docs/SETUP.md](docs/SETUP.md), which explains each
step and what to install first.

## Guides

| Guide | Read it when you want to… |
| --- | --- |
| [docs/SETUP.md](docs/SETUP.md) | Set up a fresh Windows PC from zero |
| [docs/FOLDERS.md](docs/FOLDERS.md) | Know what each folder is for and what is stored in Git |
| [docs/BUILD.md](docs/BUILD.md) | Build `VaniStudio.exe`, or move it to another PC |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Fix an error |
| [docs/MODELS.md](docs/MODELS.md) | Download and manage AI models, and make AI clips |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Make a soundscape and a 60-minute track in the app window |
| [SPEC.md](SPEC.md) | Developers: the frozen contract of every module |

## Licences of the AI models

The Phase 1 models are for **personal and non-commercial use**: MusicGen-Small
weights are CC-BY-NC 4.0, and both AudioLDM 2 models are CC-BY-NC-SA 4.0. If you ever
want to sell or monetise the output, the engines must be swapped first.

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
| PR 0 – Scaffolding | Folder layout, settings file, self-test, docs, first `.exe` | **This version** |
| PR 1 – Headless core | Folders and config in full, loop extender, MP3 cover art, MP4 export | Next |
| PR 2 – AI engines | AudioLDM 2 and MusicGen-Small, model download, `docs/MODELS.md` | Planned |
| PR 3 – App window | Dark Olive Garden UI, user guide, full `.exe` | Planned |

Right now the app can check your setup (`--selftest`). It cannot make sound yet.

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

   You should see `15 passed`.

New to all this? Start with [docs/SETUP.md](docs/SETUP.md), which explains each
step and what to install first.

## Guides

| Guide | Read it when you want to… |
| --- | --- |
| [docs/SETUP.md](docs/SETUP.md) | Set up a fresh Windows PC from zero |
| [docs/FOLDERS.md](docs/FOLDERS.md) | Know what each folder is for and what is stored in Git |
| [docs/BUILD.md](docs/BUILD.md) | Build `VaniStudio.exe` |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Fix an error |
| docs/MODELS.md | Download and manage AI models (arrives in PR 2) |
| docs/USER_GUIDE.md | Make a soundscape and a 60-minute loop (arrives in PR 3) |
| [SPEC.md](SPEC.md) | Developers: the frozen contract of every module |

## Licences of the AI models

The Phase 1 models are for **personal and non-commercial use**: MusicGen-Small
weights are CC-BY-NC 4.0 and AudioLDM 2-music is CC-BY-NC-SA 4.0. If you ever
want to sell or monetise the output, the engines must be swapped first.

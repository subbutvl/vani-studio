# Folders: what goes where

Everything lives in one project folder. **AI models live in exactly one
place, `models\`**, and both the source code and the built `.exe` use that same
copy, so nothing is downloaded twice.

```text
D:\OrganizedProjects\AI-Experiments\vani-studio\     <- the Git repo (github.com/subbutvl/vani-studio)
  vani\             app source code                           [in Git]
  tests\            automated tests                           [in Git]
  docs\             these guides                              [in Git]
  packaging\        PyInstaller spec for the .exe             [in Git]
  scripts\          build_exe.ps1 and helper scripts          [in Git]
  assets\fonts\     free UI fonts; the 16 used files           [in Git; extra fonts you add are ignored]
  assets\icons\     app icon: vani_source.png artwork, vani.ico, vani.png [in Git]
  models\           ALL AI models, one copy only              [NOT in Git]
    hf\             Hugging Face downloads (HF_HOME)
    torch\          PyTorch cache (TORCH_HOME)
    custom\         your own models (bring your own model)
    models_registry.json           your own model list       [NOT in Git]
    models_registry.example.json   template                  [in Git]
  bin\              ffmpeg.exe + ffprobe.exe                  [NOT in Git, README is]
  soundscapes\      clips you chose to keep                   [NOT in Git]
  outputs\          finished MP3 / MP4 files                  [NOT in Git]
  books\            your books: book.json + chapter texts     [NOT in Git]
  temp\             work files, deleted automatically         [NOT in Git]
  logs\             app logs (vani.log)                       [NOT in Git]
  config.json       your local settings                       [NOT in Git]
  .venv\            your Python environment                   [NOT in Git]
  build\            PyInstaller's temporary files             [NOT in Git]
  dist\VaniStudio\  the built app (VaniStudio.exe)            [NOT in Git]
  README.md  SPEC.md  pyproject.toml  .gitignore              [in Git]
```

"NOT in Git" folders are listed in `.gitignore`, so they are never uploaded to
GitHub, even by accident. Most of them are created automatically the first
time you run `python -m vani.app --selftest`.

## Each folder in plain words

| Folder | What is in it | Who fills it | Safe to delete? |
| --- | --- | --- | --- |
| `vani\` | The Python code of the app | Developers | No |
| `tests\` | Checks that the code works (`python -m pytest`) | Developers | No |
| `docs\` | Beginner guides | Developers | No |
| `packaging\` | Instructions for building the `.exe` | Developers | No |
| `scripts\` | Helper scripts: `build_exe.ps1`, `screenshots.py`, `make_icon.py` | Developers | No |
| `assets\icons\` | The app icon (`vani_source.png` is the artwork; `scripts\make_icon.py` makes the rest) | Already in Git | No |
| `assets\fonts\` | Font files for the app window | Already in Git | Only extra fonts you added yourself |
| `models\` | AI model weights, many GB | The model download (PR 2) | Only to free space; models re-download |
| `models\custom\` | Your own models | You | Yes, if you remove their registry entry |
| `bin\` | FFmpeg | You, once (SETUP step 6) | No, the app needs it |
| `soundscapes\` | Short clips you saved from the generator | The app | Yes, but they are your work |
| `outputs\` | Finished long tracks and videos | The app | Yes, but they are your work |
| `books\` | One folder per book you opened: `book.json` (chapters, status) and `chapters\` with each chapter as plain text. `.raw.txt` is what came out of the EPUB or PDF; `.txt` is the clean copy you edit. The EPUB or PDF itself is not copied here | The app (`--extract`, the Books page) | Yes, but your edits and checks are lost |
| `temp\` | Half-finished work files | The app, cleaned after each job | Yes, when the app is closed |
| `logs\` | Error and progress logs | The app | Yes |
| `config.json` | Your settings (models folder, outputs folder…) | The app / you | Yes, defaults come back |
| `.venv\` | Installed Python packages | `pip install` | Yes, then redo SETUP step 5 |
| `build\`, `dist\` | Output of the `.exe` build | `scripts\build_exe.ps1` | Yes, rebuild any time |

## config.json

The app works without this file. Create it next to `README.md` (or next to
`VaniStudio.exe`) only to change a folder. Example:

```json
{
  "models_dir": "E:\\AI\\vani-models",
  "outputs_dir": "outputs",
  "temp_dir": "temp",
  "vram_limit_gb": 5.5,
  "default_sample_rate": 44100,
  "auto_purge_temp": true,
  "offline": false
}
```

| Setting | Meaning | Default |
| --- | --- | --- |
| `models_dir` | The one folder for all AI models | `models` |
| `outputs_dir` | Where finished MP3 / MP4 files go | `outputs` |
| `temp_dir` | Work files during a job | `temp` |
| `vram_limit_gb` | Never load a model that needs more GPU memory than this | `5.5` |
| `default_sample_rate` | Sample rate of finished audio | `44100` |
| `auto_purge_temp` | Delete a job's work files once its output is checked | `true` |
| `offline` | Never touch the internet (set after the one-time model download) | `false` |

- `models_dir` can be a full path or a path relative to the app folder
  (for example `"../models"`). Use double backslashes `\\` inside JSON.
- Every setting is optional. A wrong value is ignored and the default is used.
- The Settings screen (PR 3) writes this file for you; unknown keys are kept.

## The .exe and the models folder

`VaniStudio.exe` lives in `dist\VaniStudio\`. The build writes
`dist\VaniStudio\config.json` with `models_dir` pointing back to the repo's
`models\`, so the `.exe` and the source share one copy of the weights. The
`.exe` folder itself **never contains models**.

To use the app on another PC, copy `dist\VaniStudio\` and `models\`, then point
`models_dir` at the copied models folder.

## One models folder, no duplicates

All code gets the models folder from one function (`paths.models_dir()`), and
the app sets `HF_HOME` and `TORCH_HOME` to sub-folders of it before any AI
library loads. If the self-test finds a second Hugging Face cache (usually
`C:\Users\<you>\.cache\huggingface`), it warns you; see
[TROUBLESHOOTING.md](TROUBLESHOOTING.md#duplicate-cache-warning).

# AI models: what they are, how to get them, where they live

Vani Studio uses three free AI models in Phase 1. They are downloaded **once**
into the project's `models\` folder, and after that the app never uses the
internet.

## The models

| Engine id | What it is good at | Download size | GPU memory (measured) | Time for a 20 s clip | Licence |
| --- | --- | --- | --- | --- | --- |
| `audioldm2-base` | Ambience and sound effects: rain, streams, wind, birds, fire | ~4.2 GB | 2.8 GB peak | ~9 s (16 s for 2 variations) | CC-BY-NC-SA 4.0 |
| `audioldm2-music` | Soft instrumental textures and music beds | ~4.2 GB | 2.6 GB peak | ~9 s | CC-BY-NC-SA 4.0 |
| `musicgen-small` | Melodic music: tanpura drones, flute, pads | ~2.3 GB | 1.9 GB peak | ~10 s (17 s for 2 variations) | CC-BY-NC 4.0 |

GPU memory and times were measured on the target laptop (RTX 4050 Laptop,
6 GB, plugged in) at the default settings (AudioLDM 2: 100 steps). "Peak" is the
memory the model itself used; `nvidia-smi` shows about 1–2 GB more, because
Windows and CUDA keep some for themselves. After unloading, GPU memory went
back to the same 1.09 GB it started at. Only one model is in GPU memory at a time, so the app never needs more
than the largest one. The app refuses to load a model that would go over the
`vram_limit_gb` setting (5.5 GB by default).

**Clip length.** Every engine makes clips of 5–30 seconds (MusicGen cannot go
past 30 s). For long tracks, generate 1–3 good clips and let the loop extender
turn them into 10–120 minutes.

**Licences.** All three are **non-commercial**: fine for personal use and
sharing for free, not for selling or monetised channels. (NC = non-commercial,
SA = share-alike: anything you publish from AudioLDM 2 must use the same
licence.)

## Step 1. Download the models (one time, ~10.7 GB)

With the venv turned on (`.\.venv\Scripts\Activate.ps1`):

```powershell
python -m vani.tools.download_models
```

Expected output, roughly:

```text
[get ] audioldm2-base: cvssp/audioldm2 (~4.2 GB, licence CC-BY-NC-SA 4.0)
       -> ...\models\hf\hub\models--cvssp--audioldm2\snapshots\...
[get ] audioldm2-music: ...
[get ] musicgen-small: ...
All models present: set "offline": true in config.json (no more network use).
Done.
```

- It takes 5–30 minutes depending on your internet.
- If the connection drops, the command retries by itself. If it still stops,
  run it again: finished files are kept, and it carries on where it stopped.
- Running it again later downloads nothing (`[skip]` for each model).
- Only one model? Name it: `python -m vani.tools.download_models musicgen-small`.

Check what you have:

```powershell
python -m vani.tools.download_models --list
```

## Step 2. Try each model

```powershell
python -m vani.engines.audioldm2_engine "gentle rain on leaves" --seconds 10 --variations 2
```

```powershell
python -m vani.engines.musicgen_engine "soft tanpura drone" --seconds 10 --variations 2
```

```powershell
python -m vani.engines.audioldm2_engine "calm bamboo flute" --engine audioldm2-music --seconds 10
```

Each prints the load time, the generation time, the **peak GPU memory**, and
the GPU memory after unloading. The clips are saved in `soundscapes\` (44.1 kHz
stereo WAV), named with the engine and the seed so you can make the same clip
again with `--seed`.

The same works from the built app:

```powershell
.\dist\VaniStudio\VaniStudio.exe --generate "gentle rain on leaves" --seconds 10
```

Then make a long track from a clip you like:

```powershell
python -m vani.audio.loop_extender soundscapes\<your clip>.wav --minutes 60 --cover soundscapes\test_cover.png --title "Rain"
```

### Tips for prompts

- Describe the sound, not the feeling: "steady rain on a tin roof, distant
  thunder" works better than "relaxing".
- AudioLDM 2 options: `--steps 200` for higher quality (twice as slow).
- MusicGen likes instruments and style: "slow ambient pad with tanpura drone,
  no drums".

## Phase 2: voices for mantras (Sanskrit, Tamil, Hindi)

| Engine id | What it does | Download | GPU memory (measured) | Speed | Licence |
| --- | --- | --- | --- | --- | --- |
| `indic-parler-tts` | Named voices (Sanskrit: Aryan; Tamil: Jaya, Kavitha; Hindi: Rohit, Divya, Aman, Rani). Pace and tone are set in words. | ~3.8 GB | 2.1 GB peak (half precision) | about real time; 35 s to load | Apache-2.0 |
| `indicf5` | Copies the voice of a short reference clip. Tamil and Hindi (no Sanskrit). | ~1.4 GB | 1.45 GB peak | about real time; 6 s to load | MIT |

Two small helper downloads come with them: `flan-t5-tokenizer` (10 MB, for
Parler) and `vocos-24khz` (50 MB, IndicF5's vocoder).

Both models are **gated**. The easy way is the **Models** page: **Sign in to
Hugging Face...**, **Accept terms...**, then **Download**. By hand: once, open
[indic-parler-tts](https://huggingface.co/ai4bharat/indic-parler-tts) and
[IndicF5](https://huggingface.co/ai4bharat/IndicF5), click Agree, then sign in
on this PC (a Read token is enough; never put it in a file in this project):

```powershell
.\.venv\Scripts\hf.exe auth login
```

```powershell
python -m vani.tools.download_models phase2
```

The login is saved under your user profile, not in `models\`, and the download
command reads it from there. If you get `WinError 10054 ... forcibly closed`,
run the command again: the download tool tries IPv4 first, which fixed this on
the target laptop.

These voices need an older `transformers` (4.46) than the soundscape engines
(5.x), so they run in a **voice helper**: a second process started by the app.
It is the same Python and the same PyTorch, with the folder `voice_libs\` put
first, which holds only what the voices add (about 0.7 GB). Make it once:

```powershell
.\scripts\build_voice_libs.ps1
```

`build_exe.ps1` copies it next to the exe. When the voice finishes, the helper
quits, so all of its GPU memory is given back.

### Try the voices

```powershell
python -m vani.app --recite "Gayatri mantra" --lang sa
```

```powershell
python -m vani.app --recite "Thirukkural 1" --lang ta --engine indicf5 --speed 0.85
```

A finished japa track: 108 rounds at 0.85x with a tanpura drone under the voice,
plus an MP4 for YouTube (about 2.5 minutes to make on an RTX 4050):

```powershell
python -m vani.app --recite "Gayatri mantra" --lang sa --speed 0.85 --repeats 108 --bed soundscapes\tanpura.wav --mp4
```

The built app does the same: `.\dist\VaniStudio\VaniStudioCLI.exe --recite ...`.
Everything goes to `outputs\`: the spoken round as a WAV, and (with one take)
the finished track as an MP3 at 320 kbps, -16 LUFS, with its title and cover.
Options:

| Option | What it does |
| --- | --- |
| `--recite TEXT` | A preset name (`Gayatri mantra`, `Mahamrityunjaya mantra`, `Om Namah Shivaya`, `Thirukkural 1`), a `.txt` file, or the verse itself |
| `--lang sa\|hi\|ta` | Sanskrit, Hindi or Tamil (required) |
| `--engine` | `indic-parler-tts` (default; the only one with Sanskrit) or `indicf5` |
| `--voice` | Parler: `Aryan` (sa), `Jaya` or `Kavitha` (ta), `Divya`, `Rohit`, `Aman` or `Rani` (hi). IndicF5: `parler-jaya`, `parler-divya`, ... or your own voice |
| `--style` | Parler's delivery: `calm` (default), `chant`, `expressive`, `clear` |
| `--speed` | 0.75 to 1.0 (0.85 is a little slower). The pitch stays the same. IndicF5 slows its own speech; Parler's take is stretched afterwards |
| `--takes N` | Make 1 to 5 versions with different seeds, to keep the best. With more than one take only the takes are saved: pick one, then run again with its `--seed` to make the track |
| `--repeats N` | Japa rounds, 1 to 108 (the voice speaks once; the round is repeated exactly) |
| `--gap S` | Seconds of silence between rounds (default 2) |
| `--bed FILE` | A soundscape clip to play under the voice, looped seamlessly to the full length, fading in and out |
| `--bed-db DB` | How far under the voice the soundscape sits (default -22) |
| `--cover FILE` | The cover image (default: a plain cover with ॐ and the title) |
| `--title TEXT` | The track title (default: the preset name or the first line) |
| `--format` | `mp3` (default), `wav` or `flac` |
| `--mp4` | Also a 1080p still-image MP4 for YouTube |
| `--whole-verse` | Speak each verse in one go (a more natural melody) instead of half-line by half-line |
| `--seed N` | Make the same recitation again |

**IndicF5 voices.** IndicF5 copies the voice in a short clip. The built-in
`parler-*` voices are made by Parler-TTS the first time you use them (saved in
`models\custom\voices\`). Make your own on the **Voices** page (import or
record a 6 to 15 s clip, type what it says, tick the permission box); see the
[user guide](USER_GUIDE.md), "4. Voices". A `.wav` plus `.txt` pair dropped
into that folder by hand still works too, as `--voice <name>`. Only use voices
you have permission to copy.

**Voice profiles.** `--profile "Temple chant"` uses a profile from the Voices
page (by name or id) and sets the engine, voice, style or description, and
speed in one go; `--speed` still overrides its speed.
`python -m vani.voice.profiles` lists them, and
`python -m vani.voice.profiles --check clip.wav` checks a clip the same way the
Voices page does.

**Pronunciation fixes.** If a word comes out wrong, add it to
`pronunciations.json` (beside `config.json`, created on the first
`--recite`) with a spelling that sounds right, for example
`"sa": {"त्र्यम्बकं": "त्रि-अम्बकम्"}`. Only whole words are replaced, and only
in what is spoken.

## Where the models live

```text
models\
  hf\
    hub\
      models--cvssp--audioldm2\         <- audioldm2-base
      models--cvssp--audioldm2-music\   <- audioldm2-music
      models--facebook--musicgen-small\ <- musicgen-small
    vani_downloads.json                 <- which downloads finished
  torch\                                <- PyTorch's own cache (usually empty)
  custom\                               <- your own models
```

Nothing is stored anywhere else. The app points `HF_HOME` and `TORCH_HOME` at
these folders before any AI library loads, and passes the folder explicitly to
every model load. `models\` is not in Git.

## See sizes, delete a model

```powershell
python -m vani.audio.storage --report
```

```powershell
python -m vani.audio.storage --delete cvssp/audioldm2-music
```

Deleting frees the disk space; download it again any time with
`download_models`. (Downloading again needs the internet, so the download
command switches offline mode off just for itself.)

## Already have models in `C:\Users\<you>\.cache\huggingface`?

If the self-test reports a duplicate cache holding models, press **Move into
the models folder** on the Models page, or run this (nothing is downloaded twice):

```powershell
python -m vani.audio.storage --adopt-default-cache
```

## Add your own model (BYOM)

On the **Models** page, press **Add model...** (see the
[user guide](USER_GUIDE.md), "5. Models"). Give it either:

- **a folder on this PC**: the model's own folder, the one with `config.json`
  (MusicGen, Parler-TTS) or `model_index.json` (AudioLDM 2) in it; or
- **a Hugging Face repo id**, such as `facebook/musicgen-stereo-small`. It is
  downloaded into `models\hf\` the same way as the built-in models (resumable;
  pickled weights and a second full-precision copy are skipped).

Press **Check**. The app works out the type, reads the licence from the model
card, and estimates the GPU memory from the weights (about 2 bytes per
parameter, plus room to work). Then **Add and test** writes the entry to
`models\models_registry.json` (the old file is kept as `.bak`) and loads it
once on the Models page. It then shows up on the Soundscapes page, or for a
voice model as voice profiles on the Mantras page.

| Accepted | Recognised by | Runs as |
|---|---|---|
| AudioLDM 2 variants | `model_index.json` naming `AudioLDM2Pipeline` | a soundscape engine |
| MusicGen variants (mono or stereo) | `config.json` with `"model_type": "musicgen"` | a soundscape engine |
| Parler-TTS variants | `config.json` with `"model_type": "parler_tts"` | a voice engine, in the voice helper; pick the languages it speaks |

**Refused, with the reason:**

- **Pickled weights** (`.bin`, `.pt`, `.ckpt`): loading them can run code
  hidden in the file. Only `.safetensors` weights are loaded.
- **Models that need their own code** (`trust_remote_code`, an `auto_map` in
  `config.json`). This includes IndicF5 variants, so only the built-in IndicF5
  runs. The app never runs code that comes with a model.
- **Other types** (MusicGen Melody, Stable Audio, XTTS, Whisper, ...): the app
  has no engine for them.
- Anything above the **GPU memory limit** in Settings.

On the Models page your models can be **Edit**ed (name, languages),
**Turn**ed **off** (kept, but not offered), **Remove**d (the entry only; the
files stay) or **Delete**d (the files).

From the command line: `python -m vani.models.byom <folder or repo>` shows what
the app makes of a model, and `--add "Name"` (with `--lang ta hi` for a voice
model) adds it.

### Converting a model you trust

If a model you trust has only `.bin` weights, convert it once yourself in the
app's Python, then add the converted folder:

```powershell
.\.venv\Scripts\python.exe -c "from transformers import AutoModel as M; M.from_pretrained(r'D:\models\in').save_pretrained(r'D:\models\out', safe_serialization=True)"
```

Copy the tokenizer and preprocessor files from the old folder too. This loads
the pickled file once, so do it only for a model from a source you trust.

### By hand

`models\models_registry.json` is plain JSON in the shape of
`models\models_registry.example.json`; an entry needs `id`, `class`
(`package.module:Class`), `domain` and `local_path` or `source`. A class the
app has no code for stays an advanced option for developers.

## Offline mode

After a complete download the command sets `"offline": true` in `config.json`.
From then on the app sets `HF_HUB_OFFLINE=1` and loads models only from disk,
so it works with Wi-Fi off. To download more models later, just run
`download_models` again.

# Vani Studio user guide

This guide takes you from opening the app to a 60-minute rain track with a
cover image, ready for YouTube or a music app. Allow about five minutes the
first time.

Before you start, you need:

- the app built (`dist\VaniStudio\VaniStudio.exe`, see [BUILD.md](BUILD.md))
  or the source set up (see [SETUP.md](SETUP.md));
- the AI models downloaded once (Settings has a button for that, or see
  [MODELS.md](MODELS.md)).

## Open the app

- **Built app:** double-click `dist\VaniStudio\VaniStudio.exe`.
- **From source:** in PowerShell, in the project folder:

  ```powershell
  .\.venv\Scripts\Activate.ps1
  ```

  ```powershell
  python -m vani.app
  ```

The window has three pages on the left: **Soundscapes**, **Loop Extender** and
**Settings**. Shortcuts: `Ctrl+1`, `Ctrl+2` and `Ctrl+3` switch pages, and
`Ctrl+L` shows or hides the log at the bottom.

The status bar at the bottom shows what is running, which AI model is loaded,
how much GPU memory is in use (once a model has been loaded) and the free disk
space.

## 1. Make a soundscape clip

![Soundscapes page](images/soundscapes.png)

1. Click a **preset**, for example **Rain**. It fills in a prompt and picks the
   right engine. You can also write your own prompt: describe the sound, the
   mood, and what you do not want ("no thunder", "no drums").
2. Check the settings:
   - **Engine:** *AudioLDM 2 (sounds)* for nature and ambience;
     *MusicGen Small* or *AudioLDM 2 (music)* for drones and instruments.
   - **Length:** 5 to 30 seconds. 20 seconds is a good default.
   - **Variations:** 1 to 3 different takes of the same prompt.
   - **Seed:** leave it on *Random* to explore. To make the same clip again
     later, type the seed shown next to a result.
   - **High quality:** twice as many AudioLDM 2 steps; slower, sometimes cleaner.
3. Press **Generate**. The first time, loading the model takes 10 to 20
   seconds; after that a 20-second clip takes about 10 seconds on an RTX 4050.
   **Pause** waits at the next step, **Cancel** stops and keeps nothing.
4. Under **Results**, press **Play** to listen to each variation, and
   **Save** to keep it. Saved clips go to the `soundscapes\` folder. Clips you
   do not save are deleted when you generate again or close the app.
5. Press **Use in Loop Extender** to save the results and open them on the
   next page.

## 2. Turn clips into a long track

![Loop Extender page](images/loop_extender.png)

1. The clips from step 1 are already in the list. To add others, press
   **Add clips...** (any WAV, FLAC or MP3). One clip is looped seamlessly;
   several clips play in turn with smooth crossfades.
2. Set the **Length** (10 to 120 minutes) and, if you like, the
   **Crossfade** (3 seconds suits most sounds) and **Shuffle**.
3. **Format:** MP3 for sharing, FLAC if you want a lossless master.
4. Type a **Title**. It becomes the file name and the title inside the MP3.
5. **Choose cover...** picks an image (square works best; others are
   centre-cropped). It is embedded in the MP3, so phones and music apps show it.
6. Tick **Also export an MP4 video** for YouTube: the cover becomes a still
   1080p image under the audio.
7. Press **Build track**. A 60-minute MP3 takes about a minute; the MP4 adds
   about another minute. The finished files are in `outputs\`. Press
   **Open outputs folder** to see them. A finished file is never overwritten:
   building again adds `_2`, `_3`, and so on.

Every track is levelled to -16 LUFS (the loudness YouTube and Spotify expect)
with a safe peak level, and fades in and out gently.

## 3. Settings

![Settings page](images/settings.png)

- **Models folder:** where the AI models live (about 10.7 GB). After you
  change it, press **Save settings** and restart the app. Existing models are
  not moved for you: move the `hf` folder yourself, or download again.
- **Outputs folder:** where long tracks go.
- **GPU memory limit:** models that need more than this are not loaded. Keep
  5.5 GB on a 6 GB laptop GPU.
- **Delete temporary files when a job is done:** keep this on.
- **Work offline:** the app never uses the network. It turns on by itself once
  all models are downloaded.
- **Models and disk use** lists each model, its licence and size, the space
  used by temporary files, and the free disk space. **Download missing
  models** fetches what is missing (it resumes if the network drops); **Clear
  temporary files** frees the `temp\` folder.

## When something goes wrong

Errors appear in a small window in plain English. **Show details** displays
the technical text and **Copy details** copies it, so you can paste it into a
message or an issue. The same text is in `logs\vani.log`. Common fixes are in
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Licences

All three Phase 1 models are for **non-commercial use** only (CC BY-NC). Read
[MODELS.md](MODELS.md) before you publish or monetise anything you make.

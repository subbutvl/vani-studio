# Vani Studio user guide

This guide takes you from opening the app to a 60-minute rain track with a
cover image, ready for YouTube or a music app, and then to a 108-round mantra
track over that soundscape. Allow about five minutes the first time.

Before you start, you need:

- the app built (`dist\VaniStudio\VaniStudio.exe`, see [BUILD.md](BUILD.md))
  or the source set up (see [SETUP.md](SETUP.md));
- the AI models downloaded once (the Models page has a button for that, or see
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

The window has six pages on the left: **Soundscapes**, **Loop Extender**,
**Mantras**, **Voices**, **Models** and **Settings**. Shortcuts: `Ctrl+1` to `Ctrl+6` switch pages, and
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

## 3. Make a mantra track

![Mantras page](images/mantras.png)

The voice models are a separate one-time download that needs a free Hugging
Face account (see [MODELS.md](MODELS.md), "Phase 2"). After that, everything
works offline.

1. Pick a **preset** (Gayatri mantra, Mahamrityunjaya mantra, Om Namah Shivaya,
   Thirukkural 1), or paste your own verse in Devanagari or Tamil script. End
   each half-line with । and each verse with ॥; the line under the text shows
   what was found ("2 half-lines, 1 verse").
2. **Language:** Sanskrit, Tamil or Hindi. **Voice profile:** your own voices
   from the Voices page first (marked "yours"), then the built-in ones:
   Parler's speakers in four styles (Aryan for Sanskrit, Jaya or Kavitha for
   Tamil, Divya, Rohit, Aman or Rani for Hindi; Calm, Chant, Expressive, Clear)
   and IndicF5's copied voices (Tamil and Hindi, a more natural voice). Picking
   a profile also sets its speed. **Voices...** opens the Voices page.
3. **Speak each verse in one go** gives a more natural melody; the pauses at
   each danda (0.6 s) and double danda (1.2 s) can be changed.
4. Press **Preview one round**. The first time, the voice takes up to a minute
   to load; then it speaks the verse once and plays it at the chosen speed.
   Not quite right? **Another take** speaks it again with a new seed. The seed
   of each take is shown, so you can type it into **Seed** to keep that take.

![Japa track settings](images/mantras_track.png)

5. **Speed** 0.75x to 1.0x (0.85x is a little slower; the pitch stays the
   same). **Repeats** 1 to 108 (or press 1, 11, 21, 27, 54, 108), with a **Gap
   between rounds** (2 s).
6. **Soundscape:** none, or a clip from `soundscapes\`. It plays under the
   voice for the whole track, 22 dB quieter by default, and fades in and out.
7. **Title**, **Cover** (or the plain ॐ cover), **Format**, and **Also export
   an MP4 video** for YouTube.
8. Press **Build track**. After a preview, the build reuses that round, so it
   needs no AI: a 108-round Gayatri with a soundscape and MP4 (about 23
   minutes) takes about two and a half minutes. Changing the verse, voice
   profile or pauses (or the speed, for IndicF5) needs a new take, which Build
   makes by itself.

Every round is the same take, repeated exactly, so round 108 sounds like round
1. If a word comes out wrong, see "Pronunciation fixes" in
[MODELS.md](MODELS.md).

## 4. Voices

![Voices page](images/voices.png)

A voice profile is a named voice for the Mantras page. The built-in speakers
and styles are listed first; they cannot be changed, but **Make a copy** starts
your own profile from one. **Show** filters the list by language.

**A Parler voice in your own words.** Press **New Parler voice**, pick the
**Language** and **Speaker**, and either keep a **Style** or write the
**Description** yourself, for example "{speaker} chants very slowly in a deep
voice, like a priest in a stone temple hall". `{speaker}` becomes the
speaker's name. Pace words such as "very slowly" matter most. Set a **Speed**,
press **Try it** to hear one line, then **Save**.

![A copied voice](images/voices_copied.png)

**Your own voice (IndicF5).** Press **New copied voice**, then:

1. **Import clip...** (WAV, MP3 or FLAC) or **Record** with the laptop
   microphone: a 3-2-1 countdown, then up to 15 s with a level meter. Press
   **Stop** when you are done. Read one verse clearly in a quiet room, close to
   the microphone.
2. The app trims the silence at both ends and checks the clip. It must be 6 to
   15 s long, not clipped, and not too quiet; each problem says what to change
   ("Too quiet: move closer to the microphone"). Background noise is a warning,
   because IndicF5 copies the noise too.
3. Type **exactly what is said** in the clip, in its own script. IndicF5 copies
   the voice from the clip and its words together.
4. Tick **This is my voice, or I have the speaker's permission to copy it**.
   Nothing can be tried or saved without it, as IndicF5's terms require.
5. **Try it** speaks a test line in the new voice (nothing is saved yet), then
   **Save**.

A copied voice can speak Sanskrit, Tamil and Hindi, whatever the clip's
language. Profiles live in `models\custom\voices\` (`profiles.json`, plus a
`.wav` and `.txt` per copied voice), so the folder can be copied to another PC.
**Delete...** moves a copied voice's clip and text to the Recycle Bin.

## 5. Models

![Models page](images/models.png)

Every AI model the app can use is listed with what it is for, its status, its
size on disk, the GPU memory it needs and its licence. Pick one, then:

- **Download** fetches it (or **Resume download** after a break; finished files
  are kept). The progress bar moves file by file; **Cancel** stops after the
  current file.
- **Test** loads it, makes a 5 s clip or speaks one line, plays it, and unloads
  it again.
- **Delete...** frees its disk space, after asking. You can download it again
  any time.
- **Open folder** shows its files in Explorer.

**The voice models are gated.** Once: press **Sign in to Hugging Face...**. A
separate window opens with Hugging Face's own sign-in. Paste a Read token from
[huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) there
(Vani Studio never sees it). Then pick each voice model, press **Accept
terms...**, agree on its page, and press **Download**.

**Your own models.** **Add model...** takes a fine-tune or variant of AudioLDM
2, MusicGen or Parler-TTS: pick its folder, or type its Hugging Face repo id
(for example `facebook/musicgen-stereo-small`, a stereo MusicGen) and press
**Check**. The dialog shows the type, size, GPU memory and licence, or why it
cannot be used: only `.safetensors` weights are loaded, and never code that
comes with a model. For a voice model, tick the languages it speaks. **Add and
test** adds it and tests it at once; it then appears on the Soundscapes page
(or as voices on the Mantras page). Your models get **Edit...**, **Turn off**
(hide without removing) and **Remove** (the files stay; **Delete...** removes
them). See [MODELS.md](MODELS.md), "Add your own model".

![Add model](images/add_model.png)

**Disk use** shows the models' total size, the temporary files (with **Clear
temporary files**) and the free disk space. If models sit in the default
Hugging Face cache in your user profile, **Move into the models folder** moves
them, so nothing is downloaded twice.

## 6. Settings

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

## When something goes wrong

Errors appear in a small window in plain English. **Show details** displays
the technical text and **Copy details** copies it, so you can paste it into a
message or an issue. The same text is in `logs\vani.log`. Common fixes are in
[TROUBLESHOOTING.md](TROUBLESHOOTING.md).

## Licences

All three Phase 1 models are for **non-commercial use** only (CC BY-NC). Read
[MODELS.md](MODELS.md) before you publish or monetise anything you make.

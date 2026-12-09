---
name: video-highlight-editor
description: Skim long videos, transcribe them, measure emotion from sound, and find highlight clips for any intent (funny, emotional, quotable, news-worthy, historical lessons or free text). Exports FCP or Premiere subtitles and timelines with styling. Works on Windows, macOS and Linux. Use for highlights, shorts, reels, captions or subtitles, even unprompted.
---

# Video highlight editor

Scripts in `scripts/` run in order. Claude does the judgement between steps.

| Step | Script | Output |
|---|---|---|
| 0. Setup | `setup.command` / `setup.bat` / `setup.sh` | what is installed, which GPU path will be used, install command if missing |
| 1. Analyze | `analyze.py` | `analysis.json`: transcript with word timing, per-second sound features and emotion cue |
| 2. Highlight | `highlight.py` | ranked clips for the user's intent, optionally cut to mp4 |
| 3. Subtitle | `subtitles.py` | `subtitles.srt` (plain, importable), `subtitles.ass` (styled), optional `burned.mp4` |
| 4. FCP timeline | `fcpxml.py` | `timeline.fcpxml`: clips plus editable Basic Titles for Final Cut Pro |

Paths below are relative to this skill folder. `OUT` is a working folder for this video, for example `./<video-name>-work`. Put file paths in double quotes, because video names often contain spaces.

**Commands:** the examples use `python`. On Windows, use `python` or `py`. On macOS and Linux, use `python3` if `python` is not found. Forward slashes work in paths on all three systems.

## Setup (once, no coding needed)

Komponen yang dibutuhkan (faster-whisper, numpy, imageio-ffmpeg) dipasang otomatis. Tidak perlu install manual.

- **macOS:** double-click `setup.command` di folder skill. Jika macOS memblokir, klik kanan lalu pilih **Open**.
- **Windows:** double-click `setup.bat`. Python 3.9 atau lebih baru harus sudah terpasang dari python.org (centang "Add python.exe to PATH").
- **Linux:** jalankan `./setup.sh` dari terminal.

Setup menampilkan apa yang sudah siap, GPU yang akan dipakai, dan apa yang masih kurang. Script lain juga memasang komponen yang kurang secara otomatis saat pertama kali dijalankan, jadi setelah `git pull` biasanya tidak perlu langkah tambahan.

`imageio-ffmpeg` menyediakan ffmpeg di ketiga sistem, jadi ffmpeg tidak perlu dipasang terpisah.

**For the AI agent running this skill:** before Step 1, run `python scripts/check_setup.py` (use `python3` on macOS/Linux if `python` is not found). It installs faster-whisper, numpy and imageio-ffmpeg automatically when they are missing, and ffmpeg comes with imageio-ffmpeg. Do not start Step 1 until it reports ready. If it fails, or this environment has no internet access or no permission to install packages, stop and tell the user: the analysis cannot run in this environment, and they need to run `setup.command` (macOS), `setup.bat` (Windows) or `setup.sh` (Linux) on their own computer, then try again.

## GPU or CPU

`analyze.py --device auto` (default) tests the GPU and falls back to CPU if it fails, so the same command works everywhere:

- **macOS (Apple Silicon):** Apple GPU (`mps`). About 1.6 times faster than CPU on a test sample, with slightly different wording in places.
- **Windows or Linux with an NVIDIA GPU:** `cuda`. The NVIDIA driver must be installed. CUDA libraries for faster-whisper may need to be installed separately.
- **Anything else:** CPU. Works everywhere, just slower.

Force one with `--device cpu`, `--device mps` (macOS) or `--device cuda` (Windows/Linux NVIDIA).

## Step 0: ask before running

Ask one short question if it is not already clear:
- **Intent:** funny, emotional, quotable, intense, story, news-worthy, historical lesson, or free text (for example "moments about his first job").
- **Language:** auto-detect is the default. Set `--language id` or `--language en` if detection is wrong.
- **Frame size:** 1920x1080 for landscape, 1080x1920 for Reels/TikTok/Shorts.
- **Subtitle style:** `plain` (default: white text, black outline, no effects), or `emotion`, `pop`, `karaoke`, `calm` if the user wants effects.

Do not ask again for details the user already gave.

## Step 1: analyze

```bash
python scripts/analyze.py "VIDEO" OUT --model small --language auto
```

- **Model choice:** `tiny` is for quick tests. `small` is the default and good for most speech. `large-v3` is the most accurate, especially for Indonesian or mixed languages, but is much slower.
- **Parts:** the default is a single pass over the whole audio. `--parts N` splits it into N overlapping parts transcribed in parallel and merged. Use it only when asked.
- **Long videos:** run in the background. A 60-minute video with `small` can take 10 to 30 minutes on CPU, less on a GPU.
- The script prints the device it chose, the language and the number of segments. Skim the first and last segments to check that the transcript is sensible.
- **Transcript check (optional):** for long videos, split the transcript into three ranges and run three subagents to flag suspicious text: names, broken sentences, and words that don't fit the context. They read text only and cannot hear the audio, so re-transcribe any flagged range with `large-v3` before trusting it.

## Step 2: find highlights

```bash
python scripts/highlight.py OUT/analysis.json --intent funny --top 8
python scripts/highlight.py OUT/analysis.json --intent "his story about his father" --top 8 --cut
```

Presets (`funny`, `emotional`, `quotable`, `intense`, `story`) score windows by a keyword list, the average sound arousal, and the loudness or pitch change in the first 5 seconds (the hook).

**For free-text intent, the script only gives candidates.** The keyword match is a rough filter. Do the real judgement yourself:
1. Run highlight with `--top 30` and read the `text` field of each candidate.
2. Read the transcript around any candidate that looks close. Use `segments` in `analysis.json`.
3. Keep the ones that match the user's intent, rank them, and say why in one line each.
4. Write your final choice as `OUT/chosen.json`, a list of `{"start", "end", "title", "reason"}`, for step 3.

For news-worthy or historical-lesson intents, a candidate is strong when it contains a claim, a reveal, a controversy, or a speaker explaining a past event and its lesson. Check the transcript for these before keeping a clip.

Report the timecodes as `mm:ss`. Always say when a clip was picked for content that the sound alone does not show.

Give the top 6 to 8 candidates plus 3 backups. Note any clip where the transcript looks garbled, and tell the user to check it against the audio.

## Step 3: subtitles for each chosen clip

```bash
python scripts/subtitles.py OUT/analysis.json OUT/clip_01 --start 120.5 --end 165.0 --size 1920x1080 --burn
```

The default style is `plain`: white text with a black outline, no effects. Add `--style emotion` (or `pop`, `karaoke`, `calm`) only when the user asks for effects.

- `subtitles.srt` is plain SRT with times starting at 0 for the clip. Import it:
  - **Final Cut Pro:** File > Import > Captions, then pick the .srt.
  - **Premiere Pro:** File > Import, then pick the .srt. It becomes a caption track.
- `subtitles.ass` holds the styled subtitles. `--burn` renders them into `burned.mp4`. The subtitle sits in the lower third of the frame.
- SRT cannot carry styling or animation, so FCP and Premiere show the captions in their own default caption style. Tell the user this.

## Step 4 (Final Cut Pro): FCPXML timeline

```bash
python scripts/fcpxml.py OUT/analysis.json OUT/timeline.fcpxml --clips OUT/chosen.json --fps 25 --size 1920x1080
```

- `--clips` takes `chosen.json` (list of `{"start","end","title"}`) or the `highlights.json` from step 2. All clips go on one timeline, back to back.
- Each subtitle block becomes an editable **Basic Title** on lane 1, plain white with a black outline, in the lower third. Effects are off by default; `--style emotion` adds the pop-in and colour by sound cue.
- Set `--fps` to the real frame rate of the source (24, 23.976, 25, 29.97, 30, 50, 59.94, 60). Times are snapped to that frame grid. Check the video's frame rate first; a wrong value shifts edits by up to a frame.
- Import: File > Import > XML in Final Cut Pro. The video must stay at the same path it had when the file was made.
- **Premiere Pro does not read FCPXML.** For Premiere, import the `.srt` from step 3.
- The file is checked against Final Cut's own DTD (`FCPXMLv1_10.dtd`, inside the Final Cut app on macOS) with `xmllint --dtdvalid`. This check passes on the current output. It is not run automatically; run it when editing `fcpxml.py`.

## How the sound-based emotion works

`analyze.py` measures, per second: loudness and its variation, pitch (median and range in semitones), voiced share, and words per second. It combines these into an `arousal` score relative to the video itself, and gives a cue: `high-energy`, `animated`, `tense-flat`, `calm-subdued`, or `neutral`.

**Limit:** sound shows how energetic or lively someone is, not whether they are happy or sad. For happy versus sad, read the words, and treat the cue as supporting evidence only. Say this when reporting emotion to the user.

## Output checklist for the user

- Ranked clips with timecodes, the reason for each, and a sound cue.
- The subtitle files (SRT and ASS), plus `burned.mp4` if rendered, and `timeline.fcpxml` for Final Cut. Send them as a zip where possible.
- Any limits you hit: unclear transcript, emotion inferred from sound only, and that FCP/Premiere show SRT in their own caption style.

## Troubleshooting

- **`ffmpeg not found`:** `python -m pip install imageio-ffmpeg`.
- **`python` not found on Windows:** use `py` instead, or reinstall Python with "Add to PATH" ticked.
- **`pip` not found on Linux:** install `python3-pip` with your package manager.
- **Device fell back to CPU:** this is expected on machines without a working GPU. To check the GPU path, run `check_setup.py`. On NVIDIA it needs the driver and CUDA libraries.
- **Empty transcript:** check that the video has an audio track (`ffmpeg -i VIDEO` lists the streams). For music-only audio, the script finds no speech.
- **Burned subtitles missing:** the ffmpeg build needs libass. The `imageio-ffmpeg` build includes it. If you use a different ffmpeg, check with `ffmpeg -filters | grep ass`.
- **Wrong language:** rerun analyze with `--language en` or `--language id`.
- **Garbled Indonesian characters in the console (Windows):** the scripts switch the console to UTF-8. If it still shows wrong characters, open the `.srt` or `.ass` file in a text editor instead; the files are always UTF-8.

#!/usr/bin/env python3
"""Step 3: build subtitles for one clip from analysis.json.

Usage:
  python3 subtitles.py OUTDIR/analysis.json OUTDIR/sub \
      --start 120.5 --end 165.0 --style emotion [--size 1920x1080] [--burn]

Outputs in the output folder:
  subtitles.srt  plain SRT. Import it in Final Cut Pro (captions) or
                 Premiere Pro (File > Import). Timed to the clip, starting at 0.
                 SRT has no effects; the editor applies its own styling.
  subtitles.ass  styled, animated subtitles with effects already set:
                 pop-in, karaoke word highlight, fades, and colour by emotion.
  burned.mp4     with --burn: the clip with the styled subtitles rendered in.

Styles:
  pop       white bold, pop-in animation
  karaoke   word-by-word highlight
  calm      plain white, soft fade
  emotion   chooses per block from the sound cue: high energy or animated
            gets yellow pop, tense gets red pop, calm gets a soft fade
"""
# Install any missing packages before loading heavy ones (see ensure_deps.py).
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import ensure_deps as _ensure_deps
_ensure_deps.ensure()
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import ffmpeg_path  # noqa: E402

MAX_LINE = 42      # characters per line
MAX_BLOCK_S = 4.5  # longest subtitle block
PAUSE_S = 0.8      # silence that starts a new block
SENT_END = (".", "?", "!")


def fmt_srt(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def fmt_ass(t):
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def clip_words(data, start, end):
    words = []
    for seg in data["segments"]:
        if seg["end"] < start or seg["start"] > end:
            continue
        if seg["words"]:
            for w in seg["words"]:
                if w["start"] >= start and w["end"] <= end + 0.3 and w["word"]:
                    words.append(dict(w))
        else:  # no word timing: spread the segment text over its span
            text = seg["text"].split()
            if text:
                span = (seg["end"] - seg["start"]) / len(text)
                for k, tok in enumerate(text):
                    words.append({"start": seg["start"] + k * span,
                                  "end": seg["start"] + (k + 1) * span, "word": tok})
    for w in words:
        w["start"] = max(0.0, w["start"] - start)
        w["end"] = max(w["start"] + 0.05, w["end"] - start)
    return words


def group_blocks(words):
    blocks, cur = [], []

    def flush():
        if cur:
            blocks.append(list(cur))
            cur.clear()

    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            span = w["end"] - cur[0]["start"]
            fits = len(wrap_two_lines(" ".join(x["word"] for x in cur + [w]))) <= 2
            if gap > PAUSE_S or span > MAX_BLOCK_S or not fits:
                flush()
        cur.append(w)
        if w["word"].endswith(SENT_END) and len(cur) >= 4:
            flush()
    flush()
    return blocks


def wrap_two_lines(text):
    words, lines, line = text.split(), [], ""
    for w in words:
        if line and len(line) + 1 + len(w) > MAX_LINE:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        lines.append(line)
    return lines


def block_emotion(data, b_start, b_end, clip_start):
    cues, arousal = [], []
    for r in data["seconds"]:
        t = r["t"]
        if clip_start + b_start <= t < clip_start + b_end + 1:
            cues.append(r["emotion_cue"])
            arousal.append(r["arousal"])
    avg = sum(arousal) / len(arousal) if arousal else 0.0
    cue = max(set(cues), key=cues.count) if cues else "neutral"
    return cue, avg


def style_for(style, cue):
    if style != "emotion":
        return style  # "plain" stays plain for every block
    if cue in ("high-energy", "animated"):
        return "pop-accent"
    if cue == "tense-flat":
        return "pop-red"
    if cue == "calm-subdued":
        return "calm"
    return "pop"


ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Plain,Arial,{fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,0,2,80,80,{mv},1
Style: Pop,Arial,{fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,{mv},1
Style: PopAccent,Arial,{fs},&H0000FFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,{mv},1
Style: PopRed,Arial,{fs},&H003C3CFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,{mv},1
Style: Calm,Arial,{fs},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,{mv},1
Style: Karaoke,Arial,{fs},&H0000FFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,80,80,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass_text(text):
    return text.replace("{", "(").replace("}", ")").replace("\n", "\\N")


def ass_event(block, b_start, b_end, style, style_name_map):
    lines = wrap_two_lines(" ".join(w["word"] for w in block))
    if style == "karaoke":
        parts = []
        for w in block:
            cs = max(1, int(round((w["end"] - w["start"]) * 100)))
            parts.append(f"{{\\k{cs}}}{w['word']}")
        body = " ".join(parts)
        return f"Dialogue: 0,{fmt_ass(b_start)},{fmt_ass(b_end)},Karaoke,,0,0,0,,{body}"

    name = style_name_map[style]
    if style == "plain":
        fx = ""  # no effects: plain white text with black outline
    elif style.startswith("pop"):
        fx = "{\\fad(120,80)\\fscx70\\fscy70\\t(0,140,\\fscx112\\fscy112)\\t(140,240,\\fscx100\\fscy100)}"
    elif style == "calm":
        fx = "{\\fad(350,300)}"
    else:
        fx = "{\\fad(120,80)}"
    text = ass_text("\n".join(lines))
    return f"Dialogue: 0,{fmt_ass(b_start)},{fmt_ass(b_end)},{name},,0,0,0,,{fx}{text}"


def build(data, start, end, style, size):
    w, h = size
    words = clip_words(data, start, end)
    blocks = group_blocks(words)
    if not blocks:
        sys.exit("No speech found in this range.")

    srt_lines, ass_lines = [], []
    style_name_map = {"plain": "Plain", "pop": "Pop", "pop-accent": "PopAccent",
                      "pop-red": "PopRed", "calm": "Calm", "karaoke": "Karaoke"}
    fs = max(28, int(h * 0.055))
    mv = int(h * 0.2)  # lower third: text sits about a fifth of the way up from the bottom
    ass_lines.append(ASS_HEADER.format(w=w, h=h, fs=fs, mv=mv).rstrip("\n"))

    for i, block in enumerate(blocks, 1):
        b_start = block[0]["start"]
        b_end = block[-1]["end"]
        if b_end - b_start < 0.6:
            b_end = b_start + 0.6
        text = " ".join(x["word"] for x in block)
        srt_lines += [str(i), f"{fmt_srt(b_start)} --> {fmt_srt(b_end)}",
                      "\n".join(wrap_two_lines(text)), ""]

        cue, _ = block_emotion(data, b_start, b_end, start)
        s_name = style_for(style, cue)
        ass_lines.append(ass_event(block, b_start, b_end, s_name, style_name_map))

    return "\n".join(srt_lines), "\n".join(ass_lines) + "\n", len(blocks)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles may not be UTF-8; keep Indonesian text from crashing prints
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("outdir")
    ap.add_argument("--start", type=float, required=True)
    ap.add_argument("--end", type=float, required=True)
    ap.add_argument("--style", default="plain",
                    choices=["plain", "emotion", "pop", "karaoke", "calm"])
    ap.add_argument("--size", default="1920x1080", help="frame size WxH, e.g. 1080x1920 for vertical")
    ap.add_argument("--burn", action="store_true", help="render subtitles into a clip")
    args = ap.parse_args()

    with open(args.analysis, encoding="utf-8") as f:
        data = json.load(f)
    w, h = (int(v) for v in args.size.lower().split("x"))
    os.makedirs(args.outdir, exist_ok=True)

    srt, ass, n = build(data, args.start, args.end, args.style, (w, h))
    with open(os.path.join(args.outdir, "subtitles.srt"), "w", encoding="utf-8") as f:
        f.write(srt)
    with open(os.path.join(args.outdir, "subtitles.ass"), "w", encoding="utf-8") as f:
        f.write(ass)
    print(f"Wrote {n} subtitle blocks to {args.outdir}/subtitles.srt and subtitles.ass")

    if args.burn:
        out = os.path.join(args.outdir, "burned.mp4")
        cmd = [ffmpeg_path(), "-y", "-loglevel", "error",
               "-ss", f"{args.start:.2f}", "-i", data["video"],
               "-t", f"{args.end - args.start:.2f}",
               "-vf", "ass=subtitles.ass",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
               "-c:a", "aac", "-b:a", "160k", "burned.mp4"]
        subprocess.run(cmd, check=True, cwd=args.outdir)
        print(f"Burned subtitles into {out}")


if __name__ == "__main__":
    main()

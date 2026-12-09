#!/usr/bin/env python3
"""Step 2: rank highlight windows for the user's intent.

Usage:
  python3 highlight.py OUTDIR/analysis.json --intent funny [--top 8]
  python3 highlight.py OUTDIR/analysis.json --intent "his story about his father"
  python3 highlight.py OUTDIR/analysis.json --intent emotional --cut

Presets: funny, emotional, quotable, intense, story.
Any other text is used as free-text keywords.
Writes OUTDIR/highlights.json. With --cut, also writes clip_N.mp4 files.

This script gives candidates scored by sound and keywords. For free-text
intent, read the transcript text of the top ~30 candidates and judge them
against the intent yourself. The script cannot understand meaning.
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
import re
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import ffmpeg_path  # noqa: E402

PRESETS = {
    "funny": {"keywords": ["haha", "hahaha", "lol", "lmao", "wkwk", "ketawa",
                           "ngakak", "lucu", "joke", "funny", "laugh", "laughing"],
              "w_kw": 0.5, "w_arousal": 0.3, "w_hook": 0.2},
    "emotional": {"keywords": ["cry", "crying", "sad", "miss", "love", "proud", "afraid",
                               "sorry", "nangis", "sedih", "kangen", "sayang", "cinta",
                               "takut", "maaf", "bangga"],
                  "w_kw": 0.4, "w_arousal": 0.4, "w_hook": 0.2},
    "quotable": {"keywords": [], "w_kw": 0.0, "w_arousal": 0.5, "w_hook": 0.5},
    "intense": {"keywords": ["never", "always", "must", "wrong", "fight", "angry",
                             "stop", "tidak", "jangan", "marah"],
                "w_kw": 0.2, "w_arousal": 0.6, "w_hook": 0.2},
    "story": {"keywords": ["then", "after", "when", "happened", "once", "kemudian",
                           "terus", "akhirnya", "dulu", "waktu"],
              "w_kw": 0.4, "w_arousal": 0.2, "w_hook": 0.1},
}

STOPWORDS = set("the a an of about and or to in on for with moments moment clips clip "
                "find me show all tentang yang dan di ke dari untuk the".split())


def build_intent(intent):
    key = intent.lower().strip()
    if key in PRESETS:
        return key, PRESETS[key]
    tokens = [t for t in re.findall(r"\w+", key) if t not in STOPWORDS and len(t) > 2]
    if not tokens:
        sys.exit("Intent has no usable keywords. Try a preset or more words.")
    return key, {"keywords": tokens, "w_kw": 0.6, "w_arousal": 0.2, "w_hook": 0.2}


def squash(x):
    """Map an arousal z-score roughly into 0..1."""
    return float(np.clip((x + 2) / 4, 0, 1))


def candidate_windows(segments, min_s, max_s):
    """Start a window at every segment; grow it until it reaches min_s, stop at max_s."""
    out = []
    n = len(segments)
    for i in range(n):
        start = segments[i]["start"]
        j = i
        while j < n and segments[j]["end"] - start < min_s:
            j += 1
        if j >= n:
            break
        if segments[j]["end"] - start > max_s and j > i:
            j -= 1
        end = segments[j]["end"]
        if end - start < min_s * 0.8:
            continue
        group = segments[i:j + 1]
        out.append({"start": start, "end": end, "segments": group})
    return out


def score_window(win, seconds, intent):
    rows = [r for r in seconds if win["start"] <= r["t"] < win["end"]]
    if not rows:
        return None
    arousal_vals = [r["arousal"] for r in rows]
    arousal = squash(float(np.mean(arousal_vals)))
    hook = squash(float(np.max(arousal_vals[:5])))

    text = " ".join(s["text"] for s in win["segments"]).lower()
    hits = sum(len(re.findall(r"\b" + re.escape(k) + r"\b", text)) for k in intent["keywords"])
    kw = min(hits, 5) / 5.0 if intent["keywords"] else 0.0

    score = intent["w_kw"] * kw + intent["w_arousal"] * arousal + intent["w_hook"] * hook
    cues = [r["emotion_cue"] for r in rows if r["emotion_cue"] != "neutral"]
    cue = max(set(cues), key=cues.count) if cues else "neutral"
    return {
        "start": round(win["start"], 2),
        "end": round(win["end"], 2),
        "duration": round(win["end"] - win["start"], 1),
        "score": round(score, 3),
        "keyword_hits": hits,
        "sound_cue": cue,
        "text": text[:240],
    }


def pick_non_overlapping(cands, top):
    chosen = []
    for c in sorted(cands, key=lambda c: c["score"], reverse=True):
        ok = True
        for k in chosen:
            overlap = min(c["end"], k["end"]) - max(c["start"], k["start"])
            shorter = min(c["duration"], k["duration"])
            if overlap > 0.3 * shorter:
                ok = False
                break
        if ok:
            chosen.append(c)
        if len(chosen) >= top:
            break
    return chosen


def cut_clip(video, start, end, out_path):
    cmd = [ffmpeg_path(), "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-i", video,
           "-t", f"{end - start:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-c:a", "aac", "-b:a", "160k", out_path]
    subprocess.run(cmd, check=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles may not be UTF-8; keep Indonesian text from crashing prints
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("--intent", required=True)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--min", type=float, default=12.0, help="min clip length, seconds")
    ap.add_argument("--max", type=float, default=45.0, help="max clip length, seconds")
    ap.add_argument("--pad", type=float, default=0.5, help="seconds of padding on each side")
    ap.add_argument("--cut", action="store_true", help="also cut the top clips to mp4")
    args = ap.parse_args()

    with open(args.analysis, encoding="utf-8") as f:
        data = json.load(f)
    name, intent = build_intent(args.intent)

    wins = candidate_windows(data["segments"], args.min, args.max)
    cands = [c for c in (score_window(w, data["seconds"], intent) for w in wins) if c]
    top = pick_non_overlapping(cands, args.top)

    duration = data["duration"]
    for c in top:
        c["start"] = round(max(0.0, c["start"] - args.pad), 2)
        c["end"] = round(min(duration, c["end"] + args.pad), 2)
        c["duration"] = round(c["end"] - c["start"], 1)

    print(f"Intent: {name}   candidates: {len(cands)}   top: {len(top)}\n")
    for i, c in enumerate(top, 1):
        print(f"{i:2}. {c['start']:8.1f}-{c['end']:8.1f}s  ({c['duration']:4.1f}s)  "
              f"score {c['score']:.2f}  cue={c['sound_cue']}  kw={c['keyword_hits']}")
        print(f"    {c['text'][:140]}")

    outdir = os.path.dirname(os.path.abspath(args.analysis))
    with open(os.path.join(outdir, "highlights.json"), "w", encoding="utf-8") as f:
        json.dump({"intent": name, "clips": top}, f, ensure_ascii=False, indent=1)

    if args.cut:
        for i, c in enumerate(top, 1):
            out = os.path.join(outdir, f"clip_{i:02d}.mp4")
            cut_clip(data["video"], c["start"], c["end"], out)
            print(f"cut {out}")


if __name__ == "__main__":
    main()

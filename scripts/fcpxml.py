#!/usr/bin/env python3
"""Step 4 (optional): write an FCPXML timeline for Final Cut Pro.

Each chosen clip is placed on a timeline. Each subtitle block becomes a Basic
Title on lane 1, so captions can be edited and restyled inside Final Cut.
Effects already set on the titles: a scale pop-in animation and a colour that
follows the sound cue (yellow high energy, red tense, white otherwise).

Usage:
  python3 fcpxml.py OUT/analysis.json OUT/timeline.fcpxml --clips OUT/chosen.json \
      [--style emotion] [--fps 30] [--size 1920x1080] [--name "Highlights"]

--clips takes chosen.json (a list of {"start","end","title"}) or the
highlights.json written by highlight.py.

Import: File > Import > XML in Final Cut Pro. The video file must stay at the
same path. Premiere Pro does not read FCPXML; use the SRT there.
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
import sys
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import quoteattr, escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from subtitles import (block_emotion, clip_words, group_blocks,  # noqa: E402
                       style_for, wrap_two_lines)

FRAME_DURATIONS = {
    24: "100/2400s", 25: "100/2500s", 30: "100/3000s", 50: "100/5000s", 60: "100/6000s",
    23.976: "1001/24000s", 29.97: "1001/30000s", 59.94: "1001/60000s",
}
TITLE_START = 3600  # titles carry an internal start of 1:00:00:00 in FCP exports
BASIC_TITLE_UID = (".../Titles.localized/Bumper:Opener.localized/"
                   "Basic Title.localized/Basic Title.moti")
COLORS = {"plain": "1 1 1 1", "pop": "1 1 1 1", "pop-accent": "1 0.92 0 1", "pop-red": "1 0.25 0.25 1",
          "calm": "1 1 1 1", "karaoke": "1 0.92 0 1"}


FRAME = Fraction(1, 30)  # set from --fps in build(); times snap to this grid


def rt(sec, snap=True):
    """Seconds -> reduced FCPXML rational time, e.g. 1.5 -> '3/2s'.
    With snap, the value is moved to the nearest frame so edits land on frames."""
    if snap:
        f = round(Fraction(sec).limit_denominator(100000) / FRAME) * FRAME
    else:
        f = Fraction(round(sec * 1000), 1000)
    return f"{f.numerator}s" if f.denominator == 1 else f"{f.numerator}/{f.denominator}s"


def pop_animation(pos_y):
    """Scale 70% -> 112% -> 100% over the first quarter second."""
    keys = [(0.0, "0.7 0.7"), (0.14, "1.12 1.12"), (0.24, "1 1")]
    kf = "\n".join(
        f'            <keyframe time="{rt(TITLE_START + t)}" value="{v}" interp="ease"/>'
        for t, v in keys)
    return (f'        <adjust-transform position="0 {pos_y}">\n'
            '          <param name="scale">\n'
            '            <keyframeAnimation>\n' + kf + '\n'
            '            </keyframeAnimation>\n'
            '          </param>\n'
            '        </adjust-transform>\n')


def title_xml(effect_ref, ts_id, src_start, b_start, b_end, text, style_name, fs, pos_y):
    animate = style_name not in ("plain", "calm")  # plain: no effects at all
    color = COLORS[style_name]
    name = text.replace("\n", " ")[:40].strip()
    # Child order follows the FCPXML 1.10 DTD: param*, text*, text-style-def*, ..., adjust-transform
    parts = [
        f'      <title ref="{effect_ref}" lane="1" offset="{rt(src_start + b_start)}" '
        f'name={quoteattr(name)} start="{rt(TITLE_START)}" duration="{rt(b_end - b_start)}">\n',
        f'        <text><text-style ref="{ts_id}">{escape(text)}</text-style></text>\n',
        f'        <text-style-def id="{ts_id}"><text-style font="Arial" fontSize="{fs}" '
        f'fontFace="Bold" fontColor="{color}" alignment="center" '
        f'strokeColor="0 0 0 1" strokeWidth="6"/></text-style-def>\n',
    ]
    if animate:
        parts.append(pop_animation(pos_y))
    else:
        parts.append(f'        <adjust-transform position="0 {pos_y}"/>\n')
    parts.append('      </title>\n')
    return "".join(parts)


def load_clips(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    clips = raw["clips"] if isinstance(raw, dict) else raw
    out = []
    for i, c in enumerate(clips, 1):
        out.append({"start": float(c["start"]), "end": float(c["end"]),
                    "title": c.get("title") or f"Highlight {i}"})
    return out


def build(data, clips, style, fps, size, project_name):
    global FRAME
    if fps not in FRAME_DURATIONS:
        sys.exit(f"--fps must be one of {sorted(FRAME_DURATIONS)}")
    num, den = FRAME_DURATIONS[fps].rstrip("s").split("/")
    FRAME = Fraction(int(num), int(den))
    w, h = size
    fs = max(28, int(h * 0.055))
    pos_y = -round(h * 0.33)  # lower third: centre a third of the way up from the bottom edge
    video = Path(data["video"])
    total_src = data["duration"]

    spine, ts_n, timeline_pos = [], 0, 0.0
    for clip in clips:
        start = max(0.0, clip["start"])
        end = min(total_src, clip["end"])
        dur = end - start
        if dur <= 0:
            continue
        words = clip_words(data, start, end)
        blocks = group_blocks(words)
        titles = []
        for block in blocks:
            b_start = block[0]["start"]
            b_end = min(max(block[-1]["end"], b_start + 0.6), dur)
            if b_end <= b_start:
                continue
            cue, _ = block_emotion(data, b_start, b_end, start)
            style_name = style_for(style, cue)
            text = "\n".join(wrap_two_lines(" ".join(x["word"] for x in block)))
            ts_n += 1
            titles.append(title_xml("r3", f"ts{ts_n}", start, b_start, b_end, text,
                                    style_name, fs, pos_y))
        spine.append(
            f'    <asset-clip ref="r2" offset="{rt(timeline_pos)}" '
            f'name={quoteattr(clip["title"])} start="{rt(start)}" duration="{rt(dur)}">\n'
            + "".join(titles) + '    </asset-clip>\n')
        timeline_pos += dur

    if not spine:
        sys.exit("No clips to export.")

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10">
  <resources>
    <format id="r1" name="FFVideoFormat{h}p{fps}" frameDuration="{FRAME_DURATIONS[fps]}" width="{w}" height="{h}"/>
    <asset id="r2" name={quoteattr(video.stem)} start="0s" duration="{rt(total_src, snap=False)}" hasVideo="1" hasAudio="1" format="r1" audioSources="1" audioChannels="2" audioRate="48000">
      <media-rep kind="original-media" src="{video.as_uri()}"/>
    </asset>
    <effect id="r3" name="Basic Title" uid="{BASIC_TITLE_UID}"/>
  </resources>
  <library>
    <event name={quoteattr(project_name)}>
      <project name={quoteattr(project_name)}>
        <sequence format="r1" duration="{rt(timeline_pos)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
          <spine>
{"".join(spine)}          </spine>
        </sequence>
      </project>
    </event>
  </library>
</fcpxml>
""", len(spine), ts_n


def main():
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles may not be UTF-8; keep Indonesian text from crashing prints
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("analysis")
    ap.add_argument("output")
    ap.add_argument("--clips", required=True, help="chosen.json or highlights.json")
    ap.add_argument("--style", default="plain", choices=["plain", "emotion", "pop", "karaoke", "calm"])
    ap.add_argument("--fps", type=float, default=30, help="frame rate of the source video")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--name", default="Highlights")
    args = ap.parse_args()

    with open(args.analysis, encoding="utf-8") as f:
        data = json.load(f)
    fps = int(args.fps) if args.fps == int(args.fps) else args.fps
    w, h = (int(v) for v in args.size.lower().split("x"))
    xml, n_clips, n_titles = build(data, load_clips(args.clips), args.style, fps, (w, h), args.name)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(xml)
    print(f"Wrote {args.output}: {n_clips} clips, {n_titles} titles")


if __name__ == "__main__":
    main()

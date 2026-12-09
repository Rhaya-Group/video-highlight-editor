#!/usr/bin/env python3
"""Step 1: extract audio, transcribe with word timestamps, measure sound per second.

Usage:
  python3 analyze.py VIDEO OUTDIR [--model small] [--language auto] [--threads 4]

Writes OUTDIR/analysis.json with:
  segments  - transcript segments with word-level timestamps
  seconds   - one row per second: loudness, pitch, pitch range, speech rate,
              arousal score and a sound-based emotion cue
Needs: numpy, faster-whisper; ffmpeg on PATH or the imageio-ffmpeg package.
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
import shutil
import subprocess
import sys
import wave

import numpy as np


def ffmpeg_path():
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("ffmpeg not found. Run: pip3 install imageio-ffmpeg")


def extract_audio(video, wav_path):
    cmd = [ffmpeg_path(), "-y", "-loglevel", "error", "-i", video,
           "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", wav_path]
    subprocess.run(cmd, check=True)


def load_wav(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return x, sr


def pitch_track(x, sr, frame_s=0.04, fmin=75.0, fmax=400.0, chunk=4096):
    """Autocorrelation pitch, one estimate per 40 ms frame.
    Returns (times, f0_hz, voiced_mask)."""
    n = int(frame_s * sr)
    if len(x) < n:
        return np.zeros(0), np.zeros(0), np.zeros(0, bool)
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::n]
    times = np.arange(len(frames)) * (n / sr)
    win = np.hanning(n).astype(np.float32)
    lmin, lmax = int(sr / fmax), int(sr / fmin)
    nfft = 1 << (2 * n - 1).bit_length()
    f0 = np.zeros(len(frames))
    voiced = np.zeros(len(frames), dtype=bool)
    for s in range(0, len(frames), chunk):
        block = frames[s:s + chunk] * win
        rms = np.sqrt((block ** 2).mean(axis=1))
        spec = np.fft.rfft(block, nfft)
        ac = np.fft.irfft(np.abs(spec) ** 2, nfft)[:, :n]
        seg = ac[:, lmin:lmax + 1] / (ac[:, :1] + 1e-12)
        best = seg.argmax(axis=1)
        strength = seg[np.arange(len(seg)), best]
        f0[s:s + chunk] = sr / (best + lmin)
        voiced[s:s + chunk] = (strength > 0.6) & (rms > 0.01)
    return times, f0, voiced


def per_second_features(x, sr, words, duration):
    seconds = int(np.ceil(duration))
    hop = int(0.1 * sr)
    frames = np.lib.stride_tricks.sliding_window_view(x, hop)[::hop]
    rms_db = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-9)

    tt, f0, voiced = pitch_track(x, sr)
    word_starts = np.array([w["start"] for w in words], dtype=float)

    rows = []
    for t in range(seconds):
        db = rms_db[t * 10:(t + 1) * 10]
        if db.size == 0:
            break
        i0, i1 = np.searchsorted(tt, [t, t + 1])
        v = voiced[i0:i1]
        f = f0[i0:i1][v]
        pitch = prange = None
        if f.size >= 3:
            pitch = float(np.median(f))
            prange = float(12 * np.log2(np.percentile(f, 90) / np.percentile(f, 10)))
        nwords = int(((word_starts >= t) & (word_starts < t + 1)).sum())
        rows.append({
            "t": t,
            "loud_db": round(float(db.mean()), 1),
            "loud_var_db": round(float(db.std()), 1),
            "pitch_hz": None if pitch is None else round(pitch, 1),
            "pitch_range_st": None if prange is None else round(prange, 2),
            "voiced_ratio": round(float(v.mean()) if v.size else 0.0, 2),
            "words": nwords,
        })
    return rows


def add_arousal(rows):
    def zscore(key):
        vals = np.array([np.nan if r[key] is None else r[key] for r in rows], float)
        mu = np.nanmean(vals)
        sd = np.nanstd(vals) + 1e-9
        return np.nan_to_num((vals - mu) / sd, nan=0.0)

    zl = zscore("loud_db")
    zp = zscore("pitch_range_st")
    zw = zscore("words")
    arousal = 0.5 * zl + 0.3 * zp + 0.2 * zw
    for r, a, l, p in zip(rows, arousal, zl, zp):
        r["arousal"] = round(float(a), 2)
        r["emotion_cue"] = sound_cue(float(a), float(l), float(p))


def sound_cue(arousal, loud_z, pitch_z):
    """Audio-only cue. Describes energy and vocal liveliness; it does not
    detect valence (happy vs. sad). Read the words for that."""
    if arousal >= 1.0:
        return "high-energy"
    if loud_z > 0.5 and pitch_z < -0.3:
        return "tense-flat"       # loud, little pitch movement
    if arousal >= 0.4 and pitch_z > 0.5:
        return "animated"         # wide pitch movement, lively delivery
    if arousal <= -0.8:
        return "calm-subdued"
    return "neutral"


def gpu_candidate():
    """The GPU backend to try on this OS: Apple GPU on macOS, NVIDIA CUDA elsewhere."""
    return "mps" if sys.platform == "darwin" else "cuda"


def pick_device(model_name="tiny"):
    """Return the GPU backend if faster-whisper can load a model and run it;
    otherwise 'cpu'. Checked with a one-second test clip, so a missing driver
    or unsupported GPU falls back to CPU instead of failing later."""
    gpu = gpu_candidate()
    try:
        from faster_whisper import WhisperModel
        m = WhisperModel(model_name, device=gpu, compute_type="float16")
        segs, _ = m.transcribe(np.zeros(16000, dtype=np.float32), language="en")
        list(segs)
        return gpu
    except Exception as e:  # any failure means no usable GPU path
        print(f"{gpu.upper()} not usable ({type(e).__name__}); using CPU.", file=sys.stderr)
        return "cpu"


def transcribe(audio, model_name, language, threads, device="cpu"):
    """audio: float32 mono numpy array at 16 kHz. Passing the array (not a path)
    avoids faster-whisper's own decoder, which breaks with some PyAV versions.
    device: 'cpu' (int8), 'mps' (Apple GPU) or 'cuda' (NVIDIA GPU, Windows/Linux);
    GPU runs use float16. MPS was about 1.6x faster than CPU on a 2-minute
    Indonesian sample; its output differed slightly from CPU."""
    from faster_whisper import WhisperModel

    compute = "float16" if device in ("mps", "cuda") else "int8"
    model = WhisperModel(model_name, device=device, compute_type=compute, cpu_threads=threads)
    segs, info = model.transcribe(
        audio,
        language=None if language == "auto" else language,
        word_timestamps=True,
        vad_filter=True,
        beam_size=5,
    )
    out = []
    for i, s in enumerate(segs, 1):
        out.append({
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": s.text.strip(),
            "words": [{"start": round(w.start, 2), "end": round(w.end, 2),
                       "word": w.word.strip()} for w in (s.words or [])],
        })
        if i % 100 == 0:
            print(f"  transcribed {i} segments (at {s.end:.0f}s)", file=sys.stderr)
    return out, info.language


OVERLAP_S = 60.0  # extra audio on each side of a part, so boundary words appear whole


def split_parts(duration, parts):
    """Split [0, duration) into equal cores. Each part is transcribed with
    OVERLAP_S of extra audio on both sides."""
    edges = [duration * i / parts for i in range(parts + 1)]
    jobs = []
    for i in range(parts):
        c0, c1 = edges[i], edges[i + 1]
        if i == parts - 1:
            c1 = float("inf")  # the last core keeps everything to the end
        jobs.append({"core": (c0, c1),
                     "pad": (max(0.0, c0 - OVERLAP_S), min(duration, edges[i + 1] + OVERLAP_S))})
    return jobs


def _transcribe_part(args):
    """Runs in a worker process. Returns segments with times shifted to the whole video."""
    audio, offset, model_name, language, device, threads = args
    segs, lang = transcribe(audio, model_name, language, threads, device)
    for s in segs:
        s["start"] = round(s["start"] + offset, 2)
        s["end"] = round(s["end"] + offset, 2)
        for w in s["words"]:
            w["start"] = round(w["start"] + offset, 2)
            w["end"] = round(w["end"] + offset, 2)
    return segs, lang


def merge_parts(results, jobs):
    """Keep each segment from the part whose core contains its midpoint.
    A segment in an overlap is produced by two parts, so this keeps exactly one copy."""
    merged = []
    for segs, job in zip(results, jobs):
        c0, c1 = job["core"]
        for s in segs:
            mid = (s["start"] + s["end"]) / 2
            if c0 <= mid < c1:
                merged.append(s)
    merged.sort(key=lambda s: s["start"])
    return merged


def transcribe_parallel(x, sr, duration, model_name, language, device, parts):
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    from collections import Counter

    jobs = split_parts(duration, parts)
    threads = max(1, (os.cpu_count() or 4) // parts)
    work = []
    for job in jobs:
        p0, p1 = job["pad"]
        audio = x[int(p0 * sr):int(p1 * sr)]
        work.append((audio, p0, model_name, language, device, threads))
        print(f"  part {len(work)}: {p0/60:.1f}-{p1/60:.1f} min (with overlap)", file=sys.stderr)

    ctx = multiprocessing.get_context("spawn")  # safe on macOS
    with ProcessPoolExecutor(max_workers=parts, mp_context=ctx) as pool:
        results_raw = list(pool.map(_transcribe_part, work))

    segments = merge_parts([r[0] for r in results_raw], jobs)
    lang = Counter(r[1] for r in results_raw).most_common(1)[0][0]
    return segments, lang


def main():
    if hasattr(sys.stdout, "reconfigure"):
        # Windows consoles may not be UTF-8; keep Indonesian text from crashing prints
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("outdir")
    ap.add_argument("--model", default="small",
                    help="tiny, base, small, medium, large-v3 (bigger = slower, more accurate)")
    ap.add_argument("--language", default="auto", help="e.g. en, id; auto detects")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "mps", "cuda"],
                    help="auto (default: GPU if it works, else CPU). mps = Apple GPU (macOS), "
                         "cuda = NVIDIA GPU (Windows/Linux)")
    ap.add_argument("--parts", type=int, default=1,
                    help="split into N overlapping parts transcribed in parallel "
                         "(default 1 = single pass)")
    args = ap.parse_args()
    if args.device == "auto":
        args.device = pick_device()
        print(f"Device: {args.device}", file=sys.stderr)

    os.makedirs(args.outdir, exist_ok=True)
    wav_path = os.path.join(args.outdir, "audio16k.wav")
    print("Extracting audio...", file=sys.stderr)
    extract_audio(args.video, wav_path)

    x, sr = load_wav(wav_path)
    duration = len(x) / sr
    print(f"Duration {duration/60:.1f} min. Transcribing...", file=sys.stderr)

    parts = args.parts
    if parts == 1:
        segments, lang = transcribe(x, args.model, args.language, args.threads, args.device)
    else:
        print(f"Transcribing in {parts} overlapping parts in parallel...", file=sys.stderr)
        segments, lang = transcribe_parallel(x, sr, duration, args.model, args.language,
                                             args.device, parts)
    words = [w for s in segments for w in s["words"]]

    print("Measuring sound per second...", file=sys.stderr)
    rows = per_second_features(x, sr, words, duration)
    add_arousal(rows)

    result = {
        "video": os.path.abspath(args.video),
        "duration": round(duration, 2),
        "language": lang,
        "model": args.model,
        "segments": segments,
        "seconds": rows,
    }
    out_json = os.path.join(args.outdir, "analysis.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    print(f"Wrote {out_json} ({len(segments)} segments, language {lang})")


if __name__ == "__main__":
    main()

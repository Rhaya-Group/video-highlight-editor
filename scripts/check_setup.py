#!/usr/bin/env python3
"""Check that this machine can run the video highlight editor, on Windows, macOS or Linux.

Usage:
  python check_setup.py

Prints what is installed, which GPU path will be used, and the exact command to
install anything missing. Run it once before the first analysis.
"""
# Install any missing packages before loading heavy ones (see ensure_deps.py).
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import ensure_deps as _ensure_deps
_ensure_deps.ensure()
import importlib
import os
import platform
import shutil
import subprocess
import sys

PACKAGES = {"numpy": "numpy", "faster_whisper": "faster-whisper", "imageio_ffmpeg": "imageio-ffmpeg"}


def check_module(name):
    try:
        importlib.import_module(name)
        return True
    except Exception:
        return False


def ffmpeg_status():
    if shutil.which("ffmpeg"):
        return True, "system ffmpeg on PATH"
    try:
        import imageio_ffmpeg
        return True, f"bundled ({os.path.basename(imageio_ffmpeg.get_ffmpeg_exe())})"
    except Exception:
        return False, "missing"


def gpu_status():
    if sys.platform == "darwin":
        want = "mps"
        hint = "Apple GPU (Metal) on macOS"
    else:
        want = "cuda"
        hint = "NVIDIA GPU with CUDA drivers (Windows/Linux)"
    if not check_module("faster_whisper"):
        return "unknown (faster-whisper not installed yet)", hint
    try:
        from faster_whisper import WhisperModel
        import numpy as np
        m = WhisperModel("tiny", device=want, compute_type="float16")
        segs, _ = m.transcribe(np.zeros(16000, dtype=np.float32), language="en")
        list(segs)
        return f"{want} works", hint
    except Exception as e:
        return f"not available ({type(e).__name__}); CPU will be used", hint


def install_command():
    # sys.executable makes the command use the same Python that runs this check
    py = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    return f"{py} -m pip install faster-whisper numpy imageio-ffmpeg"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(f"System:  {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Python:  {sys.version.split()[0]}  at {sys.executable}")
    if sys.version_info < (3, 9):
        print("  ! Python 3.9 or newer is required. Install it from https://www.python.org/downloads/")

    missing = []
    for mod, pkg in PACKAGES.items():
        ok = check_module(mod)
        print(f"{'ok ' if ok else 'MISSING':8} {pkg}")
        if not ok:
            missing.append(pkg)

    ok, how = ffmpeg_status()
    print(f"{'ok ' if ok else 'MISSING':8} ffmpeg: {how}")

    gpu, hint = gpu_status()
    print(f"GPU:     {gpu}  [{hint}]")

    if missing or not ok:
        print("\nInstall what is missing:")
        print(f"  {install_command()}")
        if sys.platform == "win32":
            print("  If 'python' is not found, try: py -m pip install faster-whisper numpy imageio-ffmpeg")
    else:
        print("\nReady. Run analyze.py next.")


if __name__ == "__main__":
    main()

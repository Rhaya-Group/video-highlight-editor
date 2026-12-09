"""Install missing Python packages automatically, so a fresh copy of this skill runs
after one command.

Every script imports this before loading heavy packages. When everything is
already installed it does nothing and takes a few milliseconds. When something
is missing it installs it with pip, using the same Python that runs the script.
"""
import importlib
import subprocess
import sys

# import name -> pip package name
REQUIRED = {
    "numpy": "numpy",
    "faster_whisper": "faster-whisper",
    "imageio_ffmpeg": "imageio-ffmpeg",
}
MIN_PYTHON = (3, 9)


def _say(msg):
    print(msg, file=sys.stderr, flush=True)


def _missing():
    out = []
    for mod, pkg in REQUIRED.items():
        try:
            importlib.import_module(mod)
        except Exception:
            out.append(pkg)
    return out


def _pip(args):
    return subprocess.run([sys.executable, "-m", "pip", *args],
                          capture_output=True, text=True)


def ensure():
    if sys.version_info < MIN_PYTHON:
        _say(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} atau lebih baru dibutuhkan.")
        _say("Unduh dari https://www.python.org/downloads/ lalu jalankan ulang.")
        raise SystemExit(1)

    missing = _missing()
    if not missing:
        return

    _say("Menyiapkan komponen yang dibutuhkan (hanya sekali, bisa beberapa menit):")
    _say("  " + ", ".join(missing))

    # Some Python installs ship without pip; bootstrap it first.
    if _pip(["--version"]).returncode != 0:
        subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"],
                       capture_output=True, text=True)

    res = _pip(["install", "--quiet", *missing])
    if res.returncode != 0:
        # Without admin rights, install into the user's own folder instead.
        res = _pip(["install", "--quiet", "--user", *missing])

    if res.returncode != 0:
        _say("Gagal memasang komponen. Detail error:")
        _say((res.stderr or res.stdout).strip()[-800:])
        _say(f'Coba manual: "{sys.executable}" -m pip install ' + " ".join(missing))
        raise SystemExit(1)

    still = _missing()
    if still:
        _say("Masih belum lengkap: " + ", ".join(still))
        _say("Restart script ini sekali lagi. Jika tetap gagal, kirim pesan error ini.")
        raise SystemExit(1)

    _say("Selesai. Komponen siap dipakai.")

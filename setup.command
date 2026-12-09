#!/usr/bin/env bash
# One-time setup for macOS and Linux. Checks Python and installs what is missing.
cd "$(dirname "$0")"
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
"$PY" scripts/check_setup.py
echo
read -r -p "Selesai. Tekan Enter untuk menutup." _

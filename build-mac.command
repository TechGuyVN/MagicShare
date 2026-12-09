#!/bin/bash
# === Build MagicShare.app (không cần cài Python trên máy dùng). Nhấp đôi để build. ===

cd "$(dirname "$0")" || exit 1

fail() {
    echo "$1"
    read -r -p "Press Enter to close..."
    exit 1
}

command -v python3 >/dev/null 2>&1 \
    || fail "Python 3 not found. Install it from https://www.python.org/downloads/ and try again."
python3 -c "import tkinter" >/dev/null 2>&1 \
    || fail "This Python has no tkinter (needed for the window). Install Python from https://www.python.org/downloads/ or run: brew install python-tk"

echo "Preparing the build environment (needs network)..."
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || fail "Could not create the Python environment."
fi
.venv/bin/python -m pip install --quiet --upgrade pip \
    && .venv/bin/python -m pip install --quiet -r requirements.txt pyinstaller \
    || fail "Installing libraries failed. Check your network connection and try again."

./mac-signing-cert.sh || echo "Could not create the signing certificate; building unsigned."
.venv/bin/python build.py || fail "Build failed (see the messages above)."

open dist
read -r -p "Press Enter to close..."

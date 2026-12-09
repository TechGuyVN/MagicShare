#!/bin/bash
# === MagicShare - mở giao diện trên macOS. Nhấp đôi để chạy. ===
# Mọi thiết lập (mật khẩu, tính năng...) chỉnh trong cửa sổ giao diện.
# Giữ cửa sổ Terminal này mở trong lúc dùng; đóng nó là app tắt.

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

# Lần đầu: tạo môi trường riêng và cài thư viện (cần mạng, mất khoảng 1 phút).
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import Quartz, AppKit, customtkinter" >/dev/null 2>&1; then
    echo "First-time setup..."
    python3 -m venv .venv && .venv/bin/python -m pip install --quiet --upgrade pip \
        && .venv/bin/python -m pip install --quiet -r requirements.txt \
        || fail "Setup failed. Check your network connection and try again."
fi

echo "MagicShare is running. Close its window to quit."
.venv/bin/python magicmouse_gui.py || fail "The app exited with an error (see the messages above)."

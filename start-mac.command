#!/bin/bash
# === MagicMouse - macOS (client). Nhấp đôi để chạy. ===
# SIDE = máy Windows nằm bên nào của máy Mac này: left hoặc right
SIDE=left
PASSWORD=bimat
PORT=24900
# IP của máy Windows. Nếu IP đổi hoặc để "auto", app sẽ tự dò tìm trong mạng LAN.
HOST=20.20.2.238

cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
    echo "Chưa có Python 3. Hãy cài từ https://www.python.org/downloads/ rồi chạy lại."
    read -r -p "Nhấn Enter để đóng..."
    exit 1
fi

# Lần đầu: tạo môi trường riêng và cài thư viện (cần mạng, mất khoảng 1 phút).
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import Quartz" >/dev/null 2>&1; then
    echo "Đang cài đặt lần đầu..."
    python3 -m venv .venv && .venv/bin/python -m pip install --quiet --upgrade pip \
        && .venv/bin/python -m pip install --quiet -r requirements.txt
    if [ $? -ne 0 ]; then
        echo "Cài đặt thất bại. Kiểm tra kết nối mạng rồi chạy lại."
        read -r -p "Nhấn Enter để đóng..."
        exit 1
    fi
fi

.venv/bin/python magicmouse.py client "$HOST" --side "$SIDE" --password "$PASSWORD" --port "$PORT"
echo
read -r -p "Nhấn Enter để đóng..."

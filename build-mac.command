#!/bin/bash
# === Build MagicShare.app (không cần cài Python trên máy dùng). Nhấp đôi để build. ===

cd "$(dirname "$0")" || exit 1

fail() {
    echo "$1"
    read -r -p "Nhấn Enter để đóng..."
    exit 1
}

command -v python3 >/dev/null 2>&1 \
    || fail "Chưa có Python 3. Hãy cài từ https://www.python.org/downloads/ rồi chạy lại."
python3 -c "import tkinter" >/dev/null 2>&1 \
    || fail "Python này thiếu tkinter (cần cho giao diện). Cài Python từ https://www.python.org/downloads/ hoặc chạy: brew install python-tk"

echo "Đang chuẩn bị môi trường build (cần mạng)..."
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || fail "Không tạo được môi trường Python."
fi
.venv/bin/python -m pip install --quiet --upgrade pip \
    && .venv/bin/python -m pip install --quiet -r requirements.txt pyinstaller \
    || fail "Cài thư viện thất bại. Kiểm tra kết nối mạng rồi chạy lại."

.venv/bin/python build.py || fail "Build thất bại (xem thông báo phía trên)."

open dist
read -r -p "Nhấn Enter để đóng..."

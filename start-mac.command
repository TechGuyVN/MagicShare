#!/bin/bash
# === MagicShare - mở giao diện trên macOS. Nhấp đôi để chạy. ===
# Mọi thiết lập (vai trò, mật khẩu, tính năng...) chỉnh trong cửa sổ giao diện.
# Giữ cửa sổ Terminal này mở trong lúc dùng; đóng nó là app tắt.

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

# Lần đầu: tạo môi trường riêng và cài thư viện (cần mạng, mất khoảng 1 phút).
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import Quartz, AppKit" >/dev/null 2>&1; then
    echo "Đang cài đặt lần đầu..."
    python3 -m venv .venv && .venv/bin/python -m pip install --quiet --upgrade pip \
        && .venv/bin/python -m pip install --quiet -r requirements.txt \
        || fail "Cài đặt thất bại. Kiểm tra kết nối mạng rồi chạy lại."
fi

echo "MagicShare đang chạy. Đóng cửa sổ giao diện để thoát."
.venv/bin/python magicmouse_gui.py || fail "Giao diện thoát do lỗi (xem thông báo phía trên)."

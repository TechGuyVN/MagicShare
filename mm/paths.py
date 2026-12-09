"""Nơi lưu config.json và magicmouse.log."""
import os
import sys


def is_frozen():
    """True khi đang chạy từ bản đóng gói (MagicMouse.exe / MagicMouse.app)."""
    return bool(getattr(sys, "frozen", False))


def data_dir():
    """Chạy từ source: thư mục dự án. Bản đóng gói: thư mục dữ liệu của người dùng."""
    if not is_frozen():
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.path.expanduser("~/.config")
    path = os.path.join(base, "MagicMouse")
    os.makedirs(path, exist_ok=True)
    return path

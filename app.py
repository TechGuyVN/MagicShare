"""Điểm vào của bản đóng gói (MagicShare.exe / MagicShare.app).

Một file chạy đóng hai vai: mở bình thường là giao diện; giao diện tự gọi lại chính nó
với --engine để chạy phần lõi (hook chuột/bàn phím, mạng) trong một tiến trình con.
"""
import sys


def _attach_std_streams():
    """Bản đóng gói không có console nên sys.stdin/stdout là None; nối lại vào pipe của giao diện."""
    for name, fd, mode in (("stdin", 0, "r"), ("stdout", 1, "w"), ("stderr", 2, "w")):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open(fd, mode, encoding="utf-8", errors="replace", closefd=False))
            except (OSError, ValueError):
                pass


def main():
    if "--net-probe" in sys.argv:  # chẩn đoán: gửi gói dò tìm trong LAN và in kết quả
        from mm.net import net_probe
        net_probe()
    elif "--perm-probe" in sys.argv:  # macOS: kiểm tra quyền trong một tiến trình mới (xem mm/mac.py)
        from mm.mac import probe_main
        probe_main()
    elif "--engine" in sys.argv:
        sys.argv.remove("--engine")
        _attach_std_streams()
        import magicmouse
        magicmouse.main()
    else:
        import magicmouse_gui
        magicmouse_gui.main()


if __name__ == "__main__":
    main()

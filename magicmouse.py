#!/usr/bin/env python3
"""MagicShare - dùng chung một con chuột cho máy Windows và máy Mac qua mạng LAN.

  Máy A:  python magicmouse.py server --side right --password bimat
  Máy B:  python magicmouse.py client 192.168.1.10 --side left --password bimat

--side là vị trí của MÁY KIA so với máy này (left = bên trái, right = bên phải).
"""
import argparse
import json
import os
import queue
import signal
import sys
import threading
import time
import traceback

from mm.core import Session
from mm.net import Link
from mm.paths import data_dir

DEFAULTS = {"mode": "auto", "host": None, "port": 24900, "side": None, "password": "", "speed": 1.0,
            "clipboard": True, "keyboard": True, "ctrl_is_cmd": True}


LOG_PATH = os.path.join(data_dir(), "magicmouse.log")
_log_file = None


_log_lock = threading.Lock()
_log_queue = queue.Queue()


def _console_printer():
    while True:
        line = _log_queue.get()
        try:
            print(line, flush=True)
        except Exception:
            pass
        _log_queue.task_done()


def log(msg):
    """Ghi vào magicmouse.log (tạo lại mỗi lần chạy) và in ra màn hình.

    Việc in ra màn hình do một luồng riêng làm: nếu cửa sổ terminal bị tạm dừng (đang bôi
    đen chữ, Ctrl+S, ...) thì lệnh in sẽ treo, và không được phép kéo theo luồng mạng hay hook.
    """
    global _log_file
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    with _log_lock:
        try:
            if _log_file is None:
                _log_file = open(LOG_PATH, "w", encoding="utf-8")
            _log_file.write(line + "\n")
            _log_file.flush()
        except OSError:
            pass
    _log_queue.put(line)


def _log_thread_crash(args):
    name = args.thread.name if args.thread else "?"
    detail = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    log("LỖI trong luồng %s:\n%s" % (name, detail))


def load_settings():
    p = argparse.ArgumentParser(description="Dùng chung chuột giữa Windows và macOS.")
    p.add_argument("mode", nargs="?", choices=["auto", "server", "client"],
                   help="auto (mặc định): máy mở trước làm server, máy mở sau làm client")
    p.add_argument("host", nargs="?", help="IP của máy kia (bỏ trống = tự dò tìm trong LAN). Riêng chế độ server: IP để lắng nghe")
    p.add_argument("--side", choices=["left", "right"], help="máy kia nằm bên nào của máy này")
    p.add_argument("--port", type=int, help="cổng TCP (mặc định 24900)")
    p.add_argument("--password", help="mật khẩu chung của 2 máy")
    p.add_argument("--speed", help="hệ số tốc độ con trỏ khi máy này bị điều khiển (số, hoặc 'auto')")
    p.add_argument("--no-clipboard", dest="clipboard", action="store_const", const=False,
                   help="không đồng bộ clipboard giữa 2 máy")
    p.add_argument("--no-keyboard", dest="keyboard", action="store_const", const=False,
                   help="không chia sẻ bàn phím")
    p.add_argument("--no-ctrl-cmd", dest="ctrl_is_cmd", action="store_const", const=False,
                   help="không đổi Ctrl (Windows) <-> Command (Mac)")
    p.add_argument("--config", default=os.path.join(data_dir(), "config.json"), help="file cấu hình JSON")
    p.add_argument("--gui", action="store_true", help=argparse.SUPPRESS)  # được giao diện gọi
    a = p.parse_args()

    cfg = dict(DEFAULTS)
    if os.path.exists(a.config):
        with open(a.config, encoding="utf-8") as f:
            cfg.update(json.load(f))
    for k in DEFAULTS:
        v = getattr(a, k, None)
        if v is not None:
            cfg[k] = v

    if cfg["mode"] not in ("auto", "server", "client"):
        p.error("chế độ phải là auto, server hoặc client")
    if cfg["side"] not in ("left", "right"):
        cfg["side"] = "left" if sys.platform == "darwin" else "right"  # mặc định: Mac nằm bên phải Windows
    if cfg["speed"] != "auto":
        try:
            cfg["speed"] = float(cfg["speed"])
        except (TypeError, ValueError):
            p.error("--speed phải là số hoặc 'auto'")
    cfg["gui"] = a.gui
    return cfg


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    cfg = load_settings()
    threading.Thread(target=_console_printer, daemon=True, name="mm-print").start()
    threading.excepthook = _log_thread_crash

    if sys.platform == "win32":
        from mm.win import WinBackend as Backend
    elif sys.platform == "darwin":
        try:
            from mm.mac import MacBackend as Backend
        except ImportError:
            sys.exit("Thiếu thư viện. Hãy chạy: pip3 install pyobjc-framework-Quartz")
    else:
        sys.exit("Chỉ hỗ trợ Windows và macOS.")

    backend = Backend(bool(cfg["ctrl_is_cmd"])) if sys.platform == "darwin" else Backend()
    session = Session(backend, cfg["side"], cfg["speed"], is_server=cfg["mode"] == "server", log=log)
    link = Link(session, cfg["mode"], cfg["host"], int(cfg["port"]), cfg["password"], log=log)
    stop = threading.Event()
    try:
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    except (ValueError, OSError):
        pass
    if cfg["gui"]:
        # Giao diện giữ đầu ghi của stdin; khi nó đóng (bấm Dừng hoặc giao diện tắt) thì thoát êm.
        def watch_parent():
            if sys.stdin is None:
                return  # không có stdin để theo dõi; giao diện sẽ tự kết thúc tiến trình này
            try:
                sys.stdin.read()
            except Exception:
                pass
            stop.set()
        threading.Thread(target=watch_parent, daemon=True, name="mm-parent").start()

    if not cfg["password"]:
        log("CẢNH BÁO: chưa đặt mật khẩu, bất kỳ ai trong mạng cũng có thể điều khiển chuột máy này.")
    log("MagicShare (%s) - máy kia ở bên %s, clipboard %s, bàn phím %s. Nhấn Ctrl+C để thoát."
        % (cfg["mode"], "trái" if cfg["side"] == "left" else "phải",
           "bật" if cfg["clipboard"] else "tắt", "bật" if cfg["keyboard"] else "tắt"))
    session.clipboard = bool(cfg["clipboard"])
    session.keyboard = bool(cfg["keyboard"])
    if session.clipboard:
        threading.Thread(target=session.clipboard_loop, args=(stop,), daemon=True, name="mm-clip").start()
    link.start()
    try:
        backend.run(session, stop)
    except KeyboardInterrupt:
        pass
    except (OSError, PermissionError) as e:
        log("LỖI: %s" % e)
        time.sleep(0.3)  # cho luồng in kịp đưa thông báo ra màn hình
        sys.exit(1)
    finally:
        stop.set()
        link.close()
        session.on_disconnected()
    log("Đã thoát.")
    end = time.time() + 1.0
    while _log_queue.unfinished_tasks and time.time() < end:
        time.sleep(0.02)


if __name__ == "__main__":
    main()

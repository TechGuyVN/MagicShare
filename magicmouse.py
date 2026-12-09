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

from mm.audio import platform_audio
from mm.core import RESTART_EXIT, NeedsRestart, Session
from mm.i18n import LANGS, set_lang, tr
from mm.net import Link
from mm.paths import data_dir

DEFAULTS = {"mode": "auto", "host": None, "port": 24900, "side": None, "password": "", "speed": 1.0,
            "clipboard": True, "keyboard": True, "ctrl_is_cmd": True, "lang": "en",
            "sound": False}


LOG_PATH = os.path.join(data_dir(), "magicmouse.log")
_log_file = None


STATUS_PREFIX = "@@status "  # dòng trạng thái gửi cho giao diện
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
    log(tr("ERROR in thread %s:\n%s") % (name, detail))


def load_settings():
    p = argparse.ArgumentParser(description="Share one mouse, keyboard and clipboard between Windows and macOS.")
    p.add_argument("mode", nargs="?", choices=["auto", "server", "client"],
                   help="auto (default): the first machine started serves, the second joins")
    p.add_argument("host", nargs="?", help="IP of the other machine (empty = discover on the LAN). Server mode: IP to listen on")
    p.add_argument("--side", choices=["left", "right"], help="which side of this machine the other one is on")
    p.add_argument("--port", type=int, help="TCP port (default 24900)")
    p.add_argument("--password", help="password shared by both machines")
    p.add_argument("--speed", help="pointer speed factor while this machine is controlled (number, or 'auto')")
    p.add_argument("--no-clipboard", dest="clipboard", action="store_const", const=False,
                   help="do not sync the clipboard")
    p.add_argument("--no-keyboard", dest="keyboard", action="store_const", const=False,
                   help="do not share the keyboard")
    p.add_argument("--sound", dest="sound", action="store_const", const=True,
                   help="move this machine's sound to the other machine (plays there, muted here)")
    p.add_argument("--no-ctrl-cmd", dest="ctrl_is_cmd", action="store_const", const=False,
                   help="do not swap Ctrl (Windows) <-> Command (Mac)")
    p.add_argument("--lang", choices=sorted(LANGS), help="language of messages (default en)")
    p.add_argument("--config", default=os.path.join(data_dir(), "config.json"), help="JSON config file")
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

    set_lang(cfg["lang"])
    if cfg["mode"] not in ("auto", "server", "client"):
        p.error(tr("mode must be auto, server or client"))
    if cfg["side"] not in ("left", "right"):
        cfg["side"] = "left" if sys.platform == "darwin" else "right"  # mặc định: Mac nằm bên phải Windows
    if cfg["speed"] != "auto":
        try:
            cfg["speed"] = float(cfg["speed"])
        except (TypeError, ValueError):
            p.error(tr("--speed must be a number or 'auto'"))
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
            sys.exit(tr("Missing library. Run: pip3 install pyobjc-framework-Quartz"))
    else:
        sys.exit(tr("Only Windows and macOS are supported."))

    backend = Backend(bool(cfg["ctrl_is_cmd"])) if sys.platform == "darwin" else Backend()
    session = Session(backend, cfg["side"], cfg["speed"], is_server=cfg["mode"] == "server", log=log)
    link = Link(session, cfg["mode"], cfg["host"], int(cfg["port"]), cfg["password"], log=log)
    if cfg["gui"]:
        # Trạng thái cho giao diện, không phụ thuộc ngôn ngữ của log (chỉ in ra, không ghi file log).
        link.status = lambda state: _log_queue.put(STATUS_PREFIX + state)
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
        log(tr("WARNING: no password set; anyone on the network can control this machine's mouse."))
    log(tr("MagicShare (%s) - other machine on the %s, clipboard %s, keyboard %s. Press Ctrl+C to quit.")
        % (cfg["mode"], tr(cfg["side"]),
           tr("on" if cfg["clipboard"] else "off"), tr("on" if cfg["keyboard"] else "off")))
    session.clipboard = bool(cfg["clipboard"])
    session.keyboard = bool(cfg["keyboard"])
    session.sound = bool(cfg["sound"])
    session.audio = platform_audio()
    if sys.platform == "win32":
        try:
            from mm.audio_win import unmute_after_crash
            unmute_after_crash()
        except Exception:
            pass
    if session.sound:
        log(tr("Sound: on - this machine's sound will play on the other machine while connected."))
    if session.clipboard:
        threading.Thread(target=session.clipboard_loop, args=(stop,), daemon=True, name="mm-clip").start()
    link.start()
    try:
        backend.run(session, stop)
    except KeyboardInterrupt:
        pass
    except NeedsRestart:
        if not cfg["gui"]:
            # Chạy từ Terminal: quyền thuộc về Terminal, phải mở lại Terminal mới có hiệu lực.
            log(tr("Permission granted but macOS has not applied it yet. If nothing happens, quit and reopen the app (or Terminal)."))
        stop.set()
        link.close()
        time.sleep(0.3)
        sys.exit(RESTART_EXIT)
    except (OSError, PermissionError) as e:
        log(tr("ERROR: %s") % e)
        time.sleep(0.3)  # cho luồng in kịp đưa thông báo ra màn hình
        sys.exit(1)
    finally:
        stop.set()
        link.close()
        session.on_disconnected()
    log(tr("Stopped."))
    end = time.time() + 1.0
    while _log_queue.unfinished_tasks and time.time() < end:
        time.sleep(0.02)


if __name__ == "__main__":
    main()

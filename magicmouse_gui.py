#!/usr/bin/env python3
"""Giao diện cho MagicShare: chọn thiết lập, bật/tắt tính năng, bấm Start.

Giao diện không tự đụng vào chuột/bàn phím. Nó lưu thiết lập vào config.json rồi chạy
magicmouse.py như một tiến trình con và hiển thị log của tiến trình đó.
"""
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk

from mm.core import RESTART_EXIT
from mm.i18n import LANGS, get_lang, set_lang, tr
from mm.paths import data_dir, is_frozen

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(data_dir(), "config.json")
ENGINE = os.path.join(HERE, "magicmouse.py")
IS_MAC = sys.platform == "darwin"
MAX_LOG_LINES = 500

DEFAULTS = {
    "mode": "auto",
    "host": None,
    "port": 24900,
    "side": "left" if IS_MAC else "right",
    "password": "",
    "speed": 1.0,
    "clipboard": True,
    "keyboard": True,
    "ctrl_is_cmd": True,
    "sound": False,
    "autostart": False,
    "lang": "en",
}
STATUS_PREFIX = "@@status "  # dòng trạng thái từ phần lõi (xem magicmouse.py)
# trạng thái -> (chữ hiển thị, màu chấm tròn)
STATES = {
    "stopped": ("Stopped", "#999999"),
    "error": ("Stopped with an error (see the log below)", "#d03030"),
    "running": ("Running, not connected", "#e0a000"),
    "connected": ("Connected to the other machine", "#2aa84a"),
}


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except (OSError, ValueError):
        pass
    return cfg


def local_ip():
    """IP LAN của máy này (không gửi gói tin nào đi)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return None


def engine_command():
    """Lệnh chạy phần lõi (hook + mạng) như một tiến trình con."""
    if is_frozen():
        # Bản đóng gói: gọi lại chính file chạy này ở chế độ lõi (xem app.py).
        return [sys.executable, "--engine", "--config", CONFIG, "--gui"]
    exe = sys.executable
    if os.path.basename(exe).lower() == "pythonw.exe":  # pythonw không có stdout
        alt = os.path.join(os.path.dirname(exe), "python.exe")
        if os.path.exists(alt):
            exe = alt
    return [exe, "-u", ENGINE, "--config", CONFIG, "--gui"]


class App:
    def __init__(self, root):
        self.root = root
        self.proc = None
        self.lines = queue.Queue()
        self.restart_job = None
        cfg = load_config()

        root.title("MagicShare")
        root.minsize(520, 560)
        pad = {"padx": 10, "pady": 4}
        main = ttk.Frame(root, padding=12)
        main.pack(fill="both", expand=True)
        main.columnconfigure(1, weight=1)

        self.host = tk.StringVar(value=cfg["host"] or "")
        self.side = tk.StringVar(value=cfg["side"] if cfg["side"] in ("left", "right") else DEFAULTS["side"])
        self.password = tk.StringVar(value=cfg["password"] or "")
        self.port = tk.StringVar(value=str(cfg["port"]))
        self.speed = tk.StringVar(value=str(cfg["speed"]))
        self.keyboard = tk.BooleanVar(value=bool(cfg["keyboard"]))
        self.clipboard = tk.BooleanVar(value=bool(cfg["clipboard"]))
        self.sound = tk.BooleanVar(value=bool(cfg.get("sound")))
        self.ctrl_is_cmd = tk.BooleanVar(value=bool(cfg["ctrl_is_cmd"]))
        self.autostart = tk.BooleanVar(value=bool(cfg["autostart"]))
        self.show_pw = tk.BooleanVar(value=False)
        self.lang = tk.StringVar(value=cfg["lang"] if cfg["lang"] in LANGS else DEFAULTS["lang"])
        set_lang(self.lang.get())

        self.texts = []  # (widget, chuỗi tiếng Anh, tham số) để dịch lại khi đổi ngôn ngữ
        L = self.label

        r = 0
        top = ttk.Frame(main)
        top.grid(row=r, column=0, columnspan=2, sticky="ew", **pad)
        L(ttk.Label(top, font=("", 11, "bold")), "This machine: %s  -  IP %s",
          "macOS" if IS_MAC else "Windows", local_ip() or "unknown").pack(side="left")
        self.lang_menu = tk.Menu(root, tearoff=0)
        for code, name in LANGS.items():
            self.lang_menu.add_radiobutton(label=name, value=code, variable=self.lang,
                                           command=self.language_changed)
        self.lang_button = ttk.Menubutton(top, menu=self.lang_menu)
        self.lang_button.pack(side="right")

        r += 1
        L(ttk.Label(main), "Other machine IP").grid(row=r, column=0, sticky="w", **pad)
        f = ttk.Frame(main)
        f.grid(row=r, column=1, sticky="ew", **pad)
        self.host_entry = ttk.Entry(f, textvariable=self.host, width=18)
        self.host_entry.pack(side="left")
        L(ttk.Label(f), "  optional; leave empty to discover").pack(side="left")

        r += 1
        L(ttk.Label(main), "Other machine is on the").grid(row=r, column=0, sticky="w", **pad)
        f = ttk.Frame(main)
        f.grid(row=r, column=1, sticky="w", **pad)
        L(ttk.Radiobutton(f, variable=self.side, value="left"), "Left").pack(side="left")
        L(ttk.Radiobutton(f, variable=self.side, value="right"), "Right").pack(side="left", padx=12)

        r += 1
        L(ttk.Label(main), "Shared password").grid(row=r, column=0, sticky="w", **pad)
        f = ttk.Frame(main)
        f.grid(row=r, column=1, sticky="ew", **pad)
        self.pw_entry = ttk.Entry(f, textvariable=self.password, show="*", width=24)
        self.pw_entry.pack(side="left")
        L(ttk.Checkbutton(f, variable=self.show_pw, command=self.sync_widgets), "Show").pack(side="left", padx=8)

        r += 1
        L(ttk.Label(main), "Port / Speed").grid(row=r, column=0, sticky="w", **pad)
        f = ttk.Frame(main)
        f.grid(row=r, column=1, sticky="w", **pad)
        self.port_entry = ttk.Entry(f, textvariable=self.port, width=8)
        self.port_entry.pack(side="left")
        L(ttk.Label(f), "   pointer speed").pack(side="left")
        self.speed_entry = ttk.Entry(f, textvariable=self.speed, width=6)
        self.speed_entry.pack(side="left", padx=6)
        L(ttk.Label(f), "(number, or auto)").pack(side="left")

        r += 1
        L(ttk.Label(main), "Features").grid(row=r, column=0, sticky="nw", **pad)
        f = ttk.Frame(main)
        f.grid(row=r, column=1, sticky="w", **pad)
        mouse = L(ttk.Checkbutton(f), "Mouse (always on)")
        mouse.state(["selected", "disabled", "!alternate"])
        mouse.pack(anchor="w")
        L(ttk.Checkbutton(f, variable=self.keyboard, command=self.feature_changed),
          "Keyboard - keys go to the machine that has the mouse").pack(anchor="w")
        L(ttk.Checkbutton(f, variable=self.clipboard, command=self.feature_changed),
          "Clipboard - copy on one machine, paste on the other").pack(anchor="w")
        L(ttk.Checkbutton(f, variable=self.sound, command=self.feature_changed),
          "Sound - play this machine's sound on the other machine").pack(anchor="w")
        if IS_MAC:
            L(ttk.Checkbutton(f, variable=self.ctrl_is_cmd, command=self.feature_changed),
              "Windows Ctrl = Mac Command").pack(anchor="w")
        L(ttk.Checkbutton(f, variable=self.autostart, command=self.save_config),
          "Start automatically when the app opens").pack(anchor="w", pady=(6, 0))

        r += 1
        f = ttk.Frame(main)
        f.grid(row=r, column=0, columnspan=2, sticky="ew", padx=10, pady=10)
        self.button = ttk.Button(f, command=self.toggle, width=14)
        self.button.pack(side="left")
        self.dot = tk.Canvas(f, width=16, height=16, highlightthickness=0)
        self.dot.pack(side="left", padx=(14, 4))
        self.dot_id = self.dot.create_oval(2, 2, 14, 14, fill="#999999", outline="")
        self.status = ttk.Label(f)
        self.status.pack(side="left")
        self.state = "stopped"

        r += 1
        main.rowconfigure(r, weight=1)
        f = ttk.Frame(main)
        f.grid(row=r, column=0, columnspan=2, sticky="nsew", padx=10, pady=(0, 4))
        f.rowconfigure(0, weight=1)
        f.columnconfigure(0, weight=1)
        self.log = tk.Text(f, height=10, wrap="word", state="disabled", font=("Menlo" if IS_MAC else "Consolas", 10))
        self.log.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(f, command=self.log.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=sb.set)
        self.retranslate()

        self.setting_widgets = [self.host_entry, self.pw_entry, self.port_entry, self.speed_entry]
        self.sync_widgets()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.pump)
        if self.autostart.get():
            root.after(300, self.start)

    # ------------------------------------------------------------ ngôn ngữ
    def label(self, widget, text, *args):
        """Gắn chữ (tiếng Anh, sẽ được dịch) cho widget và nhớ lại để dịch khi đổi ngôn ngữ."""
        self.texts.append((widget, text, args))
        return widget

    def retranslate(self):
        for widget, text, args in self.texts:
            widget.configure(text=tr(text) % args if args else tr(text))
        self.lang_button.configure(text="%s: %s" % (tr("Language"), LANGS[get_lang()]))
        self.button.configure(text=tr("Stop") if self.proc is not None else tr("Start"))
        self.set_state(self.state)

    def language_changed(self):
        set_lang(self.lang.get())
        self.retranslate()
        self.save_config()
        if self.proc is not None:  # để log của phần lõi cũng đổi ngôn ngữ
            self.append(tr("--- Language changed, restarting ..."))
            self.stop(restart=True)

    # ------------------------------------------------------------ thiết lập
    def collect(self):
        """Đọc và kiểm tra thiết lập. Trả về (cfg, None) hoặc (None, thông báo lỗi)."""
        try:
            port = int(self.port.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            return None, tr("Port must be a number from 1 to 65535.")
        speed = self.speed.get().strip().lower() or "1.0"
        if speed != "auto":
            try:
                speed = float(speed)
                if speed <= 0:
                    raise ValueError
            except ValueError:
                return None, tr("Speed must be a positive number or 'auto'.")
        return {
            "mode": "auto",  # máy mở trước làm server, máy mở sau làm client
            "host": self.host.get().strip() or None,
            "port": port,
            "side": self.side.get(),
            "password": self.password.get(),
            "speed": speed,
            "clipboard": bool(self.clipboard.get()),
            "keyboard": bool(self.keyboard.get()),
            "sound": bool(self.sound.get()),
            "ctrl_is_cmd": bool(self.ctrl_is_cmd.get()),
            "autostart": bool(self.autostart.get()),
            "lang": self.lang.get(),
        }, None

    def save_config(self):
        cfg, err = self.collect()
        if err:
            return None, err
        try:
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
        except OSError as e:
            return None, tr("Could not save config.json: %s") % e
        return cfg, None

    def sync_widgets(self):
        running = self.proc is not None
        self.pw_entry.configure(show="" if self.show_pw.get() else "*")
        for w in self.setting_widgets:
            w.state(["disabled"] if running else ["!disabled"])

    def feature_changed(self):
        """Bật/tắt tính năng khi đang chạy: khởi động lại phần lõi để áp dụng."""
        self.save_config()
        if self.proc is not None:
            self.append(tr("--- Features changed, restarting ..."))
            self.stop(restart=True)

    # --------------------------------------------------------- chạy / dừng
    def toggle(self):
        if self.proc is None:
            self.start()
        else:
            self.stop()

    def start(self):
        if self.proc is not None:
            return
        cfg, err = self.save_config()
        if err:
            self.append(tr("ERROR: ") + err)
            return
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        try:
            self.proc = subprocess.Popen(
                engine_command(), cwd=data_dir(), env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
        except OSError as e:
            self.proc = None
            self.append(tr("ERROR: could not start the engine: %s") % e)
            return
        threading.Thread(target=self.read_output, args=(self.proc,), daemon=True).start()
        self.button.configure(text=tr("Stop"))
        self.set_state("running")
        self.sync_widgets()

    def read_output(self, proc):
        for raw in proc.stdout:
            self.lines.put((proc, raw.decode("utf-8", "replace").rstrip("\r\n")))
        proc.wait()
        self.lines.put((proc, None))

    def stop(self, restart=False):
        proc = self.proc
        if proc is None:
            return
        self.restart_pending = restart
        self.button.state(["disabled"])
        try:
            proc.stdin.close()  # báo phần lõi thoát êm (nhả chuột, nhả phím)
        except OSError:
            pass

        def force():
            if proc.poll() is None:
                proc.kill()
        self.root.after(2500, force)

    def on_exit(self, proc):
        if proc is not self.proc:
            return
        code = proc.returncode
        self.proc = None
        if code == RESTART_EXIT:  # phần lõi xin chạy lại (vd. vừa được cấp quyền trên macOS)
            self.root.after(200, self.start)
            return
        self.button.state(["!disabled"])
        self.button.configure(text=tr("Start"))
        self.set_state("error" if code else "stopped")
        self.sync_widgets()
        if getattr(self, "restart_pending", False):
            self.restart_pending = False
            self.root.after(200, self.start)

    # ------------------------------------------------------------- hiển thị
    def set_state(self, state):
        self.state = state
        text, color = STATES[state]
        self.status.configure(text=tr(text))
        self.dot.itemconfigure(self.dot_id, fill=color)

    def append(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        extra = int(self.log.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if extra > 0:
            self.log.delete("1.0", "%d.0" % (extra + 1))
        self.log.see("end")
        self.log.configure(state="disabled")

    def pump(self):
        """Đưa log của phần lõi lên giao diện và cập nhật trạng thái theo log."""
        try:
            while True:
                proc, line = self.lines.get_nowait()
                if line is None:
                    self.on_exit(proc)
                    continue
                if line.startswith(STATUS_PREFIX):
                    if proc is self.proc:
                        state = line[len(STATUS_PREFIX):].strip()
                        self.set_state("connected" if state == "connected" else "running")
                    continue
                self.append(line)
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    def on_close(self):
        proc = self.proc
        self.save_config()
        if proc is not None:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style().theme_use("aqua" if IS_MAC else "vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()

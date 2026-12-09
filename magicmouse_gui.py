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

import customtkinter as ctk

from mm import tray
from mm.core import RESTART_EXIT
from mm.i18n import LANGS, N_, set_lang, tr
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
    "stopped": (N_("Stopped"), "#8e8e93"),
    "error": (N_("Stopped with an error (see the log below)"), "#e5484d"),
    "running": (N_("Running, not connected"), "#f5a524"),
    "connected": (N_("Connected to the other machine"), "#30a46c"),
}

# Màu (sáng, tối) theo chế độ giao diện của hệ thống.
CARD = ("#ffffff", "#232327")
WINDOW = ("#f2f2f7", "#161618")
MUTED = ("#6e6e73", "#98989f")
GREEN, GREEN_HOVER = "#30a46c", "#278a5b"
RED, RED_HOVER = "#e5484d", "#c93a3f"
MONO = "Menlo" if IS_MAC else "Consolas"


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
        self.calls = queue.Queue()  # việc từ biểu tượng khay/thanh menu, chạy trong luồng giao diện
        self.tray = None
        self.restart_pending = False
        self.state = "stopped"
        cfg = load_config()

        self.side = cfg["side"] if cfg["side"] in ("left", "right") else DEFAULTS["side"]
        self.keyboard = tk.BooleanVar(value=bool(cfg["keyboard"]))
        self.clipboard = tk.BooleanVar(value=bool(cfg["clipboard"]))
        self.sound = tk.BooleanVar(value=bool(cfg.get("sound")))
        self.ctrl_is_cmd = tk.BooleanVar(value=bool(cfg["ctrl_is_cmd"]))
        self.autostart = tk.BooleanVar(value=bool(cfg["autostart"]))
        self.show_pw = False
        self.lang = cfg["lang"] if cfg["lang"] in LANGS else DEFAULTS["lang"]
        set_lang(self.lang)
        self.texts = []  # (widget, thuộc tính, chuỗi tiếng Anh, tham số) để dịch lại khi đổi ngôn ngữ

        root.title("MagicShare")
        root.geometry("1000x660")
        root.minsize(900, 520)
        root.configure(fg_color=WINDOW)
        root.grid_columnconfigure(0, weight=0, minsize=470)
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(1, weight=1)

        self.header = self._build_header(root)
        left = ctk.CTkScrollableFrame(root, fg_color="transparent", width=450)
        left.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(0, 16))
        self.left = left
        self._build_connection(left, cfg)
        self._build_features(left)
        right = ctk.CTkFrame(root, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(8, 16), pady=(0, 16))
        self._build_status(right)
        self._build_log(right)

        self.retranslate()
        self.setting_widgets = [self.host_entry, self.pw_entry, self.port_entry, self.speed_entry]
        self.sync_widgets()
        self._setup_scrolling()
        self.fit_window()
        # Biểu tượng trên thanh menu (Mac) / khay hệ thống (Windows): đóng hoặc thu nhỏ cửa sổ thì
        # app vẫn chạy ở đó; nhấn vào biểu tượng để mở lại.
        self.tray = tray.create(self.calls.put, self.show_window, self.quit_app)
        self.set_state(self.state)
        root.protocol("WM_DELETE_WINDOW", self.hide_window if self.tray else self.quit_app)
        root.bind("<Unmap>", self._on_unmap, add=True)
        if IS_MAC:
            root.createcommand("::tk::mac::ReopenApplication", self.show_window)  # nhấn biểu tượng trên Dock
            root.createcommand("::tk::mac::Quit", self.quit_app)  # Cmd+Q
        root.after(100, self.pump)
        if self.autostart.get():
            root.after(300, self.start)

    # ------------------------------------------------------------ dựng giao diện
    def label(self, widget, text, *args, attr="text"):
        """Gắn chữ (tiếng Anh, sẽ được dịch) cho widget và nhớ lại để dịch khi đổi ngôn ngữ."""
        self.texts.append((widget, attr, text, args))
        return widget

    def _card(self, parent, title=None):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14)
        card.pack(fill="x", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        if title:
            self.label(ctk.CTkLabel(card, font=ctk.CTkFont(size=15, weight="bold"), anchor="w"), title) \
                .grid(row=0, column=0, columnspan=2, sticky="w", padx=18, pady=(12, 2))
        return card

    def _field(self, card, row, title):
        self.label(ctk.CTkLabel(card, text_color=MUTED, font=ctk.CTkFont(size=12), anchor="w"), title) \
            .grid(row=row, column=0, columnspan=2, sticky="w", padx=18, pady=(6, 2))

    def fit_window(self):
        """Cao vừa đủ để thấy hết cột thiết lập (khỏi phải cuộn), nhưng không quá màn hình."""
        root = self.root
        root.update()
        scale = ctk.ScalingTracker.get_window_scaling(root) or 1.0
        canvas = self.left._parent_canvas
        # phần nội dung còn bị che = cao nội dung - cao vùng hiển thị (đơn vị pixel thật)
        need = root.winfo_height() + self.left.winfo_reqheight() - canvas.winfo_height() + 4
        room = root.winfo_screenheight() - (100 if IS_MAC else 90)  # chừa thanh menu/Dock/taskbar
        height = max(520, int(min(need, room) / scale))
        root.geometry("%dx%d" % (int(root.winfo_width() / scale), height))

    def _setup_scrolling(self):
        """Cuộn cột thiết lập bằng con lăn chuột và trackpad.

        Tk 9 gửi cuộn trackpad bằng sự kiện <TouchpadScroll> (CustomTkinter không bắt), còn con lăn
        trên macOS có delta lớn khiến CustomTkinter cuộn một phát tới cuối, nên tự xử lý cả hai."""
        canvas = self.left._parent_canvas
        canvas.configure(yscrollincrement=1)  # cuộn theo từng pixel
        root = self.root
        root.unbind_all("<MouseWheel>")  # bỏ xử lý mặc định của CustomTkinter
        area = str(self.left._parent_frame)

        def over_settings(event):
            w = root.winfo_containing(event.x_root, event.y_root)
            return w is not None and (str(w) == area or str(w).startswith(area + "."))

        def scroll(pixels):
            if canvas.yview() != (0.0, 1.0) and pixels:
                canvas.yview_scroll(int(pixels), "units")

        def on_wheel(event):
            if over_settings(event):
                d = event.delta
                steps = d / 120.0 if abs(d) >= 120 else d  # Tk 9: 120 mỗi nấc; Tk 8.6 trên Mac: 1
                scroll(-steps * 40)

        def on_touchpad(event):
            if over_settings(event):
                try:
                    _, dy = root.tk.call("tk::PreciseScrollDeltas", event.delta)
                except tk.TclError:
                    return
                scroll(-float(dy))

        root.bind_all("<MouseWheel>", on_wheel, add=True)
        root.bind_all("<Button-4>", lambda e: over_settings(e) and scroll(-40), add=True)  # Linux
        root.bind_all("<Button-5>", lambda e: over_settings(e) and scroll(40), add=True)
        try:
            root.bind_all("<TouchpadScroll>", on_touchpad, add=True)
        except tk.TclError:
            pass  # Tk 8.6 không có sự kiện này

        bar = self.left._scrollbar

        def update_bar(_=None):
            # Đủ chỗ thì ẩn thanh cuộn; thiếu chỗ thì hiện lại.
            if canvas.yview() == (0.0, 1.0):
                bar.grid_remove()
            else:
                bar.grid()
        canvas.bind("<Configure>", lambda e: root.after_idle(update_bar), add=True)
        self.left.bind("<Configure>", lambda e: root.after_idle(update_bar), add=True)

    # ------------------------------------------------------------ khay / thanh menu
    def hide_window(self):
        self.save_config()
        self.root.withdraw()

    def show_window(self):
        root = self.root
        root.deiconify()
        root.lift()
        if not IS_MAC:  # Windows không cho tự đưa cửa sổ lên trên nếu không mượn "topmost"
            root.attributes("-topmost", True)
            root.after(200, lambda: root.attributes("-topmost", False))
        root.focus_force()
        if self.tray:
            self.tray.activate()

    def _on_unmap(self, event):
        # Thu nhỏ cửa sổ: ẩn hẳn xuống khay / thanh menu (không chiếm chỗ trên thanh tác vụ).
        if event.widget is self.root and self.tray and self.root.state() == "iconic":
            self.root.after(50, self.root.withdraw)

    def _build_header(self, root):
        f = ctk.CTkFrame(root, fg_color="transparent")
        f.grid(row=0, column=0, columnspan=2, sticky="ew", padx=20, pady=(16, 12))
        f.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(f, text="MagicShare", font=ctk.CTkFont(size=24, weight="bold")).grid(row=0, column=0, sticky="w")
        self.label(ctk.CTkLabel(f, text_color=MUTED, font=ctk.CTkFont(size=13)), N_("This machine: %s  -  IP %s"),
                   "macOS" if IS_MAC else "Windows", local_ip() or "unknown") \
            .grid(row=0, column=1, sticky="w", padx=(14, 0), pady=(6, 0))
        self.lang_menu = ctk.CTkOptionMenu(f, values=list(LANGS.values()), width=150,
                                           command=self.language_changed, dynamic_resizing=False)
        self.lang_menu.set(LANGS[self.lang])
        self.lang_menu.grid(row=0, column=2, sticky="e")
        return f

    def _build_connection(self, parent, cfg):
        card = self._card(parent, N_("Connection"))
        self._field(card, 1, N_("Other machine is on the"))
        self.side_button = ctk.CTkSegmentedButton(card, command=self.side_changed, height=32)
        self.side_button.grid(row=2, column=0, columnspan=2, sticky="ew", padx=18)

        self._field(card, 3, N_("Shared password"))
        self.pw_entry = ctk.CTkEntry(card, show="•", height=32)
        self.pw_entry.grid(row=4, column=0, sticky="ew", padx=(18, 8))
        if cfg["password"]:
            self.pw_entry.insert(0, cfg["password"])
        self.show_button = self.label(ctk.CTkButton(card, width=70, height=32, fg_color="transparent", border_width=1,
                                                    text_color=("gray20", "gray85"), command=self.toggle_password),
                                      N_("Show"))
        self.show_button.grid(row=4, column=1, sticky="e", padx=(0, 18))

        self._field(card, 5, N_("Other machine IP"))
        self.host_entry = self.label(ctk.CTkEntry(card, height=32), N_("Auto-discover on the network"),
                                     attr="placeholder_text")
        self.host_entry.grid(row=6, column=0, columnspan=2, sticky="ew", padx=18)
        if cfg["host"]:
            self.host_entry.insert(0, cfg["host"])

        self._field(card, 7, N_("Advanced"))
        f = ctk.CTkFrame(card, fg_color="transparent")
        f.grid(row=8, column=0, columnspan=2, sticky="ew", padx=18, pady=(0, 14))
        self.label(ctk.CTkLabel(f), N_("Port")).pack(side="left")
        self.port_entry = ctk.CTkEntry(f, width=80, height=30)
        self.port_entry.insert(0, str(cfg["port"]))
        self.port_entry.pack(side="left", padx=(8, 18))
        self.label(ctk.CTkLabel(f), N_("Pointer speed")).pack(side="left")
        self.speed_entry = ctk.CTkEntry(f, width=70, height=30)
        self.speed_entry.insert(0, str(cfg["speed"]))
        self.speed_entry.pack(side="left", padx=8)
        self.label(ctk.CTkLabel(f, text_color=MUTED, font=ctk.CTkFont(size=12)), N_("(number, or auto)")).pack(side="left")

    def _switch_row(self, card, row, title, desc, variable=None, command=None, always_on=False):
        f = ctk.CTkFrame(card, fg_color="transparent")
        f.grid(row=row, column=0, columnspan=2, sticky="ew", padx=18, pady=4)
        f.grid_columnconfigure(0, weight=1)
        self.label(ctk.CTkLabel(f, font=ctk.CTkFont(size=14, weight="bold"), anchor="w", justify="left",
                                wraplength=340), title) \
            .grid(row=0, column=0, sticky="w")
        if desc:
            self.label(ctk.CTkLabel(f, text_color=MUTED, font=ctk.CTkFont(size=12), anchor="w",
                                    justify="left", wraplength=340), desc).grid(row=1, column=0, sticky="w")
        sw = ctk.CTkSwitch(f, text="", width=46, variable=variable, command=command,
                           progress_color=GREEN, onvalue=True, offvalue=False)
        sw.grid(row=0, column=1, rowspan=2, sticky="e")
        if always_on:
            sw.select()
            sw.configure(state="disabled")
        return sw

    def _build_features(self, parent):
        card = self._card(parent, N_("Features"))
        r = 1
        self._switch_row(card, r, N_("Mouse"), N_("Always on: push the pointer past the screen edge to cross over"),
                         always_on=True)
        r += 1
        self._switch_row(card, r, N_("Keyboard"), N_("Keys go to the machine that has the mouse"),
                         self.keyboard, self.feature_changed)
        r += 1
        self._switch_row(card, r, N_("Clipboard"), N_("Text, images and files: copy on one machine, paste on the other"),
                         self.clipboard, self.feature_changed)
        r += 1
        self._switch_row(card, r, N_("Sound"), N_("Play this machine's sound on the other machine"),
                         self.sound, self.feature_changed)
        if IS_MAC:
            r += 1
            self._switch_row(card, r, N_("Windows Ctrl = Mac Command"),
                             N_("So Ctrl+C and Ctrl+V work the same on both machines"),
                             self.ctrl_is_cmd, self.feature_changed)
        r += 1
        ctk.CTkFrame(card, height=1, fg_color=("gray85", "gray25")).grid(row=r, column=0, columnspan=2,
                                                                         sticky="ew", padx=18, pady=4)
        r += 1
        self._switch_row(card, r, N_("Start automatically when the app opens"), None, self.autostart, self.save_config)
        ctk.CTkFrame(card, height=8, fg_color="transparent").grid(row=r + 1, column=0)

    def _build_status(self, parent):
        card = self._card(parent)
        f = ctk.CTkFrame(card, fg_color="transparent")
        f.grid(row=0, column=0, sticky="ew", padx=18, pady=(18, 12))
        self.dot = ctk.CTkLabel(f, text="●", font=ctk.CTkFont(size=22), width=24)
        self.dot.pack(side="left")
        self.status = ctk.CTkLabel(f, font=ctk.CTkFont(size=16, weight="bold"), anchor="w",
                                   justify="left", wraplength=380)
        self.status.pack(side="left", padx=(6, 0))
        self.button = ctk.CTkButton(card, height=46, corner_radius=12, font=ctk.CTkFont(size=16, weight="bold"),
                                    command=self.toggle)
        self.button.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 18))

    def _build_log(self, parent):
        card = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14)
        card.pack(fill="both", expand=True)
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)
        self.label(ctk.CTkLabel(card, font=ctk.CTkFont(size=15, weight="bold"), anchor="w"), N_("Log")) \
            .grid(row=0, column=0, sticky="w", padx=18, pady=(12, 6))
        self.label(ctk.CTkButton(card, width=70, height=28, fg_color="transparent", border_width=1,
                                 text_color=("gray20", "gray85"), command=self.clear_log), N_("Clear")) \
            .grid(row=0, column=1, sticky="e", padx=18, pady=(12, 6))
        self.log = ctk.CTkTextbox(card, wrap="word", font=ctk.CTkFont(family=MONO, size=12),
                                  fg_color=("#f7f7f9", "#1b1b1e"), corner_radius=10)
        self.log.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=12, pady=(0, 12))
        self.log.configure(state="disabled")

    # ------------------------------------------------------------ ngôn ngữ
    def retranslate(self):
        for widget, attr, text, args in self.texts:
            widget.configure(**{attr: tr(text) % args if args else tr(text)})
        self.side_button.configure(values=[tr("Left"), tr("Right")])
        self.side_button.set(tr("Left") if self.side == "left" else tr("Right"))
        self.show_button.configure(text=tr("Hide") if self.show_pw else tr("Show"))
        self.set_button()
        self.set_state(self.state)
        if self.tray:
            self.tray.retranslate()

    def language_changed(self, name):
        code = next((c for c, n in LANGS.items() if n == name), "en")
        if code == self.lang:
            return
        self.lang = code
        set_lang(code)
        self.retranslate()
        self.save_config()
        if self.proc is not None:  # để log của phần lõi cũng đổi ngôn ngữ
            self.append(tr("--- Language changed, restarting ..."))
            self.stop(restart=True)

    # ------------------------------------------------------------ thiết lập
    def side_changed(self, value):
        self.side = "left" if value == tr("Left") else "right"
        self.feature_changed()

    def toggle_password(self):
        self.show_pw = not self.show_pw
        self.show_button.configure(text=tr("Hide") if self.show_pw else tr("Show"))
        self.sync_widgets()

    def collect(self):
        """Đọc và kiểm tra thiết lập. Trả về (cfg, None) hoặc (None, thông báo lỗi)."""
        try:
            port = int(self.port_entry.get().strip())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            return None, tr("Port must be a number from 1 to 65535.")
        speed = self.speed_entry.get().strip().lower() or "1.0"
        if speed != "auto":
            try:
                speed = float(speed)
                if speed <= 0:
                    raise ValueError
            except ValueError:
                return None, tr("Speed must be a positive number or 'auto'.")
        return {
            "mode": "auto",  # máy mở trước làm server, máy mở sau làm client
            "host": self.host_entry.get().strip() or None,
            "port": port,
            "side": self.side,
            "password": self.pw_entry.get(),
            "speed": speed,
            "clipboard": bool(self.clipboard.get()),
            "keyboard": bool(self.keyboard.get()),
            "sound": bool(self.sound.get()),
            "ctrl_is_cmd": bool(self.ctrl_is_cmd.get()),
            "autostart": bool(self.autostart.get()),
            "lang": self.lang,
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
        self.pw_entry.configure(show="" if self.show_pw else "•")
        for w in self.setting_widgets:
            w.configure(state="disabled" if running else "normal",
                        text_color=MUTED if running else ("gray10", "gray90"))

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

    def set_button(self, busy=False):
        running = self.proc is not None
        self.button.configure(text=tr("Stop") if running else tr("Start"),
                              fg_color=RED if running else GREEN,
                              hover_color=RED_HOVER if running else GREEN_HOVER,
                              state="disabled" if busy else "normal")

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
        self.set_button()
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
        self.set_button(busy=True)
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
        self.set_button()
        self.set_state("error" if code else "stopped")
        self.sync_widgets()
        if self.restart_pending:
            self.restart_pending = False
            self.root.after(200, self.start)

    # ------------------------------------------------------------- hiển thị
    def set_state(self, state):
        self.state = state
        text, color = STATES[state]
        self.status.configure(text=tr(text))
        self.dot.configure(text_color=color)
        if self.tray:
            self.tray.set_status(tr(text), state == "connected")

    def append(self, line):
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        extra = int(self.log.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if extra > 0:
            self.log.delete("1.0", "%d.0" % (extra + 1))
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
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
        while True:
            try:
                fn = self.calls.get_nowait()
            except queue.Empty:
                break
            fn()
        self.root.after(100, self.pump)

    def quit_app(self):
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
        if self.tray:
            self.tray.close()
            self.tray = None
        self.root.destroy()


def main():
    ctk.set_appearance_mode("system")  # sáng/tối theo hệ điều hành
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()

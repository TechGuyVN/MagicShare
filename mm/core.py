"""State machine dùng chung cho mọi hệ điều hành.

Mỗi máy ở một trong 3 trạng thái:
  LOCAL       chuột đang ở màn hình máy này, do máy này điều khiển.
  REMOTE      chuột vật lý của máy này đang điều khiển máy kia (con trỏ ở đây bị giữ lại).
  CONTROLLED  con trỏ của máy này đang được máy kia điều khiển.

Toạ độ tuyệt đối không bao giờ được gửi qua mạng. Khi qua cạnh chỉ gửi *tỉ lệ*
theo chiều dọc (0..1), sau đó gửi độ dịch chuyển (dx, dy); máy nhận tự quy đổi
ra pixel theo độ phân giải của chính nó.
"""
import threading
import time

from .i18n import tr
from .keys import NAMES

LOCAL, REMOTE, CONTROLLED = "local", "remote", "controlled"
MAX_CLIP = 1000000  # số ký tự tối đa của clipboard được đồng bộ
CLAIM_DISTANCE = 25  # chuột máy này phải đi chừng này pixel mới giành lại bàn phím
RESTART_EXIT = 75  # mã thoát: phần lõi cần chạy lại (vd. vừa được cấp quyền trên macOS)
INSET = 4  # số pixel cách cạnh khi con trỏ vừa "nhảy" sang, tránh nhảy ngược lại ngay


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class NeedsRestart(Exception):
    """Phần lõi phải khởi động lại tiến trình mới áp dụng được thay đổi (xem RESTART_EXIT)."""


class Session:
    def __init__(self, backend, side, speed=1.0, is_server=False, log=print):
        assert side in ("left", "right")
        self.backend = backend
        self.side = side  # máy kia nằm bên nào của máy này
        self.speed_cfg = speed
        self.speed = 1.0 if speed == "auto" else float(speed)
        self.is_server = is_server
        self.log = log
        self.state = LOCAL
        self.connected = False
        self._send_fn = None
        self._lock = threading.Lock()
        self._vx = self._vy = 0.0  # vị trí con trỏ ảo khi CONTROLLED
        self._held = set()  # các nút đang được máy kia giữ trên máy này
        self.keyboard = True
        self.peer_keyboard = True  # máy kia có hỗ trợ bàn phím không (biết sau khi bắt tay)
        # Bàn phím đi theo chuột: True = máy này đang "active" (có con trỏ), phím gõ ăn ở đây.
        self._focus_me = True
        self._fwd = set()  # phím đang nhấn mà lần nhấn đã được chuyển sang máy kia
        self._kheld = set()  # phím máy kia đang giữ trên máy này
        self._claim_acc = 0.0
        self._claim_t = 0.0
        self.clipboard = True
        self.peer_clipboard = True  # máy kia có hỗ trợ clipboard không (biết sau khi bắt tay)
        self._clip = None  # nội dung clipboard gần nhất đã gửi/nhận (để không gửi vòng lại)

    # ------------------------------------------------------------ kết nối
    def on_connected(self, send_fn, peer_w, peer_h):
        l, t, r, b = self.backend.bounds()
        if self.speed_cfg == "auto" and peer_h:
            self.speed = (b - t) / float(peer_h)
        with self._lock:
            self._send_fn = send_fn
            self.connected = True
        if self.clipboard and not self.peer_clipboard:
            self.log(tr("WARNING: the other machine runs an old version or has the clipboard off -> clipboard NOT synced. Update the other machine and restart."))
        elif self.clipboard:
            self.log(tr("Shared clipboard: on for both machines."))
        if self.keyboard and not self.peer_keyboard:
            self.log(tr("WARNING: the other machine runs an old version or has the keyboard off -> keyboard NOT shared. Update the other machine and restart."))
        elif self.keyboard:
            self.log(tr("Shared keyboard: on for both machines (keys go to the machine that has the mouse)."))
        self.log(tr("Screen here %dx%d, other machine %dx%d, speed x%.2f")
                 % (r - l, b - t, peer_w, peer_h, self.speed))

    def on_disconnected(self):
        actions = []
        with self._lock:
            self.connected = False
            self._send_fn = None
            if self.state == REMOTE:
                actions.append(lambda: self.backend.ungrab(None))
            for btn in sorted(self._held):
                actions.append(lambda b=btn: self.backend.button(b, False))
            self._held.clear()
            for key in sorted(self._kheld):
                actions.append(lambda k=key: self.backend.key(k, False))
            self._kheld.clear()
            self._fwd.clear()
            self._focus_me = True
            self.state = LOCAL
        for a in actions:
            a()

    def _send(self, msg):
        fn = self._send_fn
        if fn:
            fn(msg)

    # ------------------------------------------------------------ clipboard
    def clipboard_loop(self, stop):
        """Theo dõi clipboard máy này; có nội dung chữ mới thì gửi sang máy kia."""
        be = self.backend
        try:
            seq = be.clipboard_seq()
        except Exception as e:
            self.log(tr("Cannot watch the clipboard: %r") % (e,))
            return
        pending = None
        while not stop.wait(0.4):
            try:
                n = be.clipboard_seq()
                if n != seq:
                    text = be.get_clipboard()  # nếu clipboard đang bận sẽ báo lỗi và thử lại vòng sau
                    seq = n
                    if text and text != self._clip:
                        if len(text) > MAX_CLIP:
                            self.log(tr("Clipboard too large (%d characters), not synced.") % len(text))
                        else:
                            pending = text
                if pending is not None and self.connected:
                    text, pending = pending, None
                    if not self.peer_clipboard:
                        self.log(tr("Clipboard not sent: the other machine does not support it (old version or turned off)."))
                        continue
                    self._clip = text
                    self._send({"t": "clip", "text": text})
                    self.log(tr("Sent clipboard to the other machine (%d characters)") % len(text))
            except Exception as e:
                self.log(tr("Clipboard error: %r") % (e,))

    # ---------------------------------------- sự kiện từ chuột vật lý (hook)
    # Trả về True nghĩa là "nuốt" sự kiện, không cho hệ điều hành xử lý.
    def on_local_move(self, x, y, dx, dy):
        st = self.state
        if st == REMOTE:
            if dx or dy:
                self._send({"t": "m", "x": dx, "y": dy})
            return True
        if st != LOCAL or not self.connected:
            return False
        self._claim(abs(dx) + abs(dy))
        l, t, r, b = self.backend.bounds()
        if self.side == "right":
            hit = x >= r - 1 and dx > 0
        else:
            hit = x <= l and dx < 0
        if not hit or self.backend.any_button_down():
            return False  # đang kéo-thả thì không chuyển màn hình
        with self._lock:
            if self.state != LOCAL or not self.connected:
                return False
            self.state = REMOTE
            self._focus_me = False
        ratio = _clamp((y - t) / max(1.0, b - t - 1.0), 0.0, 1.0)
        self.backend.grab()
        self._send({"t": "enter", "r": ratio})
        self.log(tr("-> mouse moved to the other machine"))
        return True

    def on_local_button(self, name, down):
        if self.state == REMOTE:
            self._send({"t": "b", "n": name, "d": bool(down)})
            return True
        if down and self.state == LOCAL:
            self._claim(CLAIM_DISTANCE)
        return False

    def on_local_scroll(self, dx, dy):
        if self.state == REMOTE:
            self._send({"t": "s", "x": dx, "y": dy})
            return True
        if self.state == LOCAL:
            self._claim(CLAIM_DISTANCE)
        return False

    def _claim(self, amount):
        """Chuột thật của máy này được dùng trong khi bàn phím đang ăn ở máy kia -> giành lại."""
        if self._focus_me or not self.connected:
            return
        now = time.monotonic()
        if now - self._claim_t > 0.4:
            self._claim_acc = 0.0  # rung nhẹ, chạm nhầm trackpad thì không tính
        self._claim_t = now
        self._claim_acc += amount
        if self._claim_acc < CLAIM_DISTANCE:
            return
        self._claim_acc = 0.0
        with self._lock:
            if self.state != LOCAL or self._focus_me:
                return
            self._focus_me = True
        self._send({"t": "focus"})
        self.log(tr("Keyboard: this machine"))

    # ------------------------------------------- sự kiện từ bàn phím vật lý
    def _keys_to_peer(self):
        return self.keyboard and self.peer_keyboard and self.connected and not self._focus_me

    def on_local_key(self, name, down):
        if down:
            if self._keys_to_peer():
                self._fwd.add(name)
                self._send({"t": "k", "n": name, "d": True})
                return True
            self._fwd.discard(name)
            return False
        # Lần nhả đi theo lần nhấn, để không phím nào bị kẹt ở máy kia khi đổi máy giữa chừng.
        if name in self._fwd:
            self._fwd.discard(name)
            self._send({"t": "k", "n": name, "d": False})
            return True
        return False

    def on_local_text(self, text, down):
        """Ký tự Unicode do bộ gõ (vd. Unikey) bơm vào thay cho phím thật."""
        if not self._keys_to_peer():
            return False
        if down:
            self._send({"t": "u", "c": text})
        return True

    def _set_clipboard(self, text):
        try:
            self.backend.set_clipboard(text)
            self.log(tr("Received clipboard from the other machine (%d characters)") % len(text))
        except Exception as e:
            self.log(tr("Cannot write the clipboard: %r") % (e,))

    # -------------------------------------------------- thông điệp từ máy kia
    def on_message(self, m):
        actions = []
        with self._lock:
            self._handle(m, actions)
        # Chỉ gọi hàm hệ điều hành sau khi nhả lock (tránh kẹt với luồng hook).
        for a in actions:
            a()

    def _handle(self, m, actions):
        t = m.get("t")
        be = self.backend
        if t == "clip":
            text = m.get("text")
            if self.clipboard and isinstance(text, str) and 0 < len(text) <= MAX_CLIP:
                self._clip = text
                actions.append(lambda: self._set_clipboard(text))
        elif t == "enter":
            if self.state == REMOTE:
                # Hai bên cùng qua cạnh một lúc: server thắng, client nhường.
                if self.is_server:
                    return
                actions.append(lambda: be.ungrab(None))
            elif self.state != LOCAL:
                return
            l, top, r, b = be.bounds()
            self._vx = float(l + INSET if self.side == "left" else r - 1 - INSET)
            self._vy = top + _clamp(float(m.get("r", 0.5)), 0.0, 1.0) * (b - top - 1)
            self.state = CONTROLLED
            self._focus_me = True
            x, y = int(round(self._vx)), int(round(self._vy))
            actions.append(lambda: be.move_to(x, y))
            self.log(tr("<- mouse arrived from the other machine"))
        elif t == "m":
            if self.state != CONTROLLED:
                return
            l, top, r, b = be.bounds()
            self._vx += float(m.get("x", 0)) * self.speed
            self._vy += float(m.get("y", 0)) * self.speed
            out = self._vx < l if self.side == "left" else self._vx > r - 1
            if out and not self._held:
                ratio = _clamp((self._vy - top) / max(1.0, b - top - 1.0), 0.0, 1.0)
                self.state = LOCAL
                self._focus_me = False
                self._send({"t": "leave", "r": ratio})
                self.log(tr("-> mouse returned to the other machine"))
                return
            self._vx = _clamp(self._vx, l, r - 1)
            self._vy = _clamp(self._vy, top, b - 1)
            x, y = int(round(self._vx)), int(round(self._vy))
            actions.append(lambda: be.move_to(x, y))
        elif t == "b":
            if self.state != CONTROLLED:
                return
            name, down = str(m.get("n")), bool(m.get("d"))
            if name not in ("left", "right", "middle", "x1", "x2"):
                return
            (self._held.add if down else self._held.discard)(name)
            actions.append(lambda: be.button(name, down))
        elif t == "s":
            if self.state != CONTROLLED:
                return
            dx, dy = float(m.get("x", 0)), float(m.get("y", 0))
            actions.append(lambda: be.scroll(dx, dy))
        elif t == "k":
            name, down = str(m.get("n")), bool(m.get("d"))
            if not self.keyboard or name not in NAMES:
                return
            (self._kheld.add if down else self._kheld.discard)(name)
            actions.append(lambda: be.key(name, down))
        elif t == "u":
            text = m.get("c")
            if self.keyboard and isinstance(text, str) and 0 < len(text) <= 8:
                actions.append(lambda: be.type_text(text))
        elif t == "focus":
            if self.state == LOCAL and self._focus_me:
                self._focus_me = False
                self.log(tr("Keyboard: other machine"))
        elif t == "leave":
            if self.state != REMOTE:
                return
            l, top, r, b = be.bounds()
            x = r - 1 - INSET if self.side == "right" else l + INSET
            y = top + _clamp(float(m.get("r", 0.5)), 0.0, 1.0) * (b - top - 1)
            self.state = LOCAL
            self._focus_me = True
            pos = (int(x), int(round(y)))
            actions.append(lambda: be.ungrab(pos))
            self.log(tr("<- mouse is back on this machine"))

"""Kết nối TCP giữa 2 máy: mỗi dòng là một thông điệp JSON.

Một máy chạy server (lắng nghe), máy kia chạy client (kết nối tới).
Hai bên xác thực lẫn nhau bằng HMAC-SHA256 trên mật khẩu chung.
"""
import base64
import hashlib
import hmac
import json
import os
import random
import queue
import secrets
import socket
import threading
import time

PROTO = 1
TIMEOUT = 5.0  # không nhận được gì trong ngần này giây thì coi như mất kết nối
MAX_LINE = 8 * 1024 * 1024  # đủ chỗ cho clipboard lớn
DISCOVER_ASK, DISCOVER_REPLY = b"MAGICMOUSE?", b"MAGICMOUSE!"



def _dumps(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "replace") + b"\n"


# --- Mã hoá nội dung clipboard (HMAC-SHA256 chạy kiểu counter + xác thực HMAC) ---
def _subkey(key, label):
    return hmac.new(key, label, hashlib.sha256).digest()


def _xor_stream(key, nonce, data):
    out = bytearray()
    i = 0
    while len(out) < len(data):
        out += hmac.new(key, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
        i += 1
    n = len(data)
    return (int.from_bytes(data, "big") ^ int.from_bytes(bytes(out[:n]), "big")).to_bytes(n, "big")


def seal(key, text):
    nonce = os.urandom(16)
    ct = _xor_stream(_subkey(key, b"enc"), nonce, text.encode("utf-8", "replace"))
    tag = hmac.new(_subkey(key, b"mac"), nonce + ct, hashlib.sha256).digest()
    return base64.b64encode(nonce + ct + tag).decode("ascii")


def unseal(key, data):
    raw = base64.b64decode(data)
    if len(raw) < 48:
        raise ValueError("clipboard hỏng")
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    want = hmac.new(_subkey(key, b"mac"), nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError("clipboard không xác thực được")
    return _xor_stream(_subkey(key, b"enc"), nonce, ct).decode("utf-8", "replace")


class _Conn:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def send(self, obj):
        self.sock.sendall(_dumps(obj))

    def recv(self):
        while b"\n" not in self.buf:
            if len(self.buf) > MAX_LINE:
                raise ConnectionError("dòng quá dài")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("máy kia đã đóng kết nối")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ConnectionError("thông điệp không hợp lệ")
        return obj


class Link:
    def __init__(self, session, mode, host, port, password, log=print):
        self.session = session
        self.mode = mode
        self.host = host
        self.port = port
        self.key = (password or "").encode()
        self.log = log
        self.stop = threading.Event()
        self._q = None
        self._listener = None
        self._ckey = None  # khoá mã hoá clipboard của phiên hiện tại
        self._id = secrets.token_hex(8)  # để phân biệt các máy khi tự chọn vai trò
        self._serving = False

    def start(self):
        target = {"server": self._run_server, "client": self._run_client}.get(self.mode, self._run_auto)
        threading.Thread(target=target, daemon=True, name="mm-net").start()
        if self.mode != "client":
            threading.Thread(target=self._run_discovery, daemon=True, name="mm-discover").start()

    def close(self):
        self.stop.set()
        if self._listener:
            try:
                self._listener.close()
            except OSError:
                pass

    def send(self, msg):
        q = self._q
        if q is not None:
            if msg.get("t") == "clip":
                msg = {"t": "clip", "d": seal(self._ckey, msg["text"])}
            q.put(msg)

    # ------------------------------------------------------------ vòng lặp
    def _listen(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Windows: SO_REUSEADDR cho phép 2 tiến trình cùng chiếm một cổng, kết nối sẽ đi lạc.
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        bind_ip = self.host if self.mode == "server" and self.host else "0.0.0.0"
        try:
            srv.bind((bind_ip, self.port))
            srv.listen(8)
        except OSError:
            srv.close()
            raise
        srv.settimeout(1.0)
        return srv

    def _listen_retry(self):
        """Mở cổng lắng nghe; nếu cổng đang bị chiếm thì báo và thử lại cho tới khi được."""
        warned = False
        while not self.stop.is_set():
            try:
                return self._listen()
            except OSError as e:
                if not warned:
                    self.log("Không mở được cổng %d (%s). Có MagicMouse khác đang chạy? "
                             "Sẽ thử lại liên tục ..." % (self.port, e))
                    warned = True
                self.stop.wait(3)
        return None

    def _accept_loop(self, srv, idle=None):
        """Nhận và phục vụ từng kết nối. idle() được gọi khi rảnh; trả True thì dừng lắng nghe."""
        while not self.stop.is_set():
            try:
                sock, addr = srv.accept()
            except socket.timeout:
                if idle and idle():
                    return
                continue
            except OSError as e:
                if self.stop.is_set():
                    return
                # Lỗi tạm thời (vd. máy kia ngắt trước khi kịp nhận): không được bỏ cuộc.
                self.log("Lỗi khi nhận kết nối (%s), tiếp tục chờ ..." % e)
                self.stop.wait(0.5)
                continue
            self.log("Có kết nối từ %s" % addr[0])
            try:
                self._serve(sock, "server")
            except Exception as e:
                self.log("Lỗi không mong đợi khi phục vụ kết nối: %r" % (e,))

    def _run_server(self):
        srv = self._listen_retry()
        if srv is None:
            return
        self._listener = srv
        self._serving = True
        self.log("Đang chờ máy kia kết nối ở cổng %d ..." % self.port)
        self._accept_loop(srv)

    def _run_discovery(self):
        """Khi đang làm server: trả lời gói dò tìm UDP để máy kia tự tìm ra IP của máy này."""
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(("", self.port))
            u.settimeout(1.0)
        except OSError as e:
            self.log("Không bật được tự dò tìm (%s); máy kia phải nhập IP." % e)
            return
        while not self.stop.is_set():
            try:
                data, addr = u.recvfrom(64)
                if data == DISCOVER_ASK and self._serving:
                    u.sendto(DISCOVER_REPLY + self._id.encode(), addr)
            except socket.timeout:
                continue
            except OSError:
                continue
        u.close()

    def _discover(self):
        """Phát gói dò tìm trong mạng LAN. Trả về (IP, mã) của một server khác, hoặc None."""
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            u.settimeout(1.0)
            try:
                u.sendto(DISCOVER_ASK, ("255.255.255.255", self.port))
                while True:
                    data, addr = u.recvfrom(64)
                    if data.startswith(DISCOVER_REPLY):
                        peer_id = data[len(DISCOVER_REPLY):].decode("ascii", "replace")
                        if peer_id != self._id:  # bỏ qua câu trả lời của chính mình
                            return addr[0], peer_id
            finally:
                u.close()
        except OSError:
            return None

    def _connect_to_server(self, fixed):
        """Thử IP đã cấu hình trước, rồi tự dò tìm. Trả về (socket, None) hoặc (None, lý do)."""
        err = "không tìm thấy server trong mạng LAN"
        for find in ((lambda: fixed), (lambda: (self._discover() or (None,))[0])):
            host = find()
            if not host:
                continue
            try:
                return socket.create_connection((host, self.port), timeout=TIMEOUT), host
            except OSError as e:
                err = "%s: %s" % (host, e)
        return None, err

    def _run_client(self):
        fixed = self.host if self.host and self.host != "auto" else None
        warned = False
        while not self.stop.is_set():
            sock, info = self._connect_to_server(fixed)
            if sock is None:
                if not warned:
                    self.log("Chưa kết nối được (%s), sẽ thử lại liên tục ..." % info)
                    warned = True
                self.stop.wait(2)
                continue
            warned = False
            self.log("Đã tìm thấy server ở %s" % info)
            try:
                self._serve(sock, "client")
            except Exception as e:
                self.log("Lỗi không mong đợi trong kết nối: %r" % (e,))
            self.stop.wait(2)

    def _run_auto(self):
        """Tự chọn vai trò: đã có máy đang chạy thì làm client, chưa có thì làm server."""
        fixed = self.host if self.host and self.host != "auto" else None
        while not self.stop.is_set():
            sock, info = self._connect_to_server(fixed)
            if sock is not None:
                self.log("Máy kia đang chạy ở %s -> máy này làm client" % info)
                self._serve_safely(sock, "client")
                self.stop.wait(1)
                continue
            srv = self._listen_retry()
            if srv is None:
                return
            self._listener = srv
            self._serving = True
            self.log("Chưa thấy máy kia chạy -> máy này làm server, chờ ở cổng %d ..." % self.port)
            handover = []
            next_probe = [time.monotonic() + random.uniform(2.0, 4.0)]

            def idle():
                # Hai máy mở cùng lúc có thể cùng thành server: thỉnh thoảng dò xem có server khác không.
                if time.monotonic() < next_probe[0]:
                    return False
                next_probe[0] = time.monotonic() + random.uniform(2.0, 4.0)
                other = self._discover()
                if other and other[1] > self._id:  # máy có mã lớn hơn giữ vai server
                    return True
                if fixed:
                    try:
                        handover.append(socket.create_connection((fixed, self.port), timeout=1.0))
                        return True
                    except OSError:
                        pass
                return False

            self._accept_loop(srv, idle)
            self._serving = False
            self._listener = None
            try:
                srv.close()
            except OSError:
                pass
            if handover and not self.stop.is_set():
                self.log("Máy kia cũng đang làm server ở %s -> máy này chuyển sang làm client" % fixed)
                self._serve_safely(handover[0], "client")
            elif not self.stop.is_set():
                self.log("Phát hiện server khác trong mạng -> máy này chuyển sang làm client")

    def _serve_safely(self, sock, role):
        try:
            self._serve(sock, role)
        except Exception as e:
            self.log("Lỗi không mong đợi trong kết nối: %r" % (e,))

    def _mac(self, role, a, b):
        return hmac.new(self.key, ("%s:%s:%s" % (role, a, b)).encode(), hashlib.sha256).hexdigest()

    def _handshake(self, c, role):
        l, t, r, b = self.session.backend.bounds()
        nonce = secrets.token_hex(16)
        c.send({"t": "hello", "v": PROTO, "nonce": nonce, "w": int(r - l), "h": int(b - t),
                "clip": bool(self.session.clipboard),
                "kbd": bool(self.session.keyboard), "side": self.session.side})
        hello = c.recv()
        if hello.get("t") != "hello" or hello.get("v") != PROTO:
            raise ConnectionError("máy kia không dùng cùng phiên bản MagicMouse")
        peer_nonce = str(hello.get("nonce", ""))
        me, peer = ("server", "client") if role == "server" else ("client", "server")
        mine = {"t": "auth", "mac": self._mac(me, nonce, peer_nonce)}
        if role == "client":
            c.send(mine)

        auth = c.recv()
        want = self._mac(peer, peer_nonce, nonce)
        if auth.get("t") != "auth" or not hmac.compare_digest(str(auth.get("mac", "")), want):
            raise ConnectionError("sai mật khẩu")
        if role == "server":
            c.send(mine)
        salt = "|".join(sorted((nonce, peer_nonce))).encode()
        self._ckey = hashlib.pbkdf2_hmac("sha256", self.key, salt, 50000)
        self.session.peer_clipboard = bool(hello.get("clip"))
        self.session.peer_keyboard = bool(hello.get("kbd"))
        if role == "client" and hello.get("side") == self.session.side:
            # Hai máy chọn cùng một bên thì không thể đúng; client tự lấy bên ngược lại.
            self.session.side = "left" if self.session.side == "right" else "right"
            self.log("Hai máy đặt cùng một bên -> máy này tự đổi: máy kia nằm bên %s"
                     % ("trái" if self.session.side == "left" else "phải"))
        return int(hello.get("w", 0)), int(hello.get("h", 0))

    def _serve(self, sock, role):
        q = queue.Queue()
        up = False
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(TIMEOUT)
            c = _Conn(sock)
            self.session.is_server = role == "server"
            pw, ph = self._handshake(c, role)
            self._q = q
            threading.Thread(target=self._writer, args=(c, q), daemon=True, name="mm-send").start()
            self.session.on_connected(self.send, pw, ph)
            up = True
            self.log("Đã kết nối.")
            while not self.stop.is_set():
                m = c.recv()
                t = m.get("t")
                if t == "clip":
                    m = {"t": "clip", "text": unseal(self._ckey, str(m.get("d", "")))}
                if t != "p":
                    self.session.on_message(m)
        except (OSError, ValueError, ConnectionError) as e:
            self.log("Mất kết nối: %s" % (e or type(e).__name__))
        finally:
            self._q = None
            q.put(None)
            if up:
                self.session.on_disconnected()
            try:
                sock.close()
            except OSError:
                pass

    def _writer(self, c, q):
        """Gửi thông điệp; gộp các lần di chuyển liên tiếp để không nghẽn mạng."""
        try:
            while True:
                try:
                    batch = [q.get(timeout=1.0)]
                except queue.Empty:
                    c.send({"t": "p"})  # ping giữ kết nối
                    continue
                while True:
                    try:
                        batch.append(q.get_nowait())
                    except queue.Empty:
                        break
                out = []
                for m in batch:
                    if m is None:
                        return
                    if m["t"] == "m" and out and out[-1]["t"] == "m":
                        out[-1] = {"t": "m", "x": out[-1]["x"] + m["x"], "y": out[-1]["y"] + m["y"]}
                    else:
                        out.append(m)
                data = b"".join(_dumps(m) for m in out)
                c.sock.sendall(data)
        except OSError:
            try:
                c.sock.close()  # đánh thức luồng đọc
            except OSError:
                pass

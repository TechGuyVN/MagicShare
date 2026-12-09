"""Kết nối TCP giữa 2 máy: mỗi dòng là một thông điệp JSON.

Một máy chạy server (lắng nghe), máy kia chạy client (kết nối tới).
Hai bên xác thực lẫn nhau bằng HMAC-SHA256 trên mật khẩu chung.
"""
import base64
import hashlib
import hmac
import json
import os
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

    def start(self):
        target = self._run_server if self.mode == "server" else self._run_client
        threading.Thread(target=target, daemon=True, name="mm-net").start()
        if self.mode == "server":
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
    def _run_server(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host or "0.0.0.0", self.port))
        srv.listen(8)
        self._listener = srv
        self.log("Đang chờ máy kia kết nối ở cổng %d ..." % self.port)
        while not self.stop.is_set():
            try:
                sock, addr = srv.accept()
            except OSError as e:
                if self.stop.is_set():
                    break
                # Lỗi tạm thời (vd. máy kia ngắt trước khi kịp nhận): không được bỏ cuộc.
                self.log("Lỗi khi nhận kết nối (%s), tiếp tục chờ ..." % e)
                self.stop.wait(0.5)
                continue
            self.log("Có kết nối từ %s" % addr[0])
            try:
                self._serve(sock)
            except Exception as e:
                self.log("Lỗi không mong đợi khi phục vụ kết nối: %r" % (e,))

    def _run_discovery(self):
        """Server: trả lời gói dò tìm UDP để client tự tìm ra IP của máy này."""
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(("", self.port))
            u.settimeout(1.0)
        except OSError as e:
            self.log("Không bật được tự dò tìm (%s); client phải nhập IP." % e)
            return
        while not self.stop.is_set():
            try:
                data, addr = u.recvfrom(64)
                if data == DISCOVER_ASK:
                    u.sendto(DISCOVER_REPLY, addr)
            except socket.timeout:
                continue
            except OSError:
                continue
        u.close()

    def _discover(self):
        """Client: phát gói dò tìm trong mạng LAN, trả về IP của server hoặc None."""
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            u.settimeout(1.0)
            try:
                u.sendto(DISCOVER_ASK, ("255.255.255.255", self.port))
                while True:
                    data, addr = u.recvfrom(64)
                    if data == DISCOVER_REPLY:
                        return addr[0]
            finally:
                u.close()
        except OSError:
            return None

    def _run_client(self):
        fixed = self.host if self.host and self.host != "auto" else None
        warned = False
        while not self.stop.is_set():
            sock = None
            err = "không tìm thấy server trong mạng LAN"
            # Thử IP đã cấu hình trước; không được thì tự dò tìm (IP có thể đã đổi).
            for find in ((lambda: fixed), self._discover):
                host = find()
                if not host:
                    continue
                try:
                    sock = socket.create_connection((host, self.port), timeout=TIMEOUT)
                    self.log("Đã tìm thấy server ở %s" % host)
                    break
                except OSError as e:
                    err = "%s: %s" % (host, e)
            if sock is None:
                if not warned:
                    self.log("Chưa kết nối được (%s), sẽ thử lại liên tục ..." % err)
                    warned = True
                self.stop.wait(2)
                continue
            warned = False
            try:
                self._serve(sock)
            except Exception as e:
                self.log("Lỗi không mong đợi trong kết nối: %r" % (e,))
            self.stop.wait(2)

    def _mac(self, role, a, b):
        return hmac.new(self.key, ("%s:%s:%s" % (role, a, b)).encode(), hashlib.sha256).hexdigest()

    def _handshake(self, c):
        l, t, r, b = self.session.backend.bounds()
        nonce = secrets.token_hex(16)
        c.send({"t": "hello", "v": PROTO, "nonce": nonce, "w": int(r - l), "h": int(b - t),
                "clip": bool(self.session.clipboard),
                "kbd": bool(self.session.keyboard)})
        hello = c.recv()
        if hello.get("t") != "hello" or hello.get("v") != PROTO:
            raise ConnectionError("máy kia không dùng cùng phiên bản MagicMouse")
        peer_nonce = str(hello.get("nonce", ""))
        me, peer = ("server", "client") if self.mode == "server" else ("client", "server")
        mine = {"t": "auth", "mac": self._mac(me, nonce, peer_nonce)}
        if self.mode == "client":
            c.send(mine)

        auth = c.recv()
        want = self._mac(peer, peer_nonce, nonce)
        if auth.get("t") != "auth" or not hmac.compare_digest(str(auth.get("mac", "")), want):
            raise ConnectionError("sai mật khẩu")
        if self.mode == "server":
            c.send(mine)
        salt = "|".join(sorted((nonce, peer_nonce))).encode()
        self._ckey = hashlib.pbkdf2_hmac("sha256", self.key, salt, 50000)
        self.session.peer_clipboard = bool(hello.get("clip"))
        self.session.peer_keyboard = bool(hello.get("kbd"))
        return int(hello.get("w", 0)), int(hello.get("h", 0))

    def _serve(self, sock):
        q = queue.Queue()
        up = False
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(TIMEOUT)
            c = _Conn(sock)
            pw, ph = self._handshake(c)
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

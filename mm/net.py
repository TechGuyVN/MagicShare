"""Kết nối TCP giữa 2 máy: mỗi dòng là một thông điệp JSON.

Một máy chạy server (lắng nghe), máy kia chạy client (kết nối tới).
Hai bên xác thực lẫn nhau bằng HMAC-SHA256 trên mật khẩu chung.
"""
import base64
import collections
import errno
import hashlib
import hmac
import json
import os
import random
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
import zlib

from .i18n import tr

PROTO = 1
TIMEOUT = 5.0  # không nhận được gì trong ngần này giây thì coi như mất kết nối
MAX_LINE = 8 * 1024 * 1024  # đủ chỗ cho clipboard lớn
CHUNK = 128 * 1024  # hình/file được chia thành từng mảnh cỡ này, gửi xen giữa các sự kiện chuột
AUDIO_BACKLOG = 25  # số thông điệp chờ gửi tối đa trước khi bỏ gói âm thanh
MAX_BLOB = 400 * 1024 * 1024  # dung lượng tối đa của một lần gửi hình/file (đã mã hoá)
# Gói dò tìm mang mã HMAC từ mật khẩu chung: chỉ máy cùng mật khẩu mới trả lời nhau, nên
# nhiều cặp máy (mỗi cặp một mật khẩu) dùng chung một mạng LAN không giẫm chân nhau.
DISCOVER_ASK, DISCOVER_REPLY = b"MAGICSHARE?", b"MAGICSHARE!"
DISCOVER_WINDOW = 1.0  # giây gom câu trả lời dò tìm
LOCAL_NETWORK_BLOCKED = ("macOS is blocking MagicShare from the local network, so the two machines cannot "
                         "find each other. Turn on MagicShare in System Settings > Privacy & Security > Local Network.")
LOCAL_NETWORK_PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork"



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


def _xor_shake(key, nonce, data):
    """Mã dòng từ SHAKE-256 (khoá + nonce): nhanh với dữ liệu lớn (hình, file)."""
    stream = hashlib.shake_256(key + nonce).digest(len(data))
    out = bytearray(len(data))
    step = 1 << 20
    for i in range(0, len(data), step):  # từng 1 MB để không tốn quá nhiều bộ nhớ một lúc
        a = data[i:i + step]
        b = stream[i:i + step]
        out[i:i + len(a)] = (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")
    return bytes(out)


def seal_bytes(key, data):
    nonce = os.urandom(16)
    ct = _xor_shake(_subkey(key, b"benc"), nonce, data)
    tag = hmac.new(_subkey(key, b"bmac"), nonce + ct, hashlib.sha256).digest()
    return nonce + ct + tag


def unseal_bytes(key, raw):
    if len(raw) < 48:
        raise ValueError(tr("corrupt clipboard"))
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    want = hmac.new(_subkey(key, b"bmac"), nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError(tr("clipboard failed authentication"))
    return _xor_shake(_subkey(key, b"benc"), nonce, ct)


def pack_blob(key, kind, data):
    """Hình/file -> danh sách thông điệp gửi đi: một header rồi các mảnh (đã nén, mã hoá)."""
    raw = seal_bytes(key, zlib.compress(kind.encode("ascii") + b"\0" + data, 1))
    parts = [raw[i:i + CHUNK] for i in range(0, len(raw), CHUNK)] or [b""]
    return parts


def unpack_blob(key, raw):
    plain = zlib.decompress(unseal_bytes(key, raw))
    kind, _, data = plain.partition(b"\0")
    return kind.decode("ascii", "replace"), data


def unseal(key, data):
    raw = base64.b64decode(data)
    if len(raw) < 48:
        raise ValueError(tr("corrupt clipboard"))
    nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
    want = hmac.new(_subkey(key, b"mac"), nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, want):
        raise ValueError(tr("clipboard failed authentication"))
    return _xor_stream(_subkey(key, b"enc"), nonce, ct).decode("utf-8", "replace")


def _discover_key(key):
    return hmac.new(key, b"discover", hashlib.sha256).digest()


def discover_ask(key, nonce):
    mac = hmac.new(_discover_key(key), b"ask|" + nonce.encode(), hashlib.sha256).hexdigest()
    return DISCOVER_ASK + json.dumps({"n": nonce, "m": mac}).encode()


def discover_reply(key, nonce, peer_id):
    mac = hmac.new(_discover_key(key), ("reply|%s|%s" % (nonce, peer_id)).encode(), hashlib.sha256).hexdigest()
    return DISCOVER_REPLY + json.dumps({"id": peer_id, "m": mac}).encode()


def _parse(data, prefix):
    if not data.startswith(prefix):
        return None
    try:
        obj = json.loads(data[len(prefix):].decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


def check_ask(key, data):
    """Trả về nonce nếu gói hỏi đến từ máy cùng mật khẩu, ngược lại None."""
    obj = _parse(data, DISCOVER_ASK)
    if not obj:
        return None
    nonce = str(obj.get("n", ""))
    if not nonce or not hmac.compare_digest(discover_ask(key, nonce), data):
        return None
    return nonce


def check_reply(key, nonce, data):
    """Trả về mã máy nếu câu trả lời hợp lệ cho đúng gói hỏi này, ngược lại None."""
    obj = _parse(data, DISCOVER_REPLY)
    if not obj:
        return None
    peer_id = str(obj.get("id", ""))
    if not peer_id or not hmac.compare_digest(discover_reply(key, nonce, peer_id), data):
        return None
    return peer_id


def net_probe(port=24900):
    """Chẩn đoán (app.py --net-probe): gửi gói dò tìm và in lỗi/câu trả lời, để biết hệ điều hành
    có chặn app gửi gói trong mạng LAN không (vd. quyền Local Network trên macOS)."""
    for target in ("255.255.255.255",):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        u.settimeout(1.5)
        try:
            u.sendto(DISCOVER_ASK + b"{}", (target, port))
            print("send %s: ok" % target, flush=True)
            while True:
                data, addr = u.recvfrom(512)
                print("reply from %s: %r" % (addr[0], data[:40]), flush=True)
        except socket.timeout:
            pass
        except OSError as e:
            print("send %s: %r" % (target, e), flush=True)
        finally:
            u.close()


class _Conn:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def send(self, obj):
        self.sock.sendall(_dumps(obj))

    def recv(self):
        while b"\n" not in self.buf:
            if len(self.buf) > MAX_LINE:
                raise ConnectionError(tr("line too long"))
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError(tr("the other machine closed the connection"))
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        obj = json.loads(line)
        if not isinstance(obj, dict):
            raise ConnectionError(tr("invalid message"))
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
        self._bulk = collections.deque()  # mảnh hình/file chờ gửi (ưu tiên thấp hơn chuột/phím)
        self._blob_id = 0
        self._rx = None  # hình/file đang nhận dở: {"id", "n", "parts"}
        self._listener = None
        self._ckey = None  # khoá mã hoá clipboard của phiên hiện tại
        self._id = secrets.token_hex(8)  # để phân biệt các máy khi tự chọn vai trò
        self._serving = False  # đang lắng nghe và sẵn sàng nhận máy kia
        self._paired = False  # đang có một kết nối đã xác thực
        self._lock = threading.Lock()
        self._discover_addr = "255.255.255.255"  # test đổi thành 127.0.0.1
        self._lan_warned = False
        self.status = lambda state: None  # báo giao diện: "connected" / "disconnected"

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
        if q is None:
            return
        if msg.get("t") == "clipx":
            # Hình/file: chia mảnh, gửi dần. Bản copy mới thay bản đang gửi dở.
            parts = pack_blob(self._ckey, msg["kind"], msg["data"])
            self._blob_id += 1
            bid = self._blob_id
            items = [{"t": "bh", "id": bid, "n": len(parts), "size": sum(len(x) for x in parts)}]
            items += [{"t": "bc", "id": bid, "i": i, "d": base64.b64encode(x).decode("ascii")}
                      for i, x in enumerate(parts)]
            self._bulk.clear()
            self._bulk.extend(items)
            q.put({"t": "_wake"})
            return
        if msg.get("t") == "a":
            # Âm thanh: mạng nghẽn thì bỏ gói (trễ còn tệ hơn mất vài chục ms tiếng).
            if q.qsize() > AUDIO_BACKLOG:
                return
            msg = {"t": "a", "d": base64.b64encode(seal_bytes(self._ckey, msg["pcm"])).decode("ascii")}
        elif msg.get("t") == "clip":
            msg = {"t": "clip", "d": seal(self._ckey, msg["text"])}
        q.put(msg)

    def _on_blob(self, m):
        """Ghép các mảnh hình/file; đủ mảnh thì giải mã và chuyển cho Session."""
        t = m.get("t")
        if t == "bh":
            n, size = int(m.get("n", 0)), int(m.get("size", 0))
            if n <= 0 or size > MAX_BLOB:
                self._rx = None
                return
            self._rx = {"id": m.get("id"), "n": n, "parts": []}
            return
        rx = self._rx
        if not rx or m.get("id") != rx["id"] or m.get("i") != len(rx["parts"]):
            return  # mảnh của bản đã bị thay, hoặc lạc thứ tự
        rx["parts"].append(base64.b64decode(str(m.get("d", ""))))
        if len(rx["parts"]) == rx["n"]:
            self._rx = None
            kind, data = unpack_blob(self._ckey, b"".join(rx["parts"]))
            self.session.on_message({"t": "clipx", "kind": kind, "data": data})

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
                    self.log(tr("Cannot open port %d (%s). Is another MagicShare running? Retrying ...") % (self.port, e))
                    warned = True
                self.stop.wait(3)
        return None

    def _accept_loop(self, srv, idle=None):
        """Nhận kết nối, mỗi kết nối bắt tay ở một luồng riêng để máy lạ (sai mật khẩu, treo)
        không chặn máy đúng cặp. idle() được gọi khi rảnh; trả True thì thôi làm server."""
        while not self.stop.is_set():
            try:
                sock, addr = srv.accept()
            except socket.timeout:
                if idle and not self._paired and idle():
                    with self._lock:
                        if not self._paired:  # trong lúc dò, chưa có máy nào kịp vào
                            self._serving = False
                            return True
                continue
            except OSError as e:
                if self.stop.is_set():
                    return False
                # Lỗi tạm thời (vd. máy kia ngắt trước khi kịp nhận): không được bỏ cuộc.
                self.log(tr("Error accepting a connection (%s), still waiting ...") % e)
                self.stop.wait(0.5)
                continue
            threading.Thread(target=self._serve_safely, args=(sock, "server", addr[0]),
                             daemon=True, name="mm-conn").start()
        return False

    def _run_server(self):
        srv = self._listen_retry()
        if srv is None:
            return
        self._listener = srv
        self._serving = True
        self.log(tr("Waiting for the other machine on port %d ...") % self.port)
        self._accept_loop(srv)

    def _run_discovery(self):
        """Khi đang làm server và chưa ghép cặp: trả lời gói dò tìm của máy cùng mật khẩu."""
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(("", self.port))
            u.settimeout(1.0)
        except OSError as e:
            u.close()
            self.log(tr("Could not enable discovery (%s); enter this IP on the other machine.") % e)
            return
        while not self.stop.is_set():
            try:
                data, addr = u.recvfrom(512)
                if not self._serving or self._paired:
                    continue  # đã có cặp: im lặng để máy khác không tìm đến
                nonce = check_ask(self.key, data)
                if nonce:
                    u.sendto(discover_reply(self.key, nonce, self._id), addr)
            except socket.timeout:
                continue
            except OSError as e:
                self._network_error(e)
                continue
        u.close()

    def _discover(self):
        """Phát gói dò tìm trong mạng LAN và gom câu trả lời trong DISCOVER_WINDOW giây.

        Chỉ máy cùng mật khẩu, đang làm server và chưa ghép cặp mới trả lời. Trả về
        (IP, mã) của máy có mã lớn nhất (để nhiều máy cùng chọn một), hoặc None."""
        nonce = secrets.token_hex(16)
        found = {}
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            try:
                u.sendto(discover_ask(self.key, nonce), (self._discover_addr, self.port))
                end = time.monotonic() + DISCOVER_WINDOW
                while True:
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    u.settimeout(left)
                    try:
                        data, addr = u.recvfrom(512)
                    except socket.timeout:
                        break
                    peer_id = check_reply(self.key, nonce, data)
                    if peer_id and peer_id != self._id:  # bỏ qua câu trả lời của chính mình
                        found[peer_id] = addr[0]
            finally:
                u.close()
        except OSError as e:
            self._network_error(e)
        if not found:
            return None
        best = max(found)
        return found[best], best

    def _network_error(self, e):
        """macOS 15+: app chưa có quyền Local Network thì mọi gói gửi vào LAN báo EHOSTUNREACH.
        Báo một lần và mở đúng trang cài đặt."""
        if sys.platform != "darwin" or getattr(e, "errno", None) != errno.EHOSTUNREACH or self._lan_warned:
            return
        self._lan_warned = True
        self.log(tr(LOCAL_NETWORK_BLOCKED))
        try:
            subprocess.Popen(["open", LOCAL_NETWORK_PANE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass

    def _connect_to_server(self, fixed):
        """Thử IP đã cấu hình trước, rồi tự dò tìm. Trả về (socket, None) hoặc (None, lý do)."""
        err = tr("no server found on the LAN")
        for find in ((lambda: fixed), (lambda: (self._discover() or (None,))[0])):
            host = find()
            if not host:
                continue
            try:
                return socket.create_connection((host, self.port), timeout=TIMEOUT), host
            except OSError as e:
                self._network_error(e)
                err = "%s: %s" % (host, e)
        return None, err

    def _run_client(self):
        fixed = self.host if self.host and self.host != "auto" else None
        warned = False
        while not self.stop.is_set():
            sock, info = self._connect_to_server(fixed)
            if sock is None:
                if not warned:
                    self.log(tr("Could not connect yet (%s), retrying ...") % info)
                    warned = True
                self.stop.wait(2)
                continue
            warned = False
            self.log(tr("Found server at %s") % info)
            self._serve_safely(sock, "client", info)
            self.stop.wait(2)

    def _run_auto(self):
        """Tự chọn vai trò: đã có máy đang chạy thì làm client, chưa có thì làm server."""
        fixed = self.host if self.host and self.host != "auto" else None
        while not self.stop.is_set():
            sock, info = self._connect_to_server(fixed)
            if sock is not None:
                self.log(tr("Other machine is running at %s -> this machine is the client") % info)
                self._serve_safely(sock, "client", info)
                self.stop.wait(1)
                continue
            srv = self._listen_retry()
            if srv is None:
                return
            self._listener = srv
            self._serving = True
            self.log(tr("Other machine not found -> this machine is the server, waiting on port %d ...") % self.port)
            handover = []
            next_probe = [time.monotonic() + random.uniform(2.0, 4.0)]

            def idle():
                # Hai máy mở cùng lúc có thể cùng thành server: thỉnh thoảng dò xem có server khác không.
                if time.monotonic() < next_probe[0]:
                    return False
                next_probe[0] = time.monotonic() + random.uniform(2.0, 4.0)
                while handover:  # kết nối chuyển vai của lần trước không được dùng
                    try:
                        handover.pop().close()
                    except OSError:
                        pass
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

            switched = self._accept_loop(srv, idle)
            self._serving = False
            self._listener = None
            try:
                srv.close()
            except OSError:
                pass
            if not switched or self.stop.is_set():
                for h in handover:
                    h.close()
            elif handover:
                self.log(tr("Other machine is also a server at %s -> this machine switches to client") % fixed)
                self._serve_safely(handover[0], "client", fixed)
            else:
                self.log(tr("Another server found on the network -> this machine switches to client"))

    def _serve_safely(self, sock, role, peer=None):
        try:
            self._serve(sock, role, peer)
        except Exception as e:
            self.log(tr("Unexpected connection error: %r") % (e,))

    def _mac(self, role, a, b):
        return hmac.new(self.key, ("%s:%s:%s" % (role, a, b)).encode(), hashlib.sha256).hexdigest()

    def _handshake(self, c, role):
        l, t, r, b = self.session.backend.bounds()
        nonce = secrets.token_hex(16)
        c.send({"t": "hello", "v": PROTO, "nonce": nonce, "w": int(r - l), "h": int(b - t),
                "clip": bool(self.session.clipboard), "clipx": bool(self.session.clipboard),
                "kbd": bool(self.session.keyboard), "snd": self.session.can_play_sound(),
                "side": self.session.side})
        hello = c.recv()
        if hello.get("t") != "hello" or hello.get("v") != PROTO:
            raise ConnectionError(tr("the other machine runs a different MagicShare version"))
        peer_nonce = str(hello.get("nonce", ""))
        me, peer = ("server", "client") if role == "server" else ("client", "server")
        mine = {"t": "auth", "mac": self._mac(me, nonce, peer_nonce)}
        if role == "client":
            c.send(mine)

        auth = c.recv()
        want = self._mac(peer, peer_nonce, nonce)
        if auth.get("t") != "auth" or not hmac.compare_digest(str(auth.get("mac", "")), want):
            raise ConnectionError(tr("wrong password"))
        if role == "server":
            c.send(mine)
        salt = "|".join(sorted((nonce, peer_nonce))).encode()
        return hello, hashlib.pbkdf2_hmac("sha256", self.key, salt, 50000)

    def _claim(self, role):
        """Giữ chỗ cho kết nối vừa xác thực xong. Mỗi lúc chỉ một kết nối được dùng."""
        with self._lock:
            if self._paired or (role == "server" and not self._serving):
                return False
            self._paired = True
            return True

    def _apply_hello(self, hello, role):
        self.session.is_server = role == "server"
        self.session.peer_clipboard = bool(hello.get("clip"))
        self.session.peer_clipx = bool(hello.get("clipx"))
        self.session.peer_keyboard = bool(hello.get("kbd"))
        self.session.peer_sound = bool(hello.get("snd"))
        if role == "client" and hello.get("side") == self.session.side:
            # Hai máy chọn cùng một bên thì không thể đúng; client tự lấy bên ngược lại.
            self.session.side = "left" if self.session.side == "right" else "right"
            self.log(tr("Both machines chose the same side -> switched here: other machine is on the %s")
                     % tr(self.session.side))
        return int(hello.get("w", 0)), int(hello.get("h", 0))

    def _serve(self, sock, role, peer=None):
        q = queue.Queue()
        claimed = up = False
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(TIMEOUT)
            c = _Conn(sock)
            try:
                hello, ckey = self._handshake(c, role)
            except (OSError, ValueError, ConnectionError) as e:
                if role == "server":
                    self.log(tr("Rejected connection from %s: %s") % (peer, e or type(e).__name__))
                    return
                raise
            if not self._claim(role):
                if role == "server":
                    self.log(tr("Rejected connection from %s: already connected") % peer)
                return
            claimed = True
            self._bulk.clear()
            self._rx = None
            pw, ph = self._apply_hello(hello, role)
            self._ckey = ckey
            self._q = q
            threading.Thread(target=self._writer, args=(c, q), daemon=True, name="mm-send").start()
            self.session.on_connected(self.send, pw, ph)
            up = True
            self.status("connected")
            self.log(tr("Connected%s.") % (tr(" to %s") % peer if peer else ""))
            while not self.stop.is_set():
                m = c.recv()
                t = m.get("t")
                if t in ("bh", "bc"):
                    try:
                        self._on_blob(m)
                    except (ValueError, zlib.error) as e:
                        self._rx = None
                        self.log(tr("Clipboard error: %r") % (e,))
                    continue
                if t == "a":
                    try:
                        self.session.on_audio(unseal_bytes(self._ckey, base64.b64decode(str(m.get("d", "")))))
                    except ValueError:
                        pass
                    continue
                if t == "clip":
                    m = {"t": "clip", "text": unseal(self._ckey, str(m.get("d", "")))}
                if t != "p":
                    self.session.on_message(m)
        except (OSError, ValueError, ConnectionError) as e:
            self.log((tr("Connection lost: %s") if up else tr("Could not connect: %s")) % (e or type(e).__name__))
        finally:
            if claimed:
                self._q = None
                q.put(None)
                if up:
                    self.session.on_disconnected()
                    self.status("disconnected")
                with self._lock:
                    self._paired = False
            try:
                sock.close()
            except OSError:
                pass

    def _writer(self, c, q):
        """Gửi thông điệp; gộp các lần di chuyển liên tiếp để không nghẽn mạng.

        Mảnh hình/file (self._bulk) chỉ được gửi khi không còn chuột/phím chờ, mỗi lần một mảnh,
        để copy một file lớn không làm chuột bị giật."""
        bulk = self._bulk
        try:
            while True:
                try:
                    batch = [q.get(timeout=0 if bulk else 1.0)]
                except queue.Empty:
                    if bulk:
                        try:
                            c.send(bulk.popleft())
                        except IndexError:
                            pass
                    else:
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
                    if m["t"] == "_wake":
                        continue
                    if m["t"] == "m" and out and out[-1]["t"] == "m":
                        out[-1] = {"t": "m", "x": out[-1]["x"] + m["x"], "y": out[-1]["y"] + m["y"]}
                    else:
                        out.append(m)
                if out:
                    c.sock.sendall(b"".join(_dumps(m) for m in out))
        except OSError:
            try:
                c.sock.close()  # đánh thức luồng đọc
            except OSError:
                pass

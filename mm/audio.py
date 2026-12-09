"""Chia sẻ âm thanh: âm thanh của máy bật "Share sound" được chuyển sang phát ở máy kia.

Định dạng truyền qua mạng cố định: PCM 16-bit, 2 kênh xen kẽ, 48 kHz, mỗi gói ~20 ms.
Mỗi hệ điều hành cung cấp:
  Capture(on_pcm)   thu âm thanh hệ thống (và tắt tiếng ở máy này) -> gọi on_pcm(bytes) mỗi gói
  Output(jitter)    phát âm thanh lấy từ JitterBuffer ra loa mặc định
Phần chuyển đổi (float/int16, số kênh, tần số lấy mẫu) viết bằng Python thuần để không cần numpy.
"""
import sys
import threading
import time
from array import array

from .i18n import tr

RATE = 48000  # Hz, trên đường truyền
CHANNELS = 2
FRAME = 4  # byte mỗi khung trên đường truyền (2 kênh x 16-bit)
PACKET_FRAMES = 960  # 20 ms
PACKET = PACKET_FRAMES * FRAME
LITTLE = sys.byteorder == "little"


def _i16(raw):
    a = array("h")
    a.frombytes(raw[:len(raw) - len(raw) % 2])
    if not LITTLE:
        a.byteswap()
    return a


def _i16_bytes(a):
    if not LITTLE:
        a = array("h", a)
        a.byteswap()
    return a.tobytes()


def to_float(raw, kind):
    """Bytes của thiết bị -> array('f') xen kẽ. kind: 'f32' hoặc 'i16'."""
    if kind == "f32":
        a = array("f")
        a.frombytes(raw[:len(raw) - len(raw) % 4])
        return a
    return array("f", [x / 32768.0 for x in _i16(raw)])


def from_float(a, kind):
    if kind == "f32":
        return a.tobytes()
    return _i16_bytes(array("h", [32767 if x >= 1.0 else -32768 if x <= -1.0 else int(x * 32767.0) for x in a]))


def remix(a, src_ch, dst_ch):
    """Đổi số kênh của dữ liệu xen kẽ: lấy 2 kênh đầu (mono thì nhân đôi), kênh thừa để im lặng."""
    if src_ch == dst_ch:
        return a
    n = len(a) // src_ch
    left = a[0::src_ch][:n]
    right = a[1::src_ch][:n] if src_ch > 1 else left
    out = array("f", bytes(4 * n * dst_ch))
    out[0::dst_ch] = left
    if dst_ch > 1:
        out[1::dst_ch] = right
    return out


class Resampler:
    """Đổi tần số lấy mẫu (nội suy tuyến tính), giữ trạng thái giữa các gói để không bị lách tách."""

    def __init__(self, src, dst, channels=CHANNELS):
        self.step = float(src) / float(dst)
        self.ch = channels
        self.pos = 0.0
        self.prev = [0.0] * channels

    def __call__(self, a):
        ch = self.ch
        n = len(a) // ch
        if not n:
            return array("f")
        out = []
        for c in range(ch):
            xs = [self.prev[c]] + list(a[c::ch][:n])
            p = self.pos
            col = []
            step = self.step
            while p < n:
                i = int(p)
                f = p - i
                x0 = xs[i]
                col.append(x0 + (xs[i + 1] - x0) * f)
                p += step
            out.append(col)
            self.prev[c] = xs[n]
        self.pos = p - n
        m = len(out[0])
        res = array("f", bytes(4 * m * ch))
        for c in range(ch):
            res[c::ch] = array("f", out[c])
        return res


class Encoder:
    """Âm thanh thu được (định dạng thiết bị) -> các gói 20 ms định dạng đường truyền."""

    def __init__(self, kind, channels, rate):
        self.kind, self.ch = kind, channels
        self.rs = Resampler(rate, RATE) if int(rate) != RATE else None
        self.buf = bytearray()

    def feed(self, raw):
        if self.kind == "i16" and self.ch == CHANNELS and not self.rs:
            self.buf += raw[:len(raw) - len(raw) % FRAME]
        else:
            a = remix(to_float(raw, self.kind), self.ch, CHANNELS)
            if self.rs:
                a = self.rs(a)
            self.buf += from_float(a, "i16")
        out = []
        while len(self.buf) >= PACKET:
            out.append(bytes(self.buf[:PACKET]))
            del self.buf[:PACKET]
        return out


class Decoder:
    """Gói định dạng đường truyền -> bytes định dạng thiết bị phát."""

    def __init__(self, kind, channels, rate):
        self.kind, self.ch = kind, channels
        self.rs = Resampler(RATE, rate) if int(rate) != RATE else None

    def __call__(self, pcm):
        if self.kind == "i16" and self.ch == CHANNELS and not self.rs:
            return pcm[:len(pcm) - len(pcm) % FRAME]
        a = to_float(pcm, "i16")
        if self.rs:
            a = self.rs(a)
        return from_float(remix(a, CHANNELS, self.ch), self.kind)


class JitterBuffer:
    """Bộ đệm chống giật: gom đủ ~60 ms mới bắt đầu phát, giữ trễ không quá ~250 ms."""

    def __init__(self, bytes_per_frame, rate, target=0.06, limit=0.25):
        self.bpf = bytes_per_frame
        self.target = int(rate * target) * bytes_per_frame
        self.limit = int(rate * limit) * bytes_per_frame
        self.buf = bytearray()
        self.priming = True
        self.lock = threading.Lock()

    def push(self, data):
        with self.lock:
            self.buf += data
            if len(self.buf) > self.limit:  # mạng dồn gói tới một lúc: bỏ phần cũ, trễ về mức thấp
                del self.buf[:len(self.buf) - self.target]

    def pull(self, n):
        """Lấy đúng n byte (thiếu thì bù im lặng)."""
        with self.lock:
            if self.priming:
                if len(self.buf) < self.target:
                    return bytes(n)
                self.priming = False
            out = bytes(self.buf[:n])
            del self.buf[:n]
            if len(out) < n:
                self.priming = True
                out += bytes(n - len(out))
            return out

    def level(self):
        with self.lock:
            return len(self.buf)


class Player:
    """Nhận gói âm thanh từ máy kia và phát. Tự mở loa khi có âm thanh, tự đóng khi im lặng lâu."""

    IDLE = 3.0  # giây không nhận được gì thì đóng thiết bị phát

    def __init__(self, open_output, log=print):
        self.open_output = open_output  # hàm () -> Output (chưa start)
        self.log = log
        self.out = None
        self.decode = None
        self.jitter = None
        self.last = 0.0
        self.failed = False
        self.lock = threading.Lock()

    def feed(self, pcm):
        with self.lock:
            self.last = time.monotonic()
            if self.out is None:
                if self.failed:
                    return
                try:
                    out = self.open_output()
                    kind, ch, rate = out.format()
                    self.jitter = JitterBuffer(ch * (4 if kind == "f32" else 2), rate)
                    self.decode = Decoder(kind, ch, rate)
                    out.start(self.jitter)
                except Exception as e:
                    self.failed = True
                    self.log(tr("Sound: cannot play sound here: %r") % (e,))
                    return
                self.out = out
                threading.Thread(target=self._idle_watch, args=(out,), daemon=True, name="mm-sound-idle").start()
            decode, jitter = self.decode, self.jitter
        jitter.push(decode(pcm))

    def _idle_watch(self, out):
        while True:
            time.sleep(0.5)
            with self.lock:
                if self.out is not out:
                    return
                if time.monotonic() - self.last > self.IDLE:
                    self.out = None
                    break
        out.stop()

    def close(self):
        with self.lock:
            out, self.out = self.out, None
            self.failed = False
        if out:
            out.stop()


def is_silent(pcm):
    return pcm == bytes(len(pcm))


def platform_audio():
    """(Capture hoặc None, Output hoặc None) của hệ điều hành này."""
    try:
        if sys.platform == "darwin":
            from . import audio_mac as m
        elif sys.platform == "win32":
            from . import audio_win as m
        else:
            return None, None
    except Exception:
        return None, None
    if not m.supported():
        return None, None
    return (m.Capture if m.capture_supported() else None), m.Output

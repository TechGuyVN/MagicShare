"""Âm thanh trên Windows: WASAPI qua ctypes (không cần thư viện ngoài).

Thu: "loopback" của loa mặc định (đúng thứ đang phát ra loa), đồng thời tắt tiếng loa máy này
trong lúc chia sẻ để âm thanh *chuyển* sang máy kia. Trạng thái tắt tiếng được trả lại khi dừng;
nếu app bị tắt ngang, lần chạy sau sẽ tự bật lại tiếng (nhờ tệp đánh dấu).
Phát: một luồng WASAPI chế độ chia sẻ trên loa mặc định.
"""
import ctypes
import os
import threading
import time
import uuid

from .audio import Encoder, is_silent
from .paths import data_dir

c_void_p, u32, u16 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint16
_ole32 = ctypes.WinDLL("ole32") if hasattr(ctypes, "WinDLL") else None

CLSCTX_ALL = 0x17
COINIT_MULTITHREADED = 0
E_RENDER, E_CONSOLE = 0, 0
LOOPBACK = 0x00020000
BUFFER_SILENT = 0x2
BUFFER_100NS = 2000000  # 200 ms
OUT_TARGET = 0.04  # giây âm thanh luôn nằm sẵn trong bộ đệm của loa
WAVE_FORMAT_PCM, WAVE_FORMAT_FLOAT, WAVE_FORMAT_EXTENSIBLE = 1, 3, 0xFFFE
MUTE_MARK = "sound-muted"


class _GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]


def _guid(s):
    g = _GUID()
    ctypes.memmove(ctypes.byref(g), uuid.UUID(s).bytes_le, 16)
    return g


CLSID_ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_AUDIO_CLIENT = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_CAPTURE_CLIENT = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
IID_RENDER_CLIENT = _guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")
IID_ENDPOINT_VOLUME = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
SUBTYPE_FLOAT = uuid.UUID("00000003-0000-0010-8000-00AA00389B71").bytes_le
SUBTYPE_PCM = uuid.UUID("00000001-0000-0010-8000-00AA00389B71").bytes_le


def _call(obj, index, *args):
    """Gọi phương thức thứ `index` trong vtable của đối tượng COM. args: (kiểu, giá trị)."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *[t for t, _ in args])(vtbl[index])
    hr = fn(obj, *[v for _, v in args])
    if hr < 0:
        raise OSError("WASAPI error 0x%08X" % (hr & 0xFFFFFFFF))
    return hr


def _release(obj):
    if obj:
        try:
            _call(obj, 2)
        except OSError:
            pass


def _com_init():
    _ole32.CoInitializeEx(None, COINIT_MULTITHREADED)


def _device():
    _com_init()
    enum = c_void_p()
    hr = _ole32.CoCreateInstance(ctypes.byref(CLSID_ENUMERATOR), None, CLSCTX_ALL,
                                 ctypes.byref(IID_ENUMERATOR), ctypes.byref(enum))
    if hr < 0:
        raise OSError("cannot open the audio system (0x%08X)" % (hr & 0xFFFFFFFF))
    try:
        dev = c_void_p()
        _call(enum, 4, (ctypes.c_int, E_RENDER), (ctypes.c_int, E_CONSOLE), (ctypes.POINTER(c_void_p), ctypes.byref(dev)))
        return dev
    finally:
        _release(enum)


def _activate(dev, iid):
    out = c_void_p()
    _call(dev, 3, (ctypes.POINTER(_GUID), ctypes.byref(iid)), (u32, CLSCTX_ALL), (c_void_p, None),
          (ctypes.POINTER(c_void_p), ctypes.byref(out)))
    return out


class _Stream:
    """IAudioClient trên loa mặc định, dùng định dạng trộn của hệ thống."""

    def __init__(self, flags):
        self.dev = _device()
        self.client = _activate(self.dev, IID_AUDIO_CLIENT)
        pwfx = c_void_p()
        _call(self.client, 8, (ctypes.POINTER(c_void_p), ctypes.byref(pwfx)))
        try:
            raw = ctypes.string_at(pwfx, 18)
            tag = int.from_bytes(raw[0:2], "little")
            self.channels = int.from_bytes(raw[2:4], "little")
            self.rate = int.from_bytes(raw[4:8], "little")
            self.block = int.from_bytes(raw[12:14], "little")
            bits = int.from_bytes(raw[14:16], "little")
            if tag == WAVE_FORMAT_EXTENSIBLE:
                sub = ctypes.string_at(pwfx.value + 24, 16)
                tag = WAVE_FORMAT_FLOAT if sub == SUBTYPE_FLOAT else WAVE_FORMAT_PCM if sub == SUBTYPE_PCM else 0
            if tag == WAVE_FORMAT_FLOAT and bits == 32:
                self.kind = "f32"
            elif tag == WAVE_FORMAT_PCM and bits == 16:
                self.kind = "i16"
            else:
                raise OSError("unsupported audio format (%d-bit)" % bits)
            _call(self.client, 3, (ctypes.c_int, 0), (u32, flags), (ctypes.c_int64, BUFFER_100NS),
                  (ctypes.c_int64, 0), (c_void_p, pwfx), (c_void_p, None))
        finally:
            _ole32.CoTaskMemFree(pwfx)

    def service(self, iid):
        out = c_void_p()
        _call(self.client, 14, (ctypes.POINTER(_GUID), ctypes.byref(iid)), (ctypes.POINTER(c_void_p), ctypes.byref(out)))
        return out

    def close(self, *extra):
        for obj in extra + (self.client, self.dev):
            _release(obj)


def supported():
    return _ole32 is not None


def capture_supported():
    return supported()


def _mark_path():
    return os.path.join(data_dir(), MUTE_MARK)


class Capture:
    def __init__(self, on_pcm, log=print):
        self.on_pcm = on_pcm
        self.log = log
        self.stop_evt = threading.Event()
        self.ready = threading.Event()
        self.error = None
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="mm-sound-cap")
        self.thread.start()
        self.ready.wait(5)
        if self.error:
            raise self.error

    def _run(self):
        s = cap = vol = None
        was_muted = None
        try:
            s = _Stream(LOOPBACK)
            cap = s.service(IID_CAPTURE_CLIENT)
            enc = Encoder(s.kind, s.channels, s.rate)
            try:
                vol = _activate(s.dev, IID_ENDPOINT_VOLUME)
                m = ctypes.c_int()
                _call(vol, 15, (ctypes.POINTER(ctypes.c_int), ctypes.byref(m)))
                # Tệp đánh dấu còn đó = lần trước app tắt ngang lúc đang tắt tiếng loa.
                was_muted = bool(m.value) and not os.path.exists(_mark_path())
                _call(vol, 14, (ctypes.c_int, 1), (c_void_p, None))
                open(_mark_path(), "w").close()
            except OSError as e:
                self.log("Sound: cannot mute this machine's speakers: %s" % e)
            _call(s.client, 10)  # Start
        except Exception as e:
            self.error = e
            self.ready.set()
            if s:
                s.close(*(x for x in (cap, vol) if x))
            return
        self.ready.set()
        data, frames, flags = c_void_p(), u32(), u32()
        n = u32()
        try:
            while not self.stop_evt.wait(0.01):
                while True:
                    _call(cap, 5, (ctypes.POINTER(u32), ctypes.byref(n)))
                    if not n.value:
                        break
                    _call(cap, 3, (ctypes.POINTER(c_void_p), ctypes.byref(data)), (ctypes.POINTER(u32), ctypes.byref(frames)),
                          (ctypes.POINTER(u32), ctypes.byref(flags)), (c_void_p, None), (c_void_p, None))
                    size = frames.value * s.block
                    raw = bytes(size) if flags.value & BUFFER_SILENT or not data.value else ctypes.string_at(data, size)
                    _call(cap, 4, (u32, frames.value))
                    for pkt in enc.feed(raw):
                        if not is_silent(pkt):
                            self.on_pcm(pkt)
        except Exception as e:
            self.log("Sound capture error: %r" % (e,))
        finally:
            try:
                _call(s.client, 11)  # Stop
            except OSError:
                pass
            if vol and was_muted is not None:
                try:
                    _call(vol, 14, (ctypes.c_int, 1 if was_muted else 0), (c_void_p, None))
                    os.remove(_mark_path())
                except OSError:
                    pass
            s.close(*(x for x in (cap, vol) if x))

    def stop(self):
        self.stop_evt.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)


def unmute_after_crash():
    """Lần trước app bị tắt ngang khi đang tắt tiếng loa: bật lại tiếng."""
    if not supported() or not os.path.exists(_mark_path()):
        return
    dev = vol = None
    try:
        dev = _device()
        vol = _activate(dev, IID_ENDPOINT_VOLUME)
        _call(vol, 14, (ctypes.c_int, 0), (c_void_p, None))
        os.remove(_mark_path())
    except OSError:
        pass
    finally:
        _release(vol)
        _release(dev)


class Output:
    def __init__(self):
        self.s = _Stream(0)
        self.render = self.s.service(IID_RENDER_CLIENT)
        self.stop_evt = threading.Event()
        self.thread = None

    def format(self):
        return self.s.kind, self.s.channels, self.s.rate

    def start(self, jitter):
        self.jitter = jitter
        self.thread = threading.Thread(target=self._run, daemon=True, name="mm-sound-out")
        self.thread.start()

    def _run(self):
        _com_init()
        s, render = self.s, self.render
        size = u32()
        _call(s.client, 4, (ctypes.POINTER(u32), ctypes.byref(size)))
        target = min(size.value, int(s.rate * OUT_TARGET))
        pad, data = u32(), c_void_p()
        try:
            _call(s.client, 10)  # Start
            while not self.stop_evt.wait(0.005):
                _call(s.client, 6, (ctypes.POINTER(u32), ctypes.byref(pad)))
                want = target - pad.value
                if want <= 0:
                    continue
                _call(render, 3, (u32, want), (ctypes.POINTER(c_void_p), ctypes.byref(data)))
                ctypes.memmove(data, self.jitter.pull(want * s.block), want * s.block)
                _call(render, 4, (u32, want), (u32, 0))
        except Exception:
            pass
        finally:
            try:
                _call(s.client, 11)
            except OSError:
                pass
            s.close(render)

    def stop(self):
        self.stop_evt.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)

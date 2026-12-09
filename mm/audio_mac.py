"""Âm thanh trên macOS (Core Audio qua ctypes; CATapDescription qua pyobjc).

Thu: "process tap" toàn hệ thống (macOS 14.2+) với chế độ tắt tiếng khi đang thu, nên âm thanh
được *chuyển* hẳn sang máy kia chứ không phát ở cả hai nơi. Tap loại trừ chính tiến trình này để
âm thanh nhận từ máy kia không bị thu vòng lại. Cần quyền "System Audio Recording".
Phát: một IOProc trên thiết bị ra mặc định.
"""
import ctypes
import ctypes.util
import os
import queue
import threading
import uuid
from array import array

from .audio import Encoder, is_silent


def _fourcc(s):
    return int.from_bytes(s.encode("ascii"), "big")


GLOBAL, OUTPUT = _fourcc("glob"), _fourcc("outp")
DEFAULT_OUTPUT = _fourcc("dOut")
STREAM_FORMAT = _fourcc("sfmt")
TAP_FORMAT = _fourcc("tfmt")
PID_TO_PROCESS = _fourcc("id2p")
SYSTEM_OBJECT = 1
MUTED_WHEN_TAPPED = 2  # CATapMutedWhenTapped
FLAG_FLOAT, FLAG_NON_INTERLEAVED = 0x1, 0x20

u32 = ctypes.c_uint32


class _Addr(ctypes.Structure):
    _fields_ = [("selector", u32), ("scope", u32), ("element", u32)]


class _ASBD(ctypes.Structure):
    _fields_ = [("rate", ctypes.c_double), ("format", u32), ("flags", u32), ("bytes_per_packet", u32),
                ("frames_per_packet", u32), ("bytes_per_frame", u32), ("channels", u32), ("bits", u32),
                ("reserved", u32)]


class _Buffer(ctypes.Structure):
    _fields_ = [("channels", u32), ("size", u32), ("data", ctypes.c_void_p)]


class _BufferList(ctypes.Structure):
    _fields_ = [("count", u32), ("buffers", _Buffer * 16)]


_IOProc = ctypes.CFUNCTYPE(ctypes.c_int32, u32, ctypes.c_void_p, ctypes.POINTER(_BufferList), ctypes.c_void_p,
                           ctypes.POINTER(_BufferList), ctypes.c_void_p, ctypes.c_void_p)

_ca = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))
_ca.AudioObjectGetPropertyData.argtypes = [u32, ctypes.POINTER(_Addr), u32, ctypes.c_void_p,
                                           ctypes.POINTER(u32), ctypes.c_void_p]
_ca.AudioDeviceCreateIOProcID.argtypes = [u32, _IOProc, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_ca.AudioDeviceDestroyIOProcID.argtypes = [u32, ctypes.c_void_p]
_ca.AudioDeviceStart.argtypes = [u32, ctypes.c_void_p]
_ca.AudioDeviceStop.argtypes = [u32, ctypes.c_void_p]
try:
    _ca.AudioHardwareCreateProcessTap.argtypes = [ctypes.c_void_p, ctypes.POINTER(u32)]
    _ca.AudioHardwareDestroyProcessTap.argtypes = [u32]
    _ca.AudioHardwareCreateAggregateDevice.argtypes = [ctypes.c_void_p, ctypes.POINTER(u32)]
    _ca.AudioHardwareDestroyAggregateDevice.argtypes = [u32]
    _HAS_TAP = True
except AttributeError:  # macOS cũ hơn 14.2
    _HAS_TAP = False


def _check(status, what):
    if status:
        code = status.to_bytes(4, "big", signed=True)
        name = code.decode("ascii") if all(32 <= c < 127 for c in code) else str(status)
        raise OSError("%s failed (%s)" % (what, name))


def _get(obj, selector, out, scope=GLOBAL, qualifier=None):
    size = u32(ctypes.sizeof(out))
    q, qs = (ctypes.byref(qualifier), ctypes.sizeof(qualifier)) if qualifier is not None else (None, 0)
    _check(_ca.AudioObjectGetPropertyData(obj, ctypes.byref(_Addr(selector, scope, 0)), qs, q,
                                          ctypes.byref(size), ctypes.byref(out)), "AudioObjectGetPropertyData")
    return out


def _kind(fmt):
    if fmt.flags & FLAG_FLOAT and fmt.bits == 32:
        return "f32"
    if not fmt.flags & FLAG_FLOAT and fmt.bits == 16:
        return "i16"
    raise OSError("unsupported audio format (%d-bit, flags 0x%x)" % (fmt.bits, fmt.flags))


def supported():
    return True


def capture_supported():
    if not _HAS_TAP:
        return False
    try:
        import objc
        objc.lookUpClass("CATapDescription")
        return True
    except Exception:
        return False


class Capture:
    """Thu toàn bộ âm thanh hệ thống (trừ chính app này) và tắt tiếng loa máy này trong lúc thu."""

    def __init__(self, on_pcm, log=print):
        self.on_pcm = on_pcm
        self.log = log
        self.tap = self.agg = 0
        self.proc_id = None
        self._proc = _IOProc(self._io)  # giữ tham chiếu, kẻo bị thu gom khi Core Audio còn gọi
        self._q = queue.Queue(maxsize=200)
        self._desc = None

    def _exclude(self):
        try:
            obj = _get(SYSTEM_OBJECT, PID_TO_PROCESS, u32(), qualifier=ctypes.c_int32(os.getpid())).value
            return [obj] if obj else []
        except OSError:
            return []

    def start(self):
        import objc
        from Foundation import NSDictionary
        Tap = objc.lookUpClass("CATapDescription")
        desc = Tap.alloc().initStereoGlobalTapButExcludeProcesses_(self._exclude())
        desc.setPrivate_(True)
        desc.setMuteBehavior_(MUTED_WHEN_TAPPED)
        self._desc = desc
        tap = u32()
        _check(_ca.AudioHardwareCreateProcessTap(objc.pyobjc_id(desc), ctypes.byref(tap)), "create audio tap")
        self.tap = tap.value
        fmt = _get(self.tap, TAP_FORMAT, _ASBD())
        self.encoder = Encoder(_kind(fmt), int(fmt.channels), fmt.rate)
        spec = NSDictionary.dictionaryWithDictionary_({
            "name": "MagicShare sound", "uid": "vn.magicshare.tap." + str(uuid.uuid4()),
            "private": True, "stacked": False, "tapautostart": True,
            "taps": [{"uid": str(desc.UUID().UUIDString()), "drift": True}],
        })
        agg = u32()
        _check(_ca.AudioHardwareCreateAggregateDevice(objc.pyobjc_id(spec), ctypes.byref(agg)), "create audio device")
        self.agg = agg.value
        pid = ctypes.c_void_p()
        _check(_ca.AudioDeviceCreateIOProcID(self.agg, self._proc, None, ctypes.byref(pid)), "create audio callback")
        self.proc_id = pid
        threading.Thread(target=self._worker, daemon=True, name="mm-sound-cap").start()
        _check(_ca.AudioDeviceStart(self.agg, self.proc_id), "start audio capture")

    def _io(self, dev, now, inp, in_time, out, out_time, client):
        try:
            bl = inp.contents
            if bl.count == 1:
                b = bl.buffers[0]
                self._q.put_nowait(ctypes.string_at(b.data, b.size))
            elif bl.count >= 2:  # mỗi kênh một bộ đệm: ghép xen kẽ 2 kênh đầu
                left = array("f", ctypes.string_at(bl.buffers[0].data, bl.buffers[0].size))
                right = array("f", ctypes.string_at(bl.buffers[1].data, bl.buffers[1].size))
                n = min(len(left), len(right))
                a = array("f", bytes(8 * n))
                a[0::2], a[1::2] = left[:n], right[:n]
                self._q.put_nowait(a.tobytes())
        except Exception:
            pass  # đầy hàng đợi (luồng xử lý chậm): bỏ gói này
        return 0

    def _worker(self):
        q = self._q
        while True:
            raw = q.get()
            if raw is None:
                return
            try:
                for pkt in self.encoder.feed(raw):
                    if not is_silent(pkt):
                        self.on_pcm(pkt)
            except Exception as e:
                self.log("Sound capture error: %r" % (e,))

    def stop(self):
        if self.proc_id is not None:
            _ca.AudioDeviceStop(self.agg, self.proc_id)
            _ca.AudioDeviceDestroyIOProcID(self.agg, self.proc_id)
            self.proc_id = None
        if self.agg:
            _ca.AudioHardwareDestroyAggregateDevice(self.agg)
            self.agg = 0
        if self.tap:
            _ca.AudioHardwareDestroyProcessTap(self.tap)
            self.tap = 0
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass


class Output:
    """Phát ra loa mặc định của máy này."""

    def __init__(self):
        self.dev = _get(SYSTEM_OBJECT, DEFAULT_OUTPUT, u32()).value
        fmt = _get(self.dev, STREAM_FORMAT, _ASBD(), scope=OUTPUT)
        self.kind = _kind(fmt)
        self.rate = fmt.rate
        self.split = bool(fmt.flags & FLAG_NON_INTERLEAVED)
        self.channels = 2 if self.split else int(fmt.channels)
        self.size = 4 if self.kind == "f32" else 2
        self.jitter = None
        self.proc_id = None
        self._proc = _IOProc(self._io)

    def format(self):
        return self.kind, self.channels, self.rate

    def start(self, jitter):
        self.jitter = jitter
        pid = ctypes.c_void_p()
        _check(_ca.AudioDeviceCreateIOProcID(self.dev, self._proc, None, ctypes.byref(pid)), "create audio output")
        self.proc_id = pid
        _check(_ca.AudioDeviceStart(self.dev, self.proc_id), "start audio output")

    def _io(self, dev, now, inp, in_time, out, out_time, client):
        try:
            bl = out.contents
            if bl.count == 1 and not self.split:
                b = bl.buffers[0]
                ctypes.memmove(b.data, self.jitter.pull(b.size), b.size)
            elif bl.count >= 1:  # mỗi kênh một bộ đệm (chỉ gặp với float)
                frames = bl.buffers[0].size // self.size
                a = array("f", self.jitter.pull(frames * self.size * 2))
                chans = (a[0::2], a[1::2])
                for i in range(bl.count):
                    b = bl.buffers[i]
                    data = chans[i].tobytes() if i < 2 else bytes(b.size)
                    ctypes.memmove(b.data, data, min(b.size, len(data)))
        except Exception:
            pass
        return 0

    def stop(self):
        if self.proc_id is not None:
            _ca.AudioDeviceStop(self.dev, self.proc_id)
            _ca.AudioDeviceDestroyIOProcID(self.dev, self.proc_id)
            self.proc_id = None

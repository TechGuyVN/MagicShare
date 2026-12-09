"""Backend macOS: CGEventTap + CGEventPost (cần pyobjc-framework-Quartz).

Toạ độ trên macOS tính bằng "point" (không phải pixel Retina), gốc ở góc trên-trái
màn hình chính, giống Windows.
"""
import ctypes
import ctypes.util
import os
import subprocess
import sys
import time

import Quartz as Q

from .core import NeedsRestart
from .i18n import tr
from .keys import mac_tables

try:
    from AppKit import (NSBitmapImageFileTypeBMP, NSBitmapImageFileTypePNG, NSBitmapImageRep, NSPasteboard,
                        NSPasteboardTypePNG, NSPasteboardTypeString, NSPasteboardTypeTIFF,
                        NSPasteboardURLReadingFileURLsOnlyKey)
    from Foundation import NSURL, NSData
except ImportError:  # thiếu AppKit thì chỉ mất tính năng clipboard
    NSPasteboard = None

MAGIC = 0x4D4D5345  # đánh dấu sự kiện do chính app này bơm vào

MOVE_TYPES = (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDragged,
              Q.kCGEventRightMouseDragged, Q.kCGEventOtherMouseDragged)
DOWN_TYPES = (Q.kCGEventLeftMouseDown, Q.kCGEventRightMouseDown, Q.kCGEventOtherMouseDown)
UP_TYPES = (Q.kCGEventLeftMouseUp, Q.kCGEventRightMouseUp, Q.kCGEventOtherMouseUp)
BUTTON_NUM = {"left": 0, "right": 1, "middle": 2, "x1": 3, "x2": 4}
BUTTON_NAME = {v: k for k, v in BUTTON_NUM.items()}
# tên nút -> (loại sự kiện nhấn, nhả, kéo)
BUTTON_EVENTS = {
    "left": (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGEventLeftMouseDragged),
    "right": (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGEventRightMouseDragged),
}
OTHER_EVENTS = (Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp, Q.kCGEventOtherMouseDragged)
KEY_TYPES = (Q.kCGEventKeyDown, Q.kCGEventKeyUp, Q.kCGEventFlagsChanged)
CAPSLOCK = 57
# keycode phím bổ trợ -> cờ chung (để gắn vào sự kiện bơm) và cờ riêng trái/phải (để biết nhấn hay nhả)
MOD_FLAG = {56: 0x20000, 60: 0x20000, 59: 0x40000, 62: 0x40000,
            58: 0x80000, 61: 0x80000, 55: 0x100000, 54: 0x100000}
MOD_DEVICE_BIT = {59: 0x1, 56: 0x2, 60: 0x4, 55: 0x8, 54: 0x10, 58: 0x20, 61: 0x40, 62: 0x2000}
ALL_MODS = 0x20000 | 0x40000 | 0x80000 | 0x100000
LINES_PER_NOTCH = 3.0  # 1 nấc cuộn trên Windows ~ 3 dòng
PIXELS_PER_LINE = 10.0

PERMISSION_HELP = (  # khoá dịch là chính chuỗi này
    "No permission to control the mouse/keyboard. Turn on MagicShare (or Terminal / the app running this command) in:\n"
    "  System Settings > Privacy & Security > Accessibility\n"
    "  System Settings > Privacy & Security > Input Monitoring")

SETTINGS_URL = "x-apple.systempreferences:com.apple.preference.security?"
PERMISSIONS = (
    # (tên, hàm kiểm tra, hàm xin quyền, trang trong System Settings)
    ("Accessibility", Q.CGPreflightPostEventAccess, Q.CGRequestPostEventAccess, "Privacy_Accessibility"),
    ("Input Monitoring", Q.CGPreflightListenEventAccess, Q.CGRequestListenEventAccess, "Privacy_ListenEvent"),
)
PERMISSION_POLL = 1.0  # giây giữa hai lần thử tạo lại event tap
PROBE_EVERY = 3.0  # giây giữa hai lần hỏi một tiến trình mới xem quyền đã có chưa
PROBE_MASK = 0
for _t in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventKeyDown):
    PROBE_MASK |= Q.CGEventMaskBit(_t)


try:
    _hiservices = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
    _hiservices.AXIsProcessTrusted.restype = ctypes.c_bool
except (OSError, AttributeError):
    _hiservices = None
TRUST_CHECK_EVERY = 1.0  # giây giữa hai lần kiểm tra quyền Accessibility còn được bật không


def still_trusted():
    """Quyền Accessibility của tiến trình này còn bật không (đọc trực tiếp, không bị nhớ đệm).

    Tắt quyền khi event tap đang chặn sự kiện có thể làm treo chuột và bàn phím của cả máy,
    nên phải phát hiện thật nhanh để gỡ tap ra."""
    if _hiservices is None:
        return True
    try:
        return bool(_hiservices.AXIsProcessTrusted())
    except Exception:
        return True


def _can_create_tap():
    tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionDefault,
                             PROBE_MASK, lambda proxy, etype, event, refcon: event, None)
    if tap is None:
        return False
    Q.CGEventTapEnable(tap, False)
    return True


def probe_main():
    """Chạy trong tiến trình con (quyền đọc mới nhất): in JSON quyền còn thiếu và thoát 0 nếu đủ hết."""
    import json
    missing = [p[0] for p in PERMISSIONS if not p[1]()]
    for name, _, request, _ in PERMISSIONS:
        if name in missing:
            request()  # đảm bảo app có mặt trong danh sách của System Settings
    tap = _can_create_tap()
    print(json.dumps({"missing": missing, "tap": tap}), flush=True)
    sys.exit(0 if tap and not missing else 1)


def probe_command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--perm-probe"]  # xem app.py
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [sys.executable, "-c", "import sys; sys.path.insert(0, %r); "
            "from mm.mac import probe_main; probe_main()" % root]


def probe():
    """Hỏi một tiến trình mới: macOS chỉ áp dụng quyền vừa cấp (nhất là Input Monitoring) cho
    tiến trình mở sau đó, nên không tin kết quả kiểm tra trong tiến trình đang chạy.
    Trả về (đủ quyền chưa, danh sách tên quyền còn thiếu hoặc None nếu không hỏi được)."""
    import json
    try:
        r = subprocess.run(probe_command(), capture_output=True, text=True, timeout=10)
        info = json.loads(r.stdout.strip().splitlines()[-1])
        return r.returncode == 0, list(info.get("missing", []))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return False, None


def missing_permissions():
    return [p for p in PERMISSIONS if not p[1]()]


def show_missing(names, log):
    """Báo quyền còn thiếu và mở trang System Settings của quyền đầu tiên trong số đó."""
    log(tr("Requesting permission: %s.\n%s\nThe app continues automatically once access is granted.")
        % (", ".join(names), tr(PERMISSION_HELP)))
    pane = {p[0]: p[3] for p in PERMISSIONS}.get(names[0])
    if pane:
        try:
            subprocess.Popen(["open", SETTINGS_URL + pane], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def request_permissions(log):
    """Hiện hộp thoại xin quyền của macOS cho mọi quyền còn thiếu và mở trang cài đặt tương ứng.

    macOS chỉ tự hiện hộp thoại ở lần xin đầu tiên, nên luôn mở thêm System Settings
    để người dùng bật được công tắc. Trả về danh sách tên quyền còn thiếu."""
    for name, _, request, _ in missing_permissions():
        request()  # thêm app vào danh sách trong System Settings và hiện hộp thoại (lần đầu)
    missing = [m[0] for m in missing_permissions()]
    if missing:
        show_missing(missing, log)
    return missing


class MacBackend:
    def __init__(self, ctrl_is_cmd=True, pasteboard=None):
        self._pasteboard = pasteboard  # None = clipboard chung của hệ thống (test truyền một bản riêng)
        self._name_to_mac, self._mac_to_name = mac_tables(ctrl_is_cmd)
        self._mods = set()  # keycode các phím bổ trợ đang được bơm giữ
        self._keys_down = set()
        self._caps = False
        self._session = None
        self._tap = None
        self._bounds = None
        self._bounds_at = 0.0
        self._grabbed = False
        self._park = None
        self._pos = (0.0, 0.0)  # vị trí bơm gần nhất
        self._down = []  # các nút đang được bơm giữ
        self._click = (0.0, None, (0.0, 0.0), 0)  # (thời điểm, nút, vị trí, số lần)
        self._wheel = [0.0, 0.0]

    def bounds(self):
        now = time.monotonic()
        if self._bounds is None or now - self._bounds_at > 2.0:
            err, ids, n = Q.CGGetActiveDisplayList(16, None, None)
            rects = [Q.CGDisplayBounds(d) for d in list(ids)[:n]] or [Q.CGDisplayBounds(Q.CGMainDisplayID())]
            l = min(r.origin.x for r in rects)
            t = min(r.origin.y for r in rects)
            rr = max(r.origin.x + r.size.width for r in rects)
            b = max(r.origin.y + r.size.height for r in rects)
            self._bounds, self._bounds_at = (l, t, rr, b), now
        return self._bounds

    def any_button_down(self):
        return any(Q.CGEventSourceButtonState(Q.kCGEventSourceStateHIDSystemState, i) for i in range(5))

    def _cursor(self):
        p = Q.CGEventGetLocation(Q.CGEventCreate(None))
        return (p.x, p.y)

    # -------------------------------------------------------------- clipboard
    def _pb(self):
        return self._pasteboard or NSPasteboard.generalPasteboard()

    def clipboard_seq(self):
        if NSPasteboard is None:
            raise RuntimeError(tr("AppKit is missing (pip3 install pyobjc-framework-Cocoa)"))
        return self._pb().changeCount()

    def get_clipboard(self):
        """Trả về chữ trong clipboard, hoặc None nếu không phải chữ."""
        pb = self._pb()
        types = [str(t) for t in (pb.types() or [])]
        # Trình quản lý mật khẩu đánh dấu dữ liệu nhạy cảm bằng các kiểu này: không đồng bộ.
        if "org.nspasteboard.ConcealedType" in types or "org.nspasteboard.TransientType" in types:
            return None
        s = pb.stringForType_(NSPasteboardTypeString)
        return str(s).replace("\r\n", "\n") if s is not None else None

    def set_clipboard(self, text):
        pb = self._pb()
        pb.clearContents()
        pb.setString_forType_(text, NSPasteboardTypeString)

    def _private(self, pb):
        types = [str(t) for t in (pb.types() or [])]
        return "org.nspasteboard.ConcealedType" in types or "org.nspasteboard.TransientType" in types

    def get_clipboard_files(self):
        """Đường dẫn các file/thư mục đang được copy (Finder), hoặc [] nếu không có."""
        pb = self._pb()
        if self._private(pb):
            return []
        urls = pb.readObjectsForClasses_options_([NSURL], {NSPasteboardURLReadingFileURLsOnlyKey: True}) or []
        return [str(u.path()) for u in urls if u.path()]

    def set_clipboard_files(self, paths):
        pb = self._pb()
        pb.clearContents()
        pb.writeObjects_([NSURL.fileURLWithPath_(p) for p in paths])

    def get_clipboard_image(self):
        """Hình trong clipboard dưới dạng file BMP (định dạng truyền qua mạng), hoặc None."""
        pb = self._pb()
        if self._private(pb):
            return None
        data = pb.dataForType_(NSPasteboardTypePNG) or pb.dataForType_(NSPasteboardTypeTIFF)
        if data is None:
            return None
        rep = NSBitmapImageRep.imageRepWithData_(data)
        bmp = rep.representationUsingType_properties_(NSBitmapImageFileTypeBMP, {}) if rep else None
        return bytes(bmp) if bmp is not None else None

    def set_clipboard_image(self, bmp):
        rep = NSBitmapImageRep.imageRepWithData_(NSData.dataWithBytes_length_(bmp, len(bmp)))
        if rep is None:
            raise ValueError("unreadable image")
        png = rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, {})
        pb = self._pb()
        pb.clearContents()
        pb.setData_forType_(png, NSPasteboardTypePNG)
        pb.setData_forType_(rep.TIFFRepresentation(), NSPasteboardTypeTIFF)

    # ------------------------------------------------------------- giữ chuột
    def grab(self):
        self._park = self._cursor()
        Q.CGAssociateMouseAndMouseCursorPosition(False)  # tách chuột khỏi con trỏ
        self._grabbed = True

    def ungrab(self, pos):
        self._grabbed = False
        if pos:
            Q.CGWarpMouseCursorPosition((float(pos[0]), float(pos[1])))
        Q.CGAssociateMouseAndMouseCursorPosition(True)

    def _hold(self, x, y):
        """Nếu con trỏ vẫn trôi (tách chuột không có tác dụng) thì kéo nó về chỗ cũ."""
        px, py = self._park
        if abs(x - px) > 1 or abs(y - py) > 1:
            Q.CGWarpMouseCursorPosition((px, py))
            Q.CGAssociateMouseAndMouseCursorPosition(True)  # huỷ khoảng trễ 0.25s sau khi warp
            Q.CGAssociateMouseAndMouseCursorPosition(False)

    # ------------------------------------------------------------ bơm sự kiện
    def _flags(self):
        """Phím bổ trợ do máy kia giữ + phím bổ trợ đang giữ thật trên máy này."""
        f = Q.CGEventSourceFlagsState(Q.kCGEventSourceStateHIDSystemState) & ALL_MODS
        for kc in self._mods:
            f |= MOD_FLAG[kc]
        if self._caps:
            f |= 0x10000
        return f

    def _post(self, ev, flags=None):
        Q.CGEventSetFlags(ev, self._flags() if flags is None else flags)
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MAGIC)
        Q.CGEventPost(Q.kCGHIDEventTap, ev)

    def key(self, name, down):
        kc = self._name_to_mac.get(name)
        if kc is None:
            return
        if kc == CAPSLOCK:
            if down:
                self._caps = not self._caps
            return
        ev = Q.CGEventCreateKeyboardEvent(None, kc, bool(down))
        if kc in MOD_FLAG:
            (self._mods.add if down else self._mods.discard)(kc)
            Q.CGEventSetType(ev, Q.kCGEventFlagsChanged)
        else:
            if down and kc in self._keys_down:
                Q.CGEventSetIntegerValueField(ev, Q.kCGKeyboardEventAutorepeat, 1)
            (self._keys_down.add if down else self._keys_down.discard)(kc)
        self._post(ev)

    def type_text(self, text):
        n = len(text.encode("utf-16-le")) // 2
        for down in (True, False):
            ev = Q.CGEventCreateKeyboardEvent(None, 0, down)
            Q.CGEventKeyboardSetUnicodeString(ev, n, text)
            self._post(ev, 0)

    def move_to(self, x, y):
        ox, oy = self._pos
        self._pos = (float(x), float(y))
        if self._down:
            name = self._down[0]
            etype = BUTTON_EVENTS.get(name, OTHER_EVENTS)[2]
        else:
            name, etype = "left", Q.kCGEventMouseMoved
        ev = Q.CGEventCreateMouseEvent(None, etype, self._pos, BUTTON_NUM[name])
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventDeltaX, int(round(x - ox)))
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventDeltaY, int(round(y - oy)))
        if self._down:
            Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, self._click[3])
        self._post(ev)

    def button(self, name, down):
        if name not in BUTTON_NUM:
            return
        now = time.monotonic()
        if down:
            # macOS không tự nhận biết double-click từ sự kiện bơm vào, phải tự đếm.
            t0, last, (lx, ly), n = self._click
            near = abs(self._pos[0] - lx) < 5 and abs(self._pos[1] - ly) < 5
            n = n + 1 if (last == name and now - t0 < 0.5 and near) else 1
            self._click = (now, name, self._pos, n)
            if name not in self._down:
                self._down.append(name)
        elif name in self._down:
            self._down.remove(name)
        etype = BUTTON_EVENTS.get(name, OTHER_EVENTS)[0 if down else 1]
        ev = Q.CGEventCreateMouseEvent(None, etype, self._pos, BUTTON_NUM[name])
        Q.CGEventSetIntegerValueField(ev, Q.kCGMouseEventClickState, self._click[3])
        self._post(ev)

    def scroll(self, dx, dy):
        # Giao thức: dy > 0 là cuộn lên, dx > 0 là sang phải. macOS: trục ngang dương là sang trái.
        out = []
        for i, v in enumerate((dy, -dx)):
            self._wheel[i] += v * LINES_PER_NOTCH * PIXELS_PER_LINE
            n = int(self._wheel[i])
            self._wheel[i] -= n
            out.append(n)
        if out[0] or out[1]:
            self._post(Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitPixel, 2, out[0], out[1]))

    # ------------------------------------------------------------- event tap
    def _on_event(self, proxy, etype, event, refcon):
        try:
            if etype in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                # Bị tắt quyền: KHÔNG bật lại tap (bật lại sẽ làm treo chuột/phím cả máy).
                if self._tap is not None and still_trusted():
                    Q.CGEventTapEnable(self._tap, True)
                else:
                    self._revoked = True
                return event
            if Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUserData) == MAGIC:
                return event
            s = self._session
            swallow = False
            if etype in MOVE_TYPES:
                loc = Q.CGEventGetLocation(event)
                dx = Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaX)
                dy = Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventDeltaY)
                swallow = s.on_local_move(loc.x, loc.y, dx, dy)
                if swallow and self._grabbed:
                    self._hold(loc.x, loc.y)
            elif etype in DOWN_TYPES or etype in UP_TYPES:
                num = Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventButtonNumber)
                name = BUTTON_NAME.get(num)
                if name:
                    swallow = s.on_local_button(name, etype in DOWN_TYPES)
            elif etype in KEY_TYPES:
                kc = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode)
                name = self._mac_to_name.get(kc)
                if name and etype != Q.kCGEventFlagsChanged:
                    swallow = s.on_local_key(name, etype == Q.kCGEventKeyDown)
                elif name and kc == CAPSLOCK:
                    swallow = s.on_local_key(name, True)
                    s.on_local_key(name, False)
                elif name and kc in MOD_DEVICE_BIT:
                    swallow = s.on_local_key(name, bool(Q.CGEventGetFlags(event) & MOD_DEVICE_BIT[kc]))
            elif etype == Q.kCGEventScrollWheel:
                dy = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis1)
                dx = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis2)
                swallow = s.on_local_scroll(-dx / LINES_PER_NOTCH, dy / LINES_PER_NOTCH)
            return None if swallow else event
        except Exception as e:  # không bao giờ để lỗi làm treo chuột
            self._session.log(tr("Event tap error: %r") % (e,))
            return event

    def _create_tap(self, mask, stop):
        """Tạo event tap; thiếu quyền thì tự xin quyền rồi chờ đến khi được cấp.

        Khi người dùng đã bật đủ quyền mà tiến trình này vẫn chưa nhận (macOS chỉ áp dụng cho
        tiến trình mới), ném NeedsRestart để giao diện chạy lại phần lõi. Bật xong một quyền
        mà vẫn còn thiếu quyền khác thì mở tiếp trang của quyền đó."""
        asked = None  # danh sách quyền còn thiếu đã báo gần nhất
        next_probe = 0.0
        while not stop.is_set():
            tap = None
            if asked is None or not missing_permissions():
                tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                         Q.kCGEventTapOptionDefault, mask, self._on_event, None)
            if tap is not None and not missing_permissions():
                if asked is not None:
                    self._session.log(tr("Permission granted, starting."))
                return tap
            if tap is not None:  # nghe được nhưng chưa được bơm sự kiện: chưa dùng được
                Q.CFMachPortInvalidate(tap)
            if asked is None:
                asked = request_permissions(self._session.log) or ["Input Monitoring"]
                next_probe = time.monotonic() + PROBE_EVERY
            elif time.monotonic() >= next_probe:
                next_probe = time.monotonic() + PROBE_EVERY
                ok, missing = probe()
                if ok:
                    self._session.log(tr("Permission granted, starting."))
                    raise NeedsRestart()
                if missing and missing != asked:
                    asked = missing
                    show_missing(missing, self._session.log)
            stop.wait(PERMISSION_POLL)
        return None

    def run(self, session, stop):
        self._session = session
        mask = 0
        types = MOVE_TYPES + DOWN_TYPES + UP_TYPES + (Q.kCGEventScrollWheel,)
        if session.keyboard:
            types += KEY_TYPES
        for t in types:
            mask |= Q.CGEventMaskBit(t)
        self._tap = self._create_tap(mask, stop)
        if self._tap is None:
            return  # bị dừng trong lúc chờ cấp quyền
        src = Q.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), src, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(self._tap, True)
        self._revoked = False
        next_check = time.monotonic() + TRUST_CHECK_EVERY
        try:
            while not stop.is_set():
                # Chạy từng nhịp ngắn để Ctrl+C có tác dụng.
                Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.25, False)
                if self._revoked or time.monotonic() >= next_check:
                    next_check = time.monotonic() + TRUST_CHECK_EVERY
                    if self._revoked or not still_trusted():
                        self._release_tap(src)
                        session.log(tr("Accessibility permission was turned off. Restarting to ask for it again ..."))
                        raise NeedsRestart()
                    if not Q.CGEventTapIsEnabled(self._tap):  # macOS tự tắt mà không báo
                        Q.CGEventTapEnable(self._tap, True)
        finally:
            self._release_tap(src)

    def _release_tap(self, src):
        """Gỡ event tap và trả con trỏ về bình thường (gọi nhiều lần cũng không sao)."""
        tap = self._tap
        if tap is None:
            return
        self._tap = None
        self._grabbed = False
        try:
            Q.CGEventTapEnable(tap, False)
            Q.CFRunLoopRemoveSource(Q.CFRunLoopGetCurrent(), src, Q.kCFRunLoopCommonModes)
            Q.CFMachPortInvalidate(tap)
        finally:
            Q.CGAssociateMouseAndMouseCursorPosition(True)

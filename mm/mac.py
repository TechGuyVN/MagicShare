"""Backend macOS: CGEventTap + CGEventPost (cần pyobjc-framework-Quartz).

Toạ độ trên macOS tính bằng "point" (không phải pixel Retina), gốc ở góc trên-trái
màn hình chính, giống Windows.
"""
import time

import Quartz as Q

try:
    from AppKit import NSPasteboard, NSPasteboardTypeString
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
LINES_PER_NOTCH = 3.0  # 1 nấc cuộn trên Windows ~ 3 dòng
PIXELS_PER_LINE = 10.0

PERMISSION_HELP = (
    "Không tạo được event tap. Hãy cấp quyền cho Terminal (hoặc app đang chạy lệnh này) tại:\n"
    "  System Settings > Privacy & Security > Accessibility\n"
    "  System Settings > Privacy & Security > Input Monitoring\n"
    "rồi chạy lại.")


class MacBackend:
    def __init__(self):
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
    def clipboard_seq(self):
        if NSPasteboard is None:
            raise RuntimeError("thiếu AppKit (pip3 install pyobjc-framework-Cocoa)")
        return NSPasteboard.generalPasteboard().changeCount()

    def get_clipboard(self):
        """Trả về chữ trong clipboard, hoặc None nếu không phải chữ."""
        pb = NSPasteboard.generalPasteboard()
        types = [str(t) for t in (pb.types() or [])]
        # Trình quản lý mật khẩu đánh dấu dữ liệu nhạy cảm bằng các kiểu này: không đồng bộ.
        if "org.nspasteboard.ConcealedType" in types or "org.nspasteboard.TransientType" in types:
            return None
        s = pb.stringForType_(NSPasteboardTypeString)
        return str(s).replace("\r\n", "\n") if s is not None else None

    def set_clipboard(self, text):
        pb = NSPasteboard.generalPasteboard()
        pb.clearContents()
        pb.setString_forType_(text, NSPasteboardTypeString)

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
    def _post(self, ev):
        Q.CGEventSetIntegerValueField(ev, Q.kCGEventSourceUserData, MAGIC)
        Q.CGEventPost(Q.kCGHIDEventTap, ev)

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
                Q.CGEventTapEnable(self._tap, True)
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
            elif etype == Q.kCGEventScrollWheel:
                dy = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis1)
                dx = Q.CGEventGetDoubleValueField(event, Q.kCGScrollWheelEventFixedPtDeltaAxis2)
                swallow = s.on_local_scroll(-dx / LINES_PER_NOTCH, dy / LINES_PER_NOTCH)
            return None if swallow else event
        except Exception as e:  # không bao giờ để lỗi làm treo chuột
            self._session.log("Lỗi event tap: %r" % (e,))
            return event

    def run(self, session, stop):
        self._session = session
        mask = 0
        for t in MOVE_TYPES + DOWN_TYPES + UP_TYPES + (Q.kCGEventScrollWheel,):
            mask |= Q.CGEventMaskBit(t)
        self._tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap,
                                       Q.kCGEventTapOptionDefault, mask, self._on_event, None)
        if self._tap is None:
            raise PermissionError(PERMISSION_HELP)
        src = Q.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), src, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(self._tap, True)
        try:
            while not stop.is_set():
                # Chạy từng nhịp ngắn để Ctrl+C có tác dụng.
                Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.25, False)
        finally:
            Q.CGEventTapEnable(self._tap, False)
            Q.CGAssociateMouseAndMouseCursorPosition(True)

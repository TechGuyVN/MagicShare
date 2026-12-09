"""Biểu tượng trên thanh menu (macOS) / khay hệ thống (Windows).

macOS: nhấn vào biểu tượng hiện menu (trạng thái, "Mở MagicShare", "Thoát MagicShare").
Windows: nhấn chuột trái mở cửa sổ, chuột phải hiện menu như trên.
Các hàm on_open / on_quit được gọi qua `post` (đưa vào luồng giao diện Tk).
"""
import struct
import sys
import threading

from .i18n import tr


def create(post, on_open, on_quit):
    """Tạo biểu tượng cho hệ điều hành này, hoặc None nếu không làm được."""
    try:
        if sys.platform == "darwin":
            return MacTray(post, on_open, on_quit)
        if sys.platform == "win32":
            return WinTray(post, on_open, on_quit)
    except Exception:
        return None
    return None


# ------------------------------------------------------------------ hình biểu tượng
def _inside(px, py, poly):
    """Điểm có nằm trong đa giác không (quy tắc chẵn-lẻ)."""
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > py) != (yj > py) and px < (xj - xi) * (py - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


POINTER = [(10, 5), (10, 24), (14.5, 19.5), (17.5, 26.5), (20.5, 25.2), (17.6, 18.4), (23.5, 18.4)]


def icon_pixels(dot=None, size=32):
    """Ảnh 32x32 RGBA (hàng trên cùng trước): ô vuông bo góc màu xanh, con trỏ trắng,
    chấm trạng thái ở góc dưới bên phải (dot = (r, g, b) hoặc None)."""
    s = size / 32.0
    out = bytearray()
    for y in range(size):
        for x in range(size):
            cx, cy = (x + 0.5) / s, (y + 0.5) / s
            r = 7.0  # bo góc
            dx = max(r - cx, 0, cx - (32 - r))
            dy = max(r - cy, 0, cy - (32 - r))
            if dx * dx + dy * dy > r * r:
                out += b"\0\0\0\0"
                continue
            color = (47, 111, 237, 255)
            if _inside(cx, cy, POINTER):
                color = (255, 255, 255, 255)
            if dot:
                d2 = (cx - 25.5) ** 2 + (cy - 25.5) ** 2
                if d2 <= 5.5 ** 2:
                    color = (255, 255, 255, 255)  # viền trắng quanh chấm
                if d2 <= 4.0 ** 2:
                    color = dot + (255,)
            out += bytes(color)
    return bytes(out)


def ico_resource(rgba, size=32):
    """Dữ liệu icon (BITMAPINFOHEADER + điểm ảnh BGRA từ dưới lên + mặt nạ AND) cho
    CreateIconFromResourceEx."""
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            r, g, b, a = rgba[(y * size + x) * 4:(y * size + x) * 4 + 4]
            row += bytes((b, g, r, a))
        rows.append(bytes(row))
    mask = bytes(((size + 31) // 32) * 4 * size)
    return header + b"".join(reversed(rows)) + mask


# ------------------------------------------------------------------ macOS
class MacTray:
    def __init__(self, post, on_open, on_quit):
        import objc
        from AppKit import NSApp, NSImage, NSMenu, NSMenuItem, NSStatusBar, NSVariableStatusItemLength
        from Foundation import NSObject

        self.post, self.on_open, self.on_quit = post, on_open, on_quit

        Target = _mac_target_class(objc, NSObject)
        self.target = Target.alloc().init()
        Target.handlers[id(self.target)] = self

        item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        button = item.button()
        image = None
        for name in ("cursorarrow.rays", "cursorarrow"):
            try:
                image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, "MagicShare")
            except AttributeError:  # macOS cũ hơn 11
                image = None
            if image is not None:
                break
        if image is not None:
            image.setTemplate_(True)  # tự đổi màu theo thanh menu sáng/tối
            button.setImage_(image)
        else:
            button.setTitle_("MS")
        self.item, self.button = item, button

        # Gắn menu vào biểu tượng: nhấn vào là menu hiện ra ngay bên dưới (như các app khác).
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self.status_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("MagicShare", None, "")
        self.status_item.setEnabled_(False)  # chỉ để xem trạng thái
        menu.addItem_(self.status_item)
        menu.addItem_(NSMenuItem.separatorItem())
        self.open_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("", "openApp:", "")
        self.quit_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("", "quitApp:", "q")
        for mi in (self.open_item, self.quit_item):
            mi.setTarget_(self.target)
        menu.addItem_(self.open_item)
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(self.quit_item)
        item.setMenu_(menu)
        self.menu = menu
        self._app = NSApp
        self.retranslate()

    def retranslate(self):
        self.open_item.setTitle_(tr("Open MagicShare"))
        self.quit_item.setTitle_(tr("Quit MagicShare"))

    def set_status(self, text, connected):
        self.button.setToolTip_("MagicShare - " + text)
        self.status_item.setTitle_(("●  " if connected else "○  ") + text)

    def activate(self):
        self._app.activateIgnoringOtherApps_(True)

    def close(self):
        from AppKit import NSStatusBar
        NSStatusBar.systemStatusBar().removeStatusItem_(self.item)


_MAC_TARGET = None


def _mac_target_class(objc, NSObject):
    """Lớp Objective-C nhận cú nhấn (chỉ được đăng ký một lần cho cả tiến trình)."""
    global _MAC_TARGET
    if _MAC_TARGET is None:
        class MagicShareTrayTarget(NSObject):
            handlers = {}

            def _tray(self):
                return MagicShareTrayTarget.handlers.get(id(self))

            def openApp_(self, sender):
                t = self._tray()
                if t:
                    t.post(t.on_open)

            def quitApp_(self, sender):
                t = self._tray()
                if t:
                    t.post(t.on_quit)
        _MAC_TARGET = MagicShareTrayTarget
    return _MAC_TARGET


# ------------------------------------------------------------------ Windows
class WinTray:
    WM_TRAY = 0x8000 + 1  # WM_APP + 1
    WM_STATUS = 0x8000 + 2

    def __init__(self, post, on_open, on_quit):
        self.post, self.on_open, self.on_quit = post, on_open, on_quit
        self.tip = "MagicShare"
        self.status = "MagicShare"
        self.connected = False
        self.hwnd = None
        self.ready = threading.Event()
        self.error = None
        threading.Thread(target=self._run, daemon=True, name="mm-tray").start()
        self.ready.wait(5)
        if self.error or not self.hwnd:
            raise OSError("tray icon not available: %r" % (self.error,))

    def _run(self):
        import ctypes
        from ctypes import wintypes as w
        try:
            self._setup(ctypes, w)
        except Exception as e:
            self.error = e
            self.ready.set()
            return
        self.ready.set()
        msg = w.MSG()
        while self.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self.user32.TranslateMessage(ctypes.byref(msg))
            self.user32.DispatchMessageW(ctypes.byref(msg))

    def _setup(self, ctypes, w):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user32, self.shell32 = user32, shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                        ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE), ("lpszMenuName", w.LPCWSTR),
                        ("lpszClassName", w.LPCWSTR)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
                        ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
                        ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
                        ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]
        self.NOTIFYICONDATAW = NOTIFYICONDATAW

        user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        user32.CreateWindowExW.restype = w.HWND
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user32.CreatePopupMenu.restype = w.HMENU
        user32.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND,
                                          w.LPVOID]
        user32.DestroyMenu.argtypes = [w.HMENU]
        user32.SetForegroundWindow.argtypes = [w.HWND]
        user32.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
        user32.CreateIconFromResourceEx.argtypes = [ctypes.c_char_p, w.DWORD, w.BOOL, w.DWORD, ctypes.c_int,
                                                    ctypes.c_int, w.UINT]
        user32.CreateIconFromResourceEx.restype = w.HICON
        user32.DestroyIcon.argtypes = [w.HICON]
        user32.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
        shell32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        kernel32.GetModuleHandleW.restype = w.HMODULE

        self.icons = {}
        for key, dot in (("idle", (142, 142, 147)), ("connected", (48, 164, 108))):
            data = ico_resource(icon_pixels(dot))
            self.icons[key] = user32.CreateIconFromResourceEx(data, len(data), True, 0x00030000, 32, 32, 0)
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        def wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == self.WM_TRAY:
                    event = lparam & 0xFFFF
                    if event == 0x0202:  # WM_LBUTTONUP
                        self.post(self.on_open)
                    elif event == 0x0205:  # WM_RBUTTONUP
                        self._menu(hwnd, ctypes, w)
                    return 0
                if msg == self.WM_STATUS:
                    self._notify(1)  # NIM_MODIFY
                    return 0
                if msg == self.taskbar_created:  # Explorer vừa khởi động lại: thêm lại biểu tượng
                    self._notify(0)
                    return 0
                if msg == 0x0002:  # WM_DESTROY
                    self._notify(2)  # NIM_DELETE
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                pass
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc = WNDPROC(wndproc)  # giữ tham chiếu
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = "MagicShareTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, "MagicShareTray", "MagicShare", 0, 0, 0, 0, 0,
                                           None, None, hinst, None)
        if not self.hwnd:
            raise OSError("CreateWindowExW failed (%d)" % ctypes.get_last_error())
        self._ctypes = ctypes
        self._notify(0)  # NIM_ADD

    def _notify(self, action):
        ctypes = self._ctypes
        nid = self.NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = 0x1 | 0x2 | 0x4  # NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = self.icons["connected" if self.connected else "idle"]
        nid.szTip = self.tip[:127]
        self.shell32.Shell_NotifyIconW(action, ctypes.byref(nid))

    def _menu(self, hwnd, ctypes, w):
        user32 = self.user32
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, 0x1, 0, self.status)  # MF_GRAYED: chỉ để xem trạng thái
        user32.AppendMenuW(menu, 0x800, 0, None)  # MF_SEPARATOR
        user32.AppendMenuW(menu, 0, 1, tr("Open MagicShare"))
        user32.AppendMenuW(menu, 0x800, 0, None)  # MF_SEPARATOR
        user32.AppendMenuW(menu, 0, 2, tr("Quit MagicShare"))
        pt = w.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)  # để menu tự đóng khi nhấn ra ngoài
        cmd = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)  # RETURNCMD | RIGHTBUTTON
        user32.PostMessageW(hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)
        if cmd == 1:
            self.post(self.on_open)
        elif cmd == 2:
            self.post(self.on_quit)

    def retranslate(self):
        pass  # menu được dựng lại mỗi lần mở

    def set_status(self, text, connected):
        self.tip = "MagicShare - " + text
        self.status = text
        self.connected = connected
        if self.hwnd:
            self.user32.PostMessageW(self.hwnd, self.WM_STATUS, 0, 0)

    def activate(self):
        pass

    def close(self):
        if self.hwnd:
            self.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)  # WM_CLOSE -> WM_DESTROY

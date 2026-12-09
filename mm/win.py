"""Backend Windows: hook chuột mức thấp (WH_MOUSE_LL) + SendInput. Chỉ dùng thư viện chuẩn."""
import ctypes
import os
import struct
import time
from ctypes import wintypes

from . import clipfmt
from .i18n import tr
from .keys import NAME_TO_WIN, WIN_TO_NAME

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

MAGIC = 0x4D4D5345  # đánh dấu sự kiện do chính app này bơm vào

# File hình mà GDI+ của Windows đọc được.
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff")
MAX_IMAGE_PIXELS = 40 * 1000 * 1000  # hình lớn hơn thì chỉ dán được dạng file


class _GdiplusStartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", ctypes.c_uint32), ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", wintypes.BOOL), ("SuppressExternalCodecs", wintypes.BOOL)]


class _GpRect(ctypes.Structure):
    _fields_ = [("X", ctypes.c_int), ("Y", ctypes.c_int), ("Width", ctypes.c_int), ("Height", ctypes.c_int)]


class _BitmapData(ctypes.Structure):
    _fields_ = [("Width", ctypes.c_uint), ("Height", ctypes.c_uint), ("Stride", ctypes.c_int),
                ("PixelFormat", ctypes.c_int), ("Scan0", ctypes.c_void_p), ("Reserved", ctypes.c_void_p)]


def image_file_to_dib(path):
    """Đọc một file hình (PNG, JPEG...) bằng GDI+ và trả về DIB 24 bit cho clipboard, hoặc None.

    Hình được vẽ lên nền trắng (GDI+ làm, nên nhanh cả với ảnh lớn): DIB 24 bit là dạng mọi
    ứng dụng Windows đều đọc đúng, còn vùng trong suốt nếu để nguyên sẽ hiện thành màu đen."""
    g = ctypes.WinDLL("gdiplus")
    token = ctypes.c_size_t()
    startup = _GdiplusStartupInput(1, None, False, False)
    if g.GdiplusStartup(ctypes.byref(token), ctypes.byref(startup), None) != 0:
        return None
    src, dst, gfx = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        if g.GdipCreateBitmapFromFile(ctypes.c_wchar_p(path), ctypes.byref(src)) != 0 or not src:
            return None
        w, h = ctypes.c_uint(), ctypes.c_uint()
        g.GdipGetImageWidth(src, ctypes.byref(w))
        g.GdipGetImageHeight(src, ctypes.byref(h))
        w, h = w.value, h.value
        if not w or not h or w * h > MAX_IMAGE_PIXELS:
            return None
        fmt24 = 0x21808  # PixelFormat24bppRGB (bộ nhớ: B, G, R; mỗi hàng đệm đủ bội số 4 byte như DIB)
        if g.GdipCreateBitmapFromScan0(w, h, 0, fmt24, None, ctypes.byref(dst)) != 0 or not dst:
            return None
        if g.GdipGetImageGraphicsContext(dst, ctypes.byref(gfx)) != 0 or not gfx:
            return None
        g.GdipGraphicsClear(gfx, ctypes.c_uint32(0xFFFFFFFF))  # nền trắng
        g.GdipSetInterpolationMode(gfx, 5)  # NearestNeighbor: chép đúng từng điểm ảnh
        g.GdipSetPixelOffsetMode(gfx, 4)  # Half
        if g.GdipDrawImageRectI(gfx, src, 0, 0, w, h) != 0:
            return None
        rect, data = _GpRect(0, 0, w, h), _BitmapData()
        if g.GdipBitmapLockBits(dst, ctypes.byref(rect), 1, fmt24, ctypes.byref(data)) != 0:
            return None
        try:
            row = (w * 3 + 3) & ~3
            stride = data.Stride
            if abs(stride) < row:
                return None
            # DIB lưu từ dưới lên
            pixels = b"".join(ctypes.string_at(data.Scan0 + y * stride, row) for y in range(h - 1, -1, -1))
        finally:
            g.GdipBitmapUnlockBits(dst, ctypes.byref(data))
    finally:
        if gfx:
            g.GdipDeleteGraphics(gfx)
        if dst:
            g.GdipDisposeImage(dst)
        if src:
            g.GdipDisposeImage(src)
        g.GdiplusShutdown(token)
    header = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    return header + pixels


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
user32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                                wintypes.UINT, wintypes.UINT)
user32.MsgWaitForMultipleObjects.argtypes = (wintypes.DWORD, ctypes.c_void_p, wintypes.BOOL,
                                             wintypes.DWORD, wintypes.DWORD)
user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.RegisterClipboardFormatW.argtypes = (wintypes.LPCWSTR,)
user32.RegisterClipboardFormatW.restype = wintypes.UINT
user32.IsClipboardFormatAvailable.argtypes = (wintypes.UINT,)
user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = (wintypes.HWND,)
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalSize.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalSize.restype = ctypes.c_size_t
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shell32.DragQueryFileW.argtypes = (wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
shell32.DragQueryFileW.restype = wintypes.UINT
CF_UNICODETEXT = 13
CF_DIB = 8
CF_HDROP = 15
DROPEFFECT_COPY = 1
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
KEY_EXTENDED, KEY_UP, KEY_UNICODE, KEY_SCANCODE = 0x0001, 0x0002, 0x0004, 0x0008
VK_PACKET = 0xE7

WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_MOUSEHWHEEL = 0x0200, 0x020A, 0x020E
WM_XBUTTONDOWN, WM_XBUTTONUP = 0x020B, 0x020C
BUTTON_MSGS = {0x0201: ("left", True), 0x0202: ("left", False),
               0x0204: ("right", True), 0x0205: ("right", False),
               0x0207: ("middle", True), 0x0208: ("middle", False)}
# tên nút -> (cờ nhấn, cờ nhả, mouseData)
BUTTON_FLAGS = {"left": (0x0002, 0x0004, 0), "right": (0x0008, 0x0010, 0),
                "middle": (0x0020, 0x0040, 0), "x1": (0x0080, 0x0100, 1), "x2": (0x0080, 0x0100, 2)}
MOVE_ABS = 0x0001 | 0x8000 | 0x4000  # MOVE | ABSOLUTE | VIRTUALDESK
WHEEL, HWHEEL = 0x0800, 0x1000


def _enable_dpi_awareness():
    """Bắt buộc: nếu không, Windows trả toạ độ đã bị co giãn theo tỉ lệ hiển thị (125%, 150%...)."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (OSError, AttributeError):
        user32.SetProcessDPIAware()


class WinBackend:
    def __init__(self):
        _enable_dpi_awareness()
        self._session = None
        self._hook = None
        self._proc = HOOKPROC(self._on_hook)  # phải giữ tham chiếu
        self._kproc = HOOKPROC(self._on_key_hook)
        self._khook = None
        self._surrogate = ""
        self._bounds = None
        self._bounds_at = 0.0
        self._wheel = [0.0, 0.0]

    def bounds(self):
        """(trái, trên, phải, dưới) của toàn bộ desktop ảo, tính bằng pixel thật."""
        now = time.monotonic()
        if self._bounds is None or now - self._bounds_at > 2.0:
            gm = user32.GetSystemMetrics
            x, y, w, h = gm(76), gm(77), gm(78), gm(79)
            self._bounds, self._bounds_at = (x, y, x + w, y + h), now
        return self._bounds

    def any_button_down(self):
        return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (1, 2, 4, 5, 6))

    # -------------------------------------------------------------- clipboard
    def clipboard_seq(self):
        return user32.GetClipboardSequenceNumber()

    def _open_clipboard(self, hwnd):
        for _ in range(10):  # app khác có thể đang giữ clipboard, thử lại vài lần
            if user32.OpenClipboard(hwnd):
                return True
            time.sleep(0.03)
        return False

    def _read(self, read):
        """Mở clipboard, gọi read() (trả None nếu là dữ liệu nhạy cảm), rồi đóng."""
        # Trình quản lý mật khẩu đánh dấu dữ liệu nhạy cảm bằng định dạng này: không đồng bộ.
        secret = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
        if not self._open_clipboard(None):
            raise OSError(tr("clipboard is busy in another app"))
        try:
            if secret and user32.IsClipboardFormatAvailable(secret):
                return None
            return read()
        finally:
            user32.CloseClipboard()

    @staticmethod
    def _data(fmt):
        """Bytes của một định dạng trong clipboard đang mở, hoặc None."""
        h = user32.GetClipboardData(fmt)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.string_at(p, kernel32.GlobalSize(h))
        finally:
            kernel32.GlobalUnlock(h)

    def get_clipboard(self):
        """Trả về chữ trong clipboard (xuống dòng kiểu \\n), hoặc None nếu không phải chữ."""
        def read():
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if not h:
                return None
            p = kernel32.GlobalLock(h)
            if not p:
                return None
            try:
                return ctypes.wstring_at(p).replace("\r\n", "\n")
            finally:
                kernel32.GlobalUnlock(h)
        return self._read(read)

    def get_clipboard_files(self):
        """Đường dẫn các file/thư mục đang được copy (Explorer), hoặc [] nếu không có."""
        def read():
            h = user32.GetClipboardData(CF_HDROP)
            if not h:
                return []
            paths = []
            for i in range(shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)):
                n = shell32.DragQueryFileW(h, i, None, 0)
                buf = ctypes.create_unicode_buffer(n + 1)
                shell32.DragQueryFileW(h, i, buf, n + 1)
                paths.append(buf.value)
            return paths
        return self._read(read) or []

    def get_clipboard_image(self):
        """Hình trong clipboard dưới dạng file BMP (định dạng truyền qua mạng), hoặc None."""
        def read():
            dib = self._data(CF_DIB)
            return clipfmt.dib_to_bmp(dib) if dib and len(dib) > 40 else None
        return self._read(read)

    def _write(self, items):
        """Xoá clipboard rồi đặt các cặp (định dạng, bytes)."""
        # Cần một cửa sổ làm chủ clipboard, nếu không SetClipboardData có thể thất bại.
        hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
        try:
            if not self._open_clipboard(hwnd):
                raise OSError(tr("clipboard is busy in another app"))
            try:
                user32.EmptyClipboard()
                for fmt, data in items:
                    h = kernel32.GlobalAlloc(0x0002, len(data))
                    p = kernel32.GlobalLock(h) if h else None
                    if not p:
                        raise OSError(tr("could not allocate clipboard memory"))
                    ctypes.memmove(p, data, len(data))
                    kernel32.GlobalUnlock(h)
                    if not user32.SetClipboardData(fmt, h):
                        kernel32.GlobalFree(h)
                        raise OSError(tr("SetClipboardData failed (error %d)") % ctypes.get_last_error())
            finally:
                user32.CloseClipboard()
        finally:
            if hwnd:
                user32.DestroyWindow(hwnd)

    def set_clipboard(self, text):
        data = text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le", "replace") + b"\0\0"
        self._write([(CF_UNICODETEXT, data)])

    def set_clipboard_files(self, paths):
        # DROPFILES: vị trí danh sách (20), điểm thả (0, 0), fNC = 0, fWide = 1; rồi các đường dẫn
        # UTF-16 cách nhau bởi ký tự 0, kết thúc bằng hai ký tự 0.
        names = "".join(p + "\0" for p in paths) + "\0"
        drop = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le")
        effect = user32.RegisterClipboardFormatW("Preferred DropEffect")
        items = [(CF_HDROP, drop)]
        if effect:
            items.append((effect, struct.pack("<I", DROPEFFECT_COPY)))  # dán = chép, không phải cắt
        items += self._image_formats(paths)
        self._write(items)

    @staticmethod
    def _image_formats(paths):
        """Nếu thứ được copy là đúng một file hình thì đặt thêm chính tấm hình vào clipboard.

        Công cụ chụp màn hình (vd. CleanShot trên Mac) copy hình dưới dạng FILE; không có phần
        này thì Paint, Word, khung chat... dán ra hình rỗng vì chúng cần dữ liệu hình, còn
        Explorer vẫn dán được file như thường."""
        if len(paths) != 1 or os.path.splitext(paths[0])[1].lower() not in IMAGE_EXTS:
            return []
        try:
            if not os.path.isfile(paths[0]):
                return []
            dib = image_file_to_dib(paths[0])
            if not dib:
                return []
            items = [(CF_DIB, dib)]
            if paths[0].lower().endswith(".png"):
                png = user32.RegisterClipboardFormatW("PNG")  # Office, trình duyệt... ưu tiên PNG gốc
                if png:
                    with open(paths[0], "rb") as f:
                        items.append((png, f.read()))
            return items
        except Exception:
            return []  # không đọc được hình thì vẫn dán được file

    def set_clipboard_image(self, bmp):
        self._write([(CF_DIB, clipfmt.bmp_to_dib(bmp))])

    # ------------------------------------------------------------- giữ chuột
    def grab(self):
        # Không cần làm gì: hook nuốt mọi sự kiện di chuyển nên con trỏ tự đứng yên.
        pass

    def ungrab(self, pos):
        if pos:
            user32.SetCursorPos(int(pos[0]), int(pos[1]))

    # ------------------------------------------------------------ bơm sự kiện
    def _send(self, dx, dy, data, flags):
        inp = INPUT(type=0, mi=MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, MAGIC))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _send_key(self, vk, scan, flags):
        inp = INPUT(type=1, ki=KEYBDINPUT(vk, scan, flags, 0, MAGIC))
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def key(self, name, down):
        k = NAME_TO_WIN.get(name)
        if k:
            scan, ext = k
            self._send_key(0, scan, KEY_SCANCODE | (KEY_EXTENDED if ext else 0) | (0 if down else KEY_UP))

    def type_text(self, text):
        raw = text.encode("utf-16-le", "replace")
        for i in range(0, len(raw), 2):
            unit = raw[i] | (raw[i + 1] << 8)
            self._send_key(0, unit, KEY_UNICODE)
            self._send_key(0, unit, KEY_UNICODE | KEY_UP)

    def move_to(self, x, y):
        l, t, r, b = self.bounds()
        w, h = r - l, b - t
        nx = -(-(x - l) * 65536 // w)  # làm tròn lên để rơi đúng pixel
        ny = -(-(y - t) * 65536 // h)
        self._send(nx, ny, 0, MOVE_ABS)

    def button(self, name, down):
        f = BUTTON_FLAGS.get(name)
        if f:
            self._send(0, 0, f[2], f[0] if down else f[1])

    def scroll(self, dx, dy):
        for i, (v, flag) in enumerate(((dy, WHEEL), (dx, HWHEEL))):
            self._wheel[i] += v * 120.0
            n = int(self._wheel[i])
            if n:
                self._wheel[i] -= n
                self._send(0, 0, n, flag)

    # ------------------------------------------------------------------ hook
    def _on_hook(self, code, wparam, lparam):
        if code == 0:
            d = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if not d.flags & 1:  # bỏ qua sự kiện được bơm vào (của app này hoặc app khác)
                try:
                    if self._dispatch(wparam, d):
                        return 1
                except Exception as e:  # không bao giờ để lỗi làm treo chuột
                    self._session.log(tr("Hook error: %r") % (e,))
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _dispatch(self, msg, d):
        s = self._session
        if msg == WM_MOUSEMOVE:
            # d.pt là vị trí con trỏ SẼ tới; trừ vị trí hiện tại ra độ dịch chuyển.
            cur = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(cur))
            return s.on_local_move(d.pt.x, d.pt.y, d.pt.x - cur.x, d.pt.y - cur.y)
        if msg in BUTTON_MSGS:
            name, down = BUTTON_MSGS[msg]
            return s.on_local_button(name, down)
        if msg in (WM_XBUTTONDOWN, WM_XBUTTONUP):
            name = "x1" if (d.mouseData >> 16) == 1 else "x2"
            return s.on_local_button(name, msg == WM_XBUTTONDOWN)
        if msg in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            n = ctypes.c_short(d.mouseData >> 16).value / 120.0
            return s.on_local_scroll(0.0, n) if msg == WM_MOUSEWHEEL else s.on_local_scroll(n, 0.0)
        return False

    def _on_key_hook(self, code, wparam, lparam):
        if code == 0:
            d = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            # Phím do bộ gõ (Unikey...) bơm vào vẫn được chuyển tiếp; chỉ bỏ qua phím của chính app này.
            if d.dwExtraInfo != MAGIC and d.vkCode != 0xFF:
                try:
                    if self._dispatch_key(d):
                        return 1
                except Exception as e:  # không bao giờ để lỗi làm treo bàn phím
                    self._session.log(tr("Keyboard hook error: %r") % (e,))
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _dispatch_key(self, d):
        s = self._session
        down = not d.flags & 0x80
        if d.vkCode == VK_PACKET:  # ký tự Unicode, scanCode chứa một đơn vị UTF-16
            ch = chr(d.scanCode & 0xFFFF)
            if not down:
                return s.on_local_text("", False)
            if 0xD800 <= ord(ch) <= 0xDBFF:  # nửa đầu của cặp surrogate, chờ nửa sau
                self._surrogate = ch
                return s.on_local_text("", False)
            if 0xDC00 <= ord(ch) <= 0xDFFF:
                ch = (self._surrogate + ch).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
            self._surrogate = ""
            return s.on_local_text(ch, True)
        scan = d.scanCode or user32.MapVirtualKeyW(d.vkCode, 0)
        ext = 1 if d.flags & 0x01 else 0
        name = WIN_TO_NAME.get((scan, ext)) or WIN_TO_NAME.get((scan, 0))
        if not name:
            return False
        return s.on_local_key(name, down)

    def run(self, session, stop):
        self._session = session
        hmod = kernel32.GetModuleHandleW(None)
        self._hook = user32.SetWindowsHookExW(14, self._proc, hmod, 0)
        if not self._hook:
            raise OSError(tr("Could not install the mouse hook (error %d)") % ctypes.get_last_error())
        if session.keyboard:
            self._khook = user32.SetWindowsHookExW(13, self._kproc, hmod, 0)
            if not self._khook:
                session.log(tr("Could not install the keyboard hook (error %d)") % ctypes.get_last_error())
        msg = wintypes.MSG()
        try:
            while not stop.is_set():
                # Thức dậy mỗi 200ms để Ctrl+C có tác dụng.
                user32.MsgWaitForMultipleObjects(0, None, False, 200, 0x04FF)
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
            if self._khook:
                user32.UnhookWindowsHookEx(self._khook)
                self._khook = None

"""Định dạng dữ liệu clipboard không phải chữ, dùng chung cho mọi hệ điều hành.

Hình: truyền qua mạng dạng file BMP. macOS đổi BMP <-> PNG/TIFF bằng AppKit; Windows chỉ cần
thêm/bỏ 14 byte đầu file để thành DIB (định dạng ảnh của clipboard Windows), nên Windows không
cần thư viện xử lý ảnh nào.

File/thư mục: đóng thành một file zip; bên nhận giải nén vào thư mục tạm rồi đặt đường dẫn
vào clipboard để dán được trong Finder/Explorer.
"""
import io
import os
import shutil
import struct
import tempfile
import time
import zipfile

MAX_FILES_BYTES = 200 * 1024 * 1024  # tổng dung lượng file tối đa cho một lần copy
KEEP_RECEIVED = 5  # số lần nhận file gần nhất được giữ lại trong thư mục tạm

BI_RGB, BI_BITFIELDS = 0, 3
STANDARD_MASKS = (0x00FF0000, 0x0000FF00, 0x000000FF)


class TooLarge(Exception):
    pass


# ------------------------------------------------------------------- hình
def _dib_info(dib):
    """(kích thước header, rộng, cao, số bit/điểm ảnh, kiểu nén, số màu trong bảng màu)."""
    size, w, h, _planes, bpp, comp = struct.unpack_from("<IiiHHI", dib, 0)
    used = struct.unpack_from("<I", dib, 32)[0] if size >= 36 else 0
    colors = used or (1 << bpp if bpp <= 8 else 0)
    return size, w, h, bpp, comp, colors


def _pixel_offset(dib):
    size, _w, _h, _bpp, comp, colors = _dib_info(dib)
    extra = 12 if size == 40 and comp == BI_BITFIELDS else 0  # 3 mặt nạ màu nằm sau header 40 byte
    return size + extra + colors * 4


def dib_to_bmp(dib):
    """DIB của clipboard Windows -> file BMP.

    Ảnh 32 bit trên clipboard Windows thường để kênh alpha = 0 (không dùng); bên đọc hiểu là
    trong suốt hoàn toàn, nên khi mọi alpha đều bằng 0 thì đặt lại thành 255 (đục)."""
    dib = bytearray(dib)
    _size, _w, _h, bpp, comp, _colors = _dib_info(dib)
    off = _pixel_offset(dib)
    if bpp == 32 and comp in (BI_RGB, BI_BITFIELDS):
        alpha = dib[off + 3::4]
        if not alpha.strip(b"\0"):
            dib[off + 3::4] = b"\xff" * len(alpha)
    header = b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + off)
    return header + bytes(dib)


def bmp_to_dib(bmp):
    """File BMP -> DIB cho clipboard Windows.

    Ảnh 24/32 bit được đổi về header 40 byte, BI_RGB, lưu từ dưới lên (AppKit xuất header V5,
    ảnh lưu từ trên xuống): dạng mà mọi ứng dụng Windows đều đọc được."""
    if bmp[:2] != b"BM":
        raise ValueError("not a BMP file")
    dib = bmp[14:]
    _size, w, h, bpp, comp, _colors = _dib_info(dib)
    if bpp not in (24, 32) or w <= 0 or h == 0:
        return dib
    if comp == BI_BITFIELDS:
        if bpp != 32 or struct.unpack_from("<III", dib, 40) != STANDARD_MASKS:
            return dib
    elif comp != BI_RGB:
        return dib
    off = _pixel_offset(dib)
    row = (w * bpp // 8 + 3) & ~3  # mỗi hàng được đệm cho đủ bội số của 4 byte
    pixels = dib[off:off + row * abs(h)]
    if h < 0:  # từ trên xuống -> từ dưới lên
        pixels = b"".join(pixels[i:i + row] for i in range((abs(h) - 1) * row, -1, -row))
    header = struct.pack("<IiiHHIIiiII", 40, w, abs(h), 1, bpp, BI_RGB, len(pixels), 2835, 2835, 0, 0)
    return header + pixels


def bmp_size(bmp):
    """(rộng, cao) của một file BMP, để ghi log."""
    _size, w, h, _bpp, _comp, _colors = _dib_info(bmp[14:])
    return w, abs(h)


# -------------------------------------------------------------------- file
def _walk(path):
    """Mọi file và thư mục con của path (kèm chính path)."""
    yield path
    if os.path.isdir(path) and not os.path.islink(path):
        for root, dirs, files in os.walk(path):
            dirs.sort()
            for name in sorted(dirs) + sorted(files):
                yield os.path.join(root, name)


def files_size(paths):
    total = 0
    for top in paths:
        for p in _walk(top):
            if os.path.isfile(p):
                total += os.path.getsize(p)
    return total


def pack_files(paths, limit=MAX_FILES_BYTES):
    """Đóng các file/thư mục được copy thành một file zip (bytes). Quá giới hạn thì ném TooLarge."""
    total = files_size(paths)
    if total > limit:
        raise TooLarge(total)
    buf = io.BytesIO()
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for top in paths:
            top = os.path.abspath(top)
            name = os.path.basename(top.rstrip(os.sep)) or "item"
            base, ext = os.path.splitext(name)
            n = 2
            while name in used:  # hai mục cùng tên (từ hai thư mục khác nhau)
                name = "%s (%d)%s" % (base, n, ext)
                n += 1
            used.add(name)
            for p in _walk(top):
                arc = name + p[len(top):].replace(os.sep, "/")
                if os.path.isdir(p):
                    z.writestr(arc.rstrip("/") + "/", b"")
                elif os.path.isfile(p):
                    z.write(p, arc)
    return buf.getvalue()


def received_root():
    return os.path.join(tempfile.gettempdir(), "MagicShare-received")


def unpack_files(data, root=None):
    """Giải nén vào một thư mục mới trong thư mục tạm. Trả về đường dẫn các mục cấp cao nhất."""
    root = root or received_root()
    os.makedirs(root, exist_ok=True)
    # dọn các lần nhận cũ (file đã dán thì đã được Finder/Explorer chép sang chỗ khác)
    old = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
    for d in old[:max(0, len(old) - (KEEP_RECEIVED - 1))]:
        shutil.rmtree(os.path.join(root, d), ignore_errors=True)
    dest = tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root)
    tops = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".", "..")]
            if not parts:
                continue
            if parts[0] not in tops:
                tops.append(parts[0])
            z.extract(info, dest)  # extract tự loại bỏ "..", đường dẫn tuyệt đối
    return [os.path.join(dest, t) for t in tops]

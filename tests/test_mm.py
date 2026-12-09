"""Kiểm thử logic chuyển màn hình bằng backend giả (không đụng tới chuột thật).

Chạy:  python -m unittest discover -s tests
"""
import ast
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mm.i18n import CATALOGS, LANGS, get_lang, set_lang, tr  # noqa: E402
from mm.core import CONTROLLED, LOCAL, REMOTE, Session  # noqa: E402
from mm import audio, clipfmt  # noqa: E402
from mm.net import Link, seal_bytes, unseal_bytes, check_ask, check_reply, discover_ask, discover_reply, seal, unseal  # noqa: E402


class FakeBackend:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.pos = None
        self.grabbed = False
        self.events = []
        self.buttons_down = False
        self.clip = None
        self.files = []
        self.image = None
        self.keys = []
        self.seq = 0

    def bounds(self):
        return (0, 0, self.w, self.h)

    def any_button_down(self):
        return self.buttons_down

    def clipboard_seq(self):
        return self.seq

    def get_clipboard(self):
        return self.clip

    def set_clipboard(self, text):
        self.clip, self.files, self.image = text, [], None
        self.seq += 1

    def get_clipboard_files(self):
        return list(self.files)

    def set_clipboard_files(self, paths):
        self.clip, self.files, self.image = None, list(paths), None
        self.seq += 1

    def get_clipboard_image(self):
        return self.image

    def set_clipboard_image(self, bmp):
        self.clip, self.files, self.image = None, [], bmp
        self.seq += 1

    def copy(self, text=None, files=(), image=None):
        """Giả lập người dùng nhấn Ctrl+C (chữ, file, hình, hoặc kết hợp)."""
        self.clip, self.files, self.image = text, list(files), image
        self.seq += 1

    def grab(self):
        self.grabbed = True

    def ungrab(self, pos):
        self.grabbed = False
        if pos:
            self.pos = pos

    def move_to(self, x, y):
        self.pos = (x, y)

    def button(self, name, down):
        self.events.append((name, down))

    def scroll(self, dx, dy):
        self.events.append(("scroll", dx, dy))

    def key(self, name, down):
        self.keys.append((name, down))

    def type_text(self, text):
        self.keys.append(("text", text))


def quiet(*_):
    pass


def pair(speed_b=1.0):
    """Windows 1920x1080 (A, bên trái) và Mac 1440x900 (B, bên phải), nối trực tiếp."""
    a = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
    b = Session(FakeBackend(1440, 900), "left", speed=speed_b, log=quiet)
    a.on_connected(b.on_message, 1440, 900)
    b.on_connected(a.on_message, 1920, 1080)
    return a, b


class CoreTest(unittest.TestCase):
    def test_no_switch_away_from_edge(self):
        a, b = pair()
        self.assertFalse(a.on_local_move(1000, 500, 5, 0))
        self.assertFalse(a.on_local_move(0, 500, -5, 0))  # cạnh trái không có máy nào
        self.assertEqual(a.state, LOCAL)

    def test_cross_and_scale_to_peer_resolution(self):
        a, b = pair()
        # Chạm cạnh phải của A ở giữa chiều cao -> xuất hiện ở giữa chiều cao của B.
        self.assertTrue(a.on_local_move(1925, 539.5, 6, 0))
        self.assertEqual((a.state, b.state), (REMOTE, CONTROLLED))
        self.assertTrue(a.backend.grabbed)
        self.assertEqual(b.backend.pos, (4, 450))
        # Sát đáy A (1079) -> sát đáy B (899), không vượt ra ngoài màn hình B.
        a2, b2 = pair()
        a2.on_local_move(1920, 1079, 1, 0)
        self.assertEqual(b2.backend.pos, (4, 899))

    def test_moves_buttons_scroll_forwarded(self):
        a, b = pair()
        a.on_local_move(1920, 0, 1, 0)
        self.assertTrue(a.on_local_move(1919, 0, 100, 50))
        self.assertEqual(b.backend.pos, (104, 50))
        self.assertTrue(a.on_local_button("left", True))
        self.assertTrue(a.on_local_button("left", False))
        self.assertTrue(a.on_local_scroll(0, 1))
        self.assertEqual(b.backend.events, [("left", True), ("left", False), ("scroll", 0.0, 1.0)])
        # Con trỏ bị chặn trong màn hình B.
        a.on_local_move(1919, 0, 99999, 99999)
        self.assertEqual(b.backend.pos, (1439, 899))

    def test_return_to_origin_screen(self):
        a, b = pair()
        a.on_local_move(1920, 0, 1, 0)
        a.on_local_move(1919, 0, 0, 450)
        a.on_local_move(1919, 0, -10, 0)  # vượt cạnh trái của B -> quay về A
        self.assertEqual((a.state, b.state), (LOCAL, LOCAL))
        self.assertFalse(a.backend.grabbed)
        x, y = a.backend.pos
        self.assertEqual(x, 1915)
        self.assertAlmostEqual(y, 540, delta=1)
        # Sau khi về, chuột A lại hoạt động bình thường.
        self.assertFalse(a.on_local_move(900, 500, -5, 0))

    def test_other_direction(self):
        a, b = pair()
        self.assertTrue(b.on_local_move(0, 450, -3, 0))  # chuột của B chạm cạnh trái
        self.assertEqual((a.state, b.state), (CONTROLLED, REMOTE))
        self.assertEqual(a.backend.pos, (1915, 540))

    def test_no_switch_while_dragging(self):
        a, b = pair()
        a.backend.buttons_down = True
        self.assertFalse(a.on_local_move(1920, 500, 5, 0))
        self.assertEqual(a.state, LOCAL)

    def test_no_leave_while_remote_button_held(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)
        a.on_local_button("left", True)
        a.on_local_move(1919, 500, -50, 0)
        self.assertEqual(b.state, CONTROLLED)
        self.assertEqual(b.backend.pos[0], 0)
        a.on_local_button("left", False)
        a.on_local_move(1919, 500, -1, 0)
        self.assertEqual((a.state, b.state), (LOCAL, LOCAL))

    def test_speed(self):
        a, b = pair(speed_b=0.5)
        a.on_local_move(1920, 0, 1, 0)
        a.on_local_move(1919, 0, 100, 0)
        self.assertEqual(b.backend.pos, (54, 0))

    def test_disconnect_releases_everything(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)
        a.on_local_button("left", True)
        a.on_disconnected()
        b.on_disconnected()
        self.assertEqual((a.state, b.state), (LOCAL, LOCAL))
        self.assertFalse(a.backend.grabbed)
        self.assertEqual(b.backend.events[-1], ("left", False))
        self.assertFalse(a.on_local_move(1920, 500, 1, 0))  # không còn kết nối thì không chuyển

    def test_simultaneous_enter_server_wins(self):
        a, b = pair()
        a._send_fn = b._send_fn = lambda m: None  # cắt mạng để cả hai cùng "enter"
        a.on_local_move(1920, 500, 1, 0)
        b.on_local_move(0, 400, -1, 0)
        a.on_message({"t": "enter", "r": 0.5})
        b.on_message({"t": "enter", "r": 0.5})
        self.assertEqual((a.state, b.state), (REMOTE, CONTROLLED))
        self.assertFalse(b.backend.grabbed)


class KeyboardTest(unittest.TestCase):
    def test_before_any_mouse_use_each_keyboard_types_locally(self):
        a, b = pair()
        self.assertFalse(a.on_local_key("a", True))
        self.assertFalse(b.on_local_key("a", True))
        self.assertEqual((a.backend.keys, b.backend.keys), ([], []))

    def test_keys_follow_the_cursor(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)  # chuột A sang màn hình B -> B active
        self.assertTrue(a.on_local_key("ctrl_l", True))
        self.assertTrue(a.on_local_key("c", True))
        self.assertTrue(a.on_local_key("c", False))
        self.assertTrue(a.on_local_key("ctrl_l", False))
        self.assertEqual(b.backend.keys, [("ctrl_l", True), ("c", True), ("c", False), ("ctrl_l", False)])
        self.assertFalse(b.on_local_key("x", True))  # bàn phím của B gõ ngay tại B
        self.assertFalse(b.on_local_key("x", False))
        # Chuột quay về A -> A active: bàn phím A gõ tại A, bàn phím B gõ sang A.
        a.on_local_move(1919, 500, -50, 0)
        self.assertEqual((a.state, b.state), (LOCAL, LOCAL))
        self.assertFalse(a.on_local_key("a", True))
        self.assertTrue(b.on_local_key("z", True))
        self.assertTrue(b.on_local_key("z", False))
        self.assertEqual(a.backend.keys, [("z", True), ("z", False)])

    def test_local_mouse_claims_keyboard_back(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)
        a.on_local_move(1919, 500, -50, 0)  # A active, B đang gõ sang A
        self.assertTrue(b.on_local_key("q", True))
        self.assertTrue(b.on_local_key("q", False))
        b.on_local_move(700, 400, 2, 1)  # rung nhẹ: chưa giành
        self.assertTrue(b.on_local_key("q", True))
        self.assertTrue(b.on_local_key("q", False))
        b.on_local_move(700, 400, 30, 10)  # dùng chuột của B thật sự -> B active
        self.assertFalse(b.on_local_key("w", True))
        self.assertTrue(a.on_local_key("e", True))  # giờ bàn phím A gõ sang B
        self.assertEqual(b.backend.keys, [("e", True)])

    def test_key_release_follows_its_press(self):
        a, b = pair()
        self.assertFalse(a.on_local_key("shift_l", True))  # nhấn khi A active
        a.on_local_move(1920, 500, 1, 0)  # rồi sang B
        self.assertFalse(a.on_local_key("shift_l", False))  # nhả vẫn về A, không kẹt Shift
        self.assertTrue(a.on_local_key("a", True))  # nhấn khi B active
        a.on_local_move(1919, 500, -50, 0)  # rồi về A
        self.assertTrue(a.on_local_key("a", False))  # nhả vẫn sang B
        self.assertEqual(b.backend.keys, [("a", True), ("a", False)])

    def test_unicode_text_and_bad_key_names(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)
        self.assertTrue(a.on_local_text("ệ", True))
        self.assertTrue(a.on_local_text("", False))
        b.on_message({"t": "k", "n": "khong-co-phim-nay", "d": True})
        self.assertEqual(b.backend.keys, [("text", "ệ")])

    def test_disconnect_releases_held_keys(self):
        a, b = pair()
        a.on_local_move(1920, 500, 1, 0)
        a.on_local_key("ctrl_l", True)
        a.on_disconnected()
        b.on_disconnected()
        self.assertEqual(b.backend.keys, [("ctrl_l", True), ("ctrl_l", False)])
        self.assertFalse(a.on_local_key("a", True))

    def test_old_peer_never_swallows_keys(self):
        a, b = pair()
        a.peer_keyboard = False
        a.on_local_move(1920, 500, 1, 0)
        self.assertFalse(a.on_local_key("a", True))

    def test_key_table_is_consistent(self):
        from mm.keys import KEYS, mac_tables
        self.assertEqual(len({k[0] for k in KEYS}), len(KEYS))
        self.assertEqual(len({(k[1], k[2]) for k in KEYS}), len(KEYS))
        self.assertEqual(len({k[3] for k in KEYS}), len(KEYS))
        by_name, by_code = mac_tables(True)
        self.assertEqual((by_name["ctrl_l"], by_name["meta_l"], by_code[55]), (55, 59, "ctrl_l"))
        self.assertEqual(mac_tables(False)[0]["ctrl_l"], 59)


class AutoRoleTest(unittest.TestCase):
    def make(self, port, host=None, side="right", size=(1920, 1080)):
        logs = []
        sess = Session(FakeBackend(*size), side, log=logs.append)
        link = Link(sess, "auto", host, port, "bimat", log=logs.append)
        self.addCleanup(link.close)
        return sess, link, logs

    def test_first_becomes_server_second_becomes_client(self):
        port = free_port()
        a, la, alog = self.make(port)
        la.start()
        self.assertTrue(wait_for(lambda: any("is the server" in x for x in alog), 6), alog)
        b, lb, blog = self.make(port, host="127.0.0.1", side="left", size=(1440, 900))
        lb.start()
        self.assertTrue(wait_for(lambda: a.connected and b.connected, 8), (alog, blog))
        self.assertTrue(any("is the client" in x for x in blog), blog)
        self.assertEqual((a.is_server, b.is_server), (True, False))
        # Chuột vẫn qua lại bình thường với vai trò tự chọn.
        a.on_local_move(1920, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.state == CONTROLLED))

    def test_same_side_on_both_machines_is_fixed_by_the_client(self):
        port = free_port()
        a, la, alog = self.make(port, side="right")
        la.start()
        self.assertTrue(wait_for(lambda: any("is the server" in x for x in alog), 6), alog)
        b, lb, blog = self.make(port, host="127.0.0.1", side="right")
        lb.start()
        self.assertTrue(wait_for(lambda: a.connected and b.connected, 8), (alog, blog))
        self.assertEqual((a.side, b.side), ("right", "left"))

    def test_port_already_in_use_is_reported_not_fatal(self):
        port = free_port()
        busy = socket.socket()
        busy.bind(("0.0.0.0", port))
        busy.listen(1)
        self.addCleanup(busy.close)
        logs = []
        sess = Session(FakeBackend(1920, 1080), "right", log=logs.append)
        link = Link(sess, "server", None, port, "x", log=logs.append)
        self.addCleanup(link.close)
        link.start()
        self.assertTrue(wait_for(lambda: any("Cannot open port" in x for x in logs), 4), logs)


@unittest.skipUnless(sys.platform == "win32", "Windows clipboard only")
class WinImageFileTest(unittest.TestCase):
    """Copy một FILE hình (vd. ảnh chụp màn hình của CleanShot) phải dán ra được hình trên Windows."""

    def make_png(self, path, w, h, pixels):
        import struct
        import zlib

        def chunk(tag, data):
            body = tag + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        raw = b"".join(b"\0" + bytes(v for px in pixels[y * w:(y + 1) * w] for v in px) for y in range(h))
        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

    def test_png_file_becomes_a_bottom_up_24bit_dib_on_white(self):
        import struct
        import tempfile
        from mm.win import WinBackend, image_file_to_dib
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        path = os.path.join(d, "shot.png")
        # 3x2: hàng trên đỏ, lục, lam; hàng dưới trắng, đen, trong suốt hoàn toàn
        self.make_png(path, 3, 2, [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255),
                                   (255, 255, 255, 255), (0, 0, 0, 255), (9, 9, 9, 0)])
        dib = image_file_to_dib(path)
        size, w, h, planes, bpp, comp = struct.unpack_from("<IiiHHI", dib, 0)
        self.assertEqual((size, w, h, planes, bpp, comp), (40, 3, 2, 1, 24, 0))
        row = 12  # 3 điểm ảnh x 3 byte, đệm lên bội số của 4
        self.assertEqual(len(dib), 40 + row * 2)
        bottom, top = dib[40:40 + 9], dib[40 + row:40 + row + 9]  # DIB lưu từ dưới lên, thứ tự B G R
        self.assertEqual(top, bytes([0, 0, 255, 0, 255, 0, 255, 0, 0]))
        self.assertEqual(bottom, bytes([255, 255, 255, 0, 0, 0, 255, 255, 255]))  # trong suốt -> trắng
        # Chỉ khi copy đúng một file hình mới kèm dữ liệu hình; trường hợp khác giữ nguyên.
        self.assertEqual(len(WinBackend._image_formats([path])), 2)  # CF_DIB + "PNG"
        self.assertEqual(WinBackend._image_formats([path, path]), [])
        self.assertEqual(WinBackend._image_formats([__file__]), [])
        self.assertEqual(WinBackend._image_formats([os.path.join(d, "missing.png")]), [])
        bad = os.path.join(d, "broken.png")
        with open(bad, "wb") as f:
            f.write(b"not an image")
        self.assertEqual(WinBackend._image_formats([bad]), [])


class EntryPointTest(unittest.TestCase):
    def test_every_source_file_compiles(self):
        import glob
        import py_compile
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for path in glob.glob(os.path.join(root, "*.py")) + glob.glob(os.path.join(root, "mm", "*.py")):
            py_compile.compile(path, doraise=True)

    def test_entry_point_imports(self):
        import magicmouse
        self.assertTrue(callable(magicmouse.main))


class ClipboardTest(unittest.TestCase):
    def test_seal_roundtrip_and_tamper(self):
        key = b"k" * 32
        text = "Xin chào\nMagicShare 🖱 " * 500
        boxed = seal(key, text)
        self.assertNotIn("MagicShare", boxed)
        self.assertEqual(unseal(key, boxed), text)
        self.assertNotEqual(seal(key, text), boxed)  # mỗi lần mã hoá ra kết quả khác
        with self.assertRaises(ValueError):
            unseal(b"x" * 32, boxed)
        bad = ("B" if boxed[30] != "B" else "C").join((boxed[:30], boxed[31:]))
        with self.assertRaises(ValueError):
            unseal(key, bad)

    def run_pair(self, password="bimat"):
        port = free_port()
        a = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
        b = Session(FakeBackend(1440, 900), "left", log=quiet)
        la = Link(a, "server", "127.0.0.1", port, password, log=quiet)
        lb = Link(b, "client", "127.0.0.1", port, password, log=quiet)
        stop = threading.Event()
        for s in (a, b):
            threading.Thread(target=s.clipboard_loop, args=(stop,), daemon=True).start()
        la.start()
        lb.start()
        self.addCleanup(la.close)
        self.addCleanup(lb.close)
        self.addCleanup(stop.set)
        self.assertTrue(wait_for(lambda: a.connected and b.connected))
        return a, b

    def test_copy_here_paste_there_both_ways(self):
        a, b = self.run_pair()
        a.backend.copy("từ Windows\ndòng 2")
        self.assertTrue(wait_for(lambda: b.backend.clip == "từ Windows\ndòng 2"))
        b.backend.copy("từ Mac")
        self.assertTrue(wait_for(lambda: a.backend.clip == "từ Mac"))
        # Không dội ngược: mỗi máy chỉ bị ghi clipboard đúng 1 lần.
        time.sleep(1.2)
        self.assertEqual((a.backend.seq, b.backend.seq), (2, 2))

    def test_large_text(self):
        a, b = self.run_pair()
        big = "ă" * 300000
        a.backend.copy(big)
        self.assertTrue(wait_for(lambda: b.backend.clip == big, 10))

    def test_image_both_ways(self):
        a, b = self.run_pair()
        img = make_bmp(64, 48)
        a.backend.copy(image=img)
        self.assertTrue(wait_for(lambda: b.backend.image == img, 10))
        img2 = make_bmp(5, 7, seed=9)
        b.backend.copy(image=img2)
        self.assertTrue(wait_for(lambda: a.backend.image == img2, 10))
        time.sleep(1.2)  # không dội ngược
        self.assertEqual((a.backend.seq, b.backend.seq), (2, 2))

    def test_files_and_folders(self):
        a, b = self.run_pair()
        src = self.tree()
        a.backend.copy(text="report.txt", files=[os.path.join(src, "report.txt"), os.path.join(src, "photos")])
        self.assertTrue(wait_for(lambda: len(b.backend.files) == 2, 10))
        got = {os.path.basename(p): p for p in b.backend.files}
        with open(got["report.txt"], encoding="utf-8") as f:
            self.assertEqual(f.read(), "báo cáo")
        with open(os.path.join(got["photos"], "sub", "x.bin"), "rb") as f:
            self.assertEqual(f.read(), bytes(range(256)) * 100)
        self.assertTrue(os.path.isdir(os.path.join(got["photos"], "empty")))
        self.assertIsNone(b.backend.clip)  # ưu tiên file hơn tên file dạng chữ

    def test_mouse_keeps_flowing_during_a_big_transfer(self):
        a, b = self.run_pair()
        big = make_bmp(1500, 1000, seed=3)  # ~6 MB
        a.backend.copy(image=big)
        a.on_local_move(1920, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.state == CONTROLLED, 10))
        t0 = time.time()
        for _ in range(20):
            a.on_local_move(1919, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.backend.pos is not None and b.backend.pos[0] >= 20, 10))
        moved = time.time() - t0
        self.assertTrue(wait_for(lambda: b.backend.image == big, 30))
        self.assertLess(moved, 2.0)

    def test_text_wins_over_its_picture(self):
        a, b = pair()
        a.backend.copy(text="ô A1", image=make_bmp(2, 2))
        self.assertEqual(a._read_clipboard(), ("text", "ô A1"))
        a.backend.copy(image=make_bmp(2, 2))
        self.assertEqual(a._read_clipboard()[0], "image")

    def tree(self):
        src = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, src, True)
        with open(os.path.join(src, "report.txt"), "w", encoding="utf-8") as f:
            f.write("báo cáo")
        os.makedirs(os.path.join(src, "photos", "sub"))
        os.makedirs(os.path.join(src, "photos", "empty"))
        with open(os.path.join(src, "photos", "sub", "x.bin"), "wb") as f:
            f.write(bytes(range(256)) * 100)
        return src

    def test_disabled_side_ignores_incoming(self):
        a, b = pair()
        b.clipboard = False
        b.on_message({"t": "clip", "text": "x"})
        self.assertIsNone(b.backend.clip)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class NetTest(unittest.TestCase):
    def start(self, pw_server, pw_client):
        port = free_port()
        a = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
        b = Session(FakeBackend(1440, 900), "left", log=quiet)
        la = Link(a, "server", "127.0.0.1", port, pw_server, log=quiet)
        lb = Link(b, "client", "127.0.0.1", port, pw_client, log=quiet)
        la.start()
        lb.start()
        self.addCleanup(la.close)
        self.addCleanup(lb.close)
        return a, b, la, lb

    def test_end_to_end_over_tcp(self):
        a, b, la, lb = self.start("bimat", "bimat")
        self.assertTrue(wait_for(lambda: a.connected and b.connected))
        a.on_local_move(1920, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.state == CONTROLLED))
        for _ in range(200):
            a.on_local_move(1919, 540, 1, 1)
        self.assertTrue(wait_for(lambda: b.backend.pos == (204, 650)), b.backend.pos)
        a.on_local_move(1919, 540, -500, 0)
        self.assertTrue(wait_for(lambda: a.state == LOCAL and not a.backend.grabbed))
        # Mất kết nối khi đang điều khiển máy kia -> chuột được trả lại.
        a.on_local_move(1920, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.state == CONTROLLED))
        lb.close()
        self.assertTrue(wait_for(lambda: a.state == LOCAL and not a.backend.grabbed, 10))

    def test_wrong_password_rejected(self):
        a, b, la, lb = self.start("bimat", "sai")
        self.assertFalse(wait_for(lambda: a.connected or b.connected, 1.5))


class MultiPairTest(unittest.TestCase):
    """Nhiều cặp máy trong cùng một mạng LAN, mỗi cặp một mật khẩu."""

    def server(self, password):
        port = free_port()
        sess = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
        logs = []
        link = Link(sess, "server", "127.0.0.1", port, password, log=logs.append)
        link.start()
        self.addCleanup(link.close)
        self.assertTrue(wait_for(lambda: link._serving))
        return sess, link, port, logs

    def client(self, port, password):
        sess = Session(FakeBackend(1440, 900), "left", log=quiet)
        link = Link(sess, "client", "127.0.0.1", port, password, log=quiet)
        self.addCleanup(link.close)
        return sess, link

    def probe(self, port, password):
        prober = Link(Session(FakeBackend(800, 600), "left", log=quiet), "auto", None, port, password, log=quiet)
        prober._discover_addr = "127.0.0.1"
        return prober._discover()

    def test_discovery_packets_are_bound_to_the_password(self):
        ask = discover_ask(b"cap-1", "abc")
        self.assertEqual(check_ask(b"cap-1", ask), "abc")
        self.assertIsNone(check_ask(b"cap-2", ask))
        self.assertIsNone(check_ask(b"cap-1", ask.replace(b"abc", b"abd")))
        self.assertIsNone(check_ask(b"cap-1", b"MAGICMOUSE?"))  # bản cũ
        reply = discover_reply(b"cap-1", "abc", "id1")
        self.assertEqual(check_reply(b"cap-1", "abc", reply), "id1")
        self.assertIsNone(check_reply(b"cap-2", "abc", reply))
        self.assertIsNone(check_reply(b"cap-1", "xyz", reply))  # trả lời cho gói hỏi khác

    def test_server_answers_only_its_own_pair(self):
        _, link, port, _ = self.server("cap-1")
        self.assertIsNone(self.probe(port, "cap-2"))
        found = self.probe(port, "cap-1")
        self.assertEqual(found, ("127.0.0.1", link._id))

    def test_paired_server_stops_answering(self):
        a, _, port, _ = self.server("cap-1")
        b, lb = self.client(port, "cap-1")
        lb.start()
        self.assertTrue(wait_for(lambda: a.connected and b.connected))
        self.assertIsNone(self.probe(port, "cap-1"))
        lb.close()
        self.assertTrue(wait_for(lambda: not a.connected, 10))
        self.assertIsNotNone(self.probe(port, "cap-1"))

    def test_silent_stranger_does_not_block_the_real_peer(self):
        a, _, port, _ = self.server("cap-1")
        stranger = socket.create_connection(("127.0.0.1", port))  # kết nối rồi im lặng
        self.addCleanup(stranger.close)
        b, lb = self.client(port, "cap-1")
        lb.start()
        self.assertTrue(wait_for(lambda: a.connected and b.connected, 3))  # nhanh hơn TIMEOUT 5 giây

    def test_third_machine_cannot_take_over_a_pair(self):
        a, _, port, logs = self.server("cap-1")
        b, lb = self.client(port, "cap-1")
        lb.start()
        self.assertTrue(wait_for(lambda: a.connected and b.connected))
        c, lc = self.client(port, "cap-1")
        lc.start()
        self.assertTrue(wait_for(lambda: any("already connected" in x for x in logs)), logs)
        self.assertFalse(c.connected)
        self.assertTrue(a.connected and b.connected)
        a.on_local_move(1920, 540, 1, 0)
        self.assertTrue(wait_for(lambda: b.state == CONTROLLED))  # cặp cũ vẫn chạy bình thường


def make_bmp(w, h, seed=1):
    """File BMP 32 bit (dạng truyền qua mạng) với nội dung giả."""
    px = bytes((i * seed + i // 7) & 0xFF if i % 4 != 3 else 255 for i in range(w * h * 4))
    dib = struct.pack("<IiiHHIIiiII", 40, w, h, 1, 32, 0, len(px), 0, 0, 0, 0) + px
    return clipfmt.dib_to_bmp(dib)


class ClipFormatTest(unittest.TestCase):
    def test_windows_dib_with_zero_alpha_becomes_opaque(self):
        px = bytes([1, 2, 3, 0] * 6)
        dib = struct.pack("<IiiHHIIiiII", 40, 3, 2, 1, 32, 0, len(px), 0, 0, 0, 0) + px
        bmp = clipfmt.dib_to_bmp(dib)
        self.assertEqual(bmp[:2], b"BM")
        self.assertEqual(struct.unpack_from("<I", bmp, 10)[0], 54)
        self.assertEqual(bmp[54:58], bytes([1, 2, 3, 255]))
        self.assertEqual(clipfmt.bmp_size(bmp), (3, 2))

    def test_top_down_v5_bmp_becomes_plain_bottom_up_dib(self):
        w, h = 2, 2
        rows = [bytes([1, 1, 1, 255, 2, 2, 2, 255]), bytes([3, 3, 3, 255, 4, 4, 4, 255])]  # hàng trên trước
        v5 = struct.pack("<IiiHHIIiiII", 124, w, -h, 1, 32, 3, 16, 0, 0, 0, 0)
        v5 += struct.pack("<IIII", 0xFF0000, 0xFF00, 0xFF, 0xFF000000) + bytes(124 - 56)
        bmp = b"BM" + struct.pack("<IHHI", 14 + len(v5) + 16, 0, 0, 14 + 124) + v5 + b"".join(rows)
        dib = clipfmt.bmp_to_dib(bmp)
        self.assertEqual(struct.unpack_from("<IiiHHI", dib, 0), (40, 2, 2, 1, 32, 0))
        self.assertEqual(dib[40:], rows[1] + rows[0])  # hàng dưới trước

    def test_24_bit_rows_are_padded(self):
        w, h = 3, 2  # 9 byte mỗi hàng -> đệm thành 12
        rows = [bytes(range(9)) + b"\0\0\0", bytes(range(9, 18)) + b"\0\0\0"]
        info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 24, 0, 24, 0, 0, 0, 0)
        bmp = b"BM" + struct.pack("<IHHI", 14 + 40 + 24, 0, 0, 54) + info + b"".join(rows)
        self.assertEqual(clipfmt.bmp_to_dib(bmp)[40:], rows[1] + rows[0])

    def test_pack_limit_and_name_clash(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        for d in ("a", "b"):
            os.makedirs(os.path.join(root, d))
            with open(os.path.join(root, d, "same.txt"), "w") as f:
                f.write(d)
        paths = [os.path.join(root, "a", "same.txt"), os.path.join(root, "b", "same.txt")]
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        got = clipfmt.unpack_files(clipfmt.pack_files(paths), out)
        self.assertEqual([os.path.basename(p) for p in got], ["same.txt", "same (2).txt"])
        with self.assertRaises(clipfmt.TooLarge):
            clipfmt.pack_files(paths, limit=1)

    def test_unpack_never_writes_outside(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../../evil.txt", "x")
            z.writestr("/abs.txt", "y")
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        for p in clipfmt.unpack_files(buf.getvalue(), out):
            self.assertTrue(os.path.realpath(p).startswith(os.path.realpath(out)), p)

    def test_seal_bytes(self):
        key = b"k" * 32
        data = os.urandom(3 * 1024 * 1024 + 5)
        boxed = seal_bytes(key, data)
        self.assertEqual(unseal_bytes(key, boxed), data)
        with self.assertRaises(ValueError):
            unseal_bytes(b"x" * 32, boxed)
        bad = bytearray(boxed)
        bad[100] ^= 1
        with self.assertRaises(ValueError):
            unseal_bytes(key, bytes(bad))


class FakeOutput:
    instances = []

    def __init__(self):
        self.jitter = None
        self.stopped = False
        FakeOutput.instances.append(self)

    def format(self):
        return "f32", 2, 44100

    def start(self, jitter):
        self.jitter = jitter

    def stop(self):
        self.stopped = True


class FakeCapture:
    def __init__(self, on_pcm, log=print):
        self.on_pcm = on_pcm
        self.stopped = threading.Event()

    def start(self):
        def run():
            tone = struct.pack("<%dh" % (2 * audio.PACKET_FRAMES), *([1000, -1000] * audio.PACKET_FRAMES))
            while not self.stopped.wait(0.02):
                self.on_pcm(tone)
        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self.stopped.set()


class AudioFormatTest(unittest.TestCase):
    def test_encoder_resamples_and_packs_20ms_packets(self):
        enc = audio.Encoder("f32", 1, 44100)  # micro 1 kênh, 44.1 kHz
        out = []
        for _ in range(10):  # 10 x 441 khung = 0.1 giây
            out += enc.feed(struct.pack("<441f", *([0.5] * 441)))
        self.assertEqual(len(out), 5)  # 0.1 giây ở 48 kHz = 5 gói 20 ms
        self.assertTrue(all(len(p) == audio.PACKET for p in out))
        vals = struct.unpack("<%dh" % (audio.PACKET // 2), out[-1])
        self.assertTrue(all(abs(v - 16383) <= 1 for v in vals), vals[:6])

    def test_decoder_to_device_format(self):
        pcm = struct.pack("<4h", 16384, -16384, 32767, -32768)
        self.assertEqual(audio.Decoder("i16", 2, 48000)(pcm), pcm)
        f = struct.unpack("<8f", audio.Decoder("f32", 4, 48000)(pcm))
        self.assertEqual(f, (0.5, -0.5, 0.0, 0.0, 32767 / 32768.0, -1.0, 0.0, 0.0))

    def test_jitter_buffer_primes_and_caps_latency(self):
        jb = audio.JitterBuffer(4, 1000, target=0.01, limit=0.05)  # 10 khung / tối đa 50 khung
        jb.push(b"\1" * 20)
        self.assertEqual(jb.pull(8), bytes(8))  # chưa đủ 10 khung: phát im lặng
        jb.push(b"\2" * 20)
        self.assertEqual(jb.pull(8), b"\1" * 8)
        jb.push(b"\3" * 400)  # dồn quá nhiều: chỉ giữ lại mức mục tiêu
        self.assertEqual(jb.level(), 40)
        self.assertEqual(jb.pull(40), b"\3" * 40)
        self.assertEqual(jb.pull(4), bytes(4))  # cạn: bù im lặng và chờ gom lại


class SoundTest(unittest.TestCase):
    def start(self, a_audio, b_audio):
        port = free_port()
        FakeOutput.instances = []
        a = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
        b = Session(FakeBackend(1440, 900), "left", log=quiet)
        a.audio, b.audio = a_audio, b_audio
        a.sound = True
        la = Link(a, "server", "127.0.0.1", port, "pw", log=quiet)
        lb = Link(b, "client", "127.0.0.1", port, "pw", log=quiet)
        la.start()
        lb.start()
        self.addCleanup(la.close)
        self.addCleanup(lb.close)
        self.assertTrue(wait_for(lambda: a.connected and b.connected))
        return a, b, la, lb

    def test_sound_moves_to_the_other_machine(self):
        a, b, la, lb = self.start((FakeCapture, None), (None, FakeOutput))
        self.assertTrue(wait_for(lambda: FakeOutput.instances and FakeOutput.instances[0].jitter
                                 and FakeOutput.instances[0].jitter.level() > 0))
        out = FakeOutput.instances[0]
        with out.jitter.lock:
            data = bytes(out.jitter.buf)
        vals = [v for v in struct.unpack("<%df" % (len(data) // 4), data) if v]
        self.assertTrue(vals and all(abs(abs(v) - 1000 / 32768.0) < 0.002 for v in vals), vals[:6])
        cap = a._capture
        lb.close()
        self.assertTrue(wait_for(lambda: cap.stopped.is_set() and out.stopped, 10))

    def test_not_shared_when_the_other_machine_cannot_play(self):
        a, b, la, lb = self.start((FakeCapture, None), (None, None))
        time.sleep(0.3)
        self.assertIsNone(a._capture)
        self.assertEqual(FakeOutput.instances, [])


class I18nTest(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    FILES = ["magicmouse.py", "magicmouse_gui.py", "mm/net.py", "mm/core.py", "mm/mac.py", "mm/win.py", "mm/audio.py", "mm/tray.py"]
    SPEC = re.compile(r"%[-+ 0#]*\d*(?:\.\d+)?[sdrfx%]")

    def tearDown(self):
        set_lang("en")

    def test_every_message_has_a_translation_with_the_same_placeholders(self):
        keys = set()
        for f in self.FILES:
            with open(os.path.join(self.ROOT, f), encoding="utf-8") as fh:
                src = fh.read()
            keys |= {ast.literal_eval(m) for m in re.findall(r'\b(?:tr|N_)\(("(?:[^"\\]|\\.)*")\)', src)}
        self.assertGreater(len(keys), 50)
        self.assertEqual(set(LANGS) - {"en"}, set(CATALOGS))
        for lang, catalog in CATALOGS.items():
            self.assertEqual(sorted(k for k in keys if k not in catalog), [], lang)
            for en, text in catalog.items():
                self.assertEqual(sorted(self.SPEC.findall(en)), sorted(self.SPEC.findall(text)), (lang, en))

    def test_default_is_english_and_unknown_falls_back(self):
        self.assertEqual(tr("Connection lost: %s"), "Connection lost: %s")
        set_lang("vi")
        self.assertEqual(tr("Connection lost: %s") % "x", "Mất kết nối: x")
        self.assertEqual(tr("not in the catalog"), "not in the catalog")
        set_lang("xx")
        self.assertEqual(get_lang(), "en")

    def test_status_reported_independently_of_language(self):
        set_lang("vi")
        port = free_port()
        states = []
        a = Session(FakeBackend(1920, 1080), "right", is_server=True, log=quiet)
        b = Session(FakeBackend(1440, 900), "left", log=quiet)
        la = Link(a, "server", "127.0.0.1", port, "pw", log=quiet)
        lb = Link(b, "client", "127.0.0.1", port, "pw", log=quiet)
        la.status = states.append
        self.addCleanup(la.close)
        la.start()
        lb.start()
        self.assertTrue(wait_for(lambda: "connected" in states))
        lb.close()
        self.assertTrue(wait_for(lambda: "disconnected" in states, 10))


if __name__ == "__main__":
    unittest.main()

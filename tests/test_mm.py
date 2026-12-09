"""Kiểm thử logic chuyển màn hình bằng backend giả (không đụng tới chuột thật).

Chạy:  python -m unittest discover -s tests
"""
import os
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mm.core import CONTROLLED, LOCAL, REMOTE, Session  # noqa: E402
from mm.net import Link, seal, unseal  # noqa: E402


class FakeBackend:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.pos = None
        self.grabbed = False
        self.events = []
        self.buttons_down = False
        self.clip = None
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
        self.clip = text
        self.seq += 1

    def copy(self, text):
        """Giả lập người dùng nhấn Ctrl+C."""
        self.clip = text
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


class ClipboardTest(unittest.TestCase):
    def test_seal_roundtrip_and_tamper(self):
        key = b"k" * 32
        text = "Xin chào\nMagicMouse 🖱 " * 500
        boxed = seal(key, text)
        self.assertNotIn("MagicMouse", boxed)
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


if __name__ == "__main__":
    unittest.main()

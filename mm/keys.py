"""Bảng phím trung lập: tên phím <-> scancode Windows <-> keycode macOS.

Ánh xạ theo VỊ TRÍ phím vật lý, nên bộ gõ/layout của máy NHẬN quyết định ký tự gõ ra.
Mỗi dòng: (tên, scancode Windows, cờ extended, keycode macOS).
"""

KEYS = [
    ("esc", 0x01, 0, 53),
    ("1", 0x02, 0, 18), ("2", 0x03, 0, 19), ("3", 0x04, 0, 20), ("4", 0x05, 0, 21), ("5", 0x06, 0, 23),
    ("6", 0x07, 0, 22), ("7", 0x08, 0, 26), ("8", 0x09, 0, 28), ("9", 0x0A, 0, 25), ("0", 0x0B, 0, 29),
    ("minus", 0x0C, 0, 27), ("equal", 0x0D, 0, 24), ("backspace", 0x0E, 0, 51), ("tab", 0x0F, 0, 48),
    ("q", 0x10, 0, 12), ("w", 0x11, 0, 13), ("e", 0x12, 0, 14), ("r", 0x13, 0, 15), ("t", 0x14, 0, 17),
    ("y", 0x15, 0, 16), ("u", 0x16, 0, 32), ("i", 0x17, 0, 34), ("o", 0x18, 0, 31), ("p", 0x19, 0, 35),
    ("lbracket", 0x1A, 0, 33), ("rbracket", 0x1B, 0, 30), ("enter", 0x1C, 0, 36), ("ctrl_l", 0x1D, 0, 59),
    ("a", 0x1E, 0, 0), ("s", 0x1F, 0, 1), ("d", 0x20, 0, 2), ("f", 0x21, 0, 3), ("g", 0x22, 0, 5),
    ("h", 0x23, 0, 4), ("j", 0x24, 0, 38), ("k", 0x25, 0, 40), ("l", 0x26, 0, 37),
    ("semicolon", 0x27, 0, 41), ("quote", 0x28, 0, 39), ("grave", 0x29, 0, 50), ("shift_l", 0x2A, 0, 56),
    ("backslash", 0x2B, 0, 42),
    ("z", 0x2C, 0, 6), ("x", 0x2D, 0, 7), ("c", 0x2E, 0, 8), ("v", 0x2F, 0, 9), ("b", 0x30, 0, 11),
    ("n", 0x31, 0, 45), ("m", 0x32, 0, 46), ("comma", 0x33, 0, 43), ("period", 0x34, 0, 47),
    ("slash", 0x35, 0, 44), ("shift_r", 0x36, 0, 60), ("kp_multiply", 0x37, 0, 67), ("alt_l", 0x38, 0, 58),
    ("space", 0x39, 0, 49), ("capslock", 0x3A, 0, 57),
    ("f1", 0x3B, 0, 122), ("f2", 0x3C, 0, 120), ("f3", 0x3D, 0, 99), ("f4", 0x3E, 0, 118),
    ("f5", 0x3F, 0, 96), ("f6", 0x40, 0, 97), ("f7", 0x41, 0, 98), ("f8", 0x42, 0, 100),
    ("f9", 0x43, 0, 101), ("f10", 0x44, 0, 109), ("f11", 0x57, 0, 103), ("f12", 0x58, 0, 111),
    ("kp7", 0x47, 0, 89), ("kp8", 0x48, 0, 91), ("kp9", 0x49, 0, 92), ("kp_minus", 0x4A, 0, 78),
    ("kp4", 0x4B, 0, 86), ("kp5", 0x4C, 0, 87), ("kp6", 0x4D, 0, 88), ("kp_plus", 0x4E, 0, 69),
    ("kp1", 0x4F, 0, 83), ("kp2", 0x50, 0, 84), ("kp3", 0x51, 0, 85), ("kp0", 0x52, 0, 82),
    ("kp_decimal", 0x53, 0, 65), ("iso", 0x56, 0, 10),
    ("kp_enter", 0x1C, 1, 76), ("ctrl_r", 0x1D, 1, 62), ("kp_divide", 0x35, 1, 75), ("alt_r", 0x38, 1, 61),
    ("home", 0x47, 1, 115), ("up", 0x48, 1, 126), ("pageup", 0x49, 1, 116), ("left", 0x4B, 1, 123),
    ("right", 0x4D, 1, 124), ("end", 0x4F, 1, 119), ("down", 0x50, 1, 125), ("pagedown", 0x51, 1, 121),
    ("insert", 0x52, 1, 114), ("delete", 0x53, 1, 117),
    ("meta_l", 0x5B, 1, 55), ("meta_r", 0x5C, 1, 54), ("menu", 0x5D, 1, 110),
]

NAMES = frozenset(k[0] for k in KEYS)
WIN_TO_NAME = {(scan, ext): name for name, scan, ext, _ in KEYS}
NAME_TO_WIN = {name: (scan, ext) for name, scan, ext, _ in KEYS}

# Windows Ctrl <-> Mac Command (và phím Windows <-> Mac Control), để Ctrl+C/V/Z... dùng như nhau.
_SWAP = {"ctrl_l": "meta_l", "ctrl_r": "meta_r", "meta_l": "ctrl_l", "meta_r": "ctrl_r"}


def mac_tables(ctrl_is_cmd=True):
    """Trả về (tên -> keycode mac, keycode mac -> tên)."""
    by_name = {name: mac for name, _, _, mac in KEYS}
    if ctrl_is_cmd:
        by_name = {name: by_name[_SWAP.get(name, name)] for name in by_name}
    return by_name, {mac: name for name, mac in by_name.items()}

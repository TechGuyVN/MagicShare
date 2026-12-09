"""Đa ngôn ngữ. Chuỗi trong code viết bằng tiếng Anh (ngôn ngữ mặc định) và dùng luôn làm khoá.

Mỗi ngôn ngữ là một file mm/locales/<mã>.py chứa STRINGS = {tiếng Anh: bản dịch}.
Thêm ngôn ngữ mới: tạo file đó, rồi thêm mã + tên vào LANGS và import ở dưới.
Chuỗi chưa có bản dịch thì hiện tiếng Anh.
"""
from .locales import de, es, fr, id, ja, ko, pt, ru, th, vi, zh

# mã -> tên hiển thị, viết bằng chính ngôn ngữ đó (theo thứ tự trong menu)
LANGS = {
    "en": "English",
    "vi": "Tiếng Việt",
    "zh": "中文 (简体)",
    "ja": "日本語",
    "ko": "한국어",
    "es": "Español",
    "fr": "Français",
    "de": "Deutsch",
    "pt": "Português",
    "ru": "Русский",
    "th": "ไทย",
    "id": "Bahasa Indonesia",
}
DEFAULT = "en"
CATALOGS = {
    "vi": vi.STRINGS, "zh": zh.STRINGS, "ja": ja.STRINGS, "ko": ko.STRINGS, "es": es.STRINGS,
    "fr": fr.STRINGS, "de": de.STRINGS, "pt": pt.STRINGS, "ru": ru.STRINGS, "th": th.STRINGS,
    "id": id.STRINGS,
}

_lang = DEFAULT


def set_lang(code):
    global _lang
    _lang = code if code in LANGS else DEFAULT


def get_lang():
    return _lang


def tr(text):
    """Dịch một chuỗi tiếng Anh sang ngôn ngữ đang chọn."""
    return CATALOGS.get(_lang, {}).get(text, text)


def N_(text):
    """Đánh dấu chuỗi cần dịch nhưng dịch sau (lúc hiển thị bằng tr)."""
    return text

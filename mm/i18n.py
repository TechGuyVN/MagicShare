"""Đa ngôn ngữ. Chuỗi trong code viết bằng tiếng Anh (ngôn ngữ mặc định) và dùng luôn làm khoá.

Thêm ngôn ngữ mới: thêm mã vào LANGS và một bảng dịch {tiếng Anh: bản dịch} vào CATALOGS.
Chuỗi chưa có bản dịch thì hiện tiếng Anh.
"""

LANGS = {"en": "English", "vi": "Tiếng Việt"}  # mã -> tên hiển thị (viết bằng chính ngôn ngữ đó)
DEFAULT = "en"

_lang = DEFAULT


def set_lang(code):
    global _lang
    _lang = code if code in LANGS else DEFAULT


def get_lang():
    return _lang


def tr(text):
    """Dịch một chuỗi tiếng Anh sang ngôn ngữ đang chọn."""
    return CATALOGS.get(_lang, {}).get(text, text)


VI = {
    '   pointer speed': '   tốc độ con trỏ',
    '  optional; leave empty to discover': '  không bắt buộc; để trống = tự dò tìm',
    ' to %s': ' với %s',
    '(number, or auto)': '(số, hoặc auto)',
    '--- Features changed, restarting ...': '--- Thay đổi tính năng, đang khởi động lại ...',
    '--- Language changed, restarting ...': '--- Đã đổi ngôn ngữ, đang khởi động lại ...',
    "--speed must be a number or 'auto'": "--speed phải là số hoặc 'auto'",
    '-> mouse moved to the other machine': '-> chuột sang máy kia',
    '-> mouse returned to the other machine': '-> trả chuột về máy kia',
    '<- mouse arrived from the other machine': '<- chuột từ máy kia sang',
    '<- mouse is back on this machine': '<- chuột quay về máy này',
    'Another server found on the network -> this machine switches to client': 'Phát hiện server khác trong mạng -> máy này chuyển sang làm client',
    'AppKit is missing (pip3 install pyobjc-framework-Cocoa)': 'thiếu AppKit (pip3 install pyobjc-framework-Cocoa)',
    'Both machines chose the same side -> switched here: other machine is on the %s': 'Hai máy đặt cùng một bên -> máy này tự đổi: máy kia nằm bên %s',
    'Cannot open port %d (%s). Is another MagicShare running? Retrying ...': 'Không mở được cổng %d (%s). Có MagicShare khác đang chạy? Sẽ thử lại liên tục ...',
    'Cannot watch the clipboard: %r': 'Không theo dõi được clipboard: %r',
    'Cannot write the clipboard: %r': 'Không ghi được clipboard: %r',
    'Clipboard - copy on one machine, paste on the other': 'Clipboard - copy máy này, paste máy kia',
    'Clipboard error: %r': 'Lỗi clipboard: %r',
    'Clipboard not sent: the other machine does not support it (old version or turned off).': 'Không gửi clipboard: máy kia chưa hỗ trợ (bản cũ hoặc đã tắt).',
    'Clipboard too large (%d characters), not synced.': 'Clipboard quá lớn (%d ký tự), không đồng bộ.',
    'Connected to the other machine': 'Đã kết nối với máy kia',
    'Connected%s.': 'Đã kết nối%s.',
    'Connection lost: %s': 'Mất kết nối: %s',
    'Could not connect yet (%s), retrying ...': 'Chưa kết nối được (%s), sẽ thử lại liên tục ...',
    'Could not connect: %s': 'Không kết nối được: %s',
    'Could not enable discovery (%s); enter this IP on the other machine.': 'Không bật được tự dò tìm (%s); máy kia phải nhập IP.',
    'Could not install the keyboard hook (error %d)': 'Không cài được hook bàn phím (mã lỗi %d)',
    'Could not install the mouse hook (error %d)': 'Không cài được hook chuột (mã lỗi %d)',
    'Could not save config.json: %s': 'Không lưu được config.json: %s',
    'ERROR in thread %s:\n%s': 'LỖI trong luồng %s:\n%s',
    'ERROR: ': 'LỖI: ',
    'ERROR: %s': 'LỖI: %s',
    'ERROR: could not start the engine: %s': 'LỖI: không chạy được phần lõi: %s',
    'Error accepting a connection (%s), still waiting ...': 'Lỗi khi nhận kết nối (%s), tiếp tục chờ ...',
    'Event tap error: %r': 'Lỗi event tap: %r',
    'Features': 'Tính năng',
    'Found server at %s': 'Đã tìm thấy server ở %s',
    'Hook error: %r': 'Lỗi hook: %r',
    'Keyboard - keys go to the machine that has the mouse': 'Bàn phím - phím ăn ở máy đang có chuột',
    'Keyboard hook error: %r': 'Lỗi hook bàn phím: %r',
    'Keyboard: other machine': 'Bàn phím: ăn ở máy kia',
    'Keyboard: this machine': 'Bàn phím: ăn ở máy này',
    'Language': 'Ngôn ngữ',
    'Left': 'Trái',
    'MagicShare (%s) - other machine on the %s, clipboard %s, keyboard %s. Press Ctrl+C to quit.': 'MagicShare (%s) - máy kia ở bên %s, clipboard %s, bàn phím %s. Nhấn Ctrl+C để thoát.',
    'Missing library. Run: pip3 install pyobjc-framework-Quartz': 'Thiếu thư viện. Hãy chạy: pip3 install pyobjc-framework-Quartz',
    'Mouse (always on)': 'Chuột (luôn bật)',
    'Only Windows and macOS are supported.': 'Chỉ hỗ trợ Windows và macOS.',
    'Other machine IP': 'IP máy kia',
    'Other machine is also a server at %s -> this machine switches to client': 'Máy kia cũng đang làm server ở %s -> máy này chuyển sang làm client',
    'Other machine is on the': 'Máy kia nằm bên',
    'Other machine is running at %s -> this machine is the client': 'Máy kia đang chạy ở %s -> máy này làm client',
    'Other machine not found -> this machine is the server, waiting on port %d ...': 'Chưa thấy máy kia chạy -> máy này làm server, chờ ở cổng %d ...',
    'No permission to control the mouse/keyboard. Turn on MagicShare (or Terminal / the app running this command) in:\n  System Settings > Privacy & Security > Accessibility\n  System Settings > Privacy & Security > Input Monitoring': 'Chưa có quyền điều khiển chuột/bàn phím. Hãy bật MagicShare (hoặc Terminal / app đang chạy lệnh này) tại:\n  System Settings > Privacy & Security > Accessibility\n  System Settings > Privacy & Security > Input Monitoring',
    'Permission granted but macOS has not applied it yet. If nothing happens, quit and reopen the app (or Terminal).': 'Đã cấp quyền nhưng macOS chưa áp dụng. Nếu chờ lâu không chạy, hãy tắt hẳn rồi mở lại app (hoặc Terminal).',
    'Permission granted, starting.': 'Đã có quyền, bắt đầu chạy.',
    'Port / Speed': 'Cổng / Tốc độ',
    'Port must be a number from 1 to 65535.': 'Cổng phải là số từ 1 đến 65535.',
    'Received clipboard from the other machine (%d characters)': 'Đã nhận clipboard từ máy kia (%d ký tự)',
    'Rejected connection from %s: %s': 'Từ chối kết nối từ %s: %s',
    'Rejected connection from %s: already connected': 'Từ chối kết nối từ %s: máy này đã có cặp',
    'Requesting permission: %s.\n%s\nThe app continues automatically once access is granted.': 'Đang xin quyền: %s.\n%s\nApp sẽ tự chạy tiếp khi được cấp quyền.',
    'Right': 'Phải',
    'Running, not connected': 'Đang chạy, chưa kết nối',
    'Screen here %dx%d, other machine %dx%d, speed x%.2f': 'Màn hình máy này %dx%d, máy kia %dx%d, tốc độ x%.2f',
    'Sent clipboard to the other machine (%d characters)': 'Đã gửi clipboard sang máy kia (%d ký tự)',
    'SetClipboardData failed (error %d)': 'SetClipboardData thất bại (mã lỗi %d)',
    'Shared clipboard: on for both machines.': 'Clipboard dùng chung: bật ở cả hai máy.',
    'Shared keyboard: on for both machines (keys go to the machine that has the mouse).': 'Bàn phím dùng chung: bật ở cả hai máy (phím ăn ở máy đang có chuột).',
    'Shared password': 'Mật khẩu chung',
    'Show': 'Hiện',
    "Speed must be a positive number or 'auto'.": "Tốc độ phải là số dương hoặc 'auto'.",
    'Start': 'Bắt đầu',
    'Start automatically when the app opens': 'Tự bắt đầu khi mở app',
    'Stop': 'Dừng',
    'Stopped': 'Đã dừng',
    'Stopped with an error (see the log below)': 'Đã dừng do lỗi (xem log bên dưới)',
    'Stopped.': 'Đã thoát.',
    'This machine: %s  -  IP %s': 'Máy này: %s  -  IP %s',
    'Unexpected connection error: %r': 'Lỗi không mong đợi trong kết nối: %r',
    "WARNING: no password set; anyone on the network can control this machine's mouse.": 'CẢNH BÁO: chưa đặt mật khẩu, bất kỳ ai trong mạng cũng có thể điều khiển chuột máy này.',
    'WARNING: the other machine runs an old version or has the clipboard off -> clipboard NOT synced. Update the other machine and restart.': 'CẢNH BÁO: máy kia đang chạy bản cũ hoặc đã tắt clipboard -> KHÔNG đồng bộ được clipboard. Hãy cập nhật máy kia rồi chạy lại.',
    'WARNING: the other machine runs an old version or has the keyboard off -> keyboard NOT shared. Update the other machine and restart.': 'CẢNH BÁO: máy kia đang chạy bản cũ hoặc đã tắt bàn phím -> KHÔNG chia sẻ được bàn phím. Hãy cập nhật máy kia rồi chạy lại.',
    'Waiting for the other machine on port %d ...': 'Đang chờ máy kia kết nối ở cổng %d ...',
    'Windows Ctrl = Mac Command': 'Ctrl của Windows = Command của Mac',
    'clipboard failed authentication': 'clipboard không xác thực được',
    'clipboard is busy in another app': 'clipboard đang bị app khác chiếm',
    'corrupt clipboard': 'clipboard hỏng',
    'could not allocate clipboard memory': 'không cấp phát được bộ nhớ cho clipboard',
    'invalid message': 'thông điệp không hợp lệ',
    'left': 'trái',
    'line too long': 'dòng quá dài',
    'mode must be auto, server or client': 'chế độ phải là auto, server hoặc client',
    'no server found on the LAN': 'không tìm thấy server trong mạng LAN',
    'off': 'tắt',
    'on': 'bật',
    'right': 'phải',
    'the other machine closed the connection': 'máy kia đã đóng kết nối',
    'the other machine runs a different MagicShare version': 'máy kia không dùng cùng phiên bản MagicShare',
    'unknown': 'không rõ',
    'wrong password': 'sai mật khẩu',
}

CATALOGS = {"vi": VI}

#!/usr/bin/env python3
"""Đóng gói MagicShare thành một app tự chạy, không cần cài Python trên máy dùng.

  Windows -> dist/MagicShare.exe
  macOS   -> dist/MagicShare.app

Phải build trên đúng hệ điều hành đích. Cách dễ nhất: nhấp đôi build-windows.bat hoặc
build-mac.command (chúng tự cài PyInstaller rồi gọi file này).
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "MagicShare"
BUNDLE_ID = "vn.magicshare.app"
SIGN_IDENTITY = "MagicShare Local Signing"  # tạo bằng mac-signing-cert.sh


def mac_app_running():
    """True nếu bản build cũ trong dist/ đang chạy (build đè lên sẽ làm nó mất quyền)."""
    exe = os.path.join(HERE, "dist", NAME + ".app", "Contents", "MacOS", NAME)
    try:
        out = subprocess.run(["pgrep", "-f", exe], capture_output=True, text=True).stdout
    except OSError:
        return False
    return bool(out.strip())


def mac_finish_bundle(app, identity):
    """Thêm các khoá Info.plist mà PyInstaller không tự thêm, rồi ký lại gói app.

    NSLocalNetworkUsageDescription: từ macOS 15, app phải được phép "Local Network" mới gửi
    được gói tin tới máy khác trong LAN (dò tìm, kết nối); thiếu khoá này macOS không hỏi
    quyền đàng hoàng và mọi gói đều bị chặn (lỗi "No route to host")."""
    import plistlib
    path = os.path.join(app, "Contents", "Info.plist")
    with open(path, "rb") as f:
        info = plistlib.load(f)
    info["NSLocalNetworkUsageDescription"] = (
        "MagicShare finds and connects to your other computer on the local network "
        "to share the mouse, keyboard and clipboard.")
    # Quyền "System Audio Recording" (macOS 14.2+) để chuyển âm thanh của máy này sang máy kia.
    info["NSAudioCaptureUsageDescription"] = (
        "MagicShare sends this Mac's sound to your other computer when \"Share sound\" is on.")
    with open(path, "wb") as f:
        plistlib.dump(info, f)
    subprocess.run(["codesign", "--force", "--sign", identity or "-", app], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def mac_sign_identity():
    """Chứng chỉ ký cố định nếu có: nhờ nó macOS giữ quyền Accessibility/Input Monitoring
    qua các lần build. Không có thì PyInstaller ký tạm (ad-hoc), mỗi lần build phải cấp quyền lại."""
    try:
        out = subprocess.run(["security", "find-identity", "-p", "codesigning"],
                             capture_output=True, text=True).stdout
    except OSError:
        return None
    return SIGN_IDENTITY if '"%s"' % SIGN_IDENTITY in out else None


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        sys.exit("PyInstaller is missing. Run: python -m pip install pyinstaller")

    os.chdir(HERE)
    if sys.platform == "darwin" and mac_app_running():
        sys.exit("MagicShare in dist/ is running. Quit it (Cmd+Q) and build again.")
    old_exe = os.path.join(HERE, "dist", NAME + ".exe")
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
        except OSError:
            sys.exit("Cannot overwrite %s because MagicShare is running. "
                     "Close the MagicShare window and build again." % old_exe)
    for stale in ("build", "dist"):
        shutil.rmtree(os.path.join(HERE, stale), ignore_errors=True)

    args = ["app.py", "--name", NAME, "--noconfirm", "--clean", "--windowed",
            "--specpath", "build", "--paths", HERE,
            "--collect-data", "customtkinter"]  # giao diện: theme .json và font của CustomTkinter
    if sys.platform == "win32":
        # Một file .exe duy nhất.
        args += ["--onefile", "--hidden-import", "mm.win", "--hidden-import", "mm.audio_win",
                 "--exclude-module", "mm.mac", "--exclude-module", "mm.audio_mac"]
        product = os.path.join(HERE, "dist", NAME + ".exe")
    elif sys.platform == "darwin":
        # Một gói .app (bên trong là thư mục; PyInstaller không khuyên dùng onefile cho .app).
        identity = mac_sign_identity()
        if identity:
            args += ["--codesign-identity", identity]
        args += ["--osx-bundle-identifier", BUNDLE_ID,
                 "--hidden-import", "mm.mac", "--hidden-import", "mm.audio_mac",
                 "--hidden-import", "Quartz", "--hidden-import", "AppKit",
                 "--exclude-module", "mm.win", "--exclude-module", "mm.audio_win"]
        product = os.path.join(HERE, "dist", NAME + ".app")
    else:
        sys.exit("Builds only on Windows and macOS.")

    pyinstaller.run(args)

    if not os.path.exists(product):
        sys.exit("Build failed: %s not found" % product)
    if sys.platform == "darwin":
        mac_finish_bundle(product, identity)
    print("\nDONE: %s" % product)
    if sys.platform == "darwin":
        if identity:
            print("Signed with \"%s\": permissions granted once are kept across rebuilds." % identity)
        else:
            print("Not signed (run ./mac-signing-cert.sh once to fix): every rebuild needs the\n"
                  "Accessibility and Input Monitoring permissions again.")


if __name__ == "__main__":
    main()

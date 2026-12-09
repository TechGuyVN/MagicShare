#!/usr/bin/env python3
"""Đóng gói MagicMouse thành một app tự chạy, không cần cài Python trên máy dùng.

  Windows -> dist/MagicMouse.exe
  macOS   -> dist/MagicMouse.app

Phải build trên đúng hệ điều hành đích. Cách dễ nhất: nhấp đôi build-windows.bat hoặc
build-mac.command (chúng tự cài PyInstaller rồi gọi file này).
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "MagicMouse"


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        import PyInstaller.__main__ as pyinstaller
    except ImportError:
        sys.exit("Thiếu PyInstaller. Hãy chạy: python -m pip install pyinstaller")

    os.chdir(HERE)
    old_exe = os.path.join(HERE, "dist", NAME + ".exe")
    if os.path.exists(old_exe):
        try:
            os.remove(old_exe)
        except OSError:
            sys.exit("Không ghi đè được %s vì MagicMouse đang chạy. "
                     "Hãy đóng cửa sổ MagicMouse rồi build lại." % old_exe)
    for stale in ("build", "dist"):
        shutil.rmtree(os.path.join(HERE, stale), ignore_errors=True)

    args = ["app.py", "--name", NAME, "--noconfirm", "--clean", "--windowed",
            "--specpath", "build", "--paths", HERE]
    if sys.platform == "win32":
        # Một file .exe duy nhất.
        args += ["--onefile", "--hidden-import", "mm.win", "--exclude-module", "mm.mac"]
        product = os.path.join(HERE, "dist", NAME + ".exe")
    elif sys.platform == "darwin":
        # Một gói .app (bên trong là thư mục; PyInstaller không khuyên dùng onefile cho .app).
        args += ["--osx-bundle-identifier", "vn.magicshare.magicmouse",
                 "--hidden-import", "mm.mac", "--hidden-import", "Quartz", "--hidden-import", "AppKit",
                 "--exclude-module", "mm.win"]
        product = os.path.join(HERE, "dist", NAME + ".app")
    else:
        sys.exit("Chỉ build được trên Windows và macOS.")

    pyinstaller.run(args)

    if not os.path.exists(product):
        sys.exit("Build thất bại: không thấy %s" % product)
    print("\nXONG: %s" % product)
    if sys.platform == "darwin":
        print("Lần đầu chạy, cấp quyền cho MagicMouse tại System Settings > Privacy & Security >\n"
              "Accessibility và Input Monitoring. Mỗi lần build lại phải cấp quyền lại.")


if __name__ == "__main__":
    main()

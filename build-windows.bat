@echo off
rem === Build MagicShare.exe (khong can cai Python tren may dung). Nhap doi chuot de build. ===
chcp 65001 >nul
cd /d "%~dp0"

where uv >nul 2>nul
if not errorlevel 1 (
    uv run --no-project --python 3.12 --with pyinstaller python build.py
    goto done
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m pip install --quiet --upgrade pyinstaller
    py -3 build.py
    goto done
)
echo Khong tim thay uv hoac Python. Hay cai Python 3 tu https://www.python.org/downloads/ roi chay lai.

:done
echo.
if exist dist\MagicShare.exe (
    echo Da tao: %~dp0dist\MagicShare.exe
    explorer /select,"%~dp0dist\MagicShare.exe"
)
pause

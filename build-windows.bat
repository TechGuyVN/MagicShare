@echo off
rem === Build MagicShare.exe (khong can cai Python tren may dung). Nhap doi chuot de build. ===
chcp 65001 >nul
cd /d "%~dp0"

where uv >nul 2>nul
if not errorlevel 1 (
    uv run --no-project --python 3.12 --with pyinstaller --with customtkinter python build.py
    goto done
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m pip install --quiet --upgrade pyinstaller customtkinter
    py -3 build.py
    goto done
)
echo uv or Python not found. Install Python 3 from https://www.python.org/downloads/ and try again.

:done
echo.
if exist dist\MagicShare.exe (
    echo Built: %~dp0dist\MagicShare.exe
    explorer /select,"%~dp0dist\MagicShare.exe"
)
pause

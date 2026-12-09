@echo off
rem === MagicMouse - Windows (server). Nhap doi chuot de chay. ===
rem SIDE = may Mac nam ben nao cua may Windows nay: left hoac right
set SIDE=right
set PASSWORD=bimat
set PORT=24900

chcp 65001 >nul
title MagicMouse
cd /d "%~dp0"
set ARGS=magicmouse.py server --side %SIDE% --password %PASSWORD% --port %PORT%

where uv >nul 2>nul
if not errorlevel 1 (
    uv run --no-project --python 3.12 python %ARGS%
    goto done
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 %ARGS%
    goto done
)
python --version >nul 2>nul
if not errorlevel 1 (
    python %ARGS%
    goto done
)
echo Khong tim thay Python. Hay cai Python 3 tu https://www.python.org/downloads/ roi chay lai.

:done
echo.
pause

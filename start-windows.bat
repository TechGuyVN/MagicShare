@echo off
rem === MagicMouse - mo giao dien tren Windows. Nhap doi chuot de chay. ===
rem Moi thiet lap (vai tro, mat khau, tinh nang...) chinh trong cua so giao dien.
chcp 65001 >nul
cd /d "%~dp0"

rem Uu tien Python do uv quan ly (tu tai ve neu chua co).
where uv >nul 2>nul
if errorlevel 1 goto try_py
set "PY="
for /f "delims=" %%i in ('uv python find 3.12 2^>nul') do set "PY=%%i"
if not defined PY (
    echo Dang tai Python lan dau, vui long cho...
    uv python install 3.12
    for /f "delims=" %%i in ('uv python find 3.12 2^>nul') do set "PY=%%i"
)
if not defined PY goto try_py
for %%i in ("%PY%") do set "PYW=%%~dpipythonw.exe"
if not exist "%PYW%" set "PYW=%PY%"
start "" "%PYW%" magicmouse_gui.py
goto :eof

:try_py
where pyw >nul 2>nul
if not errorlevel 1 (
    start "" pyw -3 magicmouse_gui.py
    goto :eof
)
where pythonw >nul 2>nul
if not errorlevel 1 (
    start "" pythonw magicmouse_gui.py
    goto :eof
)
echo Khong tim thay Python. Hay cai Python 3 tu https://www.python.org/downloads/ roi chay lai.
echo.
pause

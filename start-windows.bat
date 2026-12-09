@echo off
rem === MagicShare - mo giao dien tren Windows. Nhap doi chuot de chay. ===
rem Moi thiet lap (mat khau, tinh nang...) chinh trong cua so giao dien.
chcp 65001 >nul
cd /d "%~dp0"

rem Uu tien Python do uv quan ly (tu tai ve neu chua co).
where uv >nul 2>nul
if errorlevel 1 goto try_py
set "PY="
for /f "delims=" %%i in ('uv python find 3.12 2^>nul') do set "PY=%%i"
if not defined PY (
    echo Downloading Python for the first time, please wait...
    uv python install 3.12
    for /f "delims=" %%i in ('uv python find 3.12 2^>nul') do set "PY=%%i"
)
if not defined PY goto try_py
for %%i in ("%PY%") do set "PYW=%%~dpipythonw.exe"
if not exist "%PYW%" set "PYW=%PY%"
"%PY%" -c "import customtkinter" >nul 2>nul || (echo Installing the window library, please wait... & uv pip install --quiet --system --break-system-packages --python "%PY%" customtkinter)
start "" "%PYW%" magicmouse_gui.py
goto :eof

:try_py
where pyw >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import customtkinter" >nul 2>nul || (echo Installing the window library, please wait... & py -3 -m pip install --quiet --user customtkinter)
    start "" pyw -3 magicmouse_gui.py
    goto :eof
)
where pythonw >nul 2>nul
if not errorlevel 1 (
    python -c "import customtkinter" >nul 2>nul || (echo Installing the window library, please wait... & python -m pip install --quiet --user customtkinter)
    start "" pythonw magicmouse_gui.py
    goto :eof
)
echo Python not found. Install Python 3 from https://www.python.org/downloads/ and try again.
echo.
pause

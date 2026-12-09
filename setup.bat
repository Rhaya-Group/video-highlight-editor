@echo off
rem One-time setup for Windows. Checks Python and installs what is missing.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (py -3 scripts\check_setup.py) else (python scripts\check_setup.py)
echo.
echo Selesai. Tekan tombol apa saja untuk menutup.
pause >nul

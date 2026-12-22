@echo off
rem Starts the H3Loader menu. Needs Python 3.9 or newer: https://www.python.org/downloads/
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -m h3loader %*
  goto end
)
where python >nul 2>nul
if not errorlevel 1 (
  python -m h3loader %*
  goto end
)
echo Python was not found. Install it from https://www.python.org/downloads/ and run this again.
:end
echo.
pause

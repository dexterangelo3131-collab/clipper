@echo off
cd /d "%~dp0"
title Clipper (keep this window open while you use Clipper)
if not exist ".venv\Scripts\python.exe" (
  echo Clipper isn't installed yet - running the installer first...
  call "%~dp0Install Clipper.bat"
  exit /b
)
echo Starting Clipper at http://127.0.0.1:8765 ...
echo Keep this window open while you use Clipper. Close it to quit.
".venv\Scripts\python.exe" app.py
echo.
echo Clipper stopped. If it closed right away, run "Install Clipper.bat" again to repair it.
pause

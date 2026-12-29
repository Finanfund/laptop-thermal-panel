@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0launch.py" --demo
) else (
  echo Create a virtual environment and install requirements.txt first. See README.md.
  pause
)

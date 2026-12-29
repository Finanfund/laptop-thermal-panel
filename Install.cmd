@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto :fail
echo Ready. Double-click Demo.cmd to run with synthetic data.
pause
exit /b 0
:fail
echo Setup did not finish. Use 64-bit Python 3.13 and check README.md.
pause
exit /b 1

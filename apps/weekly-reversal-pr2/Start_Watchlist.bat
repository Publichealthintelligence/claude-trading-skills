@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="--smoke-test" goto smoke
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv
    if errorlevel 1 goto failed
)
if not exist ".venv\weekly-ready" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto failed
    echo ready>".venv\weekly-ready"
)
".venv\Scripts\python.exe" app.py --open-browser
if errorlevel 1 goto failed
exit /b 0
:smoke
python -B app.py --help
exit /b %errorlevel%
:failed
echo The dashboard could not start. Install Python 3.12 for Windows and check the message above.
pause
exit /b 1

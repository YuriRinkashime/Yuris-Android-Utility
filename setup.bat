@echo off
setlocal
cd /d "%~dp0"

echo [1/3] Creating virtual environment (.venv)...
where py >nul 2>&1
if %errorlevel%==0 (
    py -m venv .venv
) else (
    python -m venv .venv
)
if errorlevel 1 (
    echo [ERROR] Python 3.11+ not found. Install Python from python.org first.
    pause
    exit /b 1
)

echo [2/3] Upgrading pip and installing dependencies...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
"%~dp0.venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
)

echo [3/3] Setup complete! Launching Yuri's Android Utility...
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
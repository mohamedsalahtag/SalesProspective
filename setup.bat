@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo  Sales Prospective - Setup
echo ============================================
echo.

REM --- 1. Check Python is installed ---
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not on PATH.
    echo.
    echo Install Python 3.11 or newer from:
    echo     https://www.python.org/downloads/
    echo.
    echo IMPORTANT: tick "Add Python to PATH" during install.
    echo Then re-run this script.
    pause
    exit /b 1
)

echo [1/3] Python:
python --version
echo.

REM --- 2. Check Python version is 3.11+ ---
python -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11 or newer is required.
    python --version
    echo.
    echo Update from https://www.python.org/downloads/
    pause
    exit /b 1
)

REM --- 3. Create virtual environment if missing ---
if not exist ".venv\Scripts\python.exe" (
    echo [2/3] Creating virtual environment in .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [2/3] Virtual environment already present.
)
echo.

REM --- 4. Install dependencies ---
echo [3/3] Installing dependencies (this can take a few minutes)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install dependencies.
    echo Check your internet connection and try again.
    pause
    exit /b 1
)

echo.
echo ============================================
echo  Setup complete. Run "run.bat" to start.
echo ============================================
echo.
pause
endlocal

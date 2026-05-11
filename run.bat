@echo off
setlocal
cd /d "%~dp0"

REM Auto-run setup the first time
if not exist ".venv\Scripts\streamlit.exe" (
    echo First run detected. Running setup...
    echo.
    call setup.bat
    if errorlevel 1 exit /b 1
)

echo.
echo ============================================
echo  Sales Prospective - Starting...
echo ============================================
echo.
echo The app will open in your browser at:
echo     http://localhost:8501
echo.
echo Press Ctrl+C in this window to stop the server.
echo.

".venv\Scripts\streamlit.exe" run app.py

endlocal

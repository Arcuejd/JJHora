@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "app.py"
) else (
    where pythonw >nul 2>&1
    if errorlevel 1 (
        echo Install 64-bit Python 3.11-3.13 with Tcl/Tk and add Python to PATH.
        pause
        exit /b 1
    )
    start "" pythonw "app.py"
)

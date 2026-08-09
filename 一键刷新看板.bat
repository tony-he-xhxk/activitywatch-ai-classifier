@echo off
chcp 65001 >nul
set DIR=%~dp0

cd /d "%DIR%"

echo.
echo  === ActivityWatch AI: classify + dashboard ===
echo.

REM Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found. Please install Python 3.10+ first.
    echo          https://www.python.org/downloads/
    pause
    exit /b 1
)

REM Check dependencies
python -c "import aw_client" >nul 2>&1
if %errorlevel% neq 0 (
    echo  [SETUP] Dependencies not installed. Running: pip install -r requirements.txt
    pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo  [ERROR] Failed to install dependencies. Please run manually:
        echo          pip install -r requirements.txt
        pause
        exit /b 1
    )
)

echo [1/2] Running AI classifier...
python ai_classifier.py
if %errorlevel% neq 0 (
    echo [WARN] Classifier returned error, continuing...
)

echo.
echo [2/2] Generating dashboard...
python make_dashboard.py
if %errorlevel% neq 0 (
    echo [ERROR] Dashboard generation failed
    echo        Make sure ActivityWatch is running.
    pause
    exit /b 1
)

echo.
echo Done. Opening dashboard...
start "" "%DIR%dashboard.html"

echo.
echo Press any key to close this window...
pause >nul

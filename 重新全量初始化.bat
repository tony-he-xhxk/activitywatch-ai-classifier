@echo off
set DIR=%~dp0

cd /d "%DIR%"

echo.
echo  === ActivityWatch AI: Full Re-init (7 days) ===
echo.
echo  This will re-classify all data from the past 7 days.
echo  It may take a few minutes depending on your data volume.
echo.

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found.
    pause
    exit /b 1
)

python -c "import aw_client" >nul 2>&1
if %errorlevel% neq 0 (
    echo  [SETUP] Installing dependencies...
    pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo  [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
)

echo [1/2] Running AI classifier (--init mode)...
python ai_classifier.py --init
if %errorlevel% neq 0 (
    echo [WARN] Classifier returned error, continuing...
)

echo.
echo [2/2] Generating dashboard...
python make_dashboard.py
if %errorlevel% neq 0 (
    echo [ERROR] Dashboard generation failed
    pause
    exit /b 1
)

echo.
echo Done. Opening dashboard...
start "" "%DIR%dashboard.html"

echo.
echo Press any key to close this window...
pause >nul

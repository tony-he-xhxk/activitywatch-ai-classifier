@echo off
chcp 65001 >nul
REM ActivityWatch AI Classifier

set DIR=%~dp0
set LOG_DIR=%DIR%logs

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"

for /f "usebackq delims=" %%a in (`powershell -NoProfile -Command "Get-Date -Format 'yyyyMMdd_HHmmss'"`) do set TS=%%a
set LOG_FILE=%LOG_DIR%\classify_%TS%.log

echo [%date% %time%] AI Classifier Start >> "%LOG_FILE%"
python "%DIR%ai_classifier.py" >> "%LOG_FILE%" 2>&1
echo [%date% %time%] AI Classifier End >> "%LOG_FILE%"

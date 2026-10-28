@echo off
py -3 "%~dp0learned_empire.py" --strategy mixed --faction 1 --instinct-faction 0 %*
if errorlevel 1 (
    pause
    exit /b 1
)

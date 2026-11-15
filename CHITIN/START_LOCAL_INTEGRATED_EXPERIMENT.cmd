@echo off
py -3 "%~dp0local_empire.py" --mode integrated --strategy mixed --ooda-faction 1 --instinct-faction 0 %*
if errorlevel 1 (
    pause
    exit /b 1
)

@echo off
py -3 "%~dp0unified.py" --instinct-faction 0
if errorlevel 1 pause

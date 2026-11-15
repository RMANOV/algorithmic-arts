@echo off
py -3 "%~dp0imperial.py" --strategy optionality
if errorlevel 1 pause

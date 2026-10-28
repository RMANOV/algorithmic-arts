@echo off
setlocal
set "HERE=%~dp0"
py -3 "%HERE%predictive_lab.py" --gui
if errorlevel 1 pause
endlocal

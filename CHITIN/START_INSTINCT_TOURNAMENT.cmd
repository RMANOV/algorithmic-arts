@echo off
rem One instinct faction by default. Override with an argument 0..5 for experiments.
set "INSTINCT_FACTION=%~1"
if "%INSTINCT_FACTION%"=="" set "INSTINCT_FACTION=0"
py -3 "%~dp0imperial.py" --instinct-faction %INSTINCT_FACTION%
if errorlevel 1 pause

@echo off
py -3 "%~dp0local_world.py"
if errorlevel 1 pause

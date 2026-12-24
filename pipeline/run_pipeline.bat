@echo off
rem Downloads the newest crash data. Double-click to run.
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (python pipeline.py) else (py pipeline.py)
if not "%1"=="quiet" pause

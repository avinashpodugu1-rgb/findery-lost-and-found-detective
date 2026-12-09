@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m findery --demo --open --port 0
) else (
    python -m findery --demo --open --port 0
)
if errorlevel 1 pause

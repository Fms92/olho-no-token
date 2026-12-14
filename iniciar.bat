@echo off
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0token_hud.pyw"
) else (
    start "" pythonw "%~dp0token_hud.pyw"
)

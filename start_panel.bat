@echo off
setlocal
cd /d "%~dp0"
python tools\start_panel.py %*

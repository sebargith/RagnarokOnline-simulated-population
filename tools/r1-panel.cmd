@echo off
rem R1 live panel as its own window (no console). Usage: r1-panel.cmd [nilo|tarin]
set WHO=%1
if "%WHO%"=="" set WHO=nilo
start "" "%~dp0..\..\.venv\Scripts\pythonw.exe" "%~dp0..\scripts\r1_panel.py" --runtime "%~dp0..\..\runtime" --character %WHO% --window

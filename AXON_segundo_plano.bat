@echo off
REM Arranca AXON sin ventana, vigilado por el guardian (se autorrepara y se reinicia solo)
cd /d "%~dp0"
start "" venv\Scripts\pythonw.exe axon_guardian.py

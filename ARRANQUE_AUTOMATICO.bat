@echo off
REM Hace que AXON arranque solo al iniciar sesion en Windows
cd /d "%~dp0"
schtasks /Create /TN "AXON" /TR "\"%~dp0venv\Scripts\pythonw.exe\" \"%~dp0axon_guardian.py\"" /SC ONLOGON /RL HIGHEST /F
echo AXON arrancara solo al iniciar sesion.
pause

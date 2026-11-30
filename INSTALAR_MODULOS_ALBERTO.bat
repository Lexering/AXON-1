@echo off
title Instalando los modulos de Alberto en AXON
cd /d "%~dp0"
echo Instalando las librerias de Alberto una a una.
echo Si alguna falla, se salta y sigue: solo dejara de funcionar esa accion concreta.
echo Tarda un rato (10-20 min la primera vez).
echo.
for /f "usebackq tokens=*" %%p in ("requirements-alberto.txt") do (
  echo === %%p
  venv\Scripts\python -m pip install -q %%p
)
echo.
echo Instalando el navegador para el agente web (playwright)...
venv\Scripts\python -m playwright install chromium
echo.
echo Comprobando que los modulos cargan...
venv\Scripts\python -c "import sys; sys.path.insert(0,'.'); from core import tools; tools.load_plugins(); import plugins.alberto as A; print('Acciones de Alberto disponibles:', len(A.DECLS))"
echo.
echo Listo. Reinicia AXON con PARAR_AXON.bat y luego AXON_segundo_plano.bat
pause

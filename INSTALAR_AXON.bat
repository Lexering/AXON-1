@echo off
title Instalando AXON
cd /d "%~dp0"
echo [1/4] Creando entorno virtual...
python -m venv venv || (echo Python no encontrado. Instala Python 3.11+ y marca "Add to PATH". & pause & exit /b)
echo [2/4] Instalando librerias...
venv\Scripts\python -m pip install --upgrade pip >nul
venv\Scripts\pip install -r requirements.txt
echo [3/4] Preparando configuracion...
if not exist .env copy .env.example .env >nul
for /f %%k in ('venv\Scripts\python -c "import secrets;print(secrets.token_urlsafe(24))"') do set TOK=%%k
for /f %%k in ('venv\Scripts\python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"') do set BK=%%k
powershell -NoProfile -Command "(Get-Content .env) -replace '^AXON_WEB_TOKEN=$','AXON_WEB_TOKEN=%TOK%' -replace '^AXON_BACKUP_KEY=$','AXON_BACKUP_KEY=%BK%' | Set-Content .env"
echo [4/4] Listo.
echo.
echo  Token del panel web: %TOK%
echo  (guardado en .env). Ahora abre .env y pon tus claves de Gemini/OpenRouter y Telegram.
notepad .env
pause

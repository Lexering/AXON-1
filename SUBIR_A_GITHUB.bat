@echo off
title Conectar AXON con GitHub
cd /d "%~dp0"
where git >nul 2>nul || (echo Falta Git. Instalalo desde https://git-scm.com y vuelve a ejecutar esto. & pause & exit /b)
if exist .git (echo AXON ya esta conectado a GitHub. & git remote -v & pause & exit /b)
set /p REPO=URL del repo (Enter = https://github.com/Lexering/axon-1.git):
if "%REPO%"=="" set REPO=https://github.com/Lexering/axon-1.git
git init -b main
git add -A
git -c user.name=Ouail -c user.email=ouail@axon commit -m "AXON v1"
git remote add origin %REPO%
git push -u origin main || (echo. & echo El push fallo: revisa que el repo existe y que has iniciado sesion en GitHub. & pause & exit /b)
echo.
echo Listo. AXON mirara GitHub cada 10 minutos y se actualizara solo.
pause

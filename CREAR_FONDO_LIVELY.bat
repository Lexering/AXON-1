@echo off
REM Crea AXON_fondo_lively.html (con tu token) para añadirlo UNA vez a Lively.
REM El fondo real lo sirve AXON, asi que despues se actualiza solo con GitHub.
cd /d "%~dp0"
powershell -NoProfile -Command "$t=((Select-String -Path .env -Pattern '^AXON_WEB_TOKEN=').Line -split '=',2)[1].Trim(); $p=((Select-String -Path .env -Pattern '^AXON_WEB_PORT=').Line -split '=',2)[1].Trim(); if(-not $p){$p='7777'}; (Get-Content fondo\lively_cargador.html -Raw -Encoding UTF8).Replace('__TOKEN__',$t).Replace('__PUERTO__',$p) | Set-Content -Encoding UTF8 ..\AXON_fondo_lively.html"
echo.
echo Creado: %~dp0..\AXON_fondo_lively.html
echo Anadelo a Lively con  +  ^>  Abrir archivo.
pause

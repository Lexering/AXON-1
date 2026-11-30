@echo off
cd /d "%~dp0"
echo ===== Ultimos eventos importantes de AXON =====
powershell -NoProfile -Command "Get-Content logs\axon.log -Tail 400 | Select-String -Pattern '\[voz\]|\[brain\]|\[telegram\]|\[guardian\]|Traceback|Error|arrancando' | Select-Object -Last 40 | ForEach-Object { $_.Line.Substring(0, [Math]::Min(220, $_.Line.Length)) }"
echo.
echo ===== Librerias de voz =====
venv\Scripts\python -c "import importlib.util as u; [print(m, 'OK' if u.find_spec(m) else 'FALTA') for m in ('speech_recognition','pyaudio','pyttsx3')]"
echo.
echo Copia todo lo de arriba y pegaselo a Claude.
pause

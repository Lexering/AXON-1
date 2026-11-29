@echo off
REM Para AXON por completo: primero el guardian (para que no lo relance) y luego AXON
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*axon_guardian.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*AXON*main.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo AXON parado.
timeout /t 2 >nul

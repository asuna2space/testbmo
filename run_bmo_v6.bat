@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "MODEL=models\qwen2.5-0.5b-instruct-q4_k_m.gguf"
set "SERVER=bin\llama-server.exe"
set "PY=D:\BMO_TEST\venv312\Scripts\python.exe"
if not exist "%PY%" (
  set "PY=python"
  where python >nul 2>&1 || set "PY=py"
)

set "STARTED_SERVER=0"
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 goto start_face

echo [info] Starting llama-server on 127.0.0.1:8080...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$p = Start-Process -FilePath '%SERVER%' -ArgumentList '-m','%MODEL%','-c','1024','-t','4','-np','1','--host','127.0.0.1','--port','8080' -WindowStyle Hidden -PassThru; try { $p.ProcessorAffinity = 15 } catch {}; $p.Id | Out-File -Encoding ascii 'logs\server_v6.pid'"
set "STARTED_SERVER=1"

set /a TRIES=0
:wait_health
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 goto start_face
set /a TRIES+=1
if %TRIES% GEQ 60 goto cleanup
timeout /t 1 /nobreak >nul
goto wait_health

:start_face
if exist "scripts\bmo_face.py" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$f = Start-Process -FilePath '%PY%' -ArgumentList 'scripts\bmo_face.py' -PassThru; $f.Id | Out-File -Encoding ascii 'logs\face_v6.pid'"
)

set "BMO_URL=http://127.0.0.1:8080"
"%PY%" scripts\bmo_v6.py --text --speak

:cleanup
if exist "logs\face_v6.pid" (
  for /f "usebackq delims=" %%f in ("logs\face_v6.pid") do taskkill /PID %%f /F >nul 2>&1
  del /q "logs\face_v6.pid" >nul 2>&1
)
if "%STARTED_SERVER%"=="1" if exist "logs\server_v6.pid" (
  for /f "usebackq delims=" %%p in ("logs\server_v6.pid") do taskkill /PID %%p /F >nul 2>&1
  del /q "logs\server_v6.pid" >nul 2>&1
)
pause
endlocal

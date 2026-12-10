@echo off
rem ============================================================
rem  BMO Face + Chat launcher (Windows). Put in D:\BMO_TEST
rem  - starts llama-server on 127.0.0.1:8080 if not running
rem  - starts bmo_face.py in a separate window
rem  - runs chat_bmo_v5f.py with 3 tokens/s display limit
rem  - on exit stops ONLY the server and face started by this bat
rem ============================================================
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "MODEL=models\qwen2.5-0.5b-instruct-q4_k_m.gguf"
set "SERVER="
if exist "bin\llama-server.exe" set "SERVER=bin\llama-server.exe"
if not defined SERVER for /r "bin" %%f in (llama-server.exe) do if exist "%%f" if not defined SERVER set "SERVER=%%f"

if not exist "%MODEL%" (
  echo [ERROR] Model not found: %MODEL%
  pause
  exit /b 1
)
if not defined SERVER (
  echo [ERROR] llama-server.exe not found under bin\
  pause
  exit /b 1
)
if not exist "logs" mkdir "logs"

set "PY=D:\.gemini\antigravity\scratch\meet-recorder-bot\venv\Scripts\python.exe"
if not exist "%PY%" (
  set "PY=python"
  where python >nul 2>&1 || set "PY=py"
)

set "STARTED_SERVER=0"
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 (
  echo [info] llama-server already running - will not start or stop it.
  goto start_face
)

echo [info] Starting llama-server ... model stays local, port 8080, 127.0.0.1 only
del /q "logs\server_face.pid" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$p = Start-Process -FilePath '%SERVER%' -ArgumentList '-m','%MODEL%','-c','2048','-t','4','-np','1','--host','127.0.0.1','--port','8080' -WindowStyle Hidden -RedirectStandardError 'logs\server_face_stderr.log' -RedirectStandardOutput 'logs\server_face_stdout.log' -PassThru; try { $p.ProcessorAffinity = 15 } catch { Write-Host '[warn] could not set affinity' }; $p.Id | Out-File -Encoding ascii 'logs\server_face.pid'"
set "STARTED_SERVER=1"

set /a TRIES=0
:wait_health
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 goto start_face
set /a TRIES+=1
if %TRIES% GEQ 60 goto health_failed
timeout /t 1 /nobreak >nul
goto wait_health

:health_failed
echo [ERROR] llama-server did not become ready within 60 seconds.
goto cleanup

:start_face
echo [info] Starting BMO Face window...
del /q "logs\face.pid" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$f = Start-Process -FilePath '%PY%' -ArgumentList 'scripts\bmo_face.py' -PassThru; $f.Id | Out-File -Encoding ascii 'logs\face.pid'"

:run_chat
set "BMO_URL=http://127.0.0.1:8080"
set "BMO_SIM_TPS=3"
echo.
"%PY%" scripts\chat_bmo_v5f.py

:cleanup
if exist "logs\face.pid" (
  for /f "usebackq delims=" %%f in ("logs\face.pid") do taskkill /PID %%f /F >nul 2>&1
  del /q "logs\face.pid" >nul 2>&1
  echo [info] BMO Face stopped.
)
if "%STARTED_SERVER%"=="1" if exist "logs\server_face.pid" (
  for /f "usebackq delims=" %%p in ("logs\server_face.pid") do taskkill /PID %%p /F >nul 2>&1
  del /q "logs\server_face.pid" >nul 2>&1
  echo [info] llama-server stopped.
)
pause
endlocal

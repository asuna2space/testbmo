@echo off
rem ============================================================
rem  BMO launcher (Windows test). Put this file in D:\BMO_TEST
rem  - starts llama-server on 127.0.0.1:8080 (localhost only)
rem  - limits it to 4 logical cores (affinity mask 15)
rem  - runs chat_bmo_v5.py with a 3 tokens/s display limit
rem  - on exit stops ONLY the server this script started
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

set "STARTED=0"
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 (
  echo [info] llama-server already running - will not start or stop it.
  goto run_chat
)

echo [info] Starting llama-server ... model stays local, port 8080, 127.0.0.1 only
del /q "logs\server.pid" >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$p = Start-Process -FilePath '%SERVER%' -ArgumentList '-m','%MODEL%','-c','2048','-t','4','-np','1','--host','127.0.0.1','--port','8080' -WindowStyle Hidden -RedirectStandardError 'logs\server_run_stderr.log' -RedirectStandardOutput 'logs\server_run_stdout.log' -PassThru; try { $p.ProcessorAffinity = 15 } catch { Write-Host '[warn] could not set affinity' }; $p.Id | Out-File -Encoding ascii 'logs\server.pid'"
set "STARTED=1"

set /a TRIES=0
:wait_health
curl.exe -s -f -m 2 http://127.0.0.1:8080/health >nul 2>&1
if not errorlevel 1 goto run_chat
set /a TRIES+=1
if %TRIES% GEQ 60 goto health_failed
timeout /t 1 /nobreak >nul
goto wait_health

:health_failed
echo [ERROR] llama-server did not become ready within 60 seconds. Last log lines:
if exist "logs\server_run_stderr.log" powershell -NoProfile -Command "Get-Content 'logs\server_run_stderr.log' -Tail 15"
goto cleanup

:run_chat
set "BMO_URL=http://127.0.0.1:8080"
set "BMO_SIM_TPS=3"
echo.
"%PY%" scripts\chat_bmo_v5.py

:cleanup
if "%STARTED%"=="1" if exist "logs\server.pid" (
  for /f "usebackq delims=" %%p in ("logs\server.pid") do taskkill /PID %%p /F >nul 2>&1
  del /q "logs\server.pid" >nul 2>&1
  echo [info] llama-server stopped.
)
pause
endlocal

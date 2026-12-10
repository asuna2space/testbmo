@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "models" mkdir "models"

echo ============================================
echo   BMO Model Downloader
echo ============================================
echo   1) Qwen2.5-0.5B-Instruct (Q4_K_M, ~468 MB)
echo   2) Qwen3.5-0.8B (Q4_K_M, ~508 MB)
echo   3) Both models
echo ============================================
set /p "CHOICE=Choose [1/2/3]: "

if "%CHOICE%"=="1" goto dl_q25
if "%CHOICE%"=="2" goto dl_q35
if "%CHOICE%"=="3" goto dl_both
echo Invalid choice.
pause
exit /b 1

:dl_both
call :get_q25
call :get_q35
goto done

:dl_q25
call :get_q25
goto done

:dl_q35
call :get_q35
goto done

:get_q25
if exist "models\qwen2.5-0.5b-instruct-q4_k_m.gguf" (
  echo [OK] Already exists: models\qwen2.5-0.5b-instruct-q4_k_m.gguf
) else (
  echo [DL] Downloading Qwen2.5-0.5B-Instruct-Q4_K_M.gguf...
  curl.exe -L -C - -o "models\qwen2.5-0.5b-instruct-q4_k_m.gguf" "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf"
)
exit /b 0

:get_q35
if exist "models\Qwen3.5-0.8B-Q4_K_M.gguf" (
  echo [OK] Already exists: models\Qwen3.5-0.8B-Q4_K_M.gguf
) else (
  echo [DL] Downloading Qwen3.5-0.8B-Q4_K_M.gguf...
  curl.exe -L -C - -o "models\Qwen3.5-0.8B-Q4_K_M.gguf" "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q4_K_M.gguf"
)
exit /b 0

:done
echo.
echo Done!
pause
endlocal

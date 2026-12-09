@echo off
rem ============================================================
rem  JARVIS launcher
rem  Double-click this file (or the Desktop shortcut) to start.
rem  It sets the right paths, starts Ollama if it is not running,
rem  then opens the assistant in this window.
rem ============================================================
setlocal

set "HF_HOME=D:\caches\hf"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "OLLAMA_MODELS=D:\ollama\models"
set "PATH=D:\Ollama;%PATH%"

rem --- start Ollama's server only if port 11434 is closed
powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath 'D:\Ollama\ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden }" >nul 2>&1

rem --- wait up to 20 s for the API
powershell -NoProfile -Command "$t=(Get-Date).AddSeconds(20); while(-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue) -and (Get-Date) -lt $t){Start-Sleep -Milliseconds 500}" >nul 2>&1

cd /d "D:\jarvis"
title JARVIS - press Enter to talk
echo.
echo   Starting Jarvis...  (first answer is slow while the model loads)
echo.
".venv\Scripts\python.exe" jarvis.py %*

echo.
echo   Jarvis stopped. Press any key to close this window.
pause >nul

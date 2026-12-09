@echo off
rem ============================================================
rem  JARVIS - terminal version (same brain, text window)
rem  Use this when you want to see every log line and error.
rem  For the normal app, use Jarvis.bat instead.
rem ============================================================
setlocal

set "HF_HOME=D:\caches\hf"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "OLLAMA_MODELS=D:\ollama\models"
set "PATH=D:\Ollama;%PATH%"

powershell -NoProfile -WindowStyle Hidden -Command "if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath 'D:\Ollama\ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden }" >nul 2>&1
powershell -NoProfile -WindowStyle Hidden -Command "$t=(Get-Date).AddSeconds(20); while(-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue) -and (Get-Date) -lt $t){Start-Sleep -Milliseconds 500}" >nul 2>&1

cd /d "D:\jarvis"
title JARVIS (terminal) - press Enter to talk
echo.
echo   Jarvis terminal mode. Say 'exit' or Ctrl+C to quit.
echo.
".venv\Scripts\python.exe" jarvis.py %*

echo.
echo   Jarvis stopped. Press any key to close.
pause >nul

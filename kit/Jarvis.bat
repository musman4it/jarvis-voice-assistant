@echo off
rem ============================================================
rem  JARVIS desktop app launcher
rem  Double-click the Desktop icon, or press Win and type Jarvis.
rem  Starts Ollama if needed, then opens the app window.
rem  No console window stays open; problems go to jarvis_app.log
rem ============================================================
setlocal

set "HF_HOME=D:\caches\hf"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "OLLAMA_MODELS=D:\ollama\models"
set "PATH=D:\Ollama;%PATH%"

rem --- start Ollama's server only if port 11434 is closed
powershell -NoProfile -WindowStyle Hidden -Command "if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -FilePath 'D:\Ollama\ollama.exe' -ArgumentList 'serve' -WindowStyle Hidden }" >nul 2>&1

rem --- wait up to 20 s for the API
powershell -NoProfile -WindowStyle Hidden -Command "$t=(Get-Date).AddSeconds(20); while(-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue) -and (Get-Date) -lt $t){Start-Sleep -Milliseconds 500}" >nul 2>&1

cd /d "D:\jarvis"
start "" ".venv\Scripts\pythonw.exe" "jarvis_app.py"

exit /b 0

# check-my-pc.ps1 -- read-only audit: can this PC run the local Jarvis stack?
# Changes nothing. Run:  powershell -ExecutionPolicy Bypass -File .\check-my-pc.ps1
#Requires -Version 5.1

$ErrorActionPreference = 'SilentlyContinue'

function Line($label, $value, $ok) {
    $mark = if ($null -eq $ok) { '  ' } elseif ($ok) { 'OK' } else { '!!' }
    '{0,-22} {1,-10} {2}' -f $label, $mark, $value
}

Write-Host "`n=== Jarvis readiness check ===`n" -ForegroundColor Cyan

# ---- OS / hardware
$os    = Get-CimInstance Win32_OperatingSystem
$cpu   = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
$freeGB= [math]::Round($os.FreePhysicalMemory / 1MB, 1)
$gpu   = (Get-CimInstance Win32_VideoController | Select-Object -First 1).Name

Line 'OS'      ($os.Caption + ' ' + $os.Version) $null
Line 'CPU'     ($cpu.Name.Trim() + " ($($cpu.NumberOfCores)C/$($cpu.NumberOfLogicalProcessors)T)") $null
Line 'RAM'     "$ramGB GB total, $freeGB GB free" ($ramGB -ge 4)
Line 'GPU'     $gpu $null

if ($ramGB -lt 4) { Write-Host "  -> Too little RAM for a local model. Use a cloud brain instead (STEP_BY_STEP section 10)." -ForegroundColor Yellow }

# ---- disks
Write-Host "`nDisks:" -ForegroundColor Cyan
Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object {
    $free = [math]::Round($_.FreeSpace / 1GB, 1)
    $size = [math]::Round($_.Size / 1GB, 1)
    $ok   = $free -ge 4
    Line ($_.DeviceID + ' free') "$free GB of $size GB" $ok
}

# ---- physical disk type (SSD vs HDD)
$disk = Get-PhysicalDisk | Select-Object -First 1
if ($disk) { Line 'Disk' ($disk.FriendlyName + ' / ' + $disk.MediaType) $null }

# ---- tools
Write-Host "`nSoftware:" -ForegroundColor Cyan

$pyList = (& py --list 2>$null) -join ', '
Line 'Python (py)' ($pyList -replace '\s+', ' ').Trim() ([bool]$pyList)

$pyStore = Get-Command python -ErrorAction SilentlyContinue
if ($pyStore -and $pyStore.Source -like '*WindowsApps*') {
    Write-Host "  -> 'python' is the Microsoft Store stub. Use 'py' or activate a venv." -ForegroundColor Yellow
}

$git = (git --version 2>$null)
Line 'Git' $git ([bool]$git)

$node = (node --version 2>$null)
Line 'Node.js' $node $null

$ollama = (ollama --version 2>$null | Select-Object -First 1)
Line 'Ollama' $(if ($ollama) { $ollama } else { 'not installed' }) ([bool]$ollama)

# ---- Ollama service
$port = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue
Line 'Ollama API' $(if ($port) { 'listening on 11434' } else { 'not running' }) $null

if ($ollama) {
    $models = (& ollama list 2>$null | Select-Object -Skip 1 | Where-Object { $_ -match '\S' })
    if ($models) { Write-Host "`nLocal models:`n" (($models | ForEach-Object { '  ' + $_ }) -join "`n") }
}

# ---- audio
Write-Host "`nAudio:" -ForegroundColor Cyan

$mic = Get-CimInstance Win32_SoundDevice | Where-Object Name -match 'Microphone|Mic' | Select-Object -First 1
Line 'Microphone' $(if ($mic) { $mic.Name } else { 'none detected' }) ([bool]$mic)

Add-Type -AssemblyName System.Speech
$voices = (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |
          ForEach-Object { $_.VoiceInfo.Name }
Line 'Windows voices' $(if ($voices) { $voices -join ', ' } else { 'none' }) ([bool]$voices)

# ---- verdict
Write-Host "`n=== Verdict ===" -ForegroundColor Cyan
if ($ramGB -ge 8 -and (Get-PSDrive $env:SystemDrive.TrimEnd(':') ).Free -ge 4GB) {
    Write-Host 'This PC is ready: local Whisper + qwen2.5:1.5b will run.' -ForegroundColor Green
} elseif ($ramGB -ge 4) {
    Write-Host 'Workable, but close browsers/apps before running the model.' -ForegroundColor Yellow
} else {
    Write-Host 'Use a cloud brain: local models will not fit in RAM.' -ForegroundColor Red
}
Write-Host "`nNext: docs/STEP_BY_STEP.md`n" -ForegroundColor Gray

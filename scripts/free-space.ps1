# free-space.ps1 -- find out what is eating your disk, then clear caches safely.
#
#   .\free-space.ps1            measure only (changes nothing)
#   .\free-space.ps1 -Clean     measure, then ask before deleting cache folders
#
# It never deletes documents, pictures, OneDrive, Program Files or installed apps.
# Only caches and temp files are offered, all of which regenerate automatically.
#Requires -Version 5.1
param(
    [switch]$Clean,
    [int]$Top = 12
)

$ErrorActionPreference = 'SilentlyContinue'

# Fast folder size: robocopy in list mode, no copying. 5-10x faster than Get-ChildItem.
function Get-FolderBytes([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return [int64]0 }
    $out  = robocopy $Path NULL /L /S /NJH /BYTES /NFL /NDL /NC /NP /R:0 /W:0 2>$null
    $line = $out | Select-String '^\s*Bytes :' | Select-Object -First 1
    if (-not $line) { return [int64]0 }
    $nums = @(($line.Line -split '\s+') | Where-Object { $_ -match '^\d+$' })
    if ($nums.Count -eq 0) { return [int64]0 }
    return [int64]$nums[0]
}

function Show($label, $bytes) {
    '{0,-58} {1,9:N0} MB' -f $label, ($bytes / 1MB)
}

$drives = Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Free -ne $null }
Write-Host "`n=== Free space ===" -ForegroundColor Cyan
foreach ($d in $drives) {
    '{0}: {1,8:N1} GB free of {2:N1} GB' -f $d.Name, ($d.Free / 1GB), (($d.Free + $d.Used) / 1GB)
}

# ---------------------------------------------------------------- caches (safe)
$caches = @(
    @{ Name = 'User Temp';              Path = $env:TEMP },
    @{ Name = 'Windows Temp';           Path = "$env:SystemRoot\Temp" },
    @{ Name = 'pip cache';              Path = "$env:LOCALAPPDATA\pip\cache" },
    @{ Name = 'uv cache';               Path = "$env:LOCALAPPDATA\uv\cache" },
    @{ Name = 'npm cache (Local)';      Path = "$env:LOCALAPPDATA\npm-cache" },
    @{ Name = 'npm cache (Roaming)';    Path = "$env:APPDATA\npm-cache" },
    @{ Name = 'Chrome cache';           Path = "$env:LOCALAPPDATA\Google\Chrome\User Data\Default\Cache" },
    @{ Name = 'Edge cache';             Path = "$env:LOCALAPPDATA\Microsoft\Edge\User Data\Default\Cache" },
    @{ Name = 'Windows Update download';Path = "$env:SystemRoot\SoftwareDistribution\Download" },
    @{ Name = 'Thumbnail/icon cache';   Path = "$env:LOCALAPPDATA\Microsoft\Windows\Explorer" },
    @{ Name = 'Crash dumps';            Path = "$env:LOCALAPPDATA\CrashDumps" },
    @{ Name = 'Delivery Optimization';  Path = "$env:SystemRoot\ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows\DeliveryOptimization" }
)

Write-Host "`n=== Reclaimable caches (safe to delete) ===" -ForegroundColor Cyan
$total = [int64]0
$rows  = foreach ($c in $caches) {
    $b = Get-FolderBytes $c.Path
    if ($b -gt 0) { $total += $b; [pscustomobject]@{ Name = $c.Name; Path = $c.Path; Bytes = $b } }
}
$rows | Sort-Object Bytes -Descending | ForEach-Object { Show $_.Name $_.Bytes }
'{0,-58} {1,9:N0} MB' -f 'TOTAL', ($total / 1MB) | Write-Host -ForegroundColor Green

# ------------------------------------------------- big folders (informational)
Write-Host "`n=== Biggest folders in your profile (informational) ===" -ForegroundColor Cyan
$profileDir = $env:USERPROFILE
$dirs = Get-ChildItem $profileDir -Directory -Force | ForEach-Object {
    [pscustomobject]@{ Name = $_.Name; Bytes = (Get-FolderBytes $_.FullName) }
}
$dirs | Sort-Object Bytes -Descending | Select-Object -First $Top | ForEach-Object {
    Show $_.Name $_.Bytes
}
Write-Host "  (AppData usually holds browser/app caches; Downloads/Desktop may hold real files.)"

# ---------------------------------------------------------------- clean
if (-not $Clean) {
    Write-Host "`nNothing was deleted. Re-run with -Clean to clear only the caches above:" -ForegroundColor Gray
    Write-Host "   .\free-space.ps1 -Clean`n" -ForegroundColor Gray
    return
}

Write-Host "`nThis will PERMANENTLY delete the cache contents listed above ('$([math]::Round($total/1MB)) MB')." -ForegroundColor Yellow
Write-Host "Documents, pictures, OneDrive and programs are not touched." -ForegroundColor Yellow
$answer = Read-Host 'Type YES to continue'
if ($answer -ne 'YES') { Write-Host 'Cancelled.'; return }

$before = (Get-PSDrive ($env:SystemDrive.TrimEnd(':'))).Free
foreach ($c in $caches) {
    if (-not (Test-Path -LiteralPath $c.Path)) { continue }
    Get-ChildItem -LiteralPath $c.Path -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -ne 'opencode' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host ("cleared: " + $c.Name)
}

# npm has its own safe cleaner (index + cache metadata, not just files)
if (Get-Command npm -ErrorAction SilentlyContinue) { npm cache clean --force 2>$null | Out-Null }

$after = (Get-PSDrive ($env:SystemDrive.TrimEnd(':'))).Free
Write-Host ("`nFreed: {0:N1} GB    Free now: {1:N1} GB" -f (($after - $before) / 1GB), ($after / 1GB)) -ForegroundColor Green
Write-Host "Tip: keep caches off the system drive permanently:"
Write-Host '  npm config set cache D:\caches\npm'
Write-Host '  py -m pip config set global.cache-dir D:\caches\pip'
Write-Host '  setx UV_CACHE_DIR D:\caches\uv'
Write-Host '  setx HF_HOME D:\caches\hf'
Write-Host '  setx OLLAMA_MODELS D:\ollama\models'

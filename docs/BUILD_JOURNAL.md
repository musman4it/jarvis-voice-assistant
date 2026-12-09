# Build journal — what was actually done, in order

This is the honest log of building the assistant on a **Dell Latitude 3580
(i5-7200U, 2 cores / 4 threads, 7.7 GB RAM, Intel HD 620, no GPU, Windows 11 Pro
22H2, single 250 GB SSD split into C: and D:)**.

Read it as a case study: the numbers are real, the mistakes are included, and the
reasoning behind each decision is written down so you can repeat or change it.

Date: 10 December 2026.

---

## Phase 0 — Audit before installing anything

Commands used (read-only):

```powershell
Get-CimInstance Win32_Processor     | Select Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_ComputerSystem| Select TotalPhysicalMemory
Get-CimInstance Win32_VideoController | Select Name
Get-PSDrive C,D | Select Name,@{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}}
py --list
git --version ; node --version
Get-CimInstance Win32_SoundDevice | Select Name
Add-Type -AssemblyName System.Speech
(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |
  ForEach-Object { $_.VoiceInfo.Name }
```

What it found:

| Item | Value | Consequence |
|---|---|---|
| CPU | i5-7200U (2C/4T, 2016) | CPU-only inference; small models only |
| RAM | 7.7 GB, **0.6 GB free** at audit time | must close browsers; 1.5B model max |
| GPU | Intel HD 620 | no CUDA; no GPU offload |
| C: free | **4.6 GB** | too small for a 1.9 GB installer + 1 GB model |
| D: free | 78 GB | put everything heavy here |
| Python | 3.14.7 via `py`; `python` = Store stub | use `py`, or activate a venv |
| Anaconda | installed, **pip broken** | ignore it; do not debug it |
| Git / Node / VS Code / FFmpeg | installed | nothing to do |
| Ollama | **missing** | the only real dependency to add |
| Mic | Realtek, permission allowed | usable |
| Voices | Microsoft David + Zira (SAPI) | usable, zero download |

**Decision from this phase:** local stack = `faster-whisper` (tiny.en, int8) →
`qwen2.5:1.5b` on Ollama → Windows SAPI. No GPU, no cloud, no Piper for v1.

**Verified before committing to it:** every Python package has a cp314 Windows
wheel (ctranslate2 4.9.2, av, onnxruntime, plus faster-whisper 1.2.1). A throwaway
`py -3.14 -m venv` was created and deleted to prove the venv path works.

---

## Phase 1 — Disk cleanup (the real bottleneck)

### Measurement first

`C:\Users` was **65.8 GB** of the drive. Sizes were measured with `robocopy /L`
(a directory listing, not a copy) because it is 5–10× faster than
`Get-ChildItem -Recurse` on a full disk:

```powershell
robocopy $path NULL /L /S /NJH /BYTES /NFL /NDL /NC /NP /R:0 /W:0
```

### What was actually consuming C:

| Folder | Size | Verdict |
|---|---|---|
| `%LOCALAPPDATA%\npm-cache` | **11.9 GB** | pure cache → cleared |
| `%LOCALAPPDATA%\uv\cache` | 2.3 GB | pure cache → cleared |
| `%LOCALAPPDATA%\Temp` | 0.8 GB | temp → cleared |
| `%LOCALAPPDATA%\anaconda3` | 9.4 GB | kept (user's decision) |
| `%LOCALAPPDATA%\Google` (Chrome profile) | 5.8 GB | kept (cache only is safe) |
| `%LOCALAPPDATA%\wsl` | 4.0 GB | kept (Ubuntu distro) |
| `%APPDATA%\npm`, `%APPDATA%\Python` | 4.0 / 2.7 GB | kept |

**Important finding:** the user's documents, pictures, videos and downloads were
**already redirected to D:** (checked in
`HKCU\...\Explorer\User Shell Folders`, not by looking at folder sizes — the
C: folders were junction points). So there was nothing personal left to move;
only one 40 MB leftover `C:\Users\...\Downloads` with 321 files.

### Actions taken

```powershell
Remove-Item "$env:LOCALAPPDATA\Temp\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:LOCALAPPDATA\pip\cache\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:LOCALAPPDATA\uv\cache\*" -Recurse -Force -ErrorAction SilentlyContinue
npm cache clean --force
robocopy "$env:USERPROFILE\Downloads" "D:\UserData\Downloads\from-C-drive" /E /MOVE
```

Result:

| Action | Freed |
|---|---|
| Temp + pip cache | 585 MB |
| npm cache | 7.85 GB |
| uv cache | 1.21 GB |
| Downloads moved to D: | 40 MB |
| **C: free space** | **4.6 GB → 14.5 GB** |

### Making it permanent

Caches were repointed so C: cannot silently refill:

```powershell
npm config set cache "D:\caches\npm"
py -3.14 -m pip config set global.cache-dir "D:\caches\pip"
setx UV_CACHE_DIR "D:\caches\uv"
setx HF_HOME "D:\caches\hf"
setx OLLAMA_MODELS "D:\ollama\models"
```

### Duplicate / junk scan (hash-verified)

- ~18k files scanned across user folders and projects.
- **256 MB** of true duplicates found — all TikTok browser cache blobs
  (`IndexedDB` copies of uploaded reels). Harmless.
- Same-name/same-size matches (`16.wav`, `data_2`, `data_3`) were false positives;
  only MD5 equality counts.
- **Lesson:** on Windows, "junk" is almost always caches held by package managers,
  not duplicate documents.

---

## Phase 2 — Startup apps (the RAM lever)

The machine had **0.6 GB RAM free** with browsers open. Startup entries were read
from the registry rather than Task Manager, because Task Manager does not show the
real command lines:

`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` and the
`...\Explorer\StartupApproved\Run` state blob (`02` = enabled, `03` = disabled).

Disabled (7): Discord, Perplexity, ScreenRec, Teams, Chrome auto-launch, Opera GX,
Edge auto-launch.

Kept: OneDrive (sync), SecurityHealth, Realtek/Waves audio drivers.

Method: exported both keys to `.reg` backups first, then wrote the disabled state:

```powershell
$k = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
Set-ItemProperty -Path $k -Name 'Discord' -Value ([byte[]](3,0,0,0,0,0,0,0,0,0,0,0)) -Type Binary
```

Measured saving: **~1.4 GB RAM** at boot (Chrome 618 MB + Edge 374 MB +
Perplexity 361 MB + ScreenRec 69 MB). After reboot: free RAM 0.62 GB → 1.29 GB.

Undo: Task Manager → Startup apps → Enable, or double-click the `.reg` backup.

---

## Phase 3 — Python environment

```powershell
cd D:\jarvis
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install faster-whisper sounddevice numpy requests
```

Installed: faster-whisper 1.2.1, ctranslate2 4.9.2, numpy 2.5.5, sounddevice 0.5.6,
requests 2.34.2, onnxruntime 1.32.0, av 19.0.2, huggingface-hub 2.6.0.
No compiler needed — all wheels exist for cp314.

---

## Phase 4 — Verify speech-to-text without a microphone

Speaking into a mic is not reproducible, so the test was made deterministic:

1. Generate a WAV with Windows TTS (16 kHz, mono, 16-bit).
2. Transcribe it with Whisper `tiny.en`, `int8`.

```powershell
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
  16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
  [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile("D:\jarvis\_selftest16k.wav", $fmt)
$s.Speak("Jarvis is online and ready to help you today.")
$s.Dispose()
```

Result:

```
TRANSCRIPT: 'Jarvis is online and ready to help you today.'
audio 3.3 s transcribed in 1.2 s
```

**2.7× realtime on a 2-core CPU.** That is the number that justified `tiny.en`.

### Bug found during this test

`model.transcribe("file.wav")` failed with faster-whisper 1.2.1 + av 19.0.2,
while `model.transcribe(numpy_array)` worked perfectly. Since the assistant
records with `sounddevice` and passes arrays, it is unaffected — but the test was
rewritten to use the `wave` module and pass an array, so it exercises the same
code path as production. See TROUBLESHOOTING.md.

---

## Phase 5 — Verify text-to-speech

`python test_tts.py` printed the installed voices (David, Zira) and spoke through
SAPI. No install, no model file. Decision confirmed: SAPI for v1, Piper as an
optional upgrade.

---

## Phase 6 — Ollama (this is where the friction was)

Attempt 1:

```powershell
winget install --id Ollama.Ollama -e --location "D:\Ollama"
```

It downloaded all 1,932 MB, then **hung for 7 minutes at 0.7 s CPU** with no child
process and no UAC prompt. Cause: the Ollama installer does not support winget's
`--location`, so winget waited for an install that never began.

Attempt 2: copying the installer out of `%TEMP%\WinGet\...` while winget was still
rewriting it produced a 1,932 MB file that Windows rejected as
"corrupted and unreadable".

**Correct approach:** stop winget, download the installer directly, hash it, and
run it with `/DIR=`:

```powershell
Get-Process winget | Stop-Process -Force
curl.exe -L --fail --retry 3 -o D:\Downloads\OllamaSetup.exe `
  https://github.com/ollama/ollama/releases/latest/download/OllamaSetup.exe
D:\Downloads\OllamaSetup.exe /DIR=D:\Ollama
```

**Lesson worth more than the install itself:** if a package manager has no
`--location` support for an installer, it can fail *silently after a full
download*. Check `Get-Process winget` CPU time — if it is idle, it is stuck.

### What finally worked

```powershell
Start-Process .\OllamaSetup.exe -ArgumentList `
  '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR=D:\Ollama','/LOG=D:\Downloads\ollama-install.log'
```

| Fact | Value |
|---|---|
| Download size | 1,934 MB |
| SHA-256 | `613C3D713A2B2E40A24782A96A36748260E147C847D7BE2D38A1666752DB5CD2` |
| Installer framework | Inno Setup (writes `unins000.*`, real `/LOG`) |
| Installed size on D: | **3,442 MB** — mostly the bundled ROCm runtime |
| Time | ~1.5 min extraction |
| PATH | installer added `D:\Ollama` to the **user** PATH |
| UAC | none (target was a non-protected folder) |
| Version | `ollama version is 0.40.21` |

Note the size: the installer ships AMD GPU libraries even on an Intel-only
machine, which is why 1.9 GB becomes 3.4 GB. Budget for it.

The service was then started with the model directory already redirected:

```powershell
$env:OLLAMA_MODELS = "D:\ollama\models"
Start-Process "D:\Ollama\ollama app.exe"
# API up: {"version":"0.40.21"} on http://localhost:11434
```

### The model landed on C: anyway (and how that was fixed)

`ollama pull qwen2.5:1.5b` reported success (986 MB, 6 minutes), but the blobs
were in `C:\Users\...\.ollama\models`, not on D: — because the shell that
launched the server predated `setx OLLAMA_MODELS`, so the server used the default
path.

First fix attempt: move the 940 MB to D: and replace the C: folder with a
junction (`mklink /J`). That **broke Ollama**: every request logged

```
msg="bad manifest" error="The system cannot find the path specified."
```

and `/api/tags` returned `{"models":[]}`, even though the manifest and blobs were
physically present and the re-pull wrote them again successfully.

Final fix: delete the junction (link only, target untouched), start `ollama serve`
with the variable inside **its own** process:

```powershell
Start-Process cmd -ArgumentList '/c','set OLLAMA_MODELS=D:\ollama\models&& "D:\Ollama\ollama.exe" serve' -WindowStyle Hidden
```

Result: `ollama list` → `qwen2.5:1.5b  986 MB`, API healthy.

**Lessons:** (1) a stale shell environment is enough to put a GB on the wrong
drive, and `setx` never affects already-running processes; (2) do not use a
junction for `OLLAMA_MODELS` — Ollama's path resolution fails through reparse
points; (3) always confirm with
`(Get-ChildItem <models> -Recurse -File | Measure-Object Length -Sum).Sum`.

### Measured speed on this CPU

```
prompt eval rate:  41.07 tokens/s
eval rate:          9.96 tokens/s      (20 tokens in 2.0 s)
model in RAM:       1.2 GB, 100% CPU
```

`9.96 tok/s` is ~3× better than the pessimistic 3 tok/s estimate made from the
CPU spec sheet — `qwen2.5:1.5b` Q4_K_M fits comfortably in this laptop's cache
and memory bandwidth.

End-to-end, via `jarvis.py`:

| Command | Path | Wall clock |
|---|---|---|
| "what time is it" | fast tool, no AI | 4.0 s (process start + Whisper not loaded in this mode) |
| "tell me a short joke about programmers" | AI + speech | 18.7 s (first load + generate + speak the whole answer) |
| "note buy milk" | fast tool → `notes.txt` | instant, file verified |

---

## Phase 7 — The assistant loop

`jarvis.py` was written around three ideas:

1. **Record until silence**, not a fixed timer — 100 ms blocks, RMS threshold,
   stop after 1 s of quiet, hard cap 12 s.
2. **Router before the model** — "open notepad", time, volume, search and notes are
   answered in milliseconds; only unknown text goes to the LLM. This is what makes
   a 1.5B model feel usable.
3. **Speak through SAPI via PowerShell** — no extra dependency, and every Windows
   machine already has it. `$s.Speak` is blocking, so Jarvis cannot record while
   talking (avoids hearing itself).

`--once`, `--text` and `--mute` exist because debugging voice loops is painful:
you can isolate the brain, then the audio, one at a time.

---

## Checklist — reproduce it yourself

- [ ] Run `scripts/check-my-pc.ps1`; confirm ≥4 GB RAM, ≥4 GB free disk
- [ ] Free disk (`scripts/free-space.ps1`), create `D:\jarvis`
- [ ] Point caches to a data drive (`npm`, `pip`, `HF_HOME`, `OLLAMA_MODELS`)
- [ ] Install Ollama from the official installer, not winget `--location`
- [ ] `ollama pull qwen2.5:1.5b`, then record your `eval rate`
- [ ] `py -3.x -m venv .venv` + `pip install -r kit/requirements.txt`
- [ ] `python test_tts.py` — hear it
- [ ] `python test_stt.py` — see your words
- [ ] `python jarvis.py` — talk to it
- [ ] Optional: `wakeword.py`, autostart shortcut

---

## What this machine taught us

| Belief | What the measurements showed |
|---|---|
| "Old laptops cannot run AI" | They can — a 1.5B model is fine if nothing else is running |
| "Disk is full of my files" | It was 100% caches; documents were already elsewhere |
| "Moving files to D: makes it faster" | Not when C: and D: are the same SSD — free space and RAM matter |
| "CPU is too slow for speech" | 2.7× realtime with `tiny.en` int8 |
| "Ollama + Python is the hard part" | It was 5 minutes; the 7-minute winget hang was the hard part |

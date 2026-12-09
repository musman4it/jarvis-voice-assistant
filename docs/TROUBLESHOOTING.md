# Troubleshooting — every error we actually hit

These are not hypothetical. Each one happened while building this project on a
real Windows 11 laptop, and the fix is the one that worked.

---

## Setup / install

### `python` opens the Microsoft Store

Your PATH points at the Windows Store stub, not a real Python.

```powershell
py --list                 # real versions, e.g. -V:3.14
py -3.14 -m venv .venv    # use the real launcher
```

Or activate the venv first — then `python` is the venv's Python.

### `ModuleNotFoundError: No module named 'pip._vendor.typing_extensions'` (Anaconda)

A broken Anaconda install. Do not try to repair it for this project — use the
system Python and a venv instead. If you want conda gone:

```powershell
# list it first, then uninstall from Settings > Apps
Get-ChildItem "$env:LOCALAPPDATA\anaconda3" -ErrorAction SilentlyContinue
```

### `ollama` is not recognized

- Open a **new** PowerShell window (PATH changes only apply to new processes).
- If still missing, log out and back in.
- Confirm where it went: `Get-ChildItem "$env:LOCALAPPDATA\Programs\Ollama"`.
- Add it manually for the session:

```powershell
$env:PATH += ";$env:LOCALAPPDATA\Programs\Ollama"
```

### `winget install Ollama.Ollama --location D:\Ollama` downloads 1.9 GB then hangs forever

Observed: winget downloaded the full installer, then sat at **0.7 s CPU for 7
minutes** with no child process. The Ollama installer does not honour winget's
`--location` flag, so winget waits for an install that never starts.

**Fix:** stop winget and run the official installer yourself.

```powershell
Get-Process winget | Stop-Process -Force
.\OllamaSetup.exe /DIR=D:\Ollama
```

### Silent install fails, or the target folder stays empty

Ollama's Windows installer is **Inno Setup**, so these flags work on 0.40.x:

```powershell
Start-Process .\OllamaSetup.exe -ArgumentList `
  '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR=D:\Ollama',"/LOG=$PWD\ollama-install.log"
```

Checks, in order:

1. Does the log exist and contain `Installation process succeeded.`?
2. Is `D:\Ollama\ollama.exe` there? `& D:\Ollama\ollama.exe --version`.
3. Did the installer add itself to PATH? It writes `D:\Ollama` into the **user**
   PATH; a running shell will not see it. Start a new terminal.
4. Extraction is slow on a HDD and takes 1–2 minutes even on an SSD — it unpacks
   ~3.4 GB including the AMD ROCm runtime.

### Model pulled successfully, but `ollama list` is empty and the log says `bad manifest`

Real case from this build. Everything was downloaded (940 MB of blobs) but every
request failed with:

```
level=WARN source=manifest.go:1753 msg="bad manifest" name=registry.ollama.ai/library/qwen2.5:1.5b error="The system cannot find the path specified."
```

Two causes were stacked:

1. **Stale environment.** The server was launched from a shell that predated
   `setx OLLAMA_MODELS`, so it used the default `%USERPROFILE%\.ollama\models`.
2. **A directory junction.** That default folder had been replaced with a junction
   (`mklink /J`) pointing at another drive. Ollama resolved the manifest, then
   failed to resolve the blob path through the reparse point.

**Fix:** never use a junction for the models folder. Start the server with the
variable inside its own process, and verify:

```powershell
Get-Process ollama,'ollama app' | Stop-Process -Force
[System.IO.Directory]::Delete("$env:USERPROFILE\.ollama\models", $false)  # removes link only
Start-Process cmd -ArgumentList '/c','set OLLAMA_MODELS=D:\ollama\models&& "D:\Ollama\ollama.exe" serve' -WindowStyle Hidden
Invoke-WebRequest http://localhost:11434/api/tags -UseBasicParsing
ollama list
```

If a normal user environment variable is set (`setx OLLAMA_MODELS ...`), the tray
app launched at login will inherit it correctly — the trap is only when you start
the server from an already-open shell.

Verify the bytes are where you think they are:

```powershell
(Get-ChildItem D:\ollama\models -Recurse -File | Measure-Object Length -Sum).Sum/1MB
```

### `The file or directory is corrupted and unreadable` when running the installer

This happened because the `.exe` was copied out of winget's temp folder **while
winget was still rewriting it** (the file's timestamp kept updating). The copy
was 1,932 MB but not valid.

**Fix:** download it again, directly:

```powershell
curl.exe -L --fail --retry 3 -o D:\Downloads\OllamaSetup.exe `
  https://github.com/ollama/ollama/releases/latest/download/OllamaSetup.exe
Get-FileHash D:\Downloads\OllamaSetup.exe -Algorithm SHA256
```

**Lesson:** never copy a file out of `%TEMP%\WinGet\...` until the installer has
finished; hash it or check its version info before trusting it.

### `Error: connect to 127.0.0.1:11434`

Ollama is not running. Start it from the Start menu (it lives in the tray), then
confirm:

```powershell
Get-NetTCPConnection -LocalPort 11434 -State Listen
ollama ps
```

### C: drive keeps filling up

Models and caches are the usual cause. Move them and make it permanent:

```powershell
setx OLLAMA_MODELS "D:\ollama\models"
setx HF_HOME       "D:\caches\hf"
npm  config set cache "D:\caches\npm"
py -3.14 -m pip config set global.cache-dir "D:\caches\pip"
```

`npm cache clean --force` alone recovered **7.8 GB** on the build machine.

---

## Python packages

### `huggingface_hub ... does not support symlinks` warning

Harmless on Windows without Developer Mode. Silence it:

```powershell
setx HF_HUB_DISABLE_SYMLINKS_WARNING 1
```

It only means the model cache may use slightly more disk.

### `av.error.InvalidDataError` / `av` fails when transcribing a **file path**

Hit with `faster-whisper 1.2.1` + `av 19.0.2`: passing a filename to
`model.transcribe("x.wav")` failed, while passing a decoded `numpy` array worked.

**Fix (pick one):**

1. Do what this project does — decode yourself and pass an array:

```python
import wave, numpy as np
w = wave.open(path); audio = np.frombuffer(w.readframes(w.getnframes()), np.int16)
audio = audio.astype(np.float32) / 32768.0
segments, _ = model.transcribe(audio, language="en", beam_size=1, vad_filter=True)
```

2. Or pin an older decoder: `pip install "av<19"`.

### `Activate.ps1 cannot be loaded because running scripts is disabled`

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Or skip activation entirely: `.\.venv\Scripts\python.exe jarvis.py`.

---

## Audio

### `Peak level` is ~0 in `test_stt.py`

1. **Settings → Privacy & security → Microphone** → "Let desktop apps access your microphone" = On.
2. Windows **Sound settings** → Input → set the right device.
3. Force a device index (`python -c "import sounddevice as sd; print(sd.query_devices())"`), then pass it to `sd.InputStream(device=N, ...)`.

### `PortAudioError: Error querying device -1` / no default input device

No microphone is selected as default. Plug in / enable one in Windows Sound
settings, then re-run. On laptops with a headset jack, Windows often switches the
default when you unplug headphones — check before blaming the code.

### Jarvis speaks but you hear nothing

- Windows gives **each app its own volume slider**: right-click the speaker icon →
  **Volume mixer** → find `python.exe` → unmute / raise it.
- Check the default **output** device (it may be HDMI or a disconnected Bluetooth headset).
- Test the voice alone: `python test_tts.py`.

### Microphone works in Windows but not in Python

Same privacy setting as above — "Let desktop apps access your microphone" must be
**On**. A headset's mic is often a different device than the laptop's.

---

## App launching

### "Sorry, I could not find an app called …"

The resolver in `jarvis.py` tries, in order:

1. `APPS` and `APP_ALIASES` (longest phrase first, so "google chrome" beats "google")
2. the **App Paths** registry (`HKLM\...\App Paths\chrome.exe`)
3. **Start Menu shortcuts** (fuzzy match on the name)
4. executables on `PATH`

It rejects anything it cannot verify, so `spotify` only resolves if Spotify is
actually installed (App Paths or a Start Menu shortcut).

Add your own in `jarvis.py`:

```python
APPS["obs"] = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
APP_ALIASES["screen recorder"] = "obs"
```

UWP / Settings-style apps use protocol names, not paths:
`ms-settings:`, `ms-photos:`, `microsoft.windows.camera:`.

If a `.lnk` name contains the words you said but the wrong app opens, make the
alias explicit — the resolver picks the **shortest** matching shortcut name.

### It opens an app but with no window / minimised

Some installed apps refuse a second instance and just focus the existing one.
That is the app's behaviour, not Jarvis — same as double-clicking its icon.

### "open youtube" does nothing / opens the wrong thing

Websites are a separate table from apps. Add the ones you use in `jarvis.py`:

```python
SITES["hacker news"] = "https://news.ycombinator.com"
```

Any literal domain also works: "open youtube.com", "go to github.com".
Rule of thumb: Jarvis first tries to launch a **program** with that name, and
only then opens it as a **site** — which is why "open chrome" starts the browser
while "open youtube" opens a page in it.

### "close chrome" says it could not close it

Chrome is not one process — it is 20+, including background helpers that keep
running after the window disappears, and `tasklist` still lists them while they
shut down. Browsers are therefore **force-closed** (`taskkill /F`). Tabs come
back via Chrome's own restore bubble.

Office apps are handled differently on purpose: Word/Excel/PowerPoint get a
polite close first, and if the process is still alive Jarvis answers
*"Word is asking you to save"* instead of destroying your work.

Process names used by `close` live in `CLOSE_TARGETS` in `jarvis.py`:

```python
CLOSE_TARGETS["obs"] = "obs64.exe"
```

If the name is not in that table, Jarvis resolves it like an app and uses the
`.exe` basename.

## The app window

### The window closes instantly and nothing happens

`Jarvis.bat` runs the app with `pythonw.exe`, which has **no console** — a crash is
invisible. Every exception is appended to `D:\jarvis\jarvis_app.log`:

```powershell
Get-Content D:\jarvis\jarvis_app.log -Tail 30
```

Classic causes:

- `ModuleNotFoundError` → launched with system Python instead of the venv
  (`.venv\Scripts\pythonw.exe`).
- `_tkinter.TclError: expected integer but got "10.5"` → Tk 9 (Python 3.14) rejects
  **float** font sizes. Use `11`, not `10.5`.
- Port 11434 never came up → Ollama is not installed at `D:\Ollama` or the model
  path is wrong (see the models section above).

For live debugging run `python jarvis_app.py` instead — same window, with errors
printed to the console.

### An extra window appears with sign-in / "integrations" (Claude, OpenCode, ...)

That is **Ollama's own desktop app**, not Jarvis. Recent Ollama versions ship a
tray app with a sign-in screen for cloud models and a list of integrations (Claude
Code, OpenCode, Codex, ...). You do **not** need an account: Jarvis talks to
`http://localhost:11434` only, and the local model needs no login. Closing that
window (or simply not signing in) changes nothing.

If you never want to see it, remove the tray autostart; `Jarvis.bat` already starts
the server headless when needed:

```powershell
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\Ollama.lnk"
```

### "Talk" records but nothing is transcribed

The window and the CLI use the same `record_until_silence()` + Whisper path. If the
CLI works and the app does not, check that the app process is the venv one:

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -eq 'pythonw.exe' } |
  Select-Object ProcessId,CommandLine
```

## Quality / speed

### Transcription is garbage

- Speak 20–40 cm from the mic, normal speed, no background music.
- Switch model in `test_stt.py`: `tiny.en` → `small.en` (more accurate, ~3× slower).
- Keep `vad_filter=True` so silence is not transcribed as words.
- English only? The `.en` models are faster and more accurate than multilingual ones.

### Answers take forever

Check what is actually loaded:

```powershell
ollama ps
```

| Cause | Fix |
|---|---|
| Chrome / browsers / Discord eating RAM | close them before starting Jarvis |
| Model too big for RAM | use `qwen2.5:1.5b`, or `qwen2.5:0.5b` |
| First answer of the session | normal, the model is loading |
| Laptop on battery / power saving | plug in; Windows throttles the CPU |
| Disk swapping (RAM full) | watch Task Manager → Memory; free RAM or use a cloud brain |

### It answers in markdown / bullet lists, which sound terrible out loud

The system prompt already forbids that. If a model ignores it, make it stricter:

```python
SYSTEM_PROMPT = ("You are Jarvis. Answer in ONE short spoken sentence. "
                 "No lists, no markdown, no emoji, no code.")
```

### Wake word fires constantly, or never

- Raise `THRESHOLD` in `wakeword.py` (0.5 → 0.6) if it triggers on random speech.
- Lower it (0.5 → 0.35) if it ignores you.
- Keep the mic away from speakers — Jarvis's own voice can retrigger it.
- Model names carry versions (`hey_jarvis_v0.1`); match on `"jarvis" in name`,
  which `wakeword.py` already does.

---

## When all else fails

Test the three layers separately. The layer that fails tells you where to look.

```
1. can it hear?     python test_stt.py       -> mic / Whisper
2. can it think?    ollama run qwen2.5:1.5b "hi"   -> Ollama / RAM
3. can it speak?    python test_tts.py       -> SAPI / output device
```

If all three pass alone but `jarvis.py` fails, it is the glue code: run it with
`--text --mute` to remove audio from the equation, then add one back at a time.

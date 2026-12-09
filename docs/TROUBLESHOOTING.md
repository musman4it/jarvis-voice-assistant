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

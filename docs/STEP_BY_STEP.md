# Build your own Jarvis — step by step

A complete walkthrough, written for someone who has never run a local AI model.
It was written while building this on a **2016 Dell Latitude (i5-7200U, 2 cores,
8 GB RAM, Intel HD 620, no GPU)** and every step was executed and verified on it.

Total time: **1.5 – 2.5 hours**, most of it downloading.

> **Honest expectations first.** You will get a working voice assistant that runs
> offline. You will not get ChatGPT. On a CPU-only laptop expect **2–6 seconds**
> between finishing your sentence and hearing the answer. That is fine for
> "open notepad", "what's the time", "search for …". It is not fine for long
> conversations. Section 10 shows how to make it fast with a free cloud API later.

---

## 0. Check your machine first

Run the audit script — it changes nothing, it only reports:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check-my-pc.ps1
```

You need, at minimum:

| Requirement | Minimum | Comfortable |
|---|---|---|
| RAM | 4 GB | 8 GB |
| Free disk (models + packages) | 4 GB | 10 GB |
| CPU | any x64 | 4 threads or more |
| GPU | not required | not required |
| Microphone | any | any |
| Python | 3.10+ | 3.12 / 3.14 |
| Ollama | required | required |

**Verdict rule:** if you have 4 GB RAM and 4 GB free disk, you can build it. If
you have 2 GB RAM, use a cloud brain (§10) instead of a local one.

---

## 1. The plan

```
1. Free disk space + create the project folder
        |
2. Install Ollama (and optionally put models on another drive)
        |
3. Create a Python venv + install 4 packages
        |
4. TEST  microphone -> text      (test_stt.py)
        |
5. TEST  text -> voice           (test_tts.py)
        |
6. RUN   Jarvis v1               (jarvis.py)
        |
7. (optional) hands-free "hey jarvis" wake word
        |
8. (optional) start automatically at login
```

Never skip a test step. Each one isolates a different failure: a broken mic, a
broken brain, and a broken speaker all look like "Jarvis doesn't work" if you
only test at the end.

---

## Step 1 — Disk space and folders

Ollama's installer is **~1.9 GB**, the model is **~1 GB**, Python packages
**~200 MB**, Whisper model **~75 MB**. Budget **4 GB**.

Check what you have:

```powershell
Get-PSDrive C,D | Select-Object Name,
  @{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}},
  @{n='UsedGB';e={[math]::Round($_.Used/1GB,1)}}
```

If C: is tight, find the culprits (read-only, no deletions):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\free-space.ps1
```

That script reports folder sizes, then offers to clear **caches only**
(Temp, pip, npm, uv, browser cache) — these are safe: they re-download if needed.
It refuses to touch documents, OneDrive or program files.

> **Real case study:** on the build laptop, C: had 4.6 GB free. The space was not
> in documents (those were already on D:) — it was **npm cache 11.9 GB**,
> **uv cache 2.3 GB**, Temp 0.8 GB. Clearing caches took C: to 14.5 GB without
> deleting a single personal file.

Create the project folder (put it wherever you have space):

```powershell
New-Item -ItemType Directory -Force D:\jarvis, D:\jarvis\voices, D:\jarvis\hf | Out-Null
```

**Check:** `Get-PSDrive C | % { [math]::Round($_.Free/1GB,1) }` → at least **4 GB**.

---

## Step 2 — Install Ollama and pull a model

Ollama runs the AI model locally and exposes an HTTP API on `localhost:11434`.

### 2a. Install

Download from <https://ollama.com/download/windows> and run `OllamaSetup.exe`.
The installer is ~1.9 GB and needs a few GB free on the target drive.

To install somewhere other than the default (`%LOCALAPPDATA%\Programs\Ollama`):

```powershell
.\OllamaSetup.exe /DIR=D:\Ollama
```

Fully unattended (verified on Ollama 0.40.21 — the installer is **Inno Setup**):

```powershell
Start-Process .\OllamaSetup.exe -ArgumentList `
  '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/DIR=D:\Ollama','/LOG=D:\Downloads\ollama-install.log'
```

It writes a real log, and `"Installation process succeeded."` in that log is the
proof it worked. No UAC prompt appeared in our run because the install target was
a non-protected folder on D:.

**Sizes to expect:** download **1,934 MB**, installed on disk **~3.4 GB** (most of
it is the bundled ROCm/AMD GPU runtime, which is downloaded even on an Intel-only
machine). Leave room, or use the default C: location if C: has 4 GB.

> **Do not** use `winget install --location` for this package. On the build
> machine winget downloaded all 1.9 GB and then sat idle for 7 minutes because
> the Ollama installer does not accept winget's `--location` flag. Use the
> official installer directly.

### 2b. Keep models off the system drive (optional but recommended)

```powershell
setx OLLAMA_MODELS "D:\ollama\models"
```

`setx` only affects **new** processes: quit Ollama from the tray and start it
again, then open a **new** PowerShell window.

### 2c. Pull the model

```powershell
ollama --version
ollama pull qwen2.5:1.5b
```

Sizes that matter:

| Model | Size | RAM needed | Speed on a 2-core CPU |
|---|---|---|---|
| `qwen2.5:0.5b` | 400 MB | ~1 GB | fast, dumb |
| **`qwen2.5:1.5b`** | **~1 GB** | **~2 GB** | **usable** ← start here |
| `qwen2.5:3b` | 1.9 GB | ~3.5 GB | slow, smarter |
| `llama3.2:3b` | 2 GB | ~3.5 GB | slow |

### 2d. Test the brain

```powershell
ollama run qwen2.5:1.5b "Reply with exactly: Jarvis is online"
ollama ps                       # what is loaded in RAM right now
```

### 2e. Measure your real speed (do this once, write the number down)

```powershell
ollama run qwen2.5:1.5b --verbose "Explain in one sentence what a CPU is."
```

Look at the last line: `eval rate: xx tokens/s`

| Your rate | Meaning |
|---|---|
| 5+ tok/s | fine |
| 3–5 tok/s | usable for short answers |
| 1–2 tok/s | too slow — close apps, or use a cloud brain (§10) |

Typical spoken sentence ≈ 25 tokens, so **5 tok/s ≈ 5 s** before it finishes.

---

## Step 3 — Python environment

Never install these packages globally. Make a venv next to the code.

```powershell
cd D:\jarvis
py -3.10 -m venv .venv        # use 3.12/3.14 if that is what `py` lists
.\.venv\Scripts\Activate.ps1
python --version
```

If activation is blocked:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Install:

```powershell
python -m pip install --upgrade pip
python -m pip install faster-whisper sounddevice numpy requests
```

Keep the Whisper download off C: (optional):

```powershell
setx HF_HOME "D:\jarvis\hf"    # reopen PowerShell afterwards
```

**Check:**

```powershell
python -c "import faster_whisper, sounddevice, numpy, requests; print('all good')"
```

> **Windows gotcha:** if `python` opens the Microsoft Store, your PATH points at
> the Store stub. Use `py -3.10` outside the venv, or activate the venv first.

Copy the files from `kit\` into `D:\jarvis`.

---

## Step 4 — Test: microphone → text

```powershell
python test_stt.py
```

Press Enter, say a sentence, wait. First run downloads the Whisper model (~75 MB).

**Good:** your words appear as text, `Peak level` above ~0.02.
**Bad:** peak near 0 → wrong input device or blocked mic.

Fix mic access: **Settings → Privacy & security → Microphone** → allow desktop apps.
List your devices:

```powershell
python -c "import sounddevice as sd; print(sd.query_devices())"
```

---

## Step 5 — Test: text → voice

```powershell
python test_tts.py
```

You should hear a sentence through your speakers using the voice **already
installed in Windows** (David/Zira). No download. If you hear nothing, check the
default output device and the volume mixer — Windows treats `python.exe` as a
separate app with its own volume slider.

---

## Step 6 — Run Jarvis v1

```powershell
python jarvis.py
```

- Press **Enter**, speak, stop talking. It replies.
- `python jarvis.py --text` — type instead of speaking (best for debugging).
- `python jarvis.py --once "what time is it"` — one command, then exit.
- `python jarvis.py --mute` — no voice output.

Try, in this order:

```
open notepad          <- must be instant (no AI)
what time is it       <- must be instant
volume up             <- must be instant
search for python tutorials
note buy milk         <- check D:\jarvis\notes.txt
tell me a joke        <- this one goes to the AI, 2-6 s
exit
```

The **first** AI answer is slow (model loading). That is normal.

### 6b. The window version (no console)

The terminal is fine for learning, but as a daily tool it is ugly. The same
modules power a small Tk desktop app:

```powershell
python jarvis_app.py            # console visible (useful while editing)
pythonw jarvis_app.py           # no console - what the shortcut uses
```

It adds:

- a chat transcript with timings, so you can see what was heard even when muted
- one big **Talk** button (records until you stop speaking) and a text box for typing
- quick buttons: Time, Date, YouTube, Chrome, Close Chrome, Search, Note, Help
- a **Stop** button that kills speech mid-sentence, and a **Voice** on/off switch

Same `jarvis.py` underneath: `handle_command()`, `ask_llm()`, `speak()`,
`record_until_silence()`, `transcribe()` are simply imported. All the slow work
runs in worker threads and talks to the UI through a `queue.Queue`, so the
window never freezes.

**Launcher:** `Jarvis.bat` sets the environment, starts `ollama serve` if port
11434 is closed, waits for the API and then runs `pythonw jarvis_app.py`.
`Jarvis-CLI.bat` runs the old terminal version instead.

---

## Step 7 — Optional: hands-free "hey jarvis"

v1 needs Enter. A wake word makes it feel real.

```powershell
python -m pip install openwakeword
python wakeword.py
```

It listens continuously, and when it hears "hey jarvis" it records you, answers,
and goes back to listening. Uses the pretrained `hey_jarvis` model — no training.

Cost: ~150 MB RAM and constant low CPU. On a weak laptop, run it only when you
are not doing something else heavy.

---

## Step 8 — Optional: start with Windows

1. `Win + R` → `shell:startup` → Enter
2. Right-click → **New → Shortcut**
3. Target:

```
cmd /c "cd /d D:\jarvis && .venv\Scripts\python.exe jarvis.py"
```

Name it `Jarvis`. Remove the shortcut to undo.

---

## 9. What each file does

| File | Role |
|---|---|
| `jarvis.py` | `record_until_silence()` → `transcribe()` → `handle_command()` (fast tools) → `ask_llm()` (Ollama) → `speak()` (SAPI) |
| `test_stt.py` | mic levels + transcription only — isolates "can it hear me" |
| `test_tts.py` | voice only — isolates "can it talk" |
| `wakeword.py` | openWakeWord loop → calls `jarvis.py` functions |
| `scripts/check-my-pc.ps1` | read-only hardware/software audit |
| `scripts/free-space.ps1` | measures folders, clears caches with confirmation |

### Where to change things

```python
# jarvis.py
LLM_MODEL   = "qwen2.5:1.5b"   # the brain
STT_MODEL   = "tiny.en"        # "small.en" = more accurate, ~3x slower
APPS        = {...}            # add your own "open X" targets
SYSTEM_PROMPT = "..."          # tone and length of answers
```

**Adding a tool** is one branch in `handle_command()`. Return a string and Jarvis
speaks it; return `None` to fall through to the AI.

```python
if t.startswith("open my project"):
    os.startfile(r"D:\my project")
    return "Opening your project."

# where to add:
def handle_command(text: str) -> str | None:
    ...
    return None   # fall through to the local model
```

---

## 10. Upgrades that matter most

### A. Free cloud brain (fast + smart, still local ears and mouth)

Keep Whisper and SAPI local, send only the text to a free API (Groq, OpenRouter
free models, Google Gemini free tier). Answers drop from ~5 s to ~1 s.

Replace the body of `ask_llm()`:

```python
def ask_llm(text: str, history: list[dict]) -> str:
    import requests, os
    key = os.environ["GROQ_API_KEY"]          # setx GROQ_API_KEY ...
    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "llama-3.1-8b-instant",
              "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                           {"role": "user", "content": text}]},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()
```

Trade-off: needs internet, and your words leave the machine.

### B. Nicer voice (Piper, neural TTS)

```powershell
python -m pip install piper-tts
python -m piper.download_voices en_US-amy-medium --data-dir D:\jarvis\voices
```

Then change `speak()` to call Piper and play the WAV. +35 MB, sounds human.

### C. More tools — one at a time

- timers and reminders
- weather without an API key: `https://wttr.in/?format=3`
- open a named website
- lock PC / screenshot
- read the first unread email (needs an API, do it last)

---

## 11. Safety and privacy

- Jarvis runs **as you**, with your permissions. Only give it tools you would use.
- Everything in v1 is offline: audio never leaves the laptop, models are local.
- Never hard-code API keys. Use `setx NAME value` and read via `os.environ`.
- Installers and models come from `ollama.com` and Hugging Face — keep those sources.

---

## 12. Cheat sheet

```powershell
cd D:\jarvis
.\.venv\Scripts\Activate.ps1

python jarvis.py                 # talk (Enter to speak)
python jarvis.py --text          # type instead
python jarvis.py --once "what time is it"
python test_stt.py               # mic only
python test_tts.py               # voice only
python wakeword.py               # "hey jarvis"

ollama list                      # installed models
ollama ps                        # loaded in RAM
ollama stop qwen2.5:1.5b         # free RAM
ollama rm qwen2.5:1.5b           # delete model
```

Problems? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

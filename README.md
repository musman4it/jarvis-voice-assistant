# Jarvis — build your own offline voice assistant

A complete, working **"Hey Jarvis"**-style assistant that runs **100% on your own laptop**:
no cloud, no API keys, no subscription. Speech in → small local AI model → spoken reply,
plus a handful of real actions (open apps, time, volume, web search, notes).

This repo is the **field guide + working code** from actually building it on an old
Dell Latitude (i5-7200U, 8 GB RAM, no GPU). Every number in the docs was measured on
that machine — not copied from a blog post.

```
   YOU SPEAK
       |
       v
  microphone  ->  faster-whisper (speech to text, offline)
       |
       v
  router: is this a simple command?
       |                \
       | yes             \ no
       v                  v
  instant tool       Ollama + qwen2.5:1.5b (local AI, offline)
  (open app, time,        |
   volume, search,        |
   notes)                 |
       \                  /
        \                /
         v              v
     Windows SAPI voice  ->  SPEAKERS
```

## What it can do

| You say | What happens |
|---|---|
| "open notepad" / "open calculator" / "open chrome" | App opens instantly, no AI needed |
| "open youtube" / "go to gmail" / "open youtube.com" | Opens the website in your default browser |
| "close chrome" / "close notepad" / "quit word" | Closes the app (office apps get a save prompt) |
| "what time is it" / "what's the date" | Instant answer |
| "volume up" / "mute" | Instant |
| "search for python tutorials" | Opens a browser search |
| "note buy milk" | Appends to `notes.txt` and confirms |
| "what can you do" | Lists the built-in commands |
| "tell me a joke" / anything else | Local AI answers |
| "exit" | Stops |

App names are resolved against a small alias table, the Windows **App Paths**
registry and your **Start Menu shortcuts**, so most installed apps work without
editing any code. Websites come from the `SITES` table in `jarvis.py` (easy to
extend), and any literal domain like `youtube.com` also works.

## Two ways to run it

**Desktop app** (recommended for daily use) — a dark window with a chat log, one
big **Talk** button, a text box, quick command buttons, a **Stop** button for
speech, and a live brain/ears status line:

```powershell
pythonw jarvis_app.py        # no console window
python  jarvis_app.py        # console visible, for debugging
```

**Terminal** (best while learning, shows every log line):

```powershell
python jarvis.py             # press Enter to talk
python jarvis.py --text      # type instead of speaking
```

Both are the same engine: the app imports `handle_command()`, `ask_llm()`,
`speak()`, `record_until_silence()` and `transcribe()` from `jarvis.py`. Recording,
transcription, generation and speech run in worker threads and report back through
a queue, so the window never freezes.

On Windows, `Jarvis.bat` is the one-click launcher: it sets the environment, starts
`ollama serve` only if port 11434 is closed, waits for the API, then opens the app.
`Jarvis-CLI.bat` is the terminal equivalent.

## What you need

- Windows 10/11, any CPU made after ~2015
- **8 GB RAM** (4 GB works if you close everything)
- ~4 GB free disk for the model + packages
- A microphone and speakers (built-in is fine)
- Python 3.10+ (`py` launcher) and [Ollama](https://ollama.com/download)

No GPU required. It runs on the CPU, just slower.

## Quick start (the short version)

```powershell
# 1. install Ollama, then keep models off the system drive (optional)
setx OLLAMA_MODELS "D:\ollama\models"     # reopen PowerShell after setx
ollama pull qwen2.5:1.5b                  # ~1 GB

# 2. project + packages
mkdir D:\jarvis; cd D:\jarvis
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install faster-whisper sounddevice numpy requests

# 3. copy the files from kit\ into D:\jarvis, then test
python test_tts.py        # hear a voice
python test_stt.py        # speak, see your words
python jarvis.py          # press Enter and talk
```

Full walkthrough with checks, troubleshooting and upgrades:
**[docs/STEP_BY_STEP.md](docs/STEP_BY_STEP.md)** ·
**[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)** ·
**[docs/BUILD_JOURNAL.md](docs/BUILD_JOURNAL.md)** (the real build log, including the mistakes)

## Repo layout

```
kit/
  jarvis.py           the assistant (mic -> text -> router/AI -> voice)
  jarvis_app.py       desktop window (Tk) around the same engine
  Jarvis.bat          one-click launcher: env + ollama serve + app window
  Jarvis-CLI.bat      same, but the terminal version
  test_stt.py         microphone -> text test
  test_tts.py         text -> voice test
  wakeword.py         optional hands-free "hey jarvis" listener
  requirements.txt    Python packages
docs/
  STEP_BY_STEP.md     the guide (8 steps, from "free disk space" to autostart)
  TROUBLESHOOTING.md  every error we actually hit, and the fix
  BUILD_JOURNAL.md    what was done on the real laptop, in order
scripts/
  check-my-pc.ps1     read-only audit: is your PC good enough?
  free-space.ps1      safe cache cleanup + shows what is eating your disk
```

## Measured performance (Dell Latitude 3580, i5-7200U, CPU only)

| Step | Time |
|---|---|
| Speech → text, 3.3 s of audio (`tiny.en`, int8) | **1.2 s** |
| Local AI generation (`qwen2.5:1.5b`) | **9.96 tokens/s** (20 tokens in 2.0 s) |
| Prompt processing | 41 tokens/s |
| Fast tool ("what time is it") end-to-end | **~4 s**, mostly process startup |
| First AI answer of a session, including speech | ~19 s (load + generate + speak) |
| Model RAM while loaded | 1.2 GB, 100% CPU |

That is good enough for commands and short questions. It is **not** a ChatGPT replacement,
and it will not feel instant. If you want fast + smart, keep the ears and mouth local and
move only the "brain" to a free cloud API — `ask_llm()` in `jarvis.py` is the single
function to swap (see the end of the step-by-step guide).

## Design choices (and why)

| Choice | Why |
|---|---|
| `faster-whisper` `tiny.en` int8 | ~75 MB, real-time on a weak CPU |
| `qwen2.5:1.5b` | best quality that fits in 8 GB alongside Windows |
| Windows SAPI for voice | zero download, already installed, instant |
| Fast "router" before the AI | "open notepad" must not wait 4 s for a model |
| Record-until-silence | no push-to-talk key, no fixed 5-second timer |
| Wake word optional | it costs ~150 MB RAM; v1 uses Enter so it always works |

## License

MIT — use it, change it, teach with it. See [LICENSE](LICENSE).

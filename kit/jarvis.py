"""
Jarvis v1 - a basic, offline voice assistant for Windows.

Pipeline:  mic -> faster-whisper -> router (fast tools) or Ollama -> Windows voice

Usage:
    python jarvis.py                 # press Enter to talk
    python jarvis.py --text          # type commands instead of speaking
    python jarvis.py --once "what time is it"
    python jarvis.py --once "tell me a joke"

Needs:
    Ollama running + a model:   ollama pull qwen2.5:1.5b
    pip install -r requirements.txt
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
import winreg
from urllib.parse import quote_plus

import numpy as np

# --------------------------------------------------------------------------- config
SR = 16000
LLM_MODEL = os.getenv("JARVIS_LLM", "qwen2.5:1.5b")
OLLAMA_CHAT = os.getenv("JARVIS_OLLAMA", "http://localhost:11434/api/chat")
STT_MODEL = os.getenv("JARVIS_STT", "base.en")
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
NOTES_FILE = os.path.join(PROJECT_DIR, "notes.txt")

SYSTEM_PROMPT = (
    "You are Jarvis, a calm and efficient voice assistant running locally on the user's laptop. "
    "Answer in at most two short sentences, in plain spoken English. "
    "Never use markdown, lists, emoji or code. "
    "If you are not sure, say you are not sure, briefly."
)

APPS = {
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "explorer": "explorer",
    "file explorer": "explorer",
    "files": "explorer",
    "task manager": "taskmgr",
    "command prompt": "cmd",
    "cmd": "cmd",
    "terminal": "wt",
    "settings": "ms-settings:",
    "chrome": "chrome",
    "edge": "msedge",
    "word": "winword",
    "excel": "excel",
    "camera": "microsoft.windows.camera:",
}

VK = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}

# Extra names people actually say, mapped to a launcher or executable.
APP_ALIASES = {
    "google chrome": "chrome",
    "chrome browser": "chrome",
    "google": "chrome",
    "browser": "chrome",
    "web browser": "chrome",
    "microsoft edge": "msedge",
    "internet explorer": "iexplore",
    "microsoft word": "winword",
    "microsoft excel": "excel",
    "microsoft powerpoint": "powerpnt",
    "powerpoint": "powerpnt",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "sublime": "sublime_text",
    "whatsapp": "whatsapp",
    "telegram": "telegram",
    "spotify": "spotify",
    "vlc": "vlc",
    "photos": "ms-photos:",
    "paint": "mspaint",
    "snipping tool": "snippingtool",
}

# words that carry no meaning when resolving an app name
APP_FILLER = {"the", "a", "an", "app", "application", "program", "please", "up", "my"}

_START_MENU_DIRS = (
    os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
    os.path.join(os.environ.get("PROGRAMDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
)

# --------------------------------------------------------------------------- voice out
def speak(text: str, rate: int = 1) -> None:
    """Speak text with the Windows SAPI voice (offline, zero install)."""
    if not text:
        return
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="jarvis_tts_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"$s.Rate = {int(rate)};"
            "if ($env:JARVIS_TTS_VOICE) { $s.SelectVoice($env:JARVIS_TTS_VOICE) };"
            "$s.Speak([System.IO.File]::ReadAllText($env:JARVIS_TTS_TEXT))"
        )
        env = dict(os.environ,
                   JARVIS_TTS_TEXT=path,
                   JARVIS_TTS_VOICE=os.getenv("JARVIS_VOICE", ""))
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       env=env, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# --------------------------------------------------------------------------- voice in
_whisper = None


def _stt():
    global _whisper
    if _whisper is None:
        from faster_whisper import WhisperModel
        print(f"[stt] loading whisper '{STT_MODEL}' ...")
        _whisper = WhisperModel(STT_MODEL, device="cpu", compute_type="int8")
    return _whisper


def transcribe(audio: np.ndarray) -> str:
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    if peak > 1e-4:                                  # lift quiet laptop mics
        audio = np.clip(audio * min(0.9 / peak, 8.0), -1.0, 1.0)
    segments, _info = _stt().transcribe(audio, language="en", beam_size=1, vad_filter=True)
    return " ".join(s.text.strip() for s in segments).strip()


def record_until_silence(max_seconds: float = 12.0,
                         silence_seconds: float = 1.0,
                         threshold: float = 0.012) -> np.ndarray:
    """Record from the default mic until the user stops talking."""
    import sounddevice as sd

    frames: list[np.ndarray] = []
    spoke = False
    quiet_since: float | None = None
    started = time.time()

    with sd.InputStream(samplerate=SR, channels=1, dtype="float32") as stream:
        while time.time() - started < max_seconds:
            block, _overflow = stream.read(int(SR * 0.1))       # 100 ms
            block = np.asarray(block, dtype="float32").reshape(-1)
            frames.append(block.copy())
            level = float(np.sqrt(np.mean(block ** 2))) if block.size else 0.0

            if level > threshold:
                spoke = True
                quiet_since = None
            elif spoke:
                quiet_since = quiet_since if quiet_since is not None else time.time()
                if time.time() - quiet_since >= silence_seconds:
                    break
            elif time.time() - started > 4.0:
                break                                           # nobody spoke

    return np.concatenate(frames) if frames else np.zeros(0, dtype="float32")


# --------------------------------------------------------------------------- brain
def ask_llm(text: str, history: list[dict]) -> str:
    import requests

    history.append({"role": "user", "content": text})
    payload = {
        "model": LLM_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + history[-6:],
        "stream": False,
        "options": {"num_predict": 120, "temperature": 0.4, "num_ctx": 2048},
    }
    try:
        r = requests.post(OLLAMA_CHAT, json=payload, timeout=240)
        r.raise_for_status()
        reply = str(r.json()["message"]["content"]).strip()
    except Exception as exc:                                # noqa: BLE001
        return ("I cannot reach my brain right now. "
                "Make sure Ollama is running. " + str(exc)[:80])
    history.append({"role": "assistant", "content": reply})
    return reply


# --------------------------------------------------------------------------- tools
def _press(vk: int, times: int = 1) -> None:
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _shortcuts() -> list[str]:
    """All Start Menu .lnk files (cached; the walk is slow the first time)."""
    cached = getattr(_shortcuts, "_cache", None)
    if cached is not None:
        return cached
    found: list[str] = []
    for root in _START_MENU_DIRS:
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if f.lower().endswith(".lnk"):
                    found.append(os.path.join(dirpath, f))
    _shortcuts._cache = found          # type: ignore[attr-defined]
    return found


def _app_path_from_registry(name: str) -> str | None:
    """Look up <name>.exe in the App Paths registry keys."""
    exes = {name, name + ".exe", name.capitalize() + ".exe"}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for exe in exes:
            try:
                with winreg.OpenKey(
                    hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\" + exe
                ) as key:
                    value = str(winreg.QueryValue(key, None)).strip().strip('"')
                    if value and os.path.exists(value):
                        return value
            except OSError:
                continue
    return None


def _shortcut_match(words: list[str]) -> str | None:
    """Match spoken words against Start Menu shortcut names."""
    if not words:
        return None
    best: str | None = None
    best_len = 10_000
    for path in _shortcuts():
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        if all(w in stem for w in words) and len(stem) < best_len:
            best, best_len = path, len(stem)
    if best:
        return best
    query = " ".join(words)
    for path in _shortcuts():
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        if query in stem and len(stem) < best_len:
            best, best_len = path, len(stem)
    return best


def _launchable(target: str | None) -> str | None:
    """Return a target that can actually be launched (path, .lnk or URI), or None."""
    if not target:
        return None
    t = target.strip().strip('"')
    if t.startswith(("ms-", "microsoft.")) or re.match(r"^[a-z][a-z0-9+.-]*:", t):
        return t                                            # protocol / UWP URI
    if os.path.exists(t):
        return t                                            # absolute path
    exe = _app_path_from_registry(t)                        # normal .exe apps
    if exe:
        return exe
    words = [w for w in re.split(r"\s+", t.lower()) if w not in APP_FILLER]
    lnk = _shortcut_match(words)                            # Start Menu
    if lnk:
        return lnk
    exe = shutil.which(t) or shutil.which(t + ".exe")       # PATH
    return exe


def resolve_app(name: str) -> str | None:
    """Turn a spoken app name into something launchable, or None."""
    words = [w for w in re.split(r"\s+", name.lower().strip(" .,!?")) if w and w not in APP_FILLER]
    if not words:
        return None
    query = " ".join(words)

    # 1. explicit table / aliases, longest phrase first ("google chrome" before "google")
    for i in range(len(words), 0, -1):
        phrase = " ".join(words[:i])
        raw = APPS.get(phrase) or APP_ALIASES.get(phrase)
        found = _launchable(raw)
        if found:
            return found

    # 2. the whole spoken name, then single words
    for cand in (query, words[0], words[-1]):
        found = _launchable(cand)
        if found:
            return found

    return None


def open_app(name: str) -> str:
    target = resolve_app(name)
    if not target:
        return f"Sorry, I could not find an app called {name}. You can add it to APPS in jarvis.py."
    try:
        os.startfile(target)                                # type: ignore[attr-defined]
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", target])
        except OSError:
            return f"Sorry, I could not open {name}."
    return f"Opening {name}."


def web_search(query: str) -> str:
    webbrowser.open("https://duckduckgo.com/?q=" + quote_plus(query))
    return f"Searching the web for {query}."


def add_note(text: str) -> str:
    with open(NOTES_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M}] {text}\n")
    return "Noted."


def handle_command(text: str) -> str | None:
    """Return a reply for known commands, or None to send the text to the AI."""
    t = text.lower().strip().strip(".,!? ")
    if not t:
        return None

    if t in {"exit", "quit", "stop", "stop listening", "goodbye", "good bye", "bye"}:
        return "__EXIT__"

    if "what time" in t or re.fullmatch(r"(the )?time( is it| now)?", t):
        return "It is " + dt.datetime.now().strftime("%I:%M %p").lstrip("0") + "."
    if "what" in t and ("date" in t or "day is it" in t):
        return "Today is " + dt.datetime.now().strftime("%A, %d %B %Y") + "."

    m = re.match(
        r"^(?:(?:can|could|would|will) you (?:please )?)?(?:please )?"
        r"(?:open|launch|start|run|fire up)(?: up)?(?: the| my| a)? (.+)$",
        t,
    )
    if m:
        return open_app(m.group(1))

    if "volume" in t or "sound" in t:
        if "mute" in t or "silent" in t:
            _press(VK["mute"])
            return "Muted."
        if any(w in t for w in ("up", "louder", "increase")):
            _press(VK["up"], 5)
            return "Volume up."
        if any(w in t for w in ("down", "lower", "decrease", "quieter")):
            _press(VK["down"], 5)
            return "Volume down."

    m = re.match(r"^(?:search(?: the web)?(?: for)?|google|look up) (.+)$", t)
    if m:
        return web_search(m.group(1))

    m = re.match(r"^(?:make a note|note|remember)(?: that)? (.+)$", t)
    if m:
        return add_note(m.group(1))

    return None


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="Jarvis v1 - basic offline voice assistant")
    ap.add_argument("--text", action="store_true", help="type commands instead of speaking")
    ap.add_argument("--once", metavar="COMMAND", help="run one command and exit")
    ap.add_argument("--mute", action="store_true", help="no voice output (debug)")
    args = ap.parse_args()

    say = (lambda _t: None) if args.mute else speak

    if args.once:
        reply = handle_command(args.once) or ask_llm(args.once, [])
        print("Jarvis:", reply)
        say(reply)
        return

    history: list[dict] = []
    print("=" * 62)
    print(f" Jarvis v1   brain={LLM_MODEL}   stt={STT_MODEL}")
    print(" Press Enter to talk. Say 'exit' or Ctrl+C to quit.")
    print("=" * 62)
    say("Jarvis online.")

    while True:
        try:
            if args.text:
                text = input("\nYou: ").strip()
            else:
                input("\n[Enter] to talk ...")
                print("Listening ...", end=" ", flush=True)
                audio = record_until_silence()
                if audio.size < SR * 0.2:
                    print("(nothing heard)")
                    continue
                text = transcribe(audio)
                print(text or "(nothing understood)")
                if not text:
                    continue
        except (KeyboardInterrupt, EOFError):
            break

        t0 = time.time()
        reply = handle_command(text)
        if reply == "__EXIT__":
            say("Goodbye.")
            break
        if reply is None:
            print("Thinking ...", end=" ", flush=True)
            reply = ask_llm(text, history)
        print(f"Jarvis: {reply}   [{time.time() - t0:.1f}s]")
        say(reply)

    print("\nBye.")
    sys.exit(0)


if __name__ == "__main__":
    main()

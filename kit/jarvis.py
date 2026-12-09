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
import difflib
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

# Websites you can open by name ("open youtube", "go to gmail")
SITES = {
    "youtube": "https://www.youtube.com",
    "you tube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "tiktok": "https://www.tiktok.com",
    "whatsapp web": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com",
    "github": "https://github.com",
    "stack overflow": "https://stackoverflow.com",
    "wikipedia": "https://www.wikipedia.org",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
}

# "close chrome" -> process name
CLOSE_TARGETS = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "browser": "chrome.exe",
    "edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "CalculatorApp.exe",
    "calc": "CalculatorApp.exe",
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "vs code": "Code.exe",
    "vscode": "Code.exe",
    "spotify": "Spotify.exe",
    "discord": "Discord.exe",
    "telegram": "Telegram.exe",
    "whatsapp": "WhatsApp.exe",
    "paint": "mspaint.exe",
    "vlc": "vlc.exe",
    "terminal": "WindowsTerminal.exe",
}

# --------------------------------------------------------------------------- voice out
def speak_start(text: str, rate: int = 1) -> tuple[subprocess.Popen, str] | None:
    """Start speaking and return (process, tempfile) so a GUI can stop it early."""
    if not text:
        return None
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="jarvis_tts_")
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
    proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return proc, path


def speak(text: str, rate: int = 1) -> None:
    """Speak text with the Windows SAPI voice (offline, zero install)."""
    started = speak_start(text, rate)
    if not started:
        return
    proc, path = started
    try:
        proc.wait()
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


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", text.lower().strip(" .,!?")) if w and w not in APP_FILLER]


def open_site(name: str) -> str | None:
    """Open a known website, or a literal domain like youtube.com. None if not a site."""
    words = _words(name)
    if not words:
        return None
    for i in range(len(words), 0, -1):
        phrase = " ".join(words[:i])
        if phrase in SITES:
            webbrowser.open(SITES[phrase])
            return f"Opening {phrase}."
    bare = re.sub(r"^(?:https?://)?(?:www\.)?", "", " ".join(words))
    bare = re.sub(r"\.(?:com|org|net|io|dev|co\.uk|pk)$", "", bare)
    if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z]{2,})+", " ".join(words)) and " " not in bare:
        webbrowser.open("https://" + " ".join(words))
        return f"Opening {bare}."
    for i in range(len(words), 0, -1):                     # "you tube" -> youtube
        close = difflib.get_close_matches(" ".join(words[:i]), list(SITES), n=1, cutoff=0.82)
        if close:
            webbrowser.open(SITES[close[0]])
            return f"Opening {close[0]}."
    return None


def open_app(name: str) -> str:
    target = resolve_app(name)
    if not target:
        site = open_site(name)
        if site:
            return site
        return (
            f"Sorry, I could not find an app or site called {name}. "
            "You can add it to APPS or SITES in jarvis.py."
        )
    try:
        os.startfile(target)                                # type: ignore[attr-defined]
    except OSError:
        try:
            subprocess.Popen(["cmd", "/c", "start", "", target])
        except OSError:
            return f"Sorry, I could not open {name}."
    return f"Opening {name}."


def _process_image(name: str) -> str | None:
    """Spoken app name -> .exe name that tasklist/taskkill understands."""
    words = _words(name)
    for i in range(len(words), 0, -1):
        phrase = " ".join(words[:i])
        if phrase in CLOSE_TARGETS:
            return CLOSE_TARGETS[phrase]
    target = resolve_app(name)
    if target and target.lower().endswith(".exe"):
        return os.path.basename(target)
    if words:
        return words[0] + ".exe"
    return None


def _taskkill(image: str, force: bool) -> int:
    cmd = ["taskkill", "/IM", image] + (["/F"] if force else [])
    try:
        return subprocess.run(
            cmd, capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


# Browsers linger for ~10 s after a polite close and keep background processes,
# so they are force-closed (tabs are restored on next start).
FORCE_CLOSE = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
# Apps that can lose real work: ask them politely and let the save dialog win.
SAVE_PROMPT = {"winword.exe", "excel.exe", "powerpnt.exe", "notepad.exe", "code.exe"}


def close_app(name: str) -> str:
    image = _process_image(name)
    if not image:
        return f"Sorry, I do not know what {name} is."
    if not _running(image):
        return f"{name.strip().capitalize()} is not running."
    key = image.lower()

    if key in FORCE_CLOSE:
        _taskkill(image, force=True)
        for _ in range(8):
            time.sleep(0.3)
            if not _running(image):
                break
        return f"Closed {name}."

    _taskkill(image, force=False)          # polite: lets the app prompt to save
    for _ in range(5):
        time.sleep(0.4)
        if not _running(image):
            return f"Closed {name}."
    if key in SAVE_PROMPT:
        return f"{name.strip().capitalize()} is asking you to save. Answer that window, or say close {name} again."
    _taskkill(image, force=True)
    for _ in range(5):
        time.sleep(0.4)
        if not _running(image):
            return f"Closed {name}."
    return f"Closed {name}."


def _running(image: str) -> bool:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image}", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return image.lower() in out.lower()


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

    if t in {"close", "close it", "close app", "shut it", "quit app"}:
        return "Close what? Say for example: close chrome."

    if any(k in t for k in ("what can you do", "what can you do for me", "help", "list commands", "your commands")):
        return (
            "I can tell the time and date, open apps and websites, search the web, "
            "change the volume, close apps, and save notes. Ask me anything else and I will think."
        )

    if "what time" in t or re.fullmatch(r"(the )?time( is it| now)?", t):
        return "It is " + dt.datetime.now().strftime("%I:%M %p").lstrip("0") + "."
    if "what" in t and ("date" in t or "day is it" in t):
        return "Today is " + dt.datetime.now().strftime("%A, %d %B %Y") + "."

    m = re.match(
        r"^(?:(?:can|could|would|will) you (?:please )?)?(?:please )?"
        r"(?:close|shut|quit|exit|kill|stop|end)(?: down)?(?: the| my| a)? (.+)$",
        t,
    )
    if m:
        return close_app(m.group(1))

    m = re.match(
        r"^(?:(?:can|could|would|will) you (?:please )?)?(?:please )?"
        r"(?:open|launch|start|run|fire up)(?: up)?(?: the| my| a)? (.+)$",
        t,
    )
    if m:
        return open_app(m.group(1))

    m = re.match(r"^(?:go to|visit|take me to) (.+)$", t)
    if m:
        site = open_site(m.group(1))
        if site:
            return site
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

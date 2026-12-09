"""
TEST 2 - text -> voice (no downloads, uses the voices built into Windows).

Run:
    python test_tts.py

Optional:  setx JARVIS_VOICE "Microsoft Zira Desktop"   to change the voice.
"""
from __future__ import annotations

import os
import subprocess
import tempfile


def speak(text: str, voice: str | None = None, rate: int = 1) -> None:
    """Say `text` out loud using Windows SAPI (built in, offline)."""
    voice = voice or os.getenv("JARVIS_VOICE", "")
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
        env = dict(os.environ, JARVIS_TTS_TEXT=path, JARVIS_TTS_VOICE=voice)
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def list_voices() -> None:
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "(New-Object System.Speech.Synthesis.SpeechSynthesizer)"
        ".GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }"
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True)
    print("Installed Windows voices:")
    for line in out.stdout.splitlines():
        if line.strip():
            print("  -", line.strip())


if __name__ == "__main__":
    list_voices()
    print("\nSpeaking ...")
    speak("Hello. I am Jarvis. I am running locally on your laptop.")
    print("Done. If you heard it, voice output works.")

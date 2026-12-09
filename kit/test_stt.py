"""
TEST 1 - microphone -> text.

Run:
    python test_stt.py

First run downloads the whisper model (~75 MB) into your HF cache.
If you set  setx HF_HOME "D:\\jarvis\\hf"  before running, it goes to D:.
"""
from __future__ import annotations

import time

import numpy as np
import sounddevice as sd

SR = 16000
SECONDS = 5


def main() -> None:
    from faster_whisper import WhisperModel

    print("Available input devices:")
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            print(f"  [{i}] {dev['name']}")
    print(f"Default input: {sd.query_devices(kind='input')['name']}")

    print("\nLoading whisper 'tiny.en' ...")
    model = WhisperModel("tiny.en", device="cpu", compute_type="int8")

    input(f"\nPress Enter, then say a sentence ({SECONDS} seconds of recording)...")
    print("Recording ... speak now.")
    audio = sd.rec(int(SECONDS * SR), samplerate=SR, channels=1, dtype="float32")
    sd.wait()
    audio = np.asarray(audio).reshape(-1)

    peak = float(np.abs(audio).max()) if audio.size else 0.0
    print(f"Recorded. Peak level = {peak:.3f}")
    if peak < 0.01:
        print("WARNING: almost silence. Check Windows microphone privacy settings")
        print("and that the correct input device is the default one.")

    t0 = time.time()
    segments, info = model.transcribe(audio, language="en", beam_size=1)
    text = " ".join(s.text.strip() for s in segments).strip()
    elapsed = time.time() - t0

    print(f"\nLanguage: {info.language} ({info.language_probability:.0%})")
    print(f"You said: {text!r}")
    print(f"Transcription took {elapsed:.1f} s for {SECONDS} s of audio")
    print("\nOK - speech-to-text works." if text else "\nNothing recognised. Try again, louder/closer.")


if __name__ == "__main__":
    main()

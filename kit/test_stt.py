"""
TEST 1 - microphone -> text.

Run:
    python test_stt.py

Model is chosen with the JARVIS_STT environment variable:
    tiny.en  ~75 MB   fastest, least accurate   (use only on very weak CPUs)
    base.en  ~145 MB  good balance              <- default here
    small.en ~245 MB  most accurate of the three, slower

The audio is peak-normalised before transcription, which matters on laptop mics:
a quiet recording (peak < 0.05) is the usual reason a correct sentence comes out
as nonsense.

First run downloads the model into your HF cache.
Set  setx HF_HOME "D:\\caches\\hf"  before running to keep it off C:.
"""
from __future__ import annotations

import os
import time

import numpy as np
import sounddevice as sd

SR = 16000
SECONDS = 5
MODEL = os.getenv("JARVIS_STT", "base.en")


def normalise(audio: np.ndarray, target: float = 0.9, max_gain: float = 8.0) -> np.ndarray:
    """Raise quiet speech to a usable level without turning noise into a roar."""
    peak = float(np.abs(audio).max()) if audio.size else 0.0
    if peak < 1e-4:
        return audio
    gain = min(target / peak, max_gain)
    return np.clip(audio * gain, -1.0, 1.0)


def main() -> None:
    from faster_whisper import WhisperModel

    print("Available input devices:")
    for i, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            print(f"  [{i}] {dev['name']}")
    print(f"Default input: {sd.query_devices(kind='input')['name']}")

    print(f"\nLoading whisper '{MODEL}' ...")
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")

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
    elif peak < 0.05:
        print("NOTE: quiet recording. Normalising, but raising the mic level in")
        print("      Sound settings -> Input -> Microphone -> Properties -> Levels")
        print("      (+20 or +30 dB boost) will improve accuracy a lot.")

    t0 = time.time()
    segments, info = model.transcribe(
        normalise(audio), language="en", beam_size=5, vad_filter=True
    )
    text = " ".join(s.text.strip() for s in segments).strip()
    elapsed = time.time() - t0

    print(f"\nModel: {MODEL}   language: {info.language} ({info.language_probability:.0%})")
    print(f"You said: {text!r}")
    print(f"Transcription took {elapsed:.1f} s for {SECONDS} s of audio")
    print("\nOK - speech-to-text works." if text else "\nNothing recognised. Try again, louder/closer.")


if __name__ == "__main__":
    main()

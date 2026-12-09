"""
OPTIONAL - hands-free "Hey Jarvis" wake word.

Install:
    python -m pip install openwakeword sounddevice

Run (from the same folder as jarvis.py):
    python wakeword.py

It listens all the time, and when it hears "hey jarvis" it beeps, records your
command, answers it through jarvis.py, and goes back to listening.

Cost on this laptop: ~150 MB RAM + some CPU. Use it when you are not doing
heavy work, otherwise stick with jarvis.py (press Enter).
"""
from __future__ import annotations

import queue

import numpy as np
import sounddevice as sd

import jarvis

SR = 16000
FRAME = 1280          # 80 ms
THRESHOLD = 0.5


def main() -> None:
    import openwakeword
    from openwakeword.model import Model

    print("Preparing wake-word models (first run downloads ~10 MB) ...")
    openwakeword.utils.download_models()

    model = Model(inference_framework="onnx")
    audio_q: queue.Queue[np.ndarray] = queue.Queue()

    def callback(indata, frames, time_info, status):        # noqa: ANN001, ARG001
        audio_q.put(indata.copy())

    print("Say 'Hey Jarvis' ... (Ctrl+C to stop)")
    jarvis.speak("Wake word listener ready.")

    with sd.InputStream(samplerate=SR, channels=1, dtype="int16",
                        blocksize=FRAME, callback=callback):
        while True:
            try:
                frame = audio_q.get()
            except KeyboardInterrupt:
                break

            scores = model.predict(frame.reshape(-1))
            # model names include a version suffix, e.g. "hey_jarvis_v0.1"
            wake = max((v for k, v in scores.items() if "jarvis" in k), default=0.0)
            if wake > THRESHOLD:
                model.reset()
                # drain the buffer so old audio is not transcribed
                while not audio_q.empty():
                    audio_q.get()

                print("\nWake word detected. Listening ...")
                jarvis.speak("Yes?")
                audio = jarvis.record_until_silence()
                if audio.size < SR * 0.2:
                    jarvis.speak("I did not hear anything.")
                    continue

                text = jarvis.transcribe(audio)
                print("You:", text)
                if not text:
                    continue

                reply = jarvis.handle_command(text)
                if reply == "__EXIT__":
                    jarvis.speak("Goodbye.")
                    break
                if reply is None:
                    print("Thinking ...")
                    reply = jarvis.ask_llm(text, [])
                print("Jarvis:", reply)
                jarvis.speak(reply)

    print("Stopped.")


if __name__ == "__main__":
    main()

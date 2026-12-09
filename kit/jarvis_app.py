"""
Jarvis desktop app - a window instead of a black console.

Run:
    python jarvis_app.py          (a console appears; errors are visible)
    pythonw jarvis_app.py         (no console - what the shortcut uses)

Everything heavy happens in worker threads, so the window never freezes while
Whisper transcribes or the local model thinks. Errors go to jarvis_app.log.
"""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import traceback
import urllib.request

import tkinter as tk
from tkinter import scrolledtext

import jarvis as core

# --------------------------------------------------------------------- theme
BG = "#0e1014"
PANEL = "#151a23"
PANEL2 = "#1c2331"
INK = "#e7eaf3"
DIM = "#8b93a7"
ACCENT = "#4da3ff"
ACCENT_DARK = "#2b7fd4"
OK = "#3ddc97"
BAD = "#ff6b6b"
YOU = "#9ad0ff"
WARN = "#ffc857"

LOG_FILE = os.path.join(core.PROJECT_DIR, "jarvis_app.log")

CHIPS = [
    ("Time", "what time is it"),
    ("Date", "what is the date"),
    ("YouTube", "open youtube"),
    ("Chrome", "open google chrome"),
    ("Close Chrome", "close chrome"),
    ("Search", "search for "),
    ("Note", "note "),
    ("Help", "what can you do"),
]


def log(msg: str) -> None:
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except OSError:
        pass


class JarvisApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.history: list[dict] = []
        self.busy = False
        self.voice_on = True
        self.tts = None
        self.tts_path: str | None = None
        self.ears_ready = False

        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _e: self.stop_speaking())

        self._append("jarvis", "Online. Click the microphone, or type a command below.")
        self._status("Starting up ...", DIM)
        root.after(80, self._drain)

        threading.Thread(target=self._check_ollama_forever, daemon=True).start()
        threading.Thread(target=self._warm_ears, daemon=True).start()

    # ------------------------------------------------------------------ ui
    def _build(self) -> None:
        r = self.root
        r.title("Jarvis")
        r.configure(bg=BG)
        r.geometry(self._centered(860, 660))
        r.minsize(680, 520)
        try:
            r.iconbitmap(default=sys.executable)
        except tk.TclError:
            pass

        # header
        head = tk.Frame(r, bg=BG)
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(14, 6))
        head.columnconfigure(1, weight=1)

        tk.Label(head, text="JARVIS", bg=BG, fg=INK,
                 font=("Segoe UI", 18, "bold")).grid(row=0, column=0, sticky="w")
        tk.Label(head, text="local  Â·  private  Â·  offline", bg=BG, fg=DIM,
                 font=("Segoe UI", 9)).grid(row=1, column=0, sticky="w")

        right = tk.Frame(head, bg=BG)
        right.grid(row=0, column=2, rowspan=2, sticky="e")
        self.dot = tk.Canvas(right, width=12, height=12, bg=BG, highlightthickness=0)
        self.dot.grid(row=0, column=0, padx=(0, 6))
        self._dot_id = self.dot.create_oval(2, 2, 10, 10, fill=DIM, outline="")
        self.ollama_lbl = tk.Label(right, text="brain: checking ...", bg=BG, fg=DIM,
                                   font=("Segoe UI", 9))
        self.ollama_lbl.grid(row=0, column=1)

        # chat
        self.chat = scrolledtext.ScrolledText(
            r, bg=PANEL, fg=INK, insertbackground=INK, borderwidth=0,
            relief="flat", wrap="word", font=("Segoe UI", 11),
            padx=16, pady=14, spacing1=2, spacing3=6,
            highlightthickness=0, state="disabled",
        )
        self.chat.grid(row=1, column=0, sticky="nsew", padx=18, pady=6)
        r.rowconfigure(1, weight=1)
        r.columnconfigure(0, weight=1)
        self.chat.tag_configure("meta_you", foreground=YOU, font=("Segoe UI", 8, "bold"))
        self.chat.tag_configure("meta_jarvis", foreground=OK, font=("Segoe UI", 8, "bold"))
        self.chat.tag_configure("meta_sys", foreground=DIM, font=("Segoe UI", 8))
        self.chat.tag_configure("you", foreground="#d7e9ff", font=("Segoe UI", 11, "bold"),
                                lmargin1=2, lmargin2=2)
        self.chat.tag_configure("jarvis", foreground=INK, font=("Segoe UI", 11),
                                lmargin1=2, lmargin2=2)
        self.chat.tag_configure("sys", foreground=DIM, font=("Segoe UI", 9, "italic"),
                                lmargin1=2, lmargin2=2)
        self.chat.tag_configure("err", foreground=BAD, font=("Segoe UI", 10),
                                lmargin1=2, lmargin2=2)

        # quick chips
        chips = tk.Frame(r, bg=BG)
        chips.grid(row=2, column=0, sticky="ew", padx=18, pady=(2, 4))
        for i, (label, cmd) in enumerate(CHIPS):
            b = tk.Button(chips, text=label, command=lambda c=cmd: self._chip(c),
                          bg=PANEL2, fg=INK, activebackground=PANEL2, activeforeground=ACCENT,
                          relief="flat", borderwidth=0, font=("Segoe UI", 9),
                          padx=10, pady=4, cursor="hand2")
            b.grid(row=0, column=i, padx=(0, 6))

        # input row
        row = tk.Frame(r, bg=BG)
        row.grid(row=3, column=0, sticky="ew", padx=18, pady=(4, 14))
        row.columnconfigure(1, weight=1)

        self.mic = tk.Button(
            row, text="  Talk  ", command=self.on_mic,
            bg=ACCENT, fg="#06131f", activebackground=ACCENT_DARK, activeforeground="#ffffff",
            relief="flat", borderwidth=0, font=("Segoe UI", 12, "bold"),
            padx=18, pady=10, cursor="hand2",
        )
        self.mic.grid(row=0, column=0, padx=(0, 8))

        self.entry = tk.Entry(
            row, bg=PANEL, fg=INK, insertbackground=INK, relief="flat",
            font=("Segoe UI", 11), highlightthickness=1,
            highlightbackground=PANEL2, highlightcolor=ACCENT,
        )
        self.entry.grid(row=0, column=1, sticky="ew", ipady=9, padx=(0, 8))
        self.entry.bind("<Return>", lambda _e: self.on_send())
        self.entry.focus_set()

        tk.Button(row, text="Send", command=self.on_send,
                  bg=PANEL2, fg=INK, activebackground=PANEL2, activeforeground=ACCENT,
                  relief="flat", borderwidth=0, font=("Segoe UI", 10, "bold"),
                  padx=16, pady=9, cursor="hand2").grid(row=0, column=2, padx=(0, 6))

        self.stop_btn = tk.Button(row, text="Stop", command=self.stop_speaking,
                                  bg=PANEL2, fg=DIM, activebackground=PANEL2,
                                  activeforeground=BAD, relief="flat", borderwidth=0,
                                  font=("Segoe UI", 10), padx=12, pady=9, cursor="hand2")
        self.stop_btn.grid(row=0, column=3)

        # status bar
        bar = tk.Frame(r, bg=PANEL)
        bar.grid(row=4, column=0, sticky="ew")
        bar.columnconfigure(0, weight=1)
        self.status = tk.Label(bar, text="Ready", bg=PANEL, fg=DIM, anchor="w",
                               font=("Segoe UI", 9), padx=18, pady=5)
        self.status.grid(row=0, column=0, sticky="ew")
        self.voice_var = tk.BooleanVar(value=True)
        self.voice_chk = tk.Checkbutton(
            bar, text="Voice", variable=self.voice_var, command=self._toggle_voice,
            bg=PANEL, fg=DIM, selectcolor=PANEL2, activebackground=PANEL,
            activeforeground=INK, relief="flat", borderwidth=0,
            font=("Segoe UI", 9), cursor="hand2",
        )
        self.voice_chk.grid(row=0, column=1, padx=(0, 8))
        tk.Label(bar, text=f"brain {core.LLM_MODEL}   Â·   ears {core.STT_MODEL}",
                 bg=PANEL, fg=DIM, font=("Segoe UI", 9), padx=18, pady=5).grid(row=0, column=2)

    def _centered(self, w: int, h: int) -> str:
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        return f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}"

    # --------------------------------------------------------------- helpers
    def _append(self, role: str, text: str) -> None:
        label = {"you": "You", "jarvis": "Jarvis", "sys": "Â·", "err": "!"}[role]
        stamp = time.strftime("%H:%M")
        self.chat.configure(state="normal")
        self.chat.insert("end", f"{label}   {stamp}\n", f"meta_{role}")
        self.chat.insert("end", text.strip() + "\n\n", role)
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _status(self, text: str, color: str = DIM) -> None:
        self.status.configure(text=text, fg=color)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.mic.configure(state="disabled" if busy else "normal",
                           bg=PANEL2 if busy else ACCENT,
                           text="  ...  " if busy else "  Talk  ")
        self.stop_btn.configure(fg=INK if busy else DIM)

    def _toggle_voice(self) -> None:
        self.voice_on = bool(self.voice_var.get())
        self._status("Voice off" if not self.voice_on else "Ready")

    # ------------------------------------------------------------ ollama health
    def _check_ollama_forever(self) -> None:
        url = core.OLLAMA_CHAT.replace("/api/chat", "/api/version")
        while True:
            ok = False
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    ok = r.status == 200
            except Exception:                                      # noqa: BLE001
                ok = False
            self.q.put(("ollama", ok))
            time.sleep(10 if not ok else 20)

    def _warm_ears(self) -> None:
        try:
            core._stt()
            self.ears_ready = True
            self.q.put(("sys", "Ears ready. First answer after a cold start takes a few seconds."))
        except Exception as exc:                                   # noqa: BLE001
            log("warm ears failed: " + traceback.format_exc())
            self.q.put(("err", f"Speech model could not load: {exc}"))

    # ---------------------------------------------------------------- actions
    def _chip(self, cmd: str) -> None:
        if cmd.endswith(" "):
            self.entry.delete(0, "end")
            self.entry.insert(0, cmd)
            self.entry.focus_set()
            return
        self.submit(cmd)

    def on_send(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.submit(text)

    def submit(self, text: str) -> None:
        if self.busy:
            self._status("Still working on the last one ...", WARN)
            return
        self._append("you", text)
        self._set_busy(True)
        self._status("Thinking ...")
        threading.Thread(target=self._task, args=(text,), daemon=True).start()

    def on_mic(self) -> None:
        if self.busy:
            self._status("Still working on the last one ...", WARN)
            return
        self._set_busy(True)
        self._status("Listening ... speak now", ACCENT)
        threading.Thread(target=self._listen, daemon=True).start()

    # ------------------------------------------------------------- workers
    def _listen(self) -> None:
        try:
            audio = core.record_until_silence()
            if audio.size < core.SR * 0.2:
                self.q.put(("sys", "Nothing heard. Try again, a little louder or closer."))
                return
            self.q.put(("status", "Transcribing ..."))
            text = core.transcribe(audio)
            if not text:
                self.q.put(("sys", "(could not understand that)"))
                return
            self.q.put(("you", text))
            self._respond(text)
        except Exception as exc:                                   # noqa: BLE001
            log("listen failed: " + traceback.format_exc())
            self.q.put(("err", f"Microphone error: {exc}"))
        finally:
            self.q.put(("done", None))

    def _task(self, text: str) -> None:
        try:
            self._respond(text)
        except Exception as exc:                                   # noqa: BLE001
            log("task failed: " + traceback.format_exc())
            self.q.put(("err", f"Something broke: {exc}"))
        finally:
            self.q.put(("done", None))

    def _respond(self, text: str) -> None:
        t0 = time.time()
        reply = core.handle_command(text)
        if reply == "__EXIT__":
            self.q.put(("exit", None))
            return
        if reply is None:
            self.q.put(("status", "Thinking ..."))
            reply = core.ask_llm(text, self.history)
        elapsed = time.time() - t0
        self.q.put(("reply", f"{reply}    ({elapsed:.1f}s)"))
        if self.voice_on:
            self.q.put(("status", "Speaking ..."))
            self._speak(reply)

    def _speak(self, text: str) -> None:
        started = core.speak_start(text)
        if not started:
            return
        self.tts, self.tts_path = started
        try:
            self.tts.wait()
        finally:
            self._cleanup_tts()

    def _cleanup_tts(self) -> None:
        path, self.tts_path = self.tts_path, None
        self.tts = None
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass

    def stop_speaking(self) -> None:
        if self.tts and self.tts.poll() is None:
            try:
                self.tts.terminate()
            except OSError:
                pass
        self._status("Ready")

    # ----------------------------------------------------------------- queue
    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "you":
                    self._append("you", payload)
                elif kind == "reply":
                    self._append("jarvis", payload)
                elif kind == "sys":
                    self._append("sys", payload)
                elif kind == "err":
                    self._append("err", payload)
                elif kind == "status":
                    self._status(payload, ACCENT if "Listen" in payload else DIM)
                elif kind == "ollama":
                    self.dot.itemconfigure(self._dot_id, fill=OK if payload else BAD)
                    self.ollama_lbl.configure(
                        text=f"brain: {'ready' if payload else 'offline'}"
                             f"  ({core.LLM_MODEL})",
                        fg=OK if payload else BAD,
                    )
                elif kind == "done":
                    self._set_busy(False)
                    if self.status.cget("text") != "Ready":
                        self._status("Ready")
                elif kind == "exit":
                    self._append("jarvis", "Goodbye.")
                    self.root.after(600, self.close)
        except queue.Empty:
            pass
        self.root.after(80, self._drain)

    def close(self) -> None:
        self.stop_speaking()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    JarvisApp(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("fatal: " + traceback.format_exc())
        raise


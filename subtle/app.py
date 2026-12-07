"""Always-on-top subtitle window: pick a source and a language, press Start."""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font, ttk

from . import asr, languages, models as catalog, translate
from .pipeline import LiveSession
from .record import Recorder

BG, PANEL, FG, DIM = "#111317", "#1b1e24", "#f2f3f5", "#8b919c"
ACCENT, OK, WARN = "#3d7eff", "#4cc38a", "#ff6b6b"
SPEAKER_COLORS = ("#5aa9ff", "#ffb454", "#7bd88f", "#ff7eb6")  # Sortformer tells apart 4 voices
KEEP = 60  # sentences kept on screen

AUTO = "Auto-detect"
OFF = "Off (transcribe only)"
NO_MIC = "Off"
SPEECH_CHOICES = {AUTO: None, **{n: c for c, n in sorted(languages.SPEECH.items(), key=lambda x: x[1])}}
TARGET_CHOICES = {OFF: None, **{n: c for c, n in sorted(languages.TARGET.items(), key=lambda x: x[1])}}


class App:
    def __init__(self, root: tk.Tk, backend: str):
        self.root = root
        self.backend = backend
        self.events: queue.Queue = queue.Queue()
        self.models: asr.Models | None = None
        self.session: LiveSession | None = None
        self.devices = []
        self.lines: list[dict] = []    # {"id", "text", "lang", "tr", "spk"}; tr None = original big
        self.partials: dict[int, str] = {}  # live text of stretches not yet final
        self.translating = False      # the running session translates
        self.translator = "loading"    # "loading" | "ready" | why it is unavailable

        root.title("Subtle")
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.94)
        scale = root.winfo_fpixels("1i") / 96  # Windows display scaling
        w, h = int(980 * scale), int(320 * scale)
        x = (root.winfo_screenwidth() - w) // 2
        y = root.winfo_screenheight() - h - 80
        root.geometry(f"{w}x{h}+{x}+{max(0, y)}")
        root.minsize(int(560 * scale), int(180 * scale))
        root.protocol("WM_DELETE_WINDOW", self.close)

        family = "Segoe UI" if "Segoe UI" in font.families() else "DejaVu Sans"
        self.f_orig = font.Font(family=family, size=11)
        self.f_tr = font.Font(family=family, size=16)
        self.f_ui = font.Font(family=family, size=10)
        self.f_small = font.Font(family=family, size=9)

        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", background=PANEL, foreground=FG, font=self.f_ui)
        style.configure("TLabel", background=PANEL, foreground=DIM)
        style.configure("TCombobox", fieldbackground=BG, background=PANEL, foreground=FG,
                        arrowcolor=FG, bordercolor=PANEL)
        style.map("TCombobox", fieldbackground=[("readonly", BG)], foreground=[("readonly", FG)])
        style.configure("Go.TButton", background=ACCENT, foreground="white", borderwidth=0,
                        padding=(14, 4))
        style.map("Go.TButton", background=[("disabled", "#2a2f39"), ("active", "#5a92ff")])
        root.option_add("*TCombobox*Listbox.background", PANEL)
        root.option_add("*TCombobox*Listbox.foreground", FG)

        bar = ttk.Frame(root, padding=(10, 8))
        bar.pack(fill="x")
        self.button = ttk.Button(bar, text="Start", style="Go.TButton", command=self.toggle,
                                 state="disabled")
        self.button.pack(side="left")
        self.source = self._combo(bar, "Meeting", [], 22)
        self.mic = self._combo(bar, "My mic", [NO_MIC], 18, NO_MIC)
        self.speech = self._combo(bar, "Speech", list(SPEECH_CHOICES), 12, AUTO)
        self.target = self._combo(bar, "To", list(TARGET_CHOICES), 12, "Russian")
        self.boxes = (self.source, self.mic, self.speech, self.target)

        foot = ttk.Frame(root, padding=(12, 3))
        foot.pack(side="bottom", fill="x")
        self.status = ttk.Label(foot, text="Loading…", font=self.f_small)
        self.status.pack(side="left", fill="x", expand=True)
        self.tr_label = ttk.Label(foot, text="", font=self.f_small)
        self.tr_label.pack(side="right")
        ttk.Label(foot, text="© 2026 Yauheni Padniuk · GNU GPL 3.0 or later, no warranty (gnu.org/licenses/gpl-3.0.html)",
                  font=self.f_small, foreground=DIM).pack(side="right", padx=(0, 10))
        style.configure("Link.TButton", background=PANEL, foreground=DIM, borderwidth=0,
                        padding=(8, 0), font=self.f_small)
        style.map("Link.TButton", foreground=[("active", FG)], background=[("active", PANEL)])
        ttk.Button(foot, text="Recordings", style="Link.TButton",
                   command=self.open_recordings).pack(side="right", padx=(0, 10))

        self.text = tk.Text(root, bg=BG, fg=FG, bd=0, highlightthickness=0, wrap="word",
                            padx=16, pady=10, cursor="arrow", spacing1=2)
        self.text.pack(fill="both", expand=True)
        self.text.tag_configure("orig", font=self.f_orig, foreground=DIM)
        self.text.tag_configure("lang", font=self.f_orig, foreground=DIM)
        for n, color in enumerate(SPEAKER_COLORS, 1):
            self.text.tag_configure(f"spk{n}", font=self.f_ui, foreground=color, spacing1=10)
        self.text.tag_configure("tr", font=self.f_tr, foreground=FG, spacing3=8)
        self.text.tag_configure("solo", font=self.f_tr, foreground=FG, spacing3=8)
        self.text.tag_configure("partial", font=self.f_tr, foreground=DIM)
        self.text.configure(state="disabled")

        self._fill_devices()
        threading.Thread(target=self._load, daemon=True).start()
        self._prepare_translator()
        root.after(50, self._drain)

    def _combo(self, parent, label, values, width, value=None):
        ttk.Label(parent, text=label).pack(side="left", padx=(14, 4))
        box = ttk.Combobox(parent, values=values, width=width, state="readonly")
        if value:
            box.set(value)
        box.pack(side="left")
        return box

    def _fill_devices(self) -> None:
        try:
            from .audio import list_devices
            self.devices, default, mic = list_devices()
        except Exception as e:  # no WASAPI (PyAudioWPatch is Windows-only) or PortAudio failed
            self.devices, default, mic = [], None, None
            self.events.put(("status", f"No audio devices: {e}", WARN))
        self.source.configure(values=[d.label for d in self.devices])
        chosen = next((d for d in self.devices if d.index == default), None)
        if chosen or self.devices:
            self.source.set((chosen or self.devices[0]).label)
        # Loopback carries everyone but you: the call app doesn't play your own voice back.
        self.mic.configure(values=[NO_MIC] + [d.label for d in self.devices if not d.loopback])
        self.mic.set(next((d.label for d in self.devices if d.index == mic), NO_MIC))

    def _load(self) -> None:
        def progress(done, total):
            if total:
                self.events.put(("status", f"Downloading model… {done * 100 // total}%", DIM))

        try:
            self.models = asr.Models(catalog.DEFAULT_FINAL, self.backend,
                                     lambda name, done, total: progress(done, total))
            self.events.put(("ready", self.models.backend))
        except Exception as e:
            self.events.put(("status", f"Model failed: {e}", WARN))

    def _prepare_translator(self) -> None:
        """Start the language model now: loading it takes seconds, downloading it minutes."""
        self.translator = "loading"
        self.tr_label.configure(text="Translator: loading…", foreground=DIM)
        threading.Thread(target=lambda: self.events.put(("translator", translate.prepare())),
                         daemon=True).start()

    # ---- start / stop -------------------------------------------------------

    def toggle(self) -> None:
        if self.session:
            self.button.configure(state="disabled", text="Stopping…")
            session, self.session = self.session, None
            threading.Thread(
                target=lambda: (session.stop(), self.events.put(("stopped", session.recorder.folder))),
                daemon=True,
            ).start()
            return
        device = next((d for d in self.devices if d.label == self.source.get()), None)
        if device is None:
            self._set_status("No audio device selected", WARN)
            return
        mic = next((d for d in self.devices if d.label == self.mic.get() and d != device), None)
        from .audio import DeviceCapture, Mixer

        def make_source(feed):
            if mic is None:
                return DeviceCapture(device, feed)
            return Mixer(lambda f: DeviceCapture(device, f), lambda f: DeviceCapture(mic, f), feed)

        target = TARGET_CHOICES[self.target.get()]
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        recorder = Recorder(self._recordings() / started.replace(" ", "_").replace(":", "-"), [
            f"Subtle session {started}",
            f"Meeting: {device.label} · My mic: {mic.label if mic else NO_MIC}",
            f"Speech: {self.speech.get()} · Translate to: {self.target.get()}",
            "audio.wav: 16 kHz mono, as the recognizer heard it; times are positions in it",
        ])
        try:
            self.session = LiveSession(
                self.models,
                make_source,
                SPEECH_CHOICES[self.speech.get()],
                target,
                lambda *event: self.events.put(event),
                recorder,
            )
            self.session.start()
        except Exception as e:
            self.session = None
            recorder.discard()
            self._set_status(f"Can't start audio: {e}", WARN)
            return
        for box in self.boxes:
            box.configure(state="disabled")
        self.button.configure(text="Stop")
        self._set_status(f"Listening · {self.models.backend}", DIM)
        self.translating = target is not None
        if self.translating and self.translator not in ("loading", "ready"):
            self._prepare_translator()  # retry: the server may be up by now

    def close(self) -> None:
        if self.session:
            self.session.stop()
        self.root.destroy()

    @staticmethod
    def _recordings():
        return catalog.data_dir() / "sessions"

    def open_recordings(self) -> None:
        folder = self._recordings()
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            self._set_status(str(folder), DIM)

    # ---- events from worker threads ----------------------------------------

    def _drain(self) -> None:
        changed = False
        while True:
            try:
                kind, *args = self.events.get_nowait()
            except queue.Empty:
                break
            changed |= self._handle(kind, args)
        if changed:
            self._render()
        self.root.after(50, self._drain)

    def _handle(self, kind: str, args: list) -> bool:
        if kind == "partial":
            self.partials[args[0]] = args[1]
        elif kind == "final":
            self.partials.pop(args[0], None)
        elif kind == "sentence":
            sid, text, lang = args
            self.lines.append({"id": sid, "text": text, "lang": lang, "spk": None,
                               "tr": "" if self.translating else None})
            del self.lines[:-KEEP]
        elif kind == "translation":
            sid, text, error = args
            if line := self._line(sid):
                line["tr"] = text
            if error:
                self._set_status(f"Translation failed: {error}", WARN)
        elif kind == "speaker":
            sid, number = args
            if line := self._line(sid):
                line["spk"] = number
        elif kind == "translator":
            problem = args[0]
            self.translator = problem or "ready"
            if not problem:
                self.tr_label.configure(text="Translator: ready", foreground=OK)
                return False
            self.tr_label.configure(text="Translator: offline", foreground=WARN)
            self._set_status(problem, WARN)
            if self.translating:  # this session goes on without translation
                self.translating = False
                if self.session and (tr := self.session.translator):
                    self.session.translator = None
                    tr.close()
                for ln in self.lines:
                    if ln["tr"] == "":
                        ln["tr"] = None
        elif kind == "error":
            self._set_status(args[0], WARN)
        elif kind == "status":
            self._set_status(*args)
        elif kind == "ready":
            self.button.configure(state="normal")
            self._set_status(f"Ready · {args[0]}", DIM)
        elif kind == "stopped":
            self.button.configure(state="normal", text="Start")
            for box in self.boxes:
                box.configure(state="readonly")
            self._set_status(f"Saved to {args[0]}", DIM)
            self.partials.clear()
        return kind in ("partial", "final", "sentence", "translation", "speaker", "translator", "stopped")

    def _line(self, sentence_id: int) -> dict | None:
        return next((ln for ln in self.lines if ln["id"] == sentence_id), None)

    def _set_status(self, text: str, color: str = DIM) -> None:
        self.status.configure(text=text, foreground=color)

    def _render(self) -> None:
        at_bottom = self.text.yview()[1] > 0.98
        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        speaker = None
        for ln in self.lines:
            if ln["spk"] and ln["spk"] != speaker:  # a new voice: name it, chat-style
                t.insert("end", f"Speaker {ln['spk']}\n", f"spk{ln['spk']}")
            speaker = ln["spk"]
            code = languages.base(ln["lang"])
            if ln["tr"] is None:      # already in the target language
                t.insert("end", ln["text"] + "\n", "solo")
                continue
            if code:
                t.insert("end", code.upper() + "  ", "lang")
            t.insert("end", ln["text"] + "\n", "orig")
            if ln["tr"]:
                t.insert("end", ln["tr"] + "\n", "tr")
        if self.partials:
            t.insert("end", " ".join(self.partials.values()), "partial")
        t.configure(state="disabled")
        if at_bottom:
            t.see("end")


def run_app(backend: str = "auto") -> int:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on scaled displays
    root = tk.Tk()
    App(root, backend)
    root.mainloop()
    return 0

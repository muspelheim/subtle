"""The models Subtle can use, where they live on disk, and downloading them.

Speech models are the GGUF builds Handy publishes (handy-computer on Hugging Face),
the language model is Google's own GGUF; all pinned to a revision and checked by
SHA-256. Grades are Handy's RU/EN ratings.
"""

from __future__ import annotations

import hashlib
import http.client
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

HF = "https://huggingface.co"


@dataclass(frozen=True)
class Spec:
    id: str
    name: str
    role: str          # "live" | "final" | "vad" | "diar" | "llm"
    repo: str
    revision: str
    file: str
    sha256: str
    size: int
    about: str = ""
    ru: str = ""       # Handy's grades; "" = language not covered
    en: str = ""
    speed: int = 0     # 1-4, Handy's speed bars on a GPU
    source: str = ""   # download URL when the file is not on Hugging Face

    @property
    def url(self) -> str:
        return self.source or f"{HF}/{self.repo}/resolve/{self.revision}/{self.file}"


CATALOG = [
    Spec("nemotron-3.5-asr-streaming-0.6b", "Nemotron Streaming 3.5", "live",
         "handy-computer/nemotron-3.5-asr-streaming-0.6b-gguf", "6d44e540bc31b0de1dbe174a3cea87f53a7f22fb",
         "nemotron-3.5-asr-streaming-0.6b-Q8_0.gguf",
         "b94545b313b3223fda7b2857a52681da813935c2127643d1e9ff0c23d988089c", 751094240,
         "Live preview while people speak", "C", "B", 4),
    Spec("parakeet-ultra", "Parakeet Ultra", "final",
         "handy-computer/parakeet-ultra-gguf", "39eeb55181f0d354fd934f06e92fd8d5037fed8e",
         "parakeet-ultra-Q8_0.gguf",
         "007a59761e9258779f189df396b50d12b83bb5b79e66df4b955c230d2f2a0a59", 740363168,
         "Best accuracy across 25 European languages, fast", "B+", "A-", 4),
    Spec("Qwen3-ASR-1.7B", "Qwen3-ASR 1.7B", "final",
         "handy-computer/Qwen3-ASR-1.7B-gguf", "92282af1610a2db19d66f2bef1e260f5deca782d",
         "Qwen3-ASR-1.7B-Q8_0.gguf",
         "9a0d81792dfea2d5f278b8a63deb3ea6e02139ce42c2301f32ea19c4f77526b7", 2185030624,
         "Most accurate across 30 languages; wants a GPU", "B+", "A", 2),
    Spec("parakeet-tdt-0.6b-v3", "Parakeet TDT 0.6B v3", "final",
         "handy-computer/parakeet-tdt-0.6b-v3-gguf", "85ac09ea12fc4b1112fa76810059364bc6adc9de",
         "parakeet-tdt-0.6b-v3-Q8_0.gguf",
         "5859f77944efcd8eafa23a6350731960b2b55b2203df51f319665c807d802cc7", 739508576,
         "Fast and accurate, great overall multilingual pick", "B", "A-", 4),
    Spec("whisper-large-v3-turbo", "Whisper Large v3 Turbo", "final",
         "handy-computer/whisper-large-v3-turbo-gguf", "5eaf945c7978e564bae5b28a5b1639dd93c2bfb1",
         "whisper-large-v3-turbo-Q8_0.gguf",
         "b2e30cc286bc9f3aba4db9099fc7403543497c05ce7100d0d83091ddfd25a183", 886381760,
         "100 languages; slow without a GPU", "B+", "A-", 1),
    Spec("canary-1b-v2", "Canary 1B v2", "final",
         "handy-computer/canary-1b-v2-gguf", "58d13c2c0102229aad45f7e19a77ddc42b41dd9a",
         "canary-1b-v2-Q8_0.gguf",
         "224f83d1bc487b3303b495a7d6874912fdece93de19d1a04b550829c30a5d289", 1144290016,
         "Accurate small model for European languages", "B", "A-", 3),
    Spec("gigaam-v3-e2e-rnnt", "GigaAM v3", "final",
         "handy-computer/gigaam-v3-e2e-rnnt-gguf", "f719d70812344f4d0fb8c11c0887b190501a7465",
         "gigaam-v3-e2e-rnnt-Q8_0.gguf",
         "78d63b47723b7f8d78c6113a6ef983b5a86e2a86f6c273e1f5cb6967b1c4467a", 273724832,
         "Russian only", "B+", "", 4),
    Spec("silero-vad-v6.2", "Silero VAD", "vad",
         "handy-computer/silero-vad-v6.2-gguf", "97bbd75179f535e4708bccdf61e9278b8b60dfc7",
         "silero-vad-v6.2-F32.gguf",
         "0d871a800c420fdd5d1b17a3aea4296d1c39608f0ff4a9295eb76457eb1c88e6", 1241056),
    Spec("diar_streaming_sortformer_4spk-v2.1", "Streaming Sortformer", "diar",
         "handy-computer/diar_streaming_sortformer_4spk-v2.1-gguf", "ae4afbb5c3d33b71cf2dbf600022b655ee706dd0",
         "diar_streaming_sortformer_4spk-v2.1-Q8_0.gguf",
         "a5dacdc650790266c7a362e54e6bf51952015487edaa606c4e11632bc32442a9", 139310336),
    # Google's quantization-aware 4-bit build (Apache 2.0), run by llama.cpp (llm.py).
    Spec("gemma-4-E4B-it", "Gemma 4 E4B", "llm",
         "google/gemma-4-E4B-it-qat-q4_0-gguf", "4b4a2c1d584be7264f87aac328a1bc739ce81b6c",
         "gemma-4-E4B_q4_0-it.gguf",
         "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee", 5154941280,
         "Translates meetings, files and dictation; keeps product names"),
]
BY_ID = {s.id: s for s in CATALOG}
LIVE = "nemotron-3.5-asr-streaming-0.6b"
VAD = "silero-vad-v6.2"
DIAR = "diar_streaming_sortformer_4spk-v2.1"
DEFAULT_FINAL = "parakeet-ultra"
LLM = "gemma-4-E4B-it"


APP_ID = "io.github.muspelheim.subtle"  # the app's identifier (app/tauri.conf.json)


def data_dir() -> Path:
    """Models, settings and saved sessions, in a folder named by the app's identifier
    (the installer puts the app itself in %LOCALAPPDATA%\\Subtle, and its uninstaller
    offers to delete this one): %LOCALAPPDATA%\\<id> on Windows,
    ~/Library/Application Support/<id> on macOS, $XDG_DATA_HOME/<id> on Linux."""
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / APP_ID
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_ID
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_ID


# What Subtle kept in its first folder (%LOCALAPPDATA%\\subtle, ~/.cache/subtle). Named
# one by one: that folder is now also where Windows installs the app, and run.cmd's
# venv stays there.
EARLIER = ("models", "llama.cpp", "sessions", "dictations", "settings.json", "subtle.db",
           "subtle.db-wal", "subtle.db-shm", "subtle.log", "llama-server.log")


def migrate_data() -> None:
    """Move an earlier Subtle's data (run.cmd's, Windows only) into data_dir(), once
    (renames: instant on one disk). Everything goes into a folder next to it, renamed
    to data_dir() at the end, so data_dir() never holds half of it: if something is in
    use (that Subtle still runs), what moved goes back, and what could not go back
    moves on at the next start."""
    if sys.platform != "win32":
        return
    old = Path(os.environ["LOCALAPPDATA"]) / "subtle"
    new = data_dir()
    if new.exists():
        return
    moving = new.with_name(new.name + ".moving")
    found = [old / name for name in EARLIER if (old / name).exists()] if old.is_dir() else []
    if not found and not moving.exists():
        return
    moving.mkdir(parents=True, exist_ok=True)
    moved = []
    try:
        for entry in found:
            if (moving / entry.name).exists():  # the earlier Subtle made it again: never overwrite either
                raise FileExistsError(f"both {entry} and {moving / entry.name} exist; keep one")
            os.replace(entry, moving / entry.name)
            moved.append(entry)
        os.replace(moving, new)
    except OSError as e:
        try:
            for entry in reversed(moved):
                os.replace(moving / entry.name, entry)
                moved.remove(entry)
            moving.rmdir()
        except OSError:
            pass
        raise RuntimeError(f"Subtle's data could not move from {old} to {new} ({e}). Quit the Subtle "
                           "that is running, close what has its files open, and start again") from e


def path(spec: Spec) -> Path:
    return data_dir() / "models" / spec.file


def downloaded(spec: Spec) -> bool:
    return path(spec).exists()


def part(spec: Spec) -> Path:
    """Where `spec` downloads to, named by its SHA-256: a piece of another version
    of the same file is never continued."""
    target = path(spec)
    return target.with_name(f"{target.stem}.{spec.sha256[:16]}.part")


_downloading = defaultdict(threading.Lock)  # one download per model at a time


def ensure(spec: Spec, progress=lambda done, total: None) -> Path:
    """The model's file, downloaded (and checked) first if missing."""
    target = path(spec)
    with _downloading[spec.id]:
        if not target.exists():
            _download(spec, target, progress)
    return target


ATTEMPTS = 6      # a dropped connection is resumed this many times before giving up...
RETRY_S = 2.0     # ...after a pause that doubles each time (2, 4, ... 32 s)


def _download(spec: Spec, target: Path, progress) -> None:
    """Into its part(), then checked and renamed. What a dropped connection (or an
    earlier run) left there is kept: the download goes on from there."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = part(spec)
    for other in target.parent.glob(f"{target.stem}.*part"):  # a piece of another version: it never finishes
        if other != partial:
            other.unlink(missing_ok=True)
    for attempt in range(ATTEMPTS):
        try:
            digest = _resume(spec, partial, progress)
            break
        except (OSError, http.client.HTTPException) as e:  # URLError, a timeout, a cut-off read
            if isinstance(e, urllib.error.HTTPError) and 400 <= e.code < 500 and e.code not in (408, 429):
                raise RuntimeError(f"{spec.file}: the server refuses it ({e})") from e  # gone: no retry brings it back
            if attempt == ATTEMPTS - 1:
                raise RuntimeError(f"{spec.file}: the download keeps failing ({e}); "
                                   "it goes on from where it stopped next time") from e
            time.sleep(RETRY_S * 2 ** attempt)
    if digest.hexdigest() != spec.sha256:
        partial.unlink()
        raise RuntimeError(f"{spec.file}: download is corrupt (SHA-256 mismatch)")
    partial.replace(target)


def _resume(spec: Spec, partial: Path, progress):
    """Bring `partial` to the whole file, asking only for what it lacks; its SHA-256 so far."""
    digest = hashlib.sha256()
    have = partial.stat().st_size if partial.exists() else 0
    if have > spec.size:  # not a piece of this file
        partial.unlink()
        have = 0
    if have:
        with open(partial, "rb") as f:
            while chunk := f.read(1 << 20):
                digest.update(chunk)
    if have == spec.size:  # whole already: an earlier run stopped before checking it
        return digest
    headers = {"Range": f"bytes={have}-"} if have else {}
    with urllib.request.urlopen(urllib.request.Request(spec.url, headers=headers), timeout=30) as r:
        if have and r.status != 206:  # the server sends the whole file instead
            have, digest = 0, hashlib.sha256()
        length = int(r.headers.get("Content-Length", 0))
        total = have + length if length else spec.size
        done = have
        progress(done, total)
        with open(partial, "ab" if have else "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(done, total)
    if done != spec.size:
        raise ConnectionError(f"the connection closed at {done} of {spec.size} bytes")
    return digest


def delete(spec: Spec) -> None:
    path(spec).unlink(missing_ok=True)

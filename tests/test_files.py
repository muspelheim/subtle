"""Reading a file's audio through the ffmpeg program (files.decode): against a stand-in
that answers as ffmpeg does, and against a real ffmpeg when one is on the PATH."""

import shutil
import sys
import wave

import numpy as np
import pytest

from subtle import files
from subtle.asr import SAMPLE_RATE

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a shell script")


def stand_in(tmp_path, monkeypatch, script: str):
    exe = tmp_path / "ffmpeg"
    exe.write_text("#!/bin/sh\n" + script)
    exe.chmod(0o755)
    monkeypatch.setattr(files, "ffmpeg", lambda: str(exe))


@posix_only
def test_samples_and_progress_come_from_ffmpeg(tmp_path, monkeypatch):
    # 2 s of 16 kHz float32 (written by Python: the stand-in has nothing else to make it with)
    pcm = np.linspace(-1, 1, 2 * SAMPLE_RATE, dtype=np.float32)
    (tmp_path / "pcm").write_bytes(pcm.tobytes())
    stand_in(tmp_path, monkeypatch, f"""
echo "  Duration: 00:00:02.00, start: 0.000000, bitrate: 128 kb/s" >&2
cat "{tmp_path / 'pcm'}"
""")
    seen = []
    out = files.decode("call.m4a", seen.append)
    assert np.array_equal(out, pcm)
    assert seen and seen[-1] == 1.0 and seen == sorted(seen)


@posix_only
def test_a_file_without_audio_says_so(tmp_path, monkeypatch):
    stand_in(tmp_path, monkeypatch, """
echo "Stream map '0:a:0' matches no streams." >&2
echo "To ignore this, add a trailing '?' to the map." >&2
exit 1
""")
    with pytest.raises(RuntimeError, match="This file has no audio"):
        files.decode("screen.mp4")


@posix_only
def test_any_other_failure_gives_ffmpegs_last_words(tmp_path, monkeypatch):
    stand_in(tmp_path, monkeypatch, """
echo "broken.mp3: Invalid data found when processing input" >&2
exit 1
""")
    with pytest.raises(RuntimeError, match="Could not read the file: broken.mp3: Invalid data"):
        files.decode("broken.mp3")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg on the PATH")
def test_a_real_file_is_read_at_16_khz_mono(tmp_path):
    # 1.5 s of a 440 Hz tone, 44.1 kHz stereo
    rate, t = 44100, np.arange(int(1.5 * 44100)) / 44100
    tone = (np.sin(2 * np.pi * 440 * t) * 0.5 * 32767).astype(np.int16)
    with wave.open(str(tmp_path / "tone.wav"), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.repeat(tone, 2).tobytes())
    out = files.decode(str(tmp_path / "tone.wav"))
    assert abs(len(out) - int(1.5 * SAMPLE_RATE)) < SAMPLE_RATE // 100
    assert np.abs(np.fft.rfft(out[:SAMPLE_RATE])).argmax() == 440  # 1 s at 16 kHz: a bin is 1 Hz

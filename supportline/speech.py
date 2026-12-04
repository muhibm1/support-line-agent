"""Local speech round trip for the test rig: caller words -> Kokoro voice -> phone line -> whisper.

Used only to give scored test calls the kind of mistakes real speech
recognition makes (misheard digits, dropped words). Live calls use ElevenLabs
instead. Models live in $SUPPORTLINE_MODELS (default ~/models): Kokoro
kokoro-v1.0.onnx and voices-v1.0.bin, and a faster-whisper model fetched on
first use.
"""

from __future__ import annotations

import os
import zlib
from functools import lru_cache
from pathlib import Path

import numpy as np

MODELS = Path(os.environ.get("SUPPORTLINE_MODELS", "/home/user/models"))
WHISPER = os.environ.get("SUPPORTLINE_WHISPER", "small.en")
# A mix of caller voices so recognition is not tuned to one speaker.
VOICES = ["af_heart", "am_michael", "bf_emma", "am_adam", "af_nicole", "bm_george", "af_sarah", "am_eric"]


@lru_cache(maxsize=1)
def _tts():
    from kokoro_onnx import Kokoro
    return Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))


@lru_cache(maxsize=1)
def _stt():
    from faster_whisper import WhisperModel
    return WhisperModel(WHISPER, device="cpu", compute_type="int8", download_root=str(MODELS / "whisper"))


def phone_line(audio: np.ndarray, rate: int, seed: int) -> np.ndarray:
    """Make clean speech sound like a phone call: 8 kHz, narrow band, a little noise."""
    rng = np.random.default_rng(seed)
    step = max(1, rate // 8000)
    narrow = audio[::step]
    # crude band limit: remove the very low end with a first difference blend
    narrow = narrow - 0.95 * np.concatenate([[0.0], narrow[:-1]]) * 0.3
    noise = rng.normal(0, 0.004, size=narrow.shape)
    out = np.clip(narrow + noise, -1, 1).astype(np.float32)
    return np.repeat(out, step)[: len(audio)]  # back to the model's rate for whisper's resampler


def round_trip(words: str, key: str) -> str:
    """What the agent hears when a caller says `words`. Deterministic for a given key."""
    if not words.strip():
        return ""
    seed = zlib.crc32(key.encode())
    voice = VOICES[seed % len(VOICES)]
    samples, rate = _tts().create(words, voice=voice, speed=1.0 + (seed % 5 - 2) * 0.05, lang="en-us")
    audio = phone_line(np.asarray(samples, dtype=np.float32), rate, seed)
    if rate != 16000:
        idx = np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / rate))
        audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    segments, _ = _stt().transcribe(audio, language="en", beam_size=1, vad_filter=False,
                                    condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments).strip()


# ------------------------------------------------------------------ shared server
# Loading both models takes about ten seconds, and every caller reply is its own
# process, so one long-lived server keeps them loaded for all calls.

SOCKET = os.environ.get("SUPPORTLINE_SPEECH_SOCKET", "/tmp/supportline-speech.sock")


def serve() -> None:
    import json
    import socketserver
    import threading

    lock = threading.Lock()  # the models are not thread safe; calls are short

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            req = json.loads(self.rfile.readline())
            try:
                with lock:
                    heard = round_trip(req["words"], req["key"])
                self.wfile.write((json.dumps({"heard": heard}) + "\n").encode())
            except Exception as e:  # report, keep serving
                self.wfile.write((json.dumps({"error": repr(e)}) + "\n").encode())

    if os.path.exists(SOCKET):
        os.unlink(SOCKET)
    _tts(), _stt()
    with socketserver.ThreadingUnixStreamServer(SOCKET, Handler) as srv:
        print("speech server ready", flush=True)
        srv.serve_forever()


def remote_round_trip(words: str, key: str) -> str:
    """Ask the shared server; fall back to loading the models here if it is not running."""
    import json
    import socket
    if os.path.exists(SOCKET):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(120)
                s.connect(SOCKET)
                s.sendall((json.dumps({"words": words, "key": key}) + "\n").encode())
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
            res = json.loads(buf)
            if "heard" in res:
                return res["heard"]
        except OSError:
            pass
    return round_trip(words, key)


if __name__ == "__main__":
    serve()

"""What the agent hears.

"text" passes the caller's words through unchanged. "speech" sends them through
a local voice (Kokoro) and a narrow-band phone line into local speech
recognition (faster-whisper), so the agent hears the same kinds of mistakes a
real phone line makes. The result is cached per call and turn, so a rerun of
scoring never changes what was heard.
"""

import json
from pathlib import Path


def hear(words: str, mode: str, call_dir: Path, turn: int) -> str:
    if mode == "text":
        return words
    if mode == "speech":
        cache = call_dir / f"heard_{turn:03d}.json"
        if cache.exists():
            return json.loads(cache.read_text())["heard"]
        from .speech import remote_round_trip
        heard = remote_round_trip(words, f"{call_dir.parent.name}/{call_dir.name}/{turn}")
        cache.write_text(json.dumps({"said": words, "heard": heard}))
        return heard
    raise ValueError(f"unknown asr mode {mode}")

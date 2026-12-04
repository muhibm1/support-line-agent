"""What the agent hears. "text" passes words through unchanged; the speech
round trip (local text to speech, then local speech to text) is added in step 3."""

from pathlib import Path


def hear(words: str, mode: str, call_dir: Path, turn: int) -> str:
    if mode == "text":
        return words
    raise ValueError(f"unknown asr mode {mode}")

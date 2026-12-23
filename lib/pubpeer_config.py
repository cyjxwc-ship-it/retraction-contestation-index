"""Resolve the operator's own PubPeer credential outside the repository."""
import os
from pathlib import Path


def pubpeer_key():
    override = os.getenv("PUBPEER_DEVKEY", "").strip()
    if override:
        return override
    try:
        return (Path.home() / ".rci" / "pubpeer_key.txt").read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError, RuntimeError):
        return ""

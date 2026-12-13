"""Identify the supported USA disc."""

import hashlib
import re

DISC_SHA256 = "25221d7f8fdb2c4490af12d9e82f0e58bdd6acb43387f9082b3c5e79dfe090c0"


def track(cue):
    """Accept one raw, zero-offset Mode 2 track next to the CUE."""
    match = re.fullmatch(
        r'\s*FILE\s+"([^"\\/:]+\.bin)"\s+BINARY\s+TRACK\s+01\s+MODE2/2352'
        r'\s+INDEX\s+01\s+00:00:00\s*',
        cue.read_text(encoding="utf-8-sig"), re.I,
    )
    if not match:
        raise ValueError("Expected a single MODE2/2352 track with a sibling BIN")
    return cue.with_name(match[1])


def inspect(cue):
    with track(cue).open("rb") as source:
        digest = hashlib.sha256()
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    if digest.hexdigest() != DISC_SHA256:
        raise ValueError(f"Unsupported BIN SHA-256 {digest.hexdigest()}. Expected {DISC_SHA256}")

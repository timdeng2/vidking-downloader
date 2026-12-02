from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

# quieter than this (dBFS) across the whole track counts as no sound: true digital silence
# reads as -91 dB, while even quiet dialogue peaks well above -40 dB
SILENCE_THRESHOLD_DB = -60.0
MAX_VOLUME_RE = re.compile(r"max_volume:\s*(-?[\d.]+|-inf)\s*dB")


def _probe_streams(path: Path) -> list[dict]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return []
    return json.loads(result.stdout).get("streams", [])


# (1) true if the file has an audio track that isn't silent. Decodes only the audio
# (-vn), so it's a few seconds even for a long 4K file.
def has_sound(path: Path) -> bool:
    path = Path(path)
    if not path.exists() or not any(s.get("codec_type") == "audio" for s in _probe_streams(path)):
        return False
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:a:0", "-vn",
         "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    match = MAX_VOLUME_RE.search(result.stderr)
    if not match or match.group(1) == "-inf":
        return False
    return float(match.group(1)) > SILENCE_THRESHOLD_DB


# (2) true if the file has at least one subtitle/caption track
def has_captions(path: Path) -> bool:
    path = Path(path)
    return path.exists() and any(s.get("codec_type") == "subtitle" for s in _probe_streams(path))


# (3) duration in seconds, or None if the file is missing or unreadable
def duration_seconds(path: Path) -> float | None:
    path = Path(path)
    if not path.exists():
        return None
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


# (4) size in bytes, or None if the file is missing
def size_bytes(path: Path) -> int | None:
    path = Path(path)
    return path.stat().st_size if path.exists() else None


@dataclass(frozen=True)
class MediaStats:
    has_sound: bool
    has_captions: bool
    duration: float | None  # seconds
    size: int | None  # bytes

    def __str__(self) -> str:
        return (
            f"sound={self.has_sound}  captions={self.has_captions}  "
            f"duration={format_duration(self.duration)}  size={format_size(self.size)}"
        )


def check_media(path: Path) -> MediaStats:
    return MediaStats(
        has_sound=has_sound(path),
        has_captions=has_captions(path),
        duration=duration_seconds(path),
        size=size_bytes(path),
    )


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    total = round(seconds)
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def format_size(size: int | None) -> str:
    if size is None:
        return "n/a"
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{size} B"
        value /= 1024
    return f"{size} B"


# the per-media report printed at the end of a run: status line, then the stats right below
def report(name: str, success: bool, path: Path) -> str:
    return f"[{'SUCCESS' if success else 'FAIL'}] {name}\n    {check_media(path)}"

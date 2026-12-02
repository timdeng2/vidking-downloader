from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

STREAM_INF_RE = re.compile(r"#EXT-X-STREAM-INF")
BANDWIDTH_RE = re.compile(r"BANDWIDTH=(\d+)")
RESOLUTION_RE = re.compile(r"RESOLUTION=(\S+?)(?:,|$)")
MEDIA_RE = re.compile(r"#EXT-X-MEDIA:")
ATTR_RE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def _attrs(line: str) -> dict[str, str]:
    return {key: value.strip('"') for key, value in ATTR_RE.findall(line.partition(":")[2])}


@dataclass(frozen=True)
class Variant:
    url: str
    bandwidth: int
    resolution: str | None
    # separate (demuxed) audio rendition's playlist, when the variant's own segments
    # are video-only; None when audio is muxed into the variant's segments
    audio_url: str | None = None


# a master m3u8 lists quality variants that each point at their own index playlist
# (the one with the actual segment list), rather than listing segments directly
class MasterPlaylist:
    def __init__(self, raw_text: str, base_url: str):
        self.variants = self._parse(raw_text, base_url)

    @staticmethod
    def _parse(raw_text: str, base_url: str) -> list[Variant]:
        parsed = []  # (variant without audio, AUDIO group id)
        pending_attrs = None
        audio_groups: dict[str, str] = {}  # GROUP-ID -> rendition url (DEFAULT=YES wins)
        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            if MEDIA_RE.match(line):
                attrs = _attrs(line)
                if attrs.get("TYPE") == "AUDIO" and attrs.get("URI"):
                    group = attrs.get("GROUP-ID", "")
                    if group not in audio_groups or attrs.get("DEFAULT") == "YES":
                        audio_groups[group] = urljoin(base_url, attrs["URI"])
                continue
            if STREAM_INF_RE.match(line):
                pending_attrs = line
                continue
            if line.startswith("#"):
                continue
            if pending_attrs is None:
                continue
            bandwidth_match = BANDWIDTH_RE.search(pending_attrs)
            resolution_match = RESOLUTION_RE.search(pending_attrs)
            parsed.append((Variant(
                url=urljoin(base_url, line),
                bandwidth=int(bandwidth_match.group(1)) if bandwidth_match else 0,
                resolution=resolution_match.group(1) if resolution_match else None,
            ), _attrs(pending_attrs).get("AUDIO")))
            pending_attrs = None
        # AUDIO= names a group id; resolve it now that every #EXT-X-MEDIA has been seen
        return [
            Variant(v.url, v.bandwidth, v.resolution, audio_groups.get(group)) if group else v
            for v, group in parsed
        ]

    # highest-bandwidth variant, which is also the highest resolution in practice
    def best(self) -> Variant:
        return max(self.variants, key=lambda v: v.bandwidth)

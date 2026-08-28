from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

# matches the URI attribute on tag lines that reference a fetchable resource,
# e.g. #EXT-X-MAP:URI="init.mp4" or #EXT-X-KEY:METHOD=AES-128,URI="key.bin"
URI_ATTR_RE = re.compile(r'URI="([^"]*)"')


@dataclass(frozen=True)
class Segment:
    url: str
    filename: str


# an m3u8 playlist of video segments
class Playlist:
    def __init__(self, raw_text: str, base_url: str):
        self.raw_text = raw_text
        self.base_url = base_url
        self.segments = self._parse(raw_text, base_url)

    @staticmethod
    def _parse(raw_text: str, base_url: str) -> list[Segment]:
        segments = []
        seen_filenames = set()

        def add(uri: str) -> None:
            url = urljoin(base_url, uri)
            filename = Path(url.split("?", 1)[0]).name
            if filename in seen_filenames:
                return
            seen_filenames.add(filename)
            segments.append(Segment(url=url, filename=filename))

        for line in raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                match = URI_ATTR_RE.search(line)
                if match:
                    add(match.group(1))
                continue
            add(line)
        return segments

    @classmethod
    def load(cls, path: Path, base_url: str) -> "Playlist":
        return cls(path.read_text(encoding="utf-8"), base_url)

    def save(self, path: Path) -> None:
        path.write_text(self.raw_text, encoding="utf-8")

    # write a copy of this playlist pointing at local segment filenames
    def write_local(self, segments_dir: Path, path: Path) -> Path:
        def local_filename(uri: str) -> str:
            url = urljoin(self.base_url, uri)
            filename = Path(url.split("?", 1)[0]).name
            local_file = segments_dir / filename
            if not local_file.exists():
                raise FileNotFoundError(f"Missing segment: {local_file}")
            if local_file.stat().st_size == 0:
                raise ValueError(f"Empty segment: {local_file}")
            return filename

        lines = []
        for line in self.raw_text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#"):
                match = URI_ATTR_RE.search(line)
                if match:
                    filename = local_filename(match.group(1))
                    line = f'{line[:match.start()]}URI="{filename}"{line[match.end():]}'
                lines.append(line)
                continue

            lines.append(local_filename(line))

        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

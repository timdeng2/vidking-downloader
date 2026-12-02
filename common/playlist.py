from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin

# matches the URI attribute on tag lines that reference a fetchable resource,
# e.g. #EXT-X-MAP:URI="init.mp4" or #EXT-X-KEY:METHOD=AES-128,URI="key.bin"
URI_ATTR_RE = re.compile(r'URI="([^"]*)"')

# most filesystems cap a single path component at 255 bytes; stay well under that
MAX_FILENAME_BYTES = 200

# query params that authorize a request rather than identify the resource, and change on
# every scrape (e.g. vidsrc's ?token=<jwt>). Left out when naming local files, so a re-run
# with a fresh token still finds the segments it already downloaded.
AUTH_QUERY_PARAMS = {"token"}


# some CDNs put a long opaque token as the final path component instead of a short
# name, which blows past the filesystem's filename length limit. Fall back to a
# short, deterministic hash of the full url (so the same url always maps to the
# same local file) whenever the url's own name isn't safely usable as one.
#
# a query string is also disqualifying, even when short: some proxies (vidnest's
# ts-proxy among them) put every segment behind the *same* static path and encode
# the actual distinguishing segment in the query (?url=...), so naming by path
# alone silently collapses every segment in the playlist onto one local file.
def _local_filename(url: str) -> str:
    path_only, _, query = url.partition("?")
    query = urlencode([(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k not in AUTH_QUERY_PARAMS])
    raw_name = Path(path_only).name
    if raw_name and not query and len(raw_name.encode()) <= MAX_FILENAME_BYTES:
        return raw_name

    suffix = Path(raw_name).suffix
    identity = f"{path_only}?{query}" if query else path_only
    digest = hashlib.sha1(identity.encode()).hexdigest()
    return f"{digest}{suffix}" if len(suffix) <= 10 else digest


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
            filename = _local_filename(url)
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
            filename = _local_filename(url)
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

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import requests

REQUEST_TIMEOUT = 30
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/148.0.0.0 Safari/537.36"
)
SUBTITLE_FORMATS = ("srt", "vtt", "ass", "ssa")

# mp4's language tag is ISO 639-2 (3 letters); caption apis hand out ISO 639-1 (2 letters)
ISO_639_2 = {
    "ar": "ara", "cs": "ces", "da": "dan", "de": "deu", "el": "ell", "en": "eng", "es": "spa",
    "fa": "fas", "fi": "fin", "fr": "fra", "he": "heb", "hi": "hin", "hr": "hrv", "hu": "hun",
    "id": "ind", "it": "ita", "ja": "jpn", "ko": "kor", "ms": "msa", "nl": "nld", "no": "nor",
    "pl": "pol", "pt": "por", "ro": "ron", "ru": "rus", "sk": "slk", "sr": "srp", "sv": "swe",
    "th": "tha", "tr": "tur", "uk": "ukr", "vi": "vie", "zh": "zho",
}


# what's being downloaded, independent of which site it's scraped from: caption apis are
# keyed on the tmdb/imdb id + episode, not on the embed page url
@dataclass(frozen=True)
class MediaRef:
    kind: str  # "tv" or "movie"
    id: str
    season: str | None = None
    episode: str | None = None


@dataclass(frozen=True)
class Caption:
    language: str  # ISO 639-1, lowercase
    url: str
    label: str = ""
    format: str = "srt"
    score: float = 0.0  # provider-specific ranking (e.g. votes); higher is better
    headers: tuple[tuple[str, str], ...] = ()


# a caption file downloaded to disk, ready to mux
@dataclass(frozen=True)
class CaptionFile:
    path: Path
    language: str
    label: str = ""


# a source of captions for a MediaRef. Each site gets its own subclass, since every site
# gets its captions from somewhere different (its own api, a third-party subtitle api, ...).
# list() returns every caption it knows of, in any language; picking one is done by
# fetch_caption so that ranking and fallback across providers stays in one place.
class CaptionProvider:
    name: str = "captions"

    def list(self, media: MediaRef) -> list[Caption]:
        raise NotImplementedError

    @staticmethod
    def get(url: str, **kwargs) -> requests.Response:
        headers = {"user-agent": USER_AGENT, **kwargs.pop("headers", {})}
        response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT, **kwargs)
        response.raise_for_status()
        return response


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _looks_like_subtitles(text: str) -> bool:
    head = text.lstrip()[:2000]
    return "-->" in head or head.startswith("[Script Info]")


# try each provider in order; the first one with a caption in `language` that actually
# downloads wins. The file is written into work_dir (the episode's segments dir), to be
# muxed into the mp4 rather than kept alongside it. Never raises: captions are a bonus,
# so any failure just means the episode is muxed without them.
def fetch_caption(
    media: MediaRef,
    providers: tuple[CaptionProvider, ...],
    language: str,
    work_dir: Path,
    name: str,
) -> CaptionFile | None:
    language = language.lower()
    if not providers:
        print(f"[!] {name}: no caption providers for this source")
        return None

    for provider in providers:
        try:
            captions = provider.list(media)
        except Exception as e:
            print(f"[!] {name}: {provider.name} caption lookup failed: {e}")
            continue

        matches = sorted(
            (c for c in captions if c.language == language),
            key=lambda c: c.score, reverse=True,  # stable: ties keep the provider's order
        )
        if not matches:
            print(f"[!] {name}: {provider.name} has no '{language}' captions ({len(captions)} in other languages)")
            continue

        for caption in matches:
            try:
                response = CaptionProvider.get(caption.url, headers=dict(caption.headers))
            except Exception as e:
                print(f"[!] {name}: failed to download caption {caption.label or caption.url}: {e}")
                continue
            text = _decode(response.content)
            if not _looks_like_subtitles(text):
                print(f"[!] {name}: caption {caption.label or caption.url} isn't a subtitle file, skipping")
                continue

            fmt = caption.format if caption.format in SUBTITLE_FORMATS else "srt"
            path = work_dir / f"captions.{language}.{fmt}"
            path.write_text(text, encoding="utf-8")
            print(f"[+] {name}: captions ({language}) from {provider.name}: {caption.label or caption.url}")
            return CaptionFile(path=path, language=language, label=caption.label)

    print(f"[!] {name}: no '{language}' captions found; continuing without")
    return None

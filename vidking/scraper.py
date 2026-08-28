from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from .playlist import Playlist

PLAYLIST_EXTENSION = ".m3u8"
SEGMENT_WAIT_TIMEOUT_MS = 30000
SETTLE_TIMEOUT_MS = 2000


@dataclass
class ScrapeResult:
    playlist_text: str
    playlist_url: str
    headers: dict


class VidkingScraper:
    def __init__(self, headless: bool = True):
        self._headless = headless
        self._playwright = None
        self._browser = None
        self._context = None

    def __enter__(self) -> "VidkingScraper":
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(headless=self._headless)
        self._context = self._browser.new_context()
        return self

    def __exit__(self, *_exc_info) -> None:
        self._browser.close()
        self._playwright.stop()

    @property
    def request_context(self):
        return self._context.request

    def fetch_playlist(self, video_url: str) -> ScrapeResult:
        page = self._context.new_page()
        print(f"[+] Scraping playlist from {video_url} ...")

        playlist_text = None
        playlist_url = None
        request_headers = {}  # request url -> headers, for every request seen

        def handle_response(response):
            nonlocal playlist_text, playlist_url
            if urlsplit(response.url).path.endswith(PLAYLIST_EXTENSION):
                playlist_text = response.body().decode("utf-8")
                playlist_url = response.url
                print(f"[+] Captured playlist from {playlist_url}")

        def handle_request(request):
            request_headers[request.url] = request.headers

        page.on("response", handle_response)
        page.on("request", handle_request)

        page.goto(video_url, wait_until="domcontentloaded")

        deadline = time.monotonic() + SEGMENT_WAIT_TIMEOUT_MS / 1000
        while playlist_text is None and time.monotonic() < deadline:
            page.wait_for_timeout(100)

        segments = Playlist(playlist_text, playlist_url).segments if playlist_text else []
        if segments:
            try:
                page.wait_for_function(
                    """
                    (marker) => window.performance.getEntriesByType('resource')
                        .some(x => x.name.includes(marker))
                    """,
                    arg=segments[0].filename,
                    timeout=max(0, int((deadline - time.monotonic()) * 1000)),
                )
            except PlaywrightTimeoutError:
                pass

        page.wait_for_timeout(SETTLE_TIMEOUT_MS)
        page.close()

        if playlist_text is None:
            raise RuntimeError("No .m3u8 playlist was captured.")

        headers = None
        for segment in segments:
            if segment.url in request_headers:
                headers = request_headers[segment.url]
                break
            matches = (h for url, h in request_headers.items() if segment.filename in url)
            headers = next(matches, None)
            if headers is not None:
                break

        if headers is None:
            raise RuntimeError("No segment request was captured.")

        headers = dict(headers)
        headers.pop("content-length", None)
        headers.pop("host", None)

        return ScrapeResult(playlist_text=playlist_text, playlist_url=playlist_url, headers=headers)

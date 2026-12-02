from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import requests
from playwright.async_api import async_playwright

from common.master_playlist import MasterPlaylist

PLAYLIST_MAGIC = "#EXTM3U"
MASTER_PLAYLIST_TAG = "#EXT-X-STREAM-INF"
SNIFF_RESOURCE_TYPES = ("xhr", "fetch")
PLAYLIST_WAIT_TIMEOUT_MS = 30000
MAX_SCRAPE_ATTEMPTS = 3
SCRAPE_RETRY_DELAY = 2.0


@dataclass
class ScrapeResult:
    playlist_text: str
    playlist_url: str
    headers: dict
    # set when the stream's audio is a separate rendition (the video playlist is silent)
    audio_playlist_text: str | None = None
    audio_playlist_url: str | None = None


class CinejoyScraper:
    def __init__(self, headless: bool = True):
        self._headless = headless
        self._playwright = None
        self._browser = None
        self._context = None

    async def __aenter__(self) -> "CinejoyScraper":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self._headless)
        self._context = await self._browser.new_context()
        return self

    async def __aexit__(self, *_exc_info) -> None:
        await self._browser.close()
        await self._playwright.stop()

    # scrape a playlist + headers for each video url concurrently, bounded by max_concurrent.
    # each url gets its own fresh page + master playlist on every attempt (up to
    # MAX_SCRAPE_ATTEMPTS); a url that still fails after that is logged and returned as
    # None rather than aborting the others.
    async def fetch_playlists(self, video_urls: list[str], max_concurrent: int) -> list[ScrapeResult | None]:
        semaphore = asyncio.Semaphore(max_concurrent)

        async def bounded_fetch(video_url: str) -> ScrapeResult | None:
            async with semaphore:
                for attempt in range(1, MAX_SCRAPE_ATTEMPTS + 1):
                    try:
                        return await self._fetch_one(video_url)
                    except Exception as e:
                        if attempt < MAX_SCRAPE_ATTEMPTS:
                            print(f"[!] Failed to scrape {video_url} (attempt {attempt}/{MAX_SCRAPE_ATTEMPTS}): {e}; retrying...")
                            await asyncio.sleep(SCRAPE_RETRY_DELAY)
                        else:
                            print(f"[!] Failed to scrape {video_url}: {e}")
                return None

        return await asyncio.gather(*(bounded_fetch(url) for url in video_urls))

    async def _fetch_one(self, video_url: str) -> ScrapeResult:
        page = await self._context.new_page()
        print(f"[+] Scraping playlist from {video_url} ...")

        playlist_text = None
        playlist_url = None
        playlist_captured = asyncio.Event()
        request_headers = {}  # request url -> headers, for every request seen
        pending_header_tasks = []

        # cinejoy plays straight on the page (no iframe or play button), but its CDN serves
        # playlists with a fake image content-type (image/jpeg) and arbitrary extensions
        # (the index playlist is playlist.jpg), so neither can be matched on. Sniff xhr/fetch
        # bodies for the m3u8 magic instead, stopping at the first master: it's requested
        # before any segments, so only a handful of small api responses get read.
        async def handle_response(response):
            nonlocal playlist_text, playlist_url
            if playlist_text is not None or response.request.resource_type not in SNIFF_RESOURCE_TYPES:
                return
            try:
                text = (await response.body()).decode("utf-8")
            except Exception:
                return
            if playlist_text is None and text.startswith(PLAYLIST_MAGIC) and MASTER_PLAYLIST_TAG in text:
                playlist_text = text
                playlist_url = response.url
                print(f"[+] Captured master playlist from {playlist_url}")
                playlist_captured.set()

        # request.headers only reflects what's known when the request is dispatched; it
        # misses headers the browser adds at the network layer (origin, accept,
        # accept-encoding, sec-fetch-*, ...). Fetch the real wire headers via all_headers().
        async def capture_headers(request):
            try:
                request_headers[request.url] = await request.all_headers()
            except Exception:
                pass

        def handle_request(request):
            pending_header_tasks.append(asyncio.ensure_future(capture_headers(request)))

        page.on("response", handle_response)
        page.on("request", handle_request)

        deadline = time.monotonic() + PLAYLIST_WAIT_TIMEOUT_MS / 1000
        await page.goto(video_url, wait_until="domcontentloaded")

        try:
            await asyncio.wait_for(playlist_captured.wait(), timeout=max(0.0, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            pass

        if pending_header_tasks:
            await asyncio.gather(*pending_header_tasks, return_exceptions=True)

        await page.close()

        if playlist_text is None:
            raise RuntimeError("No playlist was captured.")

        master = MasterPlaylist(playlist_text, playlist_url)
        if not master.variants:
            raise RuntimeError(f"Expected a master playlist (with quality variants) but got none: {playlist_url}")

        # all_headers() also includes HTTP/2 pseudo-headers (:authority, :method, ...),
        # which aren't valid to replay as real request headers
        headers = {k: v for k, v in request_headers.get(playlist_url, {}).items() if not k.startswith(":")}
        headers.pop("content-length", None)
        headers.pop("host", None)

        # the variant urls carry no extra auth, so a plain request (reusing the master
        # request's headers) is enough to fetch the real index playlist
        variant = master.best()
        print(f"[+] Resolving best variant ({variant.resolution or variant.bandwidth}) -> {variant.url}")
        response = await asyncio.to_thread(requests.get, variant.url, headers=headers, timeout=30)
        response.raise_for_status()

        # cinejoy's CDN serves demuxed streams: the video variants have no audio track, and
        # the audio lives in its own #EXT-X-MEDIA rendition that has to be fetched separately
        audio_text = None
        if variant.audio_url:
            print(f"[+] Resolving audio rendition -> {variant.audio_url}")
            audio_response = await asyncio.to_thread(requests.get, variant.audio_url, headers=headers, timeout=30)
            audio_response.raise_for_status()
            audio_text = audio_response.text

        return ScrapeResult(
            playlist_text=response.text,
            playlist_url=variant.url,
            headers=headers,
            audio_playlist_text=audio_text,
            audio_playlist_url=variant.audio_url,
        )

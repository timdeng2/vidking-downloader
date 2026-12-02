from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests
from playwright.async_api import async_playwright

from common.browser import settle_header_tasks
from common.master_playlist import MasterPlaylist
from common.playlist import URI_ATTR_RE, Playlist

PLAYLIST_MAGIC = "#EXTM3U"
MASTER_PLAYLIST_TAG = "#EXT-X-STREAM-INF"
SNIFF_RESOURCE_TYPES = ("xhr", "fetch")
PLAYLIST_WAIT_TIMEOUT_MS = 30000
MAX_SCRAPE_ATTEMPTS = 3
SCRAPE_RETRY_DELAY = 2.0

# the real player sits behind a poster + play button several iframes deep (vidsrc.to ->
# a rotating mirror domain -> the player frame), and nothing loads until it's clicked.
# Match on the common JWPlayer big-play-button markup rather than a specific mirror
# domain, since those domains rotate.
PLAY_BUTTON_SELECTOR = "#bigPlay, .jw-bigplay, [aria-label='Play' i]"
PLAY_BUTTON_WAIT_MS = 10000


# vidsrc's stream host authorizes every request with the ?token=... the master playlist was
# fetched with, but the urls inside its playlists don't carry it: the player appends it to
# each request itself (the host 403s without it). Do the same, so the variant and segment
# urls work outside the browser.
def _with_query(url: str, query: str) -> str:
    if not query or urlsplit(url).query:
        return url
    return f"{url}?{query}"


# resolve every uri in a playlist (segment lines and URI="..." attributes) to an absolute
# url carrying `query`, so it no longer depends on base_url or the player to add the token
def _authorize_playlist(raw_text: str, base_url: str, query: str) -> str:
    def resolve(uri: str) -> str:
        return _with_query(urljoin(base_url, uri), query)

    lines = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append(line)
        elif stripped.startswith("#"):
            lines.append(URI_ATTR_RE.sub(lambda m: f'URI="{resolve(m.group(1))}"', stripped))
        else:
            lines.append(resolve(stripped))
    return "\n".join(lines) + "\n"


@dataclass
class ScrapeResult:
    playlist_text: str
    playlist_url: str
    headers: dict


class VidsrcScraper:
    def __init__(self, headless: bool = True):
        self._headless = headless
        self._playwright = None
        self._browser = None
        self._context = None

    async def __aenter__(self) -> "VidsrcScraper":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self._headless)
        self._context = await self._browser.new_context()
        return self

    async def __aexit__(self, *_exc_info) -> None:
        await self._browser.close()
        await self._playwright.stop()

    # scrape a playlist + headers for each video url concurrently, bounded by max_concurrent.
    # each url gets its own fresh page + master playlist on every attempt (up to
    # MAX_SCRAPE_ATTEMPTS), since the resolved variant url's auth token can be flaky or
    # short-lived; a url that still fails after that is logged and returned as None rather
    # than aborting the others.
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

    # the play button lives inside a nested iframe (and further iframes can appear only
    # after clicking it), so poll the whole frame tree until it shows up or time runs out
    @staticmethod
    async def _click_play_button(page, deadline: float) -> bool:
        while time.monotonic() < deadline:
            for frame in page.frames:
                try:
                    locator = frame.locator(PLAY_BUTTON_SELECTOR).first
                    if await locator.count() > 0 and await locator.is_visible():
                        await locator.click(timeout=2000)
                        return True
                except Exception:
                    continue
            await page.wait_for_timeout(300)
        return False

    async def _fetch_one(self, video_url: str) -> ScrapeResult:
        page = await self._context.new_page()
        print(f"[+] Scraping playlist from {video_url} ...")

        playlist_text = None
        playlist_url = None
        playlist_captured = asyncio.Event()
        request_headers = {}  # request url -> headers, for every request seen
        pending_header_tasks = []

        # only the master matters here: it's the first playlist the page requests, and it
        # carries the auth token needed to fetch whichever quality index we pick ourselves.
        # vidsrc's stream host serves it with no .m3u8 extension (/pl/<id>?token=...) and as
        # text/plain, so neither can be matched on; sniff xhr/fetch bodies for the m3u8 magic
        # instead. It's requested before any segments, so only a few small responses get read.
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
        # accept-encoding, sec-fetch-*, ...), which some CDNs require and 404 without.
        # Fetch the real wire headers via all_headers() instead.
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

        click_deadline = min(deadline, time.monotonic() + PLAY_BUTTON_WAIT_MS / 1000)
        if await self._click_play_button(page, click_deadline):
            print("[+] Clicked play button")

        try:
            await asyncio.wait_for(playlist_captured.wait(), timeout=max(0.0, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            pass

        await settle_header_tasks(pending_header_tasks)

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

        # with the master's token appended (see _with_query), a plain request reusing the
        # master request's headers is enough to fetch the real index playlist
        token_query = urlsplit(playlist_url).query
        variant = master.best()
        variant_url = _with_query(variant.url, token_query)
        print(f"[+] Resolving best variant ({variant.resolution or variant.bandwidth}) -> {variant.url}")
        response = await asyncio.to_thread(requests.get, variant_url, headers=headers, timeout=30)
        response.raise_for_status()

        return ScrapeResult(
            playlist_text=_authorize_playlist(response.text, variant_url, token_query),
            playlist_url=variant_url,
            headers=headers,
        )

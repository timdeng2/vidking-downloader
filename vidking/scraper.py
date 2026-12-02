# DEPRECATED (2026-12-01): vidking.net no longer resolves. This package is kept for
# reference only and is no longer registered in sources.py. Uncomment to restore.
#
# from __future__ import annotations
#
# import asyncio
# import time
# from dataclasses import dataclass
# from urllib.parse import urlsplit
#
# from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError
#
# from common.playlist import Playlist
#
# PLAYLIST_EXTENSION = ".m3u8"
# SEGMENT_WAIT_TIMEOUT_MS = 30000
# SETTLE_TIMEOUT_MS = 2000
#
#
# @dataclass
# class ScrapeResult:
#     playlist_text: str
#     playlist_url: str
#     headers: dict
#
#
# class VidkingScraper:
#     def __init__(self, headless: bool = True):
#         self._headless = headless
#         self._playwright = None
#         self._browser = None
#         self._context = None
#
#     async def __aenter__(self) -> "VidkingScraper":
#         self._playwright = await async_playwright().start()
#         self._browser = await self._playwright.chromium.launch(headless=self._headless)
#         self._context = await self._browser.new_context()
#         return self
#
#     async def __aexit__(self, *_exc_info) -> None:
#         await self._browser.close()
#         await self._playwright.stop()
#
#     # scrape a playlist + headers for each video url concurrently, bounded by max_concurrent.
#     # a failure for one url is logged and returned as None rather than aborting the others.
#     async def fetch_playlists(self, video_urls: list[str], max_concurrent: int) -> list[ScrapeResult | None]:
#         semaphore = asyncio.Semaphore(max_concurrent)
#
#         async def bounded_fetch(video_url: str) -> ScrapeResult | None:
#             async with semaphore:
#                 try:
#                     return await self._fetch_one(video_url)
#                 except Exception as e:
#                     print(f"[!] Failed to scrape {video_url}: {e}")
#                     return None
#
#         return await asyncio.gather(*(bounded_fetch(url) for url in video_urls))
#
#     async def _fetch_one(self, video_url: str) -> ScrapeResult:
#         page = await self._context.new_page()
#         print(f"[+] Scraping playlist from {video_url} ...")
#
#         playlist_text = None
#         playlist_url = None
#         playlist_captured = asyncio.Event()
#         request_headers = {}  # request url -> headers, for every request seen
#
#         async def handle_response(response):
#             nonlocal playlist_text, playlist_url
#             if urlsplit(response.url).path.endswith(PLAYLIST_EXTENSION):
#                 playlist_text = (await response.body()).decode("utf-8")
#                 playlist_url = response.url
#                 print(f"[+] Captured playlist from {playlist_url}")
#                 playlist_captured.set()
#
#         def handle_request(request):
#             request_headers[request.url] = request.headers
#
#         page.on("response", handle_response)
#         page.on("request", handle_request)
#
#         deadline = time.monotonic() + SEGMENT_WAIT_TIMEOUT_MS / 1000
#         await page.goto(video_url, wait_until="domcontentloaded")
#
#         try:
#             await asyncio.wait_for(playlist_captured.wait(), timeout=max(0.0, deadline - time.monotonic()))
#         except asyncio.TimeoutError:
#             pass
#
#         segments = Playlist(playlist_text, playlist_url).segments if playlist_text else []
#         if segments:
#             try:
#                 await page.wait_for_function(
#                     """
#                     (marker) => window.performance.getEntriesByType('resource')
#                         .some(x => x.name.includes(marker))
#                     """,
#                     arg=segments[0].filename,
#                     timeout=max(0, int((deadline - time.monotonic()) * 1000)),
#                 )
#             except PlaywrightTimeoutError:
#                 pass
#
#         await page.wait_for_timeout(SETTLE_TIMEOUT_MS)
#         await page.close()
#
#         if playlist_text is None:
#             raise RuntimeError("No .m3u8 playlist was captured.")
#
#         headers = None
#         for segment in segments:
#             if segment.url in request_headers:
#                 headers = request_headers[segment.url]
#                 break
#             matches = (h for url, h in request_headers.items() if segment.filename in url)
#             headers = next(matches, None)
#             if headers is not None:
#                 break
#
#         if headers is None:
#             raise RuntimeError("No segment request was captured.")
#
#         headers = dict(headers)
#         headers.pop("content-length", None)
#         headers.pop("host", None)
#
#         return ScrapeResult(playlist_text=playlist_text, playlist_url=playlist_url, headers=headers)

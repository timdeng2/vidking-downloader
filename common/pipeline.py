from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import asyncio

from .captions import CaptionFile, CaptionProvider, MediaRef, fetch_caption
from .concatenator import VideoConcatenator
from .downloader import DownloadJob, SegmentDownloader
from .playlist import Playlist

DEFAULT_MAX_CONCURRENT_EPISODES = 4
DEFAULT_MAX_CONCURRENT_SEGMENTS = 16


# base for a source-specific pipeline (e.g. cinejoy.CinejoyPipeline, vidsrc.VidsrcPipeline).
# (vidking.VidkingPipeline is DEPRECATED)
# a subclass sets scraper_cls to an async-context-manager scraper exposing
# fetch_playlists(video_urls, max_concurrent) -> list[ScrapeResult | None], and lists
# caption_providers in the order to try them (see common.captions)
class Pipeline:
    scraper_cls: ClassVar[type]
    caption_providers: ClassVar[tuple[CaptionProvider, ...]] = ()

    def __init__(
        self,
        video_url: str,
        name: str,
        segments_dir: Path,
        output_path: Path,
        max_attempts: int = 5,
        media: MediaRef | None = None,
    ):
        self.video_url = video_url
        self.media = media
        self.name = name
        self.segments_dir = segments_dir
        self.playlist_path = segments_dir / "playlist.m3u8"
        # separate audio rendition, for sources whose video playlist is silent. Its own dir
        # since its segment filenames typically collide with the video's (init.mp4, seg-0...)
        self.audio_dir = segments_dir / "audio"
        self.audio_playlist_path = self.audio_dir / "playlist.m3u8"
        self.output_path = output_path
        self.max_attempts = max_attempts

    # single-episode convenience wrapper around download_episodes
    async def download(self, captions_language: str | None = None) -> bool:
        results = await download_episodes(
            [self],
            max_concurrent_episodes=1,
            max_concurrent_segments=DEFAULT_MAX_CONCURRENT_SEGMENTS,
            max_attempts=self.max_attempts,
            captions_language=captions_language,
        )
        return results[self]

    # redownloads any segments missing from a previous run, and concats on success
    async def retry(self, captions_language: str | None = None) -> bool:
        if not self.playlist_path.exists():
            raise FileNotFoundError(f"No playlist found at {self.playlist_path}; run download.py first.")

        raw_text = self.playlist_path.read_text(encoding="utf-8")
        playlist = Playlist(raw_text, self.video_url)
        audio_raw_text = (
            self.audio_playlist_path.read_text(encoding="utf-8") if self.audio_playlist_path.exists() else None
        )
        audio_playlist = Playlist(audio_raw_text, self.video_url) if audio_raw_text is not None else None

        downloader = SegmentDownloader(max_retries=self.max_attempts)
        missing = downloader.missing(playlist.segments, self.segments_dir)
        audio_missing = downloader.missing(audio_playlist.segments, self.audio_dir) if audio_playlist else []
        if not missing and not audio_missing:
            print("[+] All segments already present, nothing to retry.")
            caption = await asyncio.to_thread(self.fetch_caption, captions_language)
            self._concat(playlist, audio_playlist, caption)
            return True

        async with self.scraper_cls() as scraper:
            results = await scraper.fetch_playlists([self.video_url], max_concurrent=1)
        result = results[0]
        if result is None:
            return False

        # reuse the original segment urls (still valid), just refresh the request headers
        playlist = Playlist(raw_text, result.playlist_url)
        missing = downloader.missing(playlist.segments, self.segments_dir)
        jobs = [DownloadJob(segment, result.headers, self.segments_dir) for segment in missing]
        if audio_raw_text is not None:
            audio_playlist = Playlist(audio_raw_text, result.audio_playlist_url or result.playlist_url)
            audio_missing = downloader.missing(audio_playlist.segments, self.audio_dir)
            jobs += [DownloadJob(segment, result.headers, self.audio_dir) for segment in audio_missing]
        failed = downloader.download_all(jobs, max_workers=DEFAULT_MAX_CONCURRENT_SEGMENTS)
        success = not failed

        if success:
            caption = await asyncio.to_thread(self.fetch_caption, captions_language)
            self._concat(playlist, audio_playlist, caption)
        return success

    # download a caption in `language` into the segments dir, for _concat to mux in.
    # None when captions weren't asked for or none could be found (never raises)
    def fetch_caption(self, language: str | None) -> CaptionFile | None:
        if not language:
            return None
        if self.media is None:
            print(f"[!] {self.name}: captions need a MediaRef; skipping")
            return None
        return fetch_caption(self.media, self.caption_providers, language, self.segments_dir, self.name)

    def _concat(
        self,
        playlist: Playlist,
        audio_playlist: Playlist | None = None,
        caption: CaptionFile | None = None,
    ) -> None:
        print(f"[*] Concatenating segments for {self.name}...")
        concatenator = VideoConcatenator(self.segments_dir, self.output_path)
        concatenator.concat(playlist, audio_playlist, self.audio_dir, caption)
        print(f"[+] Wrote {self.output_path}")


# scrape playlists, download segments, and concat, for many episodes concurrently:
#   1. group pipelines by scraper_cls (a batch is normally all one source, but mixed
#      batches work too), and scrape each group's playlists concurrently (bounded by
#      max_concurrent_episodes)
#   2. flatten every episode's missing segments into one worklist, download concurrently
#      (bounded by max_concurrent_segments) against a single shared pool
#   3. if captions_language is set, look up + download a caption for each episode (from
#      its source's caption_providers), alongside the segment downloads
#   4. concat each episode that ended up with every segment present, muxing in its caption
#
# a failure for one episode (scrape, download, or concat) is caught and reported for that
# episode alone; it does not abort the rest of the batch. Returns per-pipeline success.
async def download_episodes(
    pipelines: list[Pipeline],
    max_concurrent_episodes: int = DEFAULT_MAX_CONCURRENT_EPISODES,
    max_concurrent_segments: int = DEFAULT_MAX_CONCURRENT_SEGMENTS,
    max_attempts: int = 5,
    captions_language: str | None = None,
) -> dict[Pipeline, bool]:
    success = {pipeline: True for pipeline in pipelines}
    for pipeline in pipelines:
        pipeline.segments_dir.mkdir(parents=True, exist_ok=True)

    by_scraper: dict[type, list[Pipeline]] = {}
    for pipeline in pipelines:
        by_scraper.setdefault(pipeline.scraper_cls, []).append(pipeline)

    playlists: dict[Pipeline, Playlist] = {}
    audio_playlists: dict[Pipeline, Playlist] = {}
    headers_by_pipeline: dict[Pipeline, dict] = {}
    for scraper_cls, group in by_scraper.items():
        async with scraper_cls() as scraper:
            results = await scraper.fetch_playlists([p.video_url for p in group], max_concurrent_episodes)
        for pipeline, result in zip(group, results):
            if result is None:
                print(f"[!] {pipeline.name}: failed to scrape playlist")
                success[pipeline] = False
                continue
            playlist = Playlist(result.playlist_text, result.playlist_url)
            playlist.save(pipeline.playlist_path)
            playlists[pipeline] = playlist
            headers_by_pipeline[pipeline] = result.headers

            audio_text = getattr(result, "audio_playlist_text", None)
            if audio_text is not None:
                pipeline.audio_dir.mkdir(parents=True, exist_ok=True)
                audio_playlist = Playlist(audio_text, result.audio_playlist_url)
                audio_playlist.save(pipeline.audio_playlist_path)
                audio_playlists[pipeline] = audio_playlist

    # captions are a few small http requests per episode; fetch them in the background
    # while the segments download. A missing caption never fails the episode.
    caption_tasks = {
        pipeline: asyncio.ensure_future(asyncio.to_thread(pipeline.fetch_caption, captions_language))
        for pipeline in playlists
    } if captions_language else {}

    downloader = SegmentDownloader(max_retries=max_attempts)
    jobs = [
        DownloadJob(segment, headers_by_pipeline[pipeline], pipeline.segments_dir)
        for pipeline, playlist in playlists.items()
        for segment in downloader.missing(playlist.segments, pipeline.segments_dir)
    ] + [
        DownloadJob(segment, headers_by_pipeline[pipeline], pipeline.audio_dir)
        for pipeline, audio_playlist in audio_playlists.items()
        for segment in downloader.missing(audio_playlist.segments, pipeline.audio_dir)
    ]
    if jobs:
        print(f"[*] Downloading {len(jobs)} segment(s) across {len(playlists)} episode(s)...")
        dir_to_pipeline = {pipeline.segments_dir: pipeline for pipeline in playlists}
        dir_to_pipeline.update({pipeline.audio_dir: pipeline for pipeline in audio_playlists})
        failed_jobs = await asyncio.to_thread(downloader.download_all, jobs, max_concurrent_segments)
        for job in failed_jobs:
            success[dir_to_pipeline[job.output_dir]] = False

    captions = {}
    for pipeline, task in caption_tasks.items():
        try:
            captions[pipeline] = await task
        except Exception as e:
            print(f"[!] {pipeline.name}: caption lookup failed: {e}")

    for pipeline, playlist in playlists.items():
        if not success[pipeline]:
            continue
        try:
            pipeline._concat(playlist, audio_playlists.get(pipeline), captions.get(pipeline))
        except RuntimeError as e:
            print(f"[!] {pipeline.name}: {e}")
            success[pipeline] = False

    return success

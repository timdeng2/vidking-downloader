from __future__ import annotations

from pathlib import Path

from .concatenator import VideoConcatenator
from .downloader import DownloadJob, SegmentDownloader
from .playlist import Playlist
from .scraper import VidkingScraper

TV_EMBED_URL = "https://www.vidking.net/embed/tv/{series_id}/{season}/{episode}"
MOVIE_EMBED_URL = "https://www.vidking.net/embed/movie/{movie_id}"
OUTPUT_ROOT = Path("output")

DEFAULT_MAX_CONCURRENT_EPISODES = 4
DEFAULT_MAX_CONCURRENT_SEGMENTS = 16


class VidkingPipeline:
    def __init__(self, video_url: str, name: str, segments_dir: Path, output_path: Path, max_attempts: int = 5):
        self.video_url = video_url
        self.name = name
        self.segments_dir = segments_dir
        self.playlist_path = segments_dir / "playlist.m3u8"
        self.output_path = output_path
        self.max_attempts = max_attempts

    @classmethod
    def for_episode(cls, series_id: str, season: str, episode: str, max_attempts: int = 5) -> "VidkingPipeline":
        series_dir = OUTPUT_ROOT / str(series_id)
        episode_name = f"S{season}E{episode}"
        return cls(
            video_url=TV_EMBED_URL.format(series_id=series_id, season=season, episode=episode),
            name=f"{series_id} {episode_name}",
            segments_dir=series_dir / episode_name,
            output_path=series_dir / f"{episode_name}.mp4",
            max_attempts=max_attempts,
        )

    @classmethod
    def for_movie(cls, movie_id: str, max_attempts: int = 5) -> "VidkingPipeline":
        return cls(
            video_url=MOVIE_EMBED_URL.format(movie_id=movie_id),
            name=f"movie {movie_id}",
            segments_dir=OUTPUT_ROOT / str(movie_id),
            output_path=OUTPUT_ROOT / f"{movie_id}.mp4",
            max_attempts=max_attempts,
        )

    # single-episode convenience wrapper around download_episodes
    async def download(self) -> bool:
        results = await download_episodes(
            [self],
            max_concurrent_episodes=1,
            max_concurrent_segments=DEFAULT_MAX_CONCURRENT_SEGMENTS,
            max_attempts=self.max_attempts,
        )
        return results[self]

    # redownloads any segments missing from a previous run, and concats on success
    async def retry(self) -> bool:
        if not self.playlist_path.exists():
            raise FileNotFoundError(f"No playlist found at {self.playlist_path}; run download.py first.")

        raw_text = self.playlist_path.read_text(encoding="utf-8")
        playlist = Playlist(raw_text, self.video_url)

        downloader = SegmentDownloader(max_retries=self.max_attempts)
        missing = downloader.missing(playlist.segments, self.segments_dir)
        if not missing:
            print("[+] All segments already present, nothing to retry.")
            self._concat(playlist)
            return True

        async with VidkingScraper() as scraper:
            results = await scraper.fetch_playlists([self.video_url], max_concurrent=1)
        result = results[0]
        if result is None:
            return False

        # reuse the original segment urls (still valid), just refresh the request headers
        playlist = Playlist(raw_text, result.playlist_url)
        missing = downloader.missing(playlist.segments, self.segments_dir)
        jobs = [DownloadJob(segment, result.headers, self.segments_dir) for segment in missing]
        failed = downloader.download_all(jobs, max_workers=DEFAULT_MAX_CONCURRENT_SEGMENTS)
        success = not failed

        if success:
            self._concat(playlist)
        return success

    def _concat(self, playlist: Playlist) -> None:
        print(f"[*] Concatenating segments for {self.name}...")
        concatenator = VideoConcatenator(self.segments_dir, self.output_path)
        concatenator.concat(playlist)
        print(f"[+] Wrote {self.output_path}")


# scrape playlists, download segments, and concat, for many episodes concurrently:
#   1. scrape every episode's playlist + headers concurrently (bounded by max_concurrent_episodes)
#   2. flatten every episode's missing segments into one worklist, download concurrently
#      (bounded by max_concurrent_segments) against a single shared pool
#   3. concat each episode that ended up with every segment present
#
# a failure for one episode (scrape, download, or concat) is caught and reported for that
# episode alone; it does not abort the rest of the batch. Returns per-pipeline success.
async def download_episodes(
    pipelines: list[VidkingPipeline],
    max_concurrent_episodes: int = DEFAULT_MAX_CONCURRENT_EPISODES,
    max_concurrent_segments: int = DEFAULT_MAX_CONCURRENT_SEGMENTS,
    max_attempts: int = 5,
) -> dict[VidkingPipeline, bool]:
    success = {pipeline: True for pipeline in pipelines}
    for pipeline in pipelines:
        pipeline.segments_dir.mkdir(parents=True, exist_ok=True)

    async with VidkingScraper() as scraper:
        results = await scraper.fetch_playlists([p.video_url for p in pipelines], max_concurrent_episodes)

    playlists: dict[VidkingPipeline, Playlist] = {}
    headers_by_pipeline: dict[VidkingPipeline, dict] = {}
    for pipeline, result in zip(pipelines, results):
        if result is None:
            print(f"[!] {pipeline.name}: failed to scrape playlist")
            success[pipeline] = False
            continue
        playlist = Playlist(result.playlist_text, result.playlist_url)
        playlist.save(pipeline.playlist_path)
        playlists[pipeline] = playlist
        headers_by_pipeline[pipeline] = result.headers

    downloader = SegmentDownloader(max_retries=max_attempts)
    jobs = [
        DownloadJob(segment, headers_by_pipeline[pipeline], pipeline.segments_dir)
        for pipeline, playlist in playlists.items()
        for segment in downloader.missing(playlist.segments, pipeline.segments_dir)
    ]
    if jobs:
        print(f"[*] Downloading {len(jobs)} segment(s) across {len(playlists)} episode(s)...")
        dir_to_pipeline = {pipeline.segments_dir: pipeline for pipeline in playlists}
        failed_jobs = downloader.download_all(jobs, max_concurrent_segments)
        for job in failed_jobs:
            success[dir_to_pipeline[job.output_dir]] = False

    for pipeline, playlist in playlists.items():
        if not success[pipeline]:
            continue
        try:
            pipeline._concat(playlist)
        except RuntimeError as e:
            print(f"[!] {pipeline.name}: {e}")
            success[pipeline] = False

    return success

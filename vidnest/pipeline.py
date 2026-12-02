from __future__ import annotations

from pathlib import Path

from cinejoy.captions import WingSubsProvider
from common.captions import MediaRef
from common.pipeline import Pipeline

from .captions import WyzieCaptionProvider
from .scraper import VidnestScraper

TV_EMBED_URL = "https://vidnest.fun/tv/{series_id}/{season}/{episode}"
MOVIE_EMBED_URL = "https://vidnest.fun/movie/{movie_id}"
OUTPUT_ROOT = Path("output")


class VidnestPipeline(Pipeline):
    scraper_cls = VidnestScraper
    # vidnest's own provider (wyzie) currently rejects its key; wing.st is the fallback
    caption_providers = (WyzieCaptionProvider(), WingSubsProvider())

    @classmethod
    def for_episode(cls, series_id: str, season: str, episode: str, max_attempts: int = 5) -> "VidnestPipeline":
        series_dir = OUTPUT_ROOT / str(series_id)
        episode_name = f"S{season}E{episode}"
        return cls(
            video_url=TV_EMBED_URL.format(series_id=series_id, season=season, episode=episode),
            name=f"{series_id} {episode_name}",
            segments_dir=series_dir / episode_name,
            output_path=series_dir / f"{episode_name}.mp4",
            max_attempts=max_attempts,
            media=MediaRef("tv", str(series_id), str(season), str(episode)),
        )

    @classmethod
    def for_movie(cls, movie_id: str, max_attempts: int = 5) -> "VidnestPipeline":
        return cls(
            video_url=MOVIE_EMBED_URL.format(movie_id=movie_id),
            name=f"movie {movie_id}",
            segments_dir=OUTPUT_ROOT / str(movie_id),
            output_path=OUTPUT_ROOT / f"{movie_id}.mp4",
            max_attempts=max_attempts,
            media=MediaRef("movie", str(movie_id)),
        )

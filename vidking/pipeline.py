# DEPRECATED (2026-12-01): vidking.net no longer resolves. This package is kept for
# reference only and is no longer registered in sources.py. Uncomment to restore.
#
# from __future__ import annotations
#
# from pathlib import Path
#
# from cinejoy.captions import WingSubsProvider
# from common.captions import MediaRef
# from common.pipeline import Pipeline
#
# from .scraper import VidkingScraper
#
# TV_EMBED_URL = "https://www.vidking.net/embed/tv/{series_id}/{season}/{episode}"
# MOVIE_EMBED_URL = "https://www.vidking.net/embed/movie/{movie_id}"
# OUTPUT_ROOT = Path("output")
#
#
# class VidkingPipeline(Pipeline):
#     scraper_cls = VidkingScraper
#     # vidking's own captions aren't known (site unreachable when this was written), so
#     # use wing.st's general-purpose subtitle index
#     caption_providers = (WingSubsProvider(),)
#
#     @classmethod
#     def for_episode(cls, series_id: str, season: str, episode: str, max_attempts: int = 5) -> "VidkingPipeline":
#         series_dir = OUTPUT_ROOT / str(series_id)
#         episode_name = f"S{season}E{episode}"
#         return cls(
#             video_url=TV_EMBED_URL.format(series_id=series_id, season=season, episode=episode),
#             name=f"{series_id} {episode_name}",
#             segments_dir=series_dir / episode_name,
#             output_path=series_dir / f"{episode_name}.mp4",
#             max_attempts=max_attempts,
#             media=MediaRef("tv", str(series_id), str(season), str(episode)),
#         )
#
#     @classmethod
#     def for_movie(cls, movie_id: str, max_attempts: int = 5) -> "VidkingPipeline":
#         return cls(
#             video_url=MOVIE_EMBED_URL.format(movie_id=movie_id),
#             name=f"movie {movie_id}",
#             segments_dir=OUTPUT_ROOT / str(movie_id),
#             output_path=OUTPUT_ROOT / f"{movie_id}.mp4",
#             max_attempts=max_attempts,
#             media=MediaRef("movie", str(movie_id)),
#         )

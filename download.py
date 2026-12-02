import argparse
import asyncio
import sys
from pathlib import Path

from common.pipeline import download_episodes
from sources import DEFAULT_SOURCE, SOURCES
from tests.media_checks import report


def parse_bool(value: str) -> bool:
    lowered = value.lower()
    if lowered in ("true", "yes", "y", "1", "on"):
        return True
    if lowered in ("false", "no", "n", "0", "off"):
        return False
    raise argparse.ArgumentTypeError(f"expected true or false, got {value!r}")


def add_caption_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--captions", type=parse_bool, nargs="?", const=True, default=False, metavar="BOOL",
        help="Embed captions in the mp4 as a toggleable subtitle track (default: %(default)s).",
    )
    parser.add_argument(
        "--captions-lang", default="en", metavar="LANG",
        help="ISO 639-1 language code of the captions to embed (default: %(default)s).",
    )


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    add_caption_args(common)
    common.add_argument(
        "--source", choices=SOURCES, default=DEFAULT_SOURCE,
        help="Site to scrape the embed from (default: %(default)s).",
    )
    common.add_argument(
        "--output", type=Path, default=None, metavar="DIR",
        help=(
            "Directory to write the finished videos to, as DIR/S<SEASON>E<EPISODE>.mp4 or "
            "DIR/<MOVIE_ID>.mp4 (default: under output/). Segments are still kept under output/."
        ),
    )
    common.add_argument(
        "--max-concurrent-episodes", type=int, default=4, metavar="N",
        help="Max number of playlists to scrape concurrently (default: %(default)s).",
    )
    common.add_argument(
        "--max-concurrent-segments", type=int, default=16, metavar="N",
        help="Max number of segments to download concurrently, across everything being downloaded (default: %(default)s).",
    )

    parser = argparse.ArgumentParser(
        # description="Download TV episodes or movies from vidking, vidsrc, vidnest, or cinejoy.",  # vidking DEPRECATED
        description="Download TV episodes or movies from vidsrc, vidnest, or cinejoy.",
        epilog=(
            "IDs are TMDB ids (e.g. 1399) or IMDb ids (e.g. tt0944947).\n"
            "Run 'python download.py tv -h' or 'python download.py movie -h' for per-command help.\n"
            "\n"
            "Note that all current sources use TMDB, but vidsrc also enables IMDB ids"
            "examples:\n"
            "  python download.py tv [id] [season] [episode]\n"
            "  python download.py tv 1399 1 1\n"
            "  python download.py tv 1399 1 1 --end-episode 10 --source vidsrc\n"
            "  python download.py tv 1399 1 1 --source cinejoy --captions true\n"
            "  python download.py tv 1399 1 1 --output [/path/to/directory]\n"
            "  python download.py movie 14864"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="kind", required=True, title="commands", metavar="{tv,movie}")

    tv_parser = subparsers.add_parser(
        "tv", parents=[common], help="Download one or more TV episodes.",
        description="Download one or more episodes of a single season of a TV series.",
        epilog=(
            "Episodes are saved to output/<SERIES_ID>/S<SEASON>E<EPISODE>.mp4, or\n"
            "<DIR>/S<SEASON>E<EPISODE>.mp4 with --output DIR.\n"
            "\n"
            "examples:\n"
            "  python download.py tv 1399 1 1                    # S1E1 only\n"
            "  python download.py tv 1399 1 1 --end-episode 10   # S1E1 through S1E10"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    tv_parser.add_argument("series_id", metavar="SERIES_ID", help="TMDB or IMDb id of the series.")
    tv_parser.add_argument("season", metavar="SEASON", help="Season number.")
    tv_parser.add_argument("episode", type=int, metavar="EPISODE", help="Episode number (start of the range if --end-episode is set).")
    tv_parser.add_argument(
        "--end-episode", type=int, default=None, metavar="N",
        help="Download all episodes from EPISODE through N, inclusive (default: just EPISODE).",
    )

    movie_parser = subparsers.add_parser(
        "movie", parents=[common], help="Download a movie.",
        description="Download a single movie.",
        epilog=(
            "The movie is saved to output/<MOVIE_ID>.mp4, or <DIR>/<MOVIE_ID>.mp4 with --output DIR.\n"
            "\n"
            "example:\n"
            "  python download.py movie 14864"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    movie_parser.add_argument("movie_id", metavar="MOVIE_ID", help="TMDB or IMDb id of the movie.")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    pipeline_cls = SOURCES[args.source]

    if args.kind == "tv":
        end_episode = args.end_episode if args.end_episode is not None else args.episode
        if end_episode < args.episode:
            parser.error("--end-episode must be >= episode")
        pipelines = [
            pipeline_cls.for_episode(args.series_id, args.season, episode)
            for episode in range(args.episode, end_episode + 1)
        ]
    else:
        pipelines = [pipeline_cls.for_movie(args.movie_id)]

    # only the finished video moves; segments_dir (and so retry.py) is unaffected
    if args.output is not None:
        output_dir = args.output.expanduser()
        if output_dir.exists() and not output_dir.is_dir():
            parser.error(f"--output must be a directory: {output_dir}")
        output_dir.mkdir(parents=True, exist_ok=True)
        for pipeline in pipelines:
            pipeline.output_path = output_dir / pipeline.output_path.name

    results = asyncio.run(download_episodes(
        pipelines,
        max_concurrent_episodes=args.max_concurrent_episodes,
        max_concurrent_segments=args.max_concurrent_segments,
        captions_language=args.captions_lang if args.captions else None,
    ))

    all_success = True
    for pipeline in pipelines:
        success = results[pipeline]
        print(report(pipeline.name, success, pipeline.output_path))
        all_success = all_success and success

    sys.exit(0 if all_success else 1)


if __name__ == "__main__":
    main()

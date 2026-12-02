import argparse
import asyncio
import sys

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
        "--max-attempts", type=int, default=5, metavar="N",
        help="Max download attempts per missing segment (default: %(default)s).",
    )
    common.add_argument(
        "--source", choices=SOURCES, default=DEFAULT_SOURCE,
        help="Site to scrape the embed from; should match the one used for download.py (default: %(default)s).",
    )

    parser = argparse.ArgumentParser(
        description=(
            "Retry missing segments for a TV episode or movie that download.py didn't finish.\n"
            "Re-scrapes fresh request headers, downloads only the segments that are missing,\n"
            "and concatenates the video once every segment is present."
        ),
        epilog=(
            "Requires the playlist saved by a previous download.py run.\n"
            "Run 'python retry.py tv -h' or 'python retry.py movie -h' for per-command help.\n"
            "\n"
            "examples:\n"
            "  python retry.py tv 1399 1 3\n"
            "  python retry.py movie 14864 --max-attempts 10"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="kind", required=True, title="commands", metavar="{tv,movie}")

    tv_parser = subparsers.add_parser(
        "tv", parents=[common], help="Retry a TV episode.",
        description="Retry missing segments for a single TV episode.",
        epilog="example:\n  python retry.py tv 1399 1 3",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    tv_parser.add_argument("series_id", metavar="SERIES_ID", help="TMDB or IMDb id of the series.")
    tv_parser.add_argument("season", metavar="SEASON", help="Season number.")
    tv_parser.add_argument("episode", metavar="EPISODE", help="Episode number.")

    movie_parser = subparsers.add_parser(
        "movie", parents=[common], help="Retry a movie.",
        description="Retry missing segments for a movie.",
        epilog="example:\n  python retry.py movie 14864",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    movie_parser.add_argument("movie_id", metavar="MOVIE_ID", help="TMDB or IMDb id of the movie.")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    pipeline_cls = SOURCES[args.source]

    if args.kind == "tv":
        pipeline = pipeline_cls.for_episode(args.series_id, args.season, args.episode, args.max_attempts)
    else:
        pipeline = pipeline_cls.for_movie(args.movie_id, args.max_attempts)

    success = asyncio.run(pipeline.retry(args.captions_lang if args.captions else None))

    print(report(pipeline.name, success, pipeline.output_path))
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

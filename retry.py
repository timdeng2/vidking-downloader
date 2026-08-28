import argparse
import asyncio
import sys

from vidking import VidkingPipeline


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--max-attempts", type=int, default=5)

    parser = argparse.ArgumentParser(description="Retry missing segments for a Vidking TV episode or movie.")
    subparsers = parser.add_subparsers(dest="kind", required=True)

    tv_parser = subparsers.add_parser("tv", parents=[common], help="Retry a TV episode.")
    tv_parser.add_argument("series_id")
    tv_parser.add_argument("season")
    tv_parser.add_argument("episode")

    movie_parser = subparsers.add_parser("movie", parents=[common], help="Retry a movie.")
    movie_parser.add_argument("movie_id")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.kind == "tv":
        pipeline = VidkingPipeline.for_episode(args.series_id, args.season, args.episode, args.max_attempts)
    else:
        pipeline = VidkingPipeline.for_movie(args.movie_id, args.max_attempts)

    success = asyncio.run(pipeline.retry())

    print("SUCCESS" if success else "FAIL")
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()

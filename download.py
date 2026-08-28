import argparse
import asyncio
import sys

from vidking import VidkingPipeline, download_episodes


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--max-concurrent-episodes", type=int, default=4,
        help="Max number of playlists to scrape concurrently.",
    )
    common.add_argument(
        "--max-concurrent-segments", type=int, default=16,
        help="Max number of segments to download concurrently, across everything being downloaded.",
    )

    parser = argparse.ArgumentParser(description="Download Vidking TV episodes or movies.")
    subparsers = parser.add_subparsers(dest="kind", required=True)

    tv_parser = subparsers.add_parser("tv", parents=[common], help="Download one or more TV episodes.")
    tv_parser.add_argument("series_id")
    tv_parser.add_argument("season")
    tv_parser.add_argument("episode", type=int)
    tv_parser.add_argument(
        "--end-episode", type=int, default=None,
        help="Download all episodes from episode through this one, inclusive.",
    )

    movie_parser = subparsers.add_parser("movie", parents=[common], help="Download a movie.")
    movie_parser.add_argument("movie_id")

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    if args.kind == "tv":
        end_episode = args.end_episode if args.end_episode is not None else args.episode
        if end_episode < args.episode:
            parser.error("--end-episode must be >= episode")
        pipelines = [
            VidkingPipeline.for_episode(args.series_id, args.season, episode)
            for episode in range(args.episode, end_episode + 1)
        ]
    else:
        pipelines = [VidkingPipeline.for_movie(args.movie_id)]

    results = asyncio.run(download_episodes(
        pipelines,
        max_concurrent_episodes=args.max_concurrent_episodes,
        max_concurrent_segments=args.max_concurrent_segments,
    ))

    all_success = True
    for pipeline in pipelines:
        success = results[pipeline]
        print(f"{pipeline.name}: {'SUCCESS' if success else 'FAIL'}")
        all_success = all_success and success

    sys.exit(0 if all_success else 1)


if __name__ == "__main__":
    main()

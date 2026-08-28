import argparse
import asyncio
import sys

from vidking import VidkingPipeline, download_episodes


def main():
    parser = argparse.ArgumentParser(description="Download one or more Vidking TV episodes.")
    parser.add_argument("series_id")
    parser.add_argument("season")
    parser.add_argument("episode", type=int)
    parser.add_argument(
        "--end-episode", type=int, default=None,
        help="Download all episodes from episode through this one, inclusive.",
    )
    parser.add_argument(
        "--max-concurrent-episodes", type=int, default=4,
        help="Max number of episode playlists to scrape concurrently.",
    )
    parser.add_argument(
        "--max-concurrent-segments", type=int, default=16,
        help="Max number of segments to download concurrently, across all episodes.",
    )
    args = parser.parse_args()

    end_episode = args.end_episode if args.end_episode is not None else args.episode
    if end_episode < args.episode:
        parser.error("--end-episode must be >= episode")

    pipelines = [
        VidkingPipeline(args.series_id, args.season, episode)
        for episode in range(args.episode, end_episode + 1)
    ]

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

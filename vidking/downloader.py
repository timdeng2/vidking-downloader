from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import requests

from .playlist import Segment


@dataclass(frozen=True)
class DownloadJob:
    segment: Segment
    headers: dict
    output_dir: Path


# downloads video segments to disk, across one or many episodes concurrently
class SegmentDownloader:
    def __init__(
        self,
        timeout: tuple[float, float] = (10.0, 30.0),
        max_retries: int = 5,
        retry_delay: float = 2.0,
    ):
        self._session = requests.Session()
        self._timeout = timeout
        self._max_retries = max_retries
        self._retry_delay = retry_delay
        self._print_lock = threading.Lock()
        self._lock = threading.Lock()
        self._abandoned_dirs: set[Path] = set()  # episodes whose source returned a 502; not worth retrying

    @staticmethod
    def missing(segments: list[Segment], output_dir: Path) -> list[Segment]:
        return [ segment for segment in segments
            if not (output_dir / segment.filename).exists() or (output_dir / segment.filename).stat().st_size == 0 ]

    # download every job concurrently, retrying each one individually (up to max_retries
    # attempts) before giving up on it. Returns the jobs that failed.
    def download_all(self, jobs: list[DownloadJob], max_workers: int) -> list[DownloadJob]:
        failed = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._download_one, job, index, len(jobs)): job
                for index, job in enumerate(jobs, 1)
            }
            for future in as_completed(futures):
                if not future.result():
                    failed.append(futures[future])
        return failed

    def _download_one(self, job: DownloadJob, index: int, total: int) -> bool:
        segment = job.segment

        if job.output_dir in self._abandoned_dirs:
            self._log(f"[{index}/{total}] {segment.filename} [!] Skipped (episode abandoned after HTTP 502)")
            return False

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.get(segment.url, headers=job.headers, timeout=self._timeout)
                if response.ok:
                    data = response.content
                    if data:
                        (job.output_dir / segment.filename).write_bytes(data)
                        self._log(f"[{index}/{total}] {segment.filename} [+] {len(data):,} bytes")
                        return True
                    self._log(f"[{index}/{total}] {segment.filename} [!] Empty response")
                elif response.status_code == 502:
                    # 502 means the CDN origin has nothing valid to serve for this episode's
                    # source - not transient, so retrying (this segment or any other in the
                    # same episode) won't help. Abandon the whole episode immediately.
                    with self._lock:
                        self._abandoned_dirs.add(job.output_dir)
                    self._log(f"[{index}/{total}] {segment.filename} [!] HTTP 502 - abandoning episode")
                    return False
                else:
                    self._log(f"[{index}/{total}] {segment.filename} [!] HTTP {response.status_code}")
            except Exception as e:
                self._log(f"[{index}/{total}] {segment.filename} [!] {e}")

            if attempt < self._max_retries:
                time.sleep(self._retry_delay)

        self._log(f"[{index}/{total}] {segment.filename} [FAILED]")
        return False

    def _log(self, message: str) -> None:
        with self._print_lock:
            print(message)

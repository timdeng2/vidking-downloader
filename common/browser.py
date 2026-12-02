from __future__ import annotations

import asyncio

# how long to wait, after the playlist wait is over, for still-pending header captures
HEADER_CAPTURE_TIMEOUT = 5.0


# wait for in-flight all_headers() captures, but never forever: all_headers() only resolves
# once the browser has the request's wire headers, which never happens for a request that
# never completes (e.g. a page that tears itself down mid-load, like vidnest's anti-devtool
# guard). Anything still pending after `timeout` is cancelled; the only headers that matter
# are the playlist request's, which completed long before.
async def settle_header_tasks(tasks: list[asyncio.Future], timeout: float = HEADER_CAPTURE_TIMEOUT) -> None:
    if not tasks:
        return
    _done, pending = await asyncio.wait(tasks, timeout=timeout)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)

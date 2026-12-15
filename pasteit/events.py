"""Server-sent events when the store changes. The open tab refetches; it does not poll.

Writers (HTTP handlers, the speech thread) call publish(). Each open
browser tab has one stream() subscriber. A None event is the shutdown
sentinel; a 15 second silence becomes a ping so proxies do not drop
the connection.
"""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator


class Hub:
    def __init__(self) -> None:
        # Loop is stored with the queue so a worker thread can publish
        # without touching the queue from the wrong thread.
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def publish(self, event: dict) -> None:
        for loop, queue in list(self._subscribers):
            loop.call_soon_threadsafe(queue.put_nowait, event)

    def close(self) -> None:
        """End every open event stream so shutdown is not stuck on them."""
        for loop, queue in list(self._subscribers):
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except RuntimeError:
                continue

    async def stream(self) -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()
        subscriber = (loop, queue)
        self._subscribers.append(subscriber)
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield "event: ping\ndata: {}\n\n"
                    continue
                if event is None:
                    break
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

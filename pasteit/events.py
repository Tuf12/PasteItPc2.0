"""Server-sent events when the store changes. The open tab refetches; it does not poll."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator


class Hub:
    def __init__(self) -> None:
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

    def publish(self, event: dict) -> None:
        for loop, queue in list(self._subscribers):
            loop.call_soon_threadsafe(queue.put_nowait, event)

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
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            if subscriber in self._subscribers:
                self._subscribers.remove(subscriber)

"""In-process pub/sub used to fan out status, logs and toasts to websocket clients."""

from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import Any


class EventBus:
    """Fan-out of JSON events to websocket subscribers.

    ``publish`` may be called from any thread (e.g. the MITM thread or a worker thread); the
    payload is marshalled onto the event loop the bus is bound to.
    """

    def __init__(self, max_queue: int = 500) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lock = threading.Lock()
        self._max_queue = max_queue
        self._closed = False

    def bind(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        """Bind to the running loop (must be called from inside the event loop)."""
        self._loop = loop or asyncio.get_running_loop()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._max_queue)
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event: str, data: Any) -> None:
        """Publish ``{"type": event, "data": data}`` to every subscriber."""
        if self._closed:
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        payload = {"type": event, "data": data}
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._dispatch(payload)
        else:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(self._dispatch, payload)

    def _dispatch(self, payload: dict[str, Any]) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for queue in subscribers:
            if queue.full():
                # Drop the oldest event for slow clients; status updates arrive every 0.5s.
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(payload)

    def close(self) -> None:
        """Stop accepting events and drop subscribers."""
        self._closed = True
        with self._lock:
            self._subscribers.clear()

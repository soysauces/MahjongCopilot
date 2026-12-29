"""Tests for the thread-safe EventBus used by the websocket layer."""

from __future__ import annotations

import asyncio
import threading

from mahjong_copilot.api.events import EventBus


async def test_dispatch_and_slow_client_drop_oldest() -> None:
    bus = EventBus(max_queue=2)
    bus.bind()
    queue = bus.subscribe()
    assert bus.subscriber_count == 1

    bus.publish("a", 1)
    bus.publish("b", 2)
    bus.publish("c", 3)

    # The queue holds at most two events; the oldest one was dropped.
    assert queue.qsize() == 2
    assert (await queue.get()) == {"type": "b", "data": 2}
    assert (await queue.get()) == {"type": "c", "data": 3}
    assert queue.empty()

    # Multiple subscribers each receive a copy
    second = bus.subscribe()
    bus.publish("d", 4)
    assert (await queue.get())["data"] == 4
    assert (await second.get())["data"] == 4

    bus.unsubscribe(queue)
    bus.unsubscribe(second)
    assert bus.subscriber_count == 0
    bus.publish("ignored", None)  # must not raise with zero subscribers


async def test_publish_from_worker_thread() -> None:
    bus = EventBus()
    bus.bind()
    queue = bus.subscribe()

    worker = threading.Thread(target=bus.publish, args=("log", {"message": "from thread"}))
    worker.start()
    worker.join(timeout=2.0)

    event = await asyncio.wait_for(queue.get(), 2.0)
    assert event == {"type": "log", "data": {"message": "from thread"}}


async def test_unbound_and_closed_bus_ignore_events() -> None:
    bus = EventBus()
    # No loop bound yet: publishing is a no-op
    bus.publish("x", 1)

    bus.bind()
    queue = bus.subscribe()
    bus.close()
    assert bus.subscriber_count == 0
    bus.publish("x", 2)
    assert queue.empty()

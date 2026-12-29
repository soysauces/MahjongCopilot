"""Tests for the event-driven BotManager loop and its status snapshot."""

from __future__ import annotations

import asyncio
import time

from mahjong_copilot.api.events import EventBus
from mahjong_copilot.config import ConfigStore
from mahjong_copilot.manager import BotManager
from mahjong_copilot.net.mitm import WSMessage, WsType


def _manager(tmp_path, monkeypatch) -> tuple[BotManager, EventBus]:
    store = ConfigStore(tmp_path / "settings.json")
    events = EventBus()
    events.bind()
    manager = BotManager(store, events)

    async def no_services() -> None:
        return None

    monkeypatch.setattr(manager, "_start_services", no_services)
    monkeypatch.setattr(manager, "start_browser", lambda: None)
    return manager, events


async def test_loop_idles_at_tick_rate(tmp_path, monkeypatch) -> None:
    manager, _ = _manager(tmp_path, monkeypatch)
    ticks = 0
    original = manager._loop_post_msg

    async def counted() -> None:
        nonlocal ticks
        ticks += 1
        await original()

    monkeypatch.setattr(manager, "_loop_post_msg", counted)
    manager.start()
    await asyncio.sleep(1.2)
    await manager.stop()

    # 1.2s at TICK_INTERVAL=0.5 -> about three housekeeping passes, not the old 50/s poll.
    assert 2 <= ticks <= 4

    status = manager.get_status()
    assert "loop_lag_ms" in status
    assert "fps" not in status
    assert status["loop_lag_ms"] >= 0


async def test_messages_wake_the_loop_immediately(tmp_path, monkeypatch) -> None:
    manager, _ = _manager(tmp_path, monkeypatch)
    handled: list[str] = []

    async def fake_process(msg: WSMessage) -> None:
        handled.append(msg.flow_id)

    monkeypatch.setattr(manager, "_process_msg", fake_process)
    manager.start()
    await asyncio.sleep(0.05)
    started = time.monotonic()
    manager._inbox.put_nowait(WSMessage(flow_id="f1", type=WsType.START))
    for _ in range(50):
        if handled:
            break
        await asyncio.sleep(0.01)
    elapsed = time.monotonic() - started
    await manager.stop()

    assert handled == ["f1"]
    assert elapsed < 0.2  # far below the 0.5s tick interval


async def test_status_is_only_built_for_connected_clients(tmp_path, monkeypatch) -> None:
    manager, events = _manager(tmp_path, monkeypatch)
    builds = 0
    original = manager.get_status

    def counted() -> dict:
        nonlocal builds
        builds += 1
        return original()

    monkeypatch.setattr(manager, "get_status", counted)
    manager.start()
    await asyncio.sleep(0.7)
    assert builds == 0  # no websocket subscriber -> nothing to build

    queue = events.subscribe()
    await asyncio.sleep(0.7)
    await manager.stop()

    assert builds >= 1
    payload = await asyncio.wait_for(queue.get(), timeout=0.1)
    assert payload["type"] == "status"
    assert "loop_lag_ms" in payload["data"]

"""Tests for the updater and online help loader (using a local HTTP server)."""

from __future__ import annotations

import threading
import zipfile
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import mahjong_copilot.updater as updater_module
from mahjong_copilot.errors import ApiError
from mahjong_copilot.updater import (
    UpdatePhase,
    Updater,
    is_newer_version,
    parse_version,
    sanitize_help_html,
)


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def update_server(tmp_path) -> Iterator[str]:
    serve = tmp_path / "serve"
    serve.mkdir()
    (serve / "version").write_text("0.6.2\n", encoding="utf-8")
    with zipfile.ZipFile(serve / "MahjongCopilot.zip", "w") as zf:
        zf.writestr("app/new.txt", "hello update")
        zf.writestr("resources/readme.txt", "readme")
    (serve / "help").write_text(
        "<html><head><title>T</title><script>evil()</script><link rel='x' href='y'></head>"
        "<body><nav>menu</nav><h1>Help</h1><img src='x.png'><code>abc</code></body></html>",
        encoding="utf-8",
    )
    handler = partial(_QuietHandler, directory=str(serve))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_version_helpers() -> None:
    assert parse_version("0.6.1") == (0, 6, 1)
    assert parse_version("bad") is None
    assert parse_version("") is None
    assert is_newer_version("0.6.1", "0.6.0")
    assert is_newer_version("0.10.0", "0.9.9")
    assert is_newer_version("1.0.0", "0.6.0")
    assert not is_newer_version("0.6.0", "0.6.0")
    assert not is_newer_version("0.6.0", "0.6.1")
    assert not is_newer_version("garbage", "0.6.0")


def test_sanitize_help_html() -> None:
    html = sanitize_help_html(
        "<html><head><title>T</title><script>evil()</script><meta charset='utf-8'></head>"
        "<body><nav>menu</nav><h1>Hi</h1><code>x = 1</code></body></html>"
    )
    assert "<script" not in html
    assert "<title" not in html
    assert "<nav" not in html
    assert "<h1>Hi</h1>" in html
    assert "<i>x = 1</i>" in html


async def test_check_finds_new_version(update_server: str) -> None:
    events: list[tuple[str, dict]] = []
    updater = Updater(update_server, on_event=lambda e, d: events.append((e, d)), current_version="0.6.0")

    state = await updater.check()
    assert state.phase == UpdatePhase.AVAILABLE
    assert state.latest_version == "0.6.2"
    assert state.can_download is True
    assert state.can_install is False
    assert state.error == ""

    payload = state.model_dump(mode="json")
    assert payload["phase"] == "available"
    assert events and events[-1][0] == "update"
    assert events[-1][1]["phase"] == "available"


async def test_check_up_to_date_and_error(update_server: str) -> None:
    updater = Updater(update_server, current_version="0.6.2")
    assert (await updater.check()).phase == UpdatePhase.UP_TO_DATE

    broken = Updater(update_server + "/missing", current_version="0.6.0")
    state = await broken.check()
    assert state.phase == UpdatePhase.ERROR
    assert state.error
    assert state.can_download is False


async def test_prepare_downloads_and_extracts(update_server: str, isolated_data_dir: Path) -> None:
    updater = Updater(update_server, current_version="0.6.0")

    with pytest.raises(ApiError) as not_available:
        updater.start_prepare()
    assert not_available.value.code == "ERR_UPDATE_NOT_READY"

    await updater.check()
    updater.start_prepare()
    # start_prepare schedules the background task; wait for it to finish.
    assert updater._task is not None
    await updater._task

    state = updater.state()
    assert state.phase == UpdatePhase.PREPARED, state.error
    assert state.percent == 100.0
    assert state.can_install is True

    update_dir = isolated_data_dir / "update"
    assert (update_dir / "app" / "new.txt").read_text(encoding="utf-8") == "hello update"
    assert (update_dir / "resources" / "readme.txt").is_file()
    # The archive was downloaded into the temp folder
    assert (isolated_data_dir / "temp" / "MahjongCopilot.zip").is_file()


async def test_prepare_without_update_raises(update_server: str) -> None:
    updater = Updater(update_server, current_version="0.6.0")
    with pytest.raises(ApiError) as exc:
        updater.start_prepare()
    assert exc.value.code == "ERR_UPDATE_NOT_READY"
    with pytest.raises(ApiError) as install_exc:
        await updater.install()
    assert install_exc.value.code == "ERR_UPDATE_NOT_READY"


async def test_install_requires_packaged_build(update_server: str) -> None:
    updater = Updater(update_server, current_version="0.6.0")
    await updater.check()
    updater.start_prepare()
    assert updater._task is not None
    await updater._task
    assert updater.phase == UpdatePhase.PREPARED

    # Tests run from source (not frozen), so installing must be refused cleanly.
    with pytest.raises(ApiError) as exc:
        await updater.install()
    assert exc.value.code == "ERR_UPDATE_UNSUPPORTED"


async def test_help_loading(update_server: str, monkeypatch, isolated_data_dir: Path) -> None:
    monkeypatch.setattr(updater_module, "WEBSITE", update_server)
    events: list[tuple[str, dict]] = []
    updater = Updater(update_server, on_event=lambda e, d: events.append((e, d)), current_version="0.6.0")

    state = await updater.reload_help()
    assert state["loading"] is False
    assert state["error"] is None
    assert "<h1>Help</h1>" in state["html"]
    assert "evil()" not in state["html"]
    assert events and events[-1][0] == "help"

    # Background start also completes and publishes the result
    updater.help_html = None
    updater.start_help_load()
    assert updater._help_task is not None
    await updater._help_task
    assert updater.help_html is not None and "<h1>Help</h1>" in updater.help_html


def test_is_update_supported_matches_platform() -> None:
    import sys

    assert updater_module.is_update_supported() == (sys.platform in ("win32", "darwin"))

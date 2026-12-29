"""Integration tests for the FastAPI control API and websocket event stream."""

from __future__ import annotations

import json
import threading
import time
import zipfile
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

import mahjong_copilot.api.app as app_module
import mahjong_copilot.updater as updater_module
from mahjong_copilot import __version__
from mahjong_copilot.api.app import create_app
from mahjong_copilot.config import ConfigStore, SettingsPatch
from mahjong_copilot.paths import models_dir


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


@pytest.fixture
def web_server(tmp_path) -> Iterator[str]:
    serve = tmp_path / "serve"
    serve.mkdir()
    (serve / "version").write_text("99.0.0\n", encoding="utf-8")
    with zipfile.ZipFile(serve / "MahjongCopilot.zip", "w") as zf:
        zf.writestr("app/readme.txt", "updated")
    (serve / "help").write_text(
        "<html><body><nav>menu</nav><h1>Online Help</h1><script>x()</script></body></html>",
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


@pytest.fixture
def env(tmp_path, monkeypatch, web_server: str):
    """A running app (manager disabled) wired to a local update/help server."""
    monkeypatch.setattr(updater_module, "WEBSITE", web_server)
    monkeypatch.setattr(app_module, "WEBSITE", web_server)
    static = tmp_path / "site"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>MC</title><div id=app>shell</div>", encoding="utf-8")
    store = ConfigStore(tmp_path / "data" / "settings.json")
    store.update(SettingsPatch(update_url=web_server))
    exit_called = threading.Event()
    app = create_app(
        store=store,
        static_dir=static,
        log_file=False,
        console_logging=False,
        start_manager=False,
        exit_callback=exit_called.set,
    )
    with TestClient(app) as client:
        yield type(
            "Env",
            (),
            {"client": client, "store": store, "app": app, "url": web_server, "exit_called": exit_called},
        )


# ---------------------------------------------------------------------------
# Basic endpoints
# ---------------------------------------------------------------------------


def test_health_and_static_shell(env) -> None:
    res = env.client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "version": __version__}

    shell = env.client.get("/")
    assert shell.status_code == 200
    assert "id=app" in shell.text


def test_meta(env) -> None:
    res = env.client.get("/api/meta")
    assert res.status_code == 200
    meta = res.json()
    assert meta["version"] == __version__
    assert meta["locale"]["code"] == "ZHS"
    assert {loc["code"] for loc in meta["locales"]} == {"EN", "ZHS"}
    assert meta["modelTypes"] == ["Local", "AkagiOT", "MJAPI"]
    assert meta["gameModes"] == ["4E", "4S", "3E", "3S"]
    assert meta["exitSupported"] is True
    assert meta["updateSupported"] == updater_module.is_update_supported()
    assert meta["website"] == env.url


def test_status_snapshot(env) -> None:
    res = env.client.get("/api/status")
    assert res.status_code == 200
    status = res.json()
    for key in (
        "version",
        "manager_running",
        "loop_lag_ms",
        "in_game",
        "bot",
        "browser",
        "bridge",
        "ui_state",
        "automation",
        "game_info",
        "guide",
        "status",
        "errors",
        "restart_required",
    ):
        assert key in status
    assert status["version"] == __version__
    assert status["manager_running"] is False
    assert status["in_game"] is False


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


def test_settings_get_patch_reset(env) -> None:
    defaults = env.client.get("/api/settings").json()
    assert defaults["language"] == "ZHS"
    assert defaults["enable_overlay"] is True

    res = env.client.patch("/api/settings", json={"language": "EN", "enable_overlay": False})
    assert res.status_code == 200
    body = res.json()
    assert body["settings"]["language"] == "EN"
    assert body["settings"]["enable_overlay"] is False
    assert body["restartRequired"] is False
    assert body["botReloadRequired"] is False
    assert env.store.settings.language == "EN"

    # Restart-required and bot-reload-required flags are reported
    res = env.client.patch("/api/settings", json={"mitm_port": 11000})
    assert res.json()["restartRequired"] is True
    res = env.client.patch("/api/settings", json={"model_type": "AkagiOT"})
    assert res.json()["botReloadRequired"] is True

    meta = env.client.get("/api/meta").json()
    assert meta["locale"]["code"] == "EN"

    res = env.client.post("/api/settings/reset")
    assert res.status_code == 200
    body = res.json()
    assert body["settings"]["language"] == "ZHS"
    assert body["settings"]["mitm_port"] == 10999
    assert body["settings"]["model_type"] == "Local"
    assert body["restartRequired"] is True
    assert env.store.settings.mitm_port == 10999


def test_settings_patch_validation_errors(env) -> None:
    res = env.client.patch("/api/settings", json={"language": "fr"})
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "ERR_INVALID_REQUEST"
    assert "language" in err["detail"]

    res = env.client.patch("/api/settings", json={"mitm_port": 80})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "ERR_INVALID_REQUEST"
    # Invalid patch never changes the stored settings
    assert env.store.settings.mitm_port == 10999


# ---------------------------------------------------------------------------
# Logs / models / files
# ---------------------------------------------------------------------------


def test_logs_and_models(env) -> None:
    res = env.client.get("/api/logs?limit=10")
    assert res.status_code == 200
    assert isinstance(res.json()["records"], list)

    res = env.client.get("/api/logs?limit=0")
    assert res.status_code == 422

    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mortal_4p.bin").write_bytes(b"12345")
    (folder / ".hidden").write_bytes(b"x")
    res = env.client.get("/api/models")
    assert res.status_code == 200
    body = res.json()
    assert body["dir"] == str(folder)
    assert [f["name"] for f in body["files"]] == ["mortal_4p.bin"]
    assert body["files"][0]["size"] == 5


def test_open_targets(env, monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(app_module, "open_in_os", lambda path: opened.append(str(path)) or True)

    for target in ("models", "logs", "logfile", "data"):
        res = env.client.post(f"/api/open/{target}")
        assert res.status_code == 200
        assert res.json()["opened"] is True
    assert len(opened) == 4

    res = env.client.post("/api/open/unknown")
    assert res.status_code == 404
    assert res.json()["error"] == {"code": "ERR_NOT_FOUND", "detail": "unknown"}


def test_unknown_api_route(env) -> None:
    res = env.client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "ERR_NOT_FOUND"


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------


def test_browser_controls_and_reload(env) -> None:
    res = env.client.post("/api/browser/stop")
    assert res.status_code == 200
    assert res.json() == {"stopped": True}

    # The bridge is not running, so starting the browser reports an error instead of crashing
    res = env.client.post("/api/browser/start")
    assert res.status_code in (200, 409)

    # The manager loop is disabled, so no bot is loaded: reloading just recreates it (still None)
    res = env.client.post("/api/bot/reload")
    assert res.status_code == 200
    assert "bot" in res.json()


def test_app_exit(env) -> None:
    res = env.client.post("/api/app/exit")
    assert res.status_code == 200
    assert res.json() == {"exiting": True}
    assert env.exit_called.wait(2.0)


# ---------------------------------------------------------------------------
# Update / help
# ---------------------------------------------------------------------------


def test_update_flow(env) -> None:
    state = env.client.get("/api/update").json()
    assert state["phase"] == "idle"

    # Download before check is rejected
    res = env.client.post("/api/update/download")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "ERR_UPDATE_NOT_READY"

    res = env.client.post("/api/update/check")
    assert res.status_code == 200
    state = res.json()
    assert state["phase"] == "available"
    assert state["latest_version"] == "99.0.0"
    assert state["can_download"] == updater_module.is_update_supported()

    res = env.client.post("/api/update/download")
    assert res.status_code == 200
    deadline = time.time() + 5.0
    while time.time() < deadline:
        state = env.client.get("/api/update").json()
        if state["phase"] in ("prepared", "error"):
            break
        time.sleep(0.05)
    assert state["phase"] == "prepared", state
    assert state["percent"] == 100.0
    assert state["can_install"] == updater_module.is_update_supported()

    if updater_module.is_update_supported():
        # Source checkout (not a packaged build) cannot self-update
        res = env.client.post("/api/update/install")
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "ERR_UPDATE_UNSUPPORTED"


def test_help_loading(env) -> None:
    deadline = time.time() + 5.0
    state = env.client.get("/api/help").json()
    while state["loading"] and time.time() < deadline:
        time.sleep(0.05)
        state = env.client.get("/api/help").json()
    assert state["loading"] is False
    assert state["error"] is None
    assert "<h1>Online Help</h1>" in state["html"]
    assert "x()" not in state["html"]

    res = env.client.post("/api/help/refresh")
    assert res.status_code == 200
    assert "<h1>Online Help</h1>" in res.json()["html"]


# ---------------------------------------------------------------------------
# Websocket
# ---------------------------------------------------------------------------


def test_websocket_snapshot_ping_and_events(env) -> None:
    ctx = env.app.state.ctx
    with env.client.websocket_connect("/api/ws") as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        data = snapshot["data"]
        assert {"status", "update", "help", "logs"} <= set(data)
        assert data["status"]["version"] == __version__
        assert data["update"]["phase"] == "idle"

        ws.send_json({"type": "ping"})
        pong = None
        for _ in range(20):
            msg = ws.receive_json()
            if msg["type"] == "pong":
                pong = msg
                break
        assert pong is not None and "time" in pong["data"]

        ctx.events.publish("toast", {"kind": "info", "key": "TOAST_BROWSER_STARTING"})
        toast = None
        for _ in range(20):
            msg = ws.receive_json()
            if msg["type"] == "toast":
                toast = msg
                break
        assert toast is not None
        assert toast["data"]["key"] == "TOAST_BROWSER_STARTING"

        # Invalid client frames are ignored, the socket keeps working
        ws.send_text("not json")
        ws.send_json({"type": "ping"})
        pong = None
        for _ in range(20):
            msg = ws.receive_json()
            if msg["type"] == "pong":
                pong = msg
                break
        assert pong is not None


def test_websocket_broadcast_json_serialisable(env) -> None:
    """Events published by background threads reach connected websocket clients."""
    with env.client.websocket_connect("/api/ws") as ws:
        assert ws.receive_json()["type"] == "snapshot"
        worker = threading.Thread(
            target=env.app.state.ctx.events.publish, args=("log", {"level": "INFO", "message": "hello"})
        )
        worker.start()
        worker.join(timeout=2.0)
        for _ in range(20):
            msg = ws.receive_json()
            if msg["type"] == "log":
                break
        else:  # pragma: no cover
            pytest.fail("log event was not delivered")
        assert msg["data"]["message"] == "hello"
        # Ensure payloads stay JSON serialisable
        json.dumps(msg)

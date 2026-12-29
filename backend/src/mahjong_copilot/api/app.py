"""FastAPI application: REST control API + websocket event stream.

Every route lives under ``/api``. If a built frontend (``frontend/dist``) is available it is
served from ``/`` so the backend can also be used standalone from a browser.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __version__
from ..config import GAME_MODES, MODEL_TYPES, ConfigStore, Settings, SettingsPatch
from ..errors import ApiError, ConfigError
from ..game.ui import GameClientType
from ..i18n import available_languages, load_locales
from ..logging_setup import log_file_path, log_ring, setup_logging
from ..manager import BotManager
from ..paths import data_dir, logs_dir, models_dir
from ..platform_utils import open_in_os
from ..updater import WEBSITE, Updater
from .events import EventBus


@dataclass
class AppContext:
    """Objects shared by all request handlers."""

    store: ConfigStore
    events: EventBus
    manager: BotManager
    updater: Updater
    exit_callback: Callable[[], None] | None = None
    log_unsubscribe: Callable[[], None] | None = None

    def request_exit(self) -> None:
        if self.exit_callback is not None:
            loop = asyncio.get_running_loop()
            loop.call_later(0.25, self.exit_callback)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _resolve_static_dir(explicit: str | os.PathLike[str] | None = None) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("MC_STATIC_DIR")
    if env:
        candidates.append(Path(env))
    # Repository layout: <repo>/backend/src/mahjong_copilot/api/app.py -> <repo>/frontend/dist
    here = Path(__file__).resolve()
    if len(here.parents) > 4:
        candidates.append(here.parents[4] / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _describe_validation_error(exc: RequestValidationError) -> str:
    parts: list[str] = []
    for error in exc.errors()[:4]:
        loc = ".".join(str(x) for x in error.get("loc", ()) if x not in ("body", "query", "path"))
        msg = str(error.get("msg", "invalid"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "Invalid request"


def create_app(
    *,
    store: ConfigStore | None = None,
    static_dir: str | os.PathLike[str] | None = None,
    log_file: bool = True,
    console_logging: bool = True,
    start_manager: bool = True,
    exit_callback: Callable[[], None] | None = None,
) -> FastAPI:
    """Build the FastAPI application.

    ``store`` / ``static_dir`` / ``exit_callback`` can be injected for tests; the defaults are
    production behaviour.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        setup_logging(console=console_logging, file=log_file)
        cfg = store or ConfigStore()
        events = EventBus()
        events.bind()

        manager = BotManager(cfg, events)
        updater = Updater(str(cfg.settings.update_url), on_event=events.publish)
        cb = exit_callback if exit_callback is not None else getattr(app.state, "exit_callback", None)
        ctx = AppContext(store=cfg, events=events, manager=manager, updater=updater, exit_callback=cb)
        ctx.log_unsubscribe = log_ring().add_sink(lambda entry: events.publish("log", entry))
        app.state.ctx = ctx

        from ..logging_setup import LOGGER

        LOGGER.info("Backend %s starting on Python %s (%s)", __version__, sys.version.split()[0], sys.platform)
        updater.start_help_load()
        if start_manager:
            manager.start()
        try:
            yield
        finally:
            if ctx.log_unsubscribe is not None:
                ctx.log_unsubscribe()
            await updater.aclose()
            if start_manager:
                await manager.stop()
            else:
                await manager.automation.shutdown()
                with contextlib.suppress(Exception):
                    await manager.browser.stop()
                with contextlib.suppress(Exception):
                    manager.mitm_server.stop()
                bot = manager.bot
                manager.bot = None
                if bot is not None:
                    with contextlib.suppress(Exception):
                        await asyncio.to_thread(bot.close)
            events.close()
            LOGGER.info("Backend stopped.")

    app = FastAPI(title="Mahjong Copilot", version=__version__, lifespan=lifespan)
    if exit_callback is not None:
        app.state.exit_callback = exit_callback

    # -- error handlers ----------------------------------------------------

    @app.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "detail": exc.detail}},
        )

    @app.exception_handler(ConfigError)
    async def _config_error_handler(_request: Request, exc: ConfigError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "ERR_INVALID_REQUEST", "detail": str(exc)}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "ERR_INVALID_REQUEST", "detail": _describe_validation_error(exc)}},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "ERR_NOT_FOUND" if exc.status_code == 404 else "ERR_INVALID_REQUEST"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "detail": str(exc.detail)}},
        )

    # -- meta / settings ---------------------------------------------------

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/meta")
    async def meta(request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        locales = load_locales()
        active = ctx.store.settings.lan()
        return {
            "version": __version__,
            "platform": sys.platform,
            "website": WEBSITE,
            "dataDir": str(data_dir()),
            "modelsDir": str(models_dir()),
            "logsDir": str(logs_dir()),
            "logFile": str(log_file_path) if log_file_path is not None else None,
            "locales": [locales[code].to_api() for code in available_languages()],
            "locale": active.to_api(),
            "modelTypes": list(MODEL_TYPES),
            "gameModes": list(GAME_MODES),
            "updateSupported": ctx.updater.supported,
            "exitSupported": ctx.exit_callback is not None or getattr(request.app.state, "exit_callback", None) is not None,
        }

    @app.get("/api/settings")
    async def get_settings(request: Request) -> dict[str, Any]:
        return _ctx(request).store.settings.model_dump()

    def _apply_settings(ctx: AppContext, old: Settings, new: Settings, restart: bool, reload: bool) -> None:
        if old.update_url != new.update_url:
            ctx.updater.set_update_url(str(new.update_url))
        ctx.manager.on_settings_changed(old, new, restart, reload)

    @app.patch("/api/settings")
    async def patch_settings(patch: SettingsPatch, request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        old = ctx.store.settings
        new, restart_required, bot_reload_required = ctx.store.update(patch)
        _apply_settings(ctx, old, new, restart_required, bot_reload_required)
        return {
            "settings": new.model_dump(),
            "restartRequired": restart_required,
            "botReloadRequired": bot_reload_required,
        }

    @app.post("/api/settings/reset")
    async def reset_settings(request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        old = ctx.store.settings
        new, restart_required, bot_reload_required = ctx.store.replace(Settings())
        _apply_settings(ctx, old, new, restart_required, bot_reload_required)
        return {
            "settings": new.model_dump(),
            "restartRequired": restart_required,
            "botReloadRequired": bot_reload_required,
        }

    # -- status / controls -------------------------------------------------

    @app.get("/api/status")
    async def status(request: Request) -> dict[str, Any]:
        return _ctx(request).manager.get_status()

    @app.post("/api/browser/start")
    async def start_browser(request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        manager = ctx.manager
        if manager.browser.is_running():
            raise ApiError("ERR_BROWSER_RUNNING", status_code=409)
        if manager.get_game_client_type() == GameClientType.PROXY:
            raise ApiError("ERR_PROXY_CLIENT_ACTIVE", status_code=409)
        manager.start_browser()
        return {"starting": True}

    @app.post("/api/browser/stop")
    async def stop_browser(request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        ctx.manager.cancel_browser_start()
        await ctx.manager.browser.stop()
        return {"stopped": True}

    @app.post("/api/bot/reload")
    async def reload_bot(request: Request) -> dict[str, Any]:
        ctx = _ctx(request)
        await ctx.manager.reload_bot_now()
        return ctx.manager.get_status()

    # -- logs / files ------------------------------------------------------

    @app.get("/api/logs")
    async def logs(limit: int = Query(default=200, ge=1, le=400)) -> dict[str, Any]:
        return {"records": log_ring().snapshot(limit)}

    @app.get("/api/models")
    async def list_models() -> dict[str, Any]:
        folder = models_dir()
        entries: list[dict[str, Any]] = []
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append(
                {
                    "name": path.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                }
            )
        return {"dir": str(folder), "files": entries}

    @app.post("/api/open/{target}")
    async def open_target(target: str, request: Request) -> dict[str, Any]:
        _ctx(request)
        if target == "models":
            path = models_dir()
        elif target == "logs":
            path = logs_dir()
        elif target == "logfile":
            path = log_file_path or logs_dir()
        elif target == "data":
            path = data_dir()
        else:
            raise ApiError("ERR_NOT_FOUND", detail=target, status_code=404)
        opened = await asyncio.to_thread(open_in_os, path)
        return {"opened": opened, "path": str(path)}

    # -- update / help -----------------------------------------------------

    @app.get("/api/update")
    async def update_state(request: Request) -> dict[str, Any]:
        return _ctx(request).updater.state().model_dump(mode="json")

    @app.post("/api/update/check")
    async def update_check(request: Request) -> dict[str, Any]:
        state = await _ctx(request).updater.check()
        return state.model_dump(mode="json")

    @app.post("/api/update/download")
    async def update_download(request: Request) -> dict[str, Any]:
        state = _ctx(request).updater.start_prepare()
        return state.model_dump(mode="json")

    @app.post("/api/update/install")
    async def update_install(request: Request) -> dict[str, Any]:
        await _ctx(request).updater.install()
        return {"installing": True}

    @app.get("/api/help")
    async def help_state(request: Request) -> dict[str, Any]:
        return _ctx(request).updater.help_state()

    @app.post("/api/help/refresh")
    async def help_refresh(request: Request) -> dict[str, Any]:
        return await _ctx(request).updater.reload_help()

    @app.post("/api/app/exit")
    async def app_exit(request: Request) -> dict[str, Any]:
        _ctx(request).request_exit()
        return {"exiting": True}

    # -- websocket ---------------------------------------------------------

    @app.websocket("/api/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        ctx: AppContext = websocket.app.state.ctx
        await websocket.accept()
        queue = ctx.events.subscribe()
        send_lock = asyncio.Lock()

        async def send(payload: dict[str, Any]) -> None:
            async with send_lock:
                await websocket.send_json(payload)

        async def sender() -> None:
            while True:
                payload = await queue.get()
                await send(payload)

        sender_task = asyncio.create_task(sender(), name="WSSender")
        try:
            await send(
                {
                    "type": "snapshot",
                    "data": {
                        "status": ctx.manager.get_status(),
                        "update": ctx.updater.state().model_dump(mode="json"),
                        "help": ctx.updater.help_state(),
                        "logs": log_ring().snapshot(100),
                    },
                }
            )
            while True:
                try:
                    message = await websocket.receive_json()
                except WebSocketDisconnect:
                    break
                except ValueError:
                    continue
                if isinstance(message, dict) and message.get("type") == "ping":
                    await send({"type": "pong", "data": {"time": time.time()}})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            from ..logging_setup import LOGGER

            LOGGER.debug("Websocket closed: %s", exc)
        finally:
            sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sender_task
            ctx.events.unsubscribe(queue)

    # -- optional static frontend -----------------------------------------

    resolved_static = _resolve_static_dir(static_dir)
    if resolved_static is not None:
        app.mount("/", StaticFiles(directory=str(resolved_static), html=True), name="web")

    # Expose for ASGI servers / tests
    app.state.static_dir = resolved_static
    return app

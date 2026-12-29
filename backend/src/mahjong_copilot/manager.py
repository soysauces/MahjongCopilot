"""BotManager: coordinates the MITM bridge, game session, AI bot, browser and automation.

The manager runs as a single asyncio task on the API event loop. It is event driven: it
sleeps until a websocket message arrives (forwarded by the MITM thread) or the next
housekeeping tick is due, feeds messages to the current :class:`GameSession` (bot inference
runs in a worker thread so the API stays responsive), triggers autoplay and keeps the
browser HUD overlay in sync.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING, Any

from . import __version__
from .bots import Bot, create_bot
from .config import ConfigStore, Settings
from .errors import ApiError, MitmCertNotInstalled, MitmServiceError, describe_error
from .game.automation import END_GAME, JOIN_GAME, Automation
from .game.browser import GameBrowser
from .game.guide import build_guide
from .game.session import GameSession
from .game.ui import GameClientType, UiState
from .i18n import LocaleBundle
from .logging_setup import LOGGER
from .net.mitm import HTTP, SOCKS5, MitmController, WSMessage, WsType
from .net.proxinject import ProxyInjector
from .protocol.liqi import LiqiMethod, LiqiProtocol, MsgType

if TYPE_CHECKING:  # pragma: no cover
    from .api.events import EventBus

METHODS_TO_IGNORE = frozenset(
    [
        LiqiMethod.checkNetworkDelay,
        LiqiMethod.heartbeat,
        LiqiMethod.loginBeat,
        LiqiMethod.fetchAccountActivityData,
        LiqiMethod.fetchServerTime,
    ]
)


class BotManager:
    """Owns the bridge, bot, browser and automation for one application instance."""

    #: period of the housekeeping tick: bridge health, HUD sync, automation retries and
    #: the status broadcast (seconds). Everything else is driven by incoming messages.
    TICK_INTERVAL = 0.5

    def __init__(self, store: ConfigStore, events: EventBus | None = None) -> None:
        self.store = store
        self.events = events

        st = store.settings
        self.game_state: GameSession | None = None
        self.liqi_parser = LiqiProtocol()
        self.mitm_server = MitmController()
        self.proxy_injector = ProxyInjector()
        self.browser = GameBrowser(st.browser_width, st.browser_height)
        self.automation = Automation(self.browser, lambda: self.store.settings)
        self.bot: Bot | None = None

        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._inbox: asyncio.Queue[WSMessage] = asyncio.Queue()
        self._browser_start_task: asyncio.Task[None] | None = None

        self.lobby_flow_id: str | None = None
        self.game_flow_id: str | None = None

        self._bot_need_update = True
        self.is_loading_bot = False
        self.main_thread_exception: BaseException | None = None
        self.game_exception: BaseException | None = None
        self.restart_required = False

        self._loop_lag_ms = 0.0

    # ------------------------------------------------------------------
    # Properties / helpers
    # ------------------------------------------------------------------

    @property
    def settings(self) -> Settings:
        return self.store.settings

    def _notify(self, event: str, data: Any) -> None:
        if self.events is not None:
            self.events.publish(event, data)

    def _toast(self, level: str, key: str, detail: str = "") -> None:
        self._notify("toast", {"level": level, "key": key, "detail": detail})

    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def is_in_game(self) -> bool:
        return self.game_state is not None

    def get_game_info(self):
        """Snapshot of the current round, or None."""
        if self.game_state is None:
            return None
        return self.game_state.get_game_info()

    def is_game_syncing(self) -> bool:
        if self.game_state is not None:
            return bool(self.game_state.is_ms_syncing)
        return False

    def get_game_error(self) -> BaseException | None:
        return self.game_exception

    def get_game_client_type(self) -> GameClientType | None:
        if self.browser.is_running():
            return GameClientType.PLAYWRIGHT
        if self.lobby_flow_id or self.game_flow_id:
            return GameClientType.PROXY
        return None

    def is_browser_zoom_off(self) -> bool:
        if self.browser.is_page_normal():
            zoom = self.browser.zoomlevel_check
            if zoom is not None and abs(zoom - 1) > 0.001:
                return True
        return False

    def is_bot_created(self) -> bool:
        return self.bot is not None

    def is_bot_calculating(self) -> bool:
        return bool(self.game_state and self.game_state.is_bot_calculating)

    def get_pending_reaction(self) -> dict[str, Any] | None:
        if self.game_state is None:
            return None
        return self.game_state.get_pending_reaction()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the manager task on the running event loop."""
        if self.is_running():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(), name="BotManager")

    async def stop(self) -> None:
        """Stop the manager task and release all resources."""
        self._stop_event.set()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10.0)
            except TimeoutError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            except asyncio.CancelledError:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            except Exception:
                pass

    async def _run(self) -> None:
        try:
            await self._start_services()
            if self.store.settings.auto_launch_browser:
                self.start_browser()
            next_tick = time.monotonic()
            while not self._stop_event.is_set():
                timeout = max(0.0, next_tick - time.monotonic())
                msg: WSMessage | None = None
                with contextlib.suppress(TimeoutError):
                    msg = await asyncio.wait_for(self._inbox.get(), timeout=timeout)
                if msg is not None:
                    try:
                        await self._process_msg(msg)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        LOGGER.error("Error processing msg: %s", exc, exc_info=True)
                        self.game_exception = exc
                    if self.browser.is_overlay_working():
                        with contextlib.suppress(Exception):
                            await self._update_overlay()
                now = time.monotonic()
                if now >= next_tick:
                    self._loop_lag_ms = max(0.0, (now - next_tick) * 1000.0)
                    next_tick = now + self.TICK_INTERVAL
                    await self._loop_pre_msg()
                    await self._loop_post_msg()
                    self._emit_status_now()
        except asyncio.CancelledError:
            LOGGER.info("Bot manager task cancelled")
        except Exception as exc:
            self.main_thread_exception = exc
            LOGGER.error("Bot Manager main loop exception: %s", exc, exc_info=True)
            self._toast("error", "MAIN_THREAD_ERROR", str(exc))
        finally:
            await self._shutdown()

    async def _shutdown(self) -> None:
        LOGGER.info("Shutting down...")
        task = self._browser_start_task
        self._browser_start_task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        with contextlib.suppress(Exception):
            await self.automation.shutdown()
        LOGGER.info("Shutting down browser")
        with contextlib.suppress(Exception):
            await self.browser.stop()
        LOGGER.info("Shutting down MITM")
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self.mitm_server.stop)
        if self.proxy_injector.is_running():
            LOGGER.info("Shutting down proxy injector")
            with contextlib.suppress(Exception):
                await asyncio.to_thread(self.proxy_injector.stop, True)
        bot = self.bot
        self.bot = None
        if bot is not None:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(bot.close)
        LOGGER.info("Bot manager stopped.")

    async def _start_services(self) -> None:
        """Start the MITM bridge, install its certificate and start proxy injection."""
        st = self.store.settings
        # proxy injection requires socks5, which disables the upstream proxy
        if st.enable_proxinject:
            mode = SOCKS5
            LOGGER.debug("Enabling proxyinject requires socks5, and it disables upstream proxy")
        else:
            mode = HTTP

        loop = asyncio.get_running_loop()

        def sink(msg: WSMessage) -> None:
            with contextlib.suppress(RuntimeError):  # loop closed while shutting down
                loop.call_soon_threadsafe(self._inbox.put_nowait, msg)

        self.mitm_server.start(st.mitm_port, mode, st.upstream_proxy or None, sink)
        ready = await asyncio.to_thread(self.mitm_server.wait_ready, 10.0)
        if not ready:
            LOGGER.error("MITM server did not start in time")
        cert_ok = await asyncio.to_thread(self.mitm_server.install_mitm_cert, 6.0)
        if not cert_ok:
            self.main_thread_exception = MitmCertNotInstalled(str(self.mitm_server.cert_file))
            self._toast("error", "MITM_CERT_NOT_INSTALLED", str(self.mitm_server.cert_file))

        if st.enable_proxinject:
            self.proxy_injector.start(st.inject_process_name, "127.0.0.1", st.mitm_port)

    # ------------------------------------------------------------------
    # Browser
    # ------------------------------------------------------------------

    def start_browser(self) -> None:
        """Launch the built-in browser in the background (non-blocking)."""
        task = self._browser_start_task
        if task is not None and not task.done():
            return
        self._browser_start_task = asyncio.create_task(self._start_browser_impl(), name="StartBrowser")

    async def _start_browser_impl(self) -> None:
        st = self.store.settings
        proxy = self.mitm_server.proxy_str
        if not proxy:
            LOGGER.error("Cannot start browser: the bridge is not running")
            self._toast("error", "MITM_SERVER_ERROR")
            return
        self._toast("info", "TOAST_BROWSER_STARTING")
        ok = await self.browser.start(
            st.ms_url,
            proxy,
            st.browser_width,
            st.browser_height,
            st.enable_chrome_ext,
        )
        if not ok:
            self._toast("error", "BROWSER_LAUNCH_ERROR", self.browser.last_error or "")

    def cancel_browser_start(self) -> None:
        """Cancel an in-flight browser launch (does not close an already running browser)."""
        task = self._browser_start_task
        self._browser_start_task = None
        if task is not None and not task.done():
            task.cancel()

    # ------------------------------------------------------------------
    # Settings / control API used by the REST layer
    # ------------------------------------------------------------------

    def request_bot_reload(self) -> None:
        """Mark the bot for reload; applied when no game is in progress."""
        self._bot_need_update = True
        if self.is_in_game():
            self._toast("info", "ERR_MODEL_IN_GAME")
        else:
            self._toast("info", "TOAST_MODEL_RELOADING")

    async def reload_bot_now(self) -> None:
        """Force a bot reload when not in game (used by the 'Reload model' button)."""
        if self.is_in_game():
            raise ApiError("ERR_MODEL_IN_GAME", status_code=409)
        self._bot_need_update = False
        await self._create_bot(warmup=True)
        self._emit_status_now()

    def on_settings_changed(
        self,
        old: Settings,
        new: Settings,
        restart_required: bool,
        bot_reload_required: bool,
    ) -> None:
        """React to a settings change made through the API."""
        if bot_reload_required:
            self.request_bot_reload()
        if old.enable_automation != new.enable_automation:
            if new.enable_automation:
                LOGGER.debug("Bot Manager enabling automation")
                self.automation.decide_lobby_action()
            else:
                LOGGER.debug("Bot Manager disabling automation")
                self.automation.stop_previous()
        if old.auto_join_game and not new.auto_join_game:
            LOGGER.debug("Disabling Auto Join")
            info = self.automation.running_task_info()
            if info is not None and info[0] in (JOIN_GAME, END_GAME):
                self.automation.stop_previous()
        if restart_required:
            self.restart_required = True
            self._toast("info", "RESTART_REQUIRED_DESC")

    # ------------------------------------------------------------------
    # Main loop helpers
    # ------------------------------------------------------------------

    async def _loop_pre_msg(self) -> None:
        if self._bot_need_update and not self.is_in_game():
            self._bot_need_update = False
            await self._create_bot()

    async def _create_bot(self, *, warmup: bool = False) -> None:
        """Create the Bot object based on settings (blocking work runs in a thread).

        Heavy model weights are loaded lazily on the first game; ``warmup`` forces them to be
        loaded right away (used by the explicit "Reload model" action).
        """
        old = self.bot
        self.bot = None
        self.is_loading_bot = True
        try:
            settings = self.store.settings
            bot = await asyncio.to_thread(create_bot, settings, self._persist_mjapi_settings)
            if warmup:
                await asyncio.to_thread(bot.warmup)
            self.bot = bot
            self.game_exception = None
            LOGGER.info("Created bot: %s. Supported Modes: %s", bot.name, bot.supported_modes)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOGGER.warning("Failed to create bot: %s", exc, exc_info=True)
            self.bot = None
            self.game_exception = exc
            info = describe_error(exc)
            self._toast("error", info["key"] or "MODEL_ERROR", info["detail"])
        finally:
            self.is_loading_bot = False
        if old is not None and old is not self.bot:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(old.close)

    def _persist_mjapi_settings(self, changes: dict[str, Any]) -> None:
        self.store.apply_internal(**changes)

    async def _loop_post_msg(self) -> None:
        # 1. bridge health
        if self.mitm_server.is_running() is False:
            if not isinstance(self.game_exception, MitmServiceError):
                err = self.mitm_server.start_error
                self.game_exception = MitmServiceError(
                    f"MITM server stopped{f': {err}' if err else ''}"
                )
        elif isinstance(self.game_exception, MitmServiceError):
            self.game_exception = None

        # 2. HUD overlay on/off
        if self.browser.is_page_normal():
            overlay_enabled = self.store.settings.enable_overlay
            if overlay_enabled and not self.browser.is_overlay_working():
                LOGGER.debug("Bot manager attempting to turn on browser overlay")
                with contextlib.suppress(Exception):
                    await self.browser.start_overlay()
            elif not overlay_enabled and self.browser.is_overlay_working():
                LOGGER.debug("Bot manager turning off browser overlay")
                with contextlib.suppress(Exception):
                    await self.browser.stop_overlay()

        # 3. retry pending automation
        self.automation.automate_retry_pending(self.game_state)

        # 4. lobby automation
        if not self.game_exception:
            self.automation.decide_lobby_action()

        # 5. overlay content (identical updates are skipped inside GameBrowser)
        if self.browser.is_page_normal() and self.browser.is_overlay_working():
            with contextlib.suppress(Exception):
                await self._update_overlay()

    async def _update_overlay(self) -> None:
        locale = self.store.settings.lan()
        reaction = self.get_pending_reaction()
        if reaction:
            guide = build_guide(reaction, 3, locale)
            options = [(o.label, o.probability) for o in guide.options]
            await self.browser.overlay_update_guidance(guide.text, locale.t("OPTIONS_TITLE"), options)
        else:
            await self.browser.overlay_clear_guidance()
        await self.browser.overlay_set_status(self.overlay_status_text(locale))

    def overlay_status_text(self, locale: LocaleBundle | None = None) -> str:
        """Bottom-left HUD text (app title, model, autoplay and status lines)."""
        if locale is None:
            locale = self.store.settings.lan()
        t = locale.t
        st = self.store.settings
        text = "😸" + t("APP_TITLE")

        if self.is_bot_created():
            model_text = "🤖" + t("MODEL") + ": " + st.model_type
        else:
            model_text = "🤖" + t("MODEL_NOT_LOADED")

        if st.enable_automation:
            autoplay_text = "✅" + t("AUTOPLAY") + ": " + t("ON")
        else:
            autoplay_text = "⬛" + t("AUTOPLAY") + ": " + t("OFF")
        if self.automation.is_running_execution():
            autoplay_text += "🖱️⏳"

        if self.main_thread_exception:
            line = "❌" + t("MAIN_THREAD_ERROR")
        elif self.game_exception:
            line = "❌" + t("GAME_ERROR")
        elif self.is_browser_zoom_off():
            line = "❌" + t("CHECK_ZOOM")
        elif self.is_game_syncing():
            line = "⏳" + t("SYNCING")
        elif self.is_bot_calculating():
            line = "⏳" + t("CALCULATING")
        elif self.is_in_game():
            line = "▶️" + t("GAME_RUNNING")
        else:
            line = "🟢" + t("READY_FOR_GAME")
        return "\n".join((text, model_text, autoplay_text, line))

    # ------------------------------------------------------------------
    # Message processing
    # ------------------------------------------------------------------

    async def _process_msg(self, msg: WSMessage) -> None:
        if msg.type == WsType.START:
            LOGGER.debug("Websocket Flow started: %s", msg.flow_id)
            return

        if msg.type == WsType.END:
            LOGGER.debug("Websocket Flow ended: %s", msg.flow_id)
            if msg.flow_id == self.game_flow_id:
                LOGGER.info("Game flow ended. processing end game")
                await self._process_end_game()
                self.game_flow_id = None
            if msg.flow_id == self.lobby_flow_id:
                LOGGER.info("Lobby flow ended.")
                self.lobby_flow_id = None
                self.automation.on_exit_lobby()
            return

        if msg.type != WsType.MESSAGE or not msg.content:
            return

        try:
            liqimsg = self.liqi_parser.parse(msg.content)
        except Exception as exc:
            LOGGER.warning("Failed to parse liqi msg: %s\nError: %s", msg.content, exc)
            return
        if liqimsg is None:
            return

        liqi_id = liqimsg.get("id")
        liqi_type = liqimsg.get("type")
        liqi_method = liqimsg.get("method")

        if liqi_method in METHODS_TO_IGNORE:
            return

        if (liqi_type, liqi_method) == (MsgType.RES, LiqiMethod.oauth2Login):
            if self.lobby_flow_id is None:
                LOGGER.info("Lobby login done. lobby flow ID = %s", msg.flow_id)
                self.lobby_flow_id = msg.flow_id
                self.automation.on_lobby_login(liqimsg)
            else:
                LOGGER.warning(
                    "Lobby flow exists %s, ignoring new lobby flow %s", self.lobby_flow_id, msg.flow_id
                )
            return

        if (liqi_type, liqi_method) == (MsgType.REQ, LiqiMethod.authGame):
            if self.game_flow_id is None:
                LOGGER.info("Game Started. Game Flow ID=%s", msg.flow_id)
                self.game_flow_id = msg.flow_id
                self.automation.on_enter_game()
                if self.bot is None:
                    self.game_state = None
                    LOGGER.error("Game started but no AI bot is loaded: %s", self.game_exception)
                    return
                session = GameSession(self.bot)
                await asyncio.to_thread(session.input, liqimsg)
                self.game_state = session
                self.game_exception = None
            else:
                LOGGER.warning(
                    "Game flow %s already started. ignoring new game flow %s",
                    self.game_flow_id, msg.flow_id,
                )
            return

        if self.game_flow_id is not None and msg.flow_id == self.game_flow_id:
            if self.game_state is None:
                return
            LOGGER.debug("Game msg: %s", liqimsg)
            reaction = await asyncio.to_thread(self.game_state.input, liqimsg)
            if reaction:
                self._do_automation(reaction)
            else:
                self._process_idle_automation(liqimsg)
            return

        if self.lobby_flow_id is not None and msg.flow_id == self.lobby_flow_id:
            LOGGER.debug(
                "Lobby msg(suppressed): id=%s, type=%s, method=%s, len=%d",
                liqi_id, liqi_type, liqi_method, len(str(liqimsg)),
            )
            return

        LOGGER.debug("Other msg (ignored): %s", liqimsg)

    def _process_idle_automation(self, liqimsg: dict[str, Any]) -> None:
        liqi_method = liqimsg.get("method")
        if liqi_method == LiqiMethod.NotifyGameBroadcast:
            data = liqimsg.get("data") or {}
            if self.game_state is not None and data.get("seat") != self.game_state.seat:
                self.automation.automate_send_emoji()
        else:
            self.automation.automate_idle_mouse_move(0.05)

    async def _process_end_game(self) -> None:
        self.game_state = None
        self.game_exception = None
        with contextlib.suppress(Exception):
            await self.browser.overlay_clear_guidance()
        self.automation.on_end_game()

    def _do_automation(self, reaction: dict[str, Any]) -> bool:
        if not reaction:
            return False
        try:
            return self.automation.automate_action(reaction, self.game_state)  # type: ignore[arg-type]
        except Exception as exc:
            LOGGER.error(
                "Failed to automate action for %s: %s", reaction.get("type"), exc, exc_info=True
            )
            return False

    # ------------------------------------------------------------------
    # Status snapshot
    # ------------------------------------------------------------------

    def get_status(self) -> dict[str, Any]:
        """Everything the UI needs for its dashboard, as a JSON-serializable dict."""
        st = self.store.settings
        locale = st.lan()
        gi = self.get_game_info()
        pending = self.get_pending_reaction()
        guide = None
        if pending is not None:
            try:
                guide = build_guide(pending, 3, locale).model_dump()
            except Exception as exc:
                LOGGER.debug("Cannot build guide: %s", exc)

        bot = self.bot
        client_type = self.get_game_client_type()
        task_info = self.automation.running_task_info()
        status_text, status_level = self._status_summary(locale, gi)
        return {
            "version": __version__,
            "manager_running": self.is_running(),
            "loop_lag_ms": self.loop_lag_ms,
            "in_game": self.is_in_game(),
            "game_syncing": self.is_game_syncing(),
            "bot_calculating": self.is_bot_calculating(),
            "bot": {
                "created": bot is not None,
                "loading": self.is_loading_bot,
                "name": bot.name if bot else None,
                "info": bot.info_str if bot else None,
                "supported_modes": [m.value for m in bot.supported_modes] if bot else [],
            },
            "client_type": client_type.value if client_type is not None else None,
            "browser": {
                "running": self.browser.is_running(),
                "page_normal": self.browser.is_page_normal(),
                "overlay_working": self.browser.is_overlay_working(),
                "zoom_off": self.is_browser_zoom_off(),
                "title": self.browser.page_title,
                "last_error": self.browser.last_error,
            },
            "bridge": {
                "running": self.mitm_server.is_running(),
                "proxy": self.mitm_server.proxy_str,
                "port": st.mitm_port,
                "cert_file": str(self.mitm_server.cert_file),
            },
            "proxy_inject_running": self.proxy_injector.is_running(),
            "ui_state": self.automation.ui_state.name.lower(),
            "automation": {
                "running": task_info is not None,
                "task": task_info[0] if task_info else None,
                "desc": task_info[1] if task_info else None,
            },
            "game_info": gi.model_dump() if gi is not None else None,
            "guide": guide,
            "status": {"level": status_level, "text": status_text},
            "errors": {
                "main": self._error_info(self.main_thread_exception, locale),
                "game": self._error_info(self.game_exception, locale),
            },
            "restart_required": self.restart_required,
        }

    def _status_summary(self, locale: LocaleBundle, gi: Any) -> tuple[str, str]:
        """Localized overall status line and a level hint (ok/error/warn/ready/idle)."""
        t = locale.t
        if self.main_thread_exception:
            return self._error_text(self.main_thread_exception, locale), "error"
        if self.game_exception:
            return self._error_text(self.game_exception, locale), "error"
        if self.is_browser_zoom_off():
            return t("BROWSER_ZOOM_OFF"), "error"
        if self.is_in_game():
            info = t("GAME_RUNNING")
            if self.is_game_syncing():
                return info + " - " + t("SYNCING"), "ok"
            if gi is not None and gi.bakaze:
                round_str = (
                    f"{locale.mjai(gi.bakaze)} {gi.kyoku} {t('KYOKU')} {gi.honba} {t('HONBA')}"
                )
                return info + " - " + round_str, "ok"
            return info + " - " + t("GAME_STARTING"), "ok"
        state_dict = {
            UiState.MAIN_MENU: t("MAIN_MENU"),
            UiState.GAME_ENDING: t("GAME_ENDING"),
            UiState.NOT_RUNNING: t("GAME_NOT_RUNNING"),
        }
        return t("READY_FOR_GAME") + " - " + state_dict.get(self.automation.ui_state, ""), "ready"

    @staticmethod
    def _error_text(exc: BaseException, locale: LocaleBundle) -> str:
        info = describe_error(exc)
        key = info["key"]
        detail = info["detail"]
        if not key:
            return detail or exc.__class__.__name__
        base = locale.t(key)
        if key in ("MODEL_NOT_SUPPORT_MODE_ERROR", "CONNECTION_ERROR") and detail:
            return f"{base} {detail}" if key == "MODEL_NOT_SUPPORT_MODE_ERROR" else f"{base}: {detail}"
        return base

    def _error_info(self, exc: BaseException | None, locale: LocaleBundle) -> dict[str, str] | None:
        if exc is None:
            return None
        info = describe_error(exc)
        return {
            "key": info["key"],
            "detail": info["detail"],
            "text": self._error_text(exc, locale),
        }

    # ------------------------------------------------------------------
    # Status broadcasting
    # ------------------------------------------------------------------

    @property
    def loop_lag_ms(self) -> int:
        """How late the last housekeeping tick ran, in milliseconds (event-loop responsiveness)."""
        return int(self._loop_lag_ms)

    def _emit_status_now(self) -> None:
        # Building the status snapshot is wasted work when no UI is connected.
        if self.events is None or self.events.subscriber_count == 0:
            return
        self._notify("status", self.get_status())

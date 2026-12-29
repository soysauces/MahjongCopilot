"""Async Playwright controller for the built-in Majsoul browser client."""

from __future__ import annotations

import asyncio
import contextlib
from functools import lru_cache
from typing import Any

from ..logging_setup import LOGGER
from ..paths import browser_data_dir, chrome_ext_dir, resources_dir

_UNSET = object()


@lru_cache(maxsize=1)
def _overlay_script() -> str:
    """The HUD overlay script bundled with the package."""
    return (resources_dir() / "overlay.js").read_text(encoding="utf-8")


def _extension_dirs() -> list[str]:
    """Unpacked Chrome extensions placed in the ``chrome_ext`` data folder."""
    folder = chrome_ext_dir()
    return sorted(str(child.resolve()) for child in folder.iterdir() if child.is_dir())


class GameBrowser:
    """Controls a Chromium instance running the Majsoul web client.

    All methods are coroutines and must be awaited on the event loop that called :meth:`start`.
    """

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        self.last_error: str | None = None
        self.zoomlevel_check: float | None = None
        self._page_title: str | None = None

        self._playwright: Any = None
        self._context: Any = None
        self._page: Any = None
        self._monitor_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

        self._overlay_on = False
        self._last_guide: Any = _UNSET
        self._last_status: Any = _UNSET

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def is_running(self) -> bool:
        """True while a browser context is open."""
        return self._context is not None and self._page is not None

    def is_page_normal(self) -> bool:
        """True when the page is loaded and responsive."""
        return self._page is not None and self._page_title is not None

    def is_overlay_working(self) -> bool:
        """True when the HUD canvas is injected and active."""
        return self._page is not None and self._overlay_on

    @property
    def page_title(self) -> str | None:
        return self._page_title

    async def start(
        self,
        url: str,
        proxy: str | None = None,
        width: int | None = None,
        height: int | None = None,
        enable_chrome_ext: bool = False,
    ) -> bool:
        """Launch Chromium with a persistent profile and open ``url``.

        Returns ``True`` when the browser was launched (even if the initial navigation failed
        because of certificate issues). On failure ``last_error`` holds the reason.
        """
        async with self._lock:
            if self.is_running():
                LOGGER.info("Browser already running.")
                return True
            if width is not None and width > 0:
                self.width = int(width)
            if height is not None and height > 0:
                self.height = int(height)
            self.last_error = None
            self._page_title = None
            self.zoomlevel_check = None
            self._overlay_on = False
            self._last_guide = _UNSET
            self._last_status = _UNSET

            try:
                from playwright.async_api import async_playwright
            except Exception as exc:  # pragma: no cover - optional dependency
                self.last_error = f"Playwright is not available: {exc}"
                LOGGER.error(self.last_error)
                return False

            proxy_object = {"server": proxy} if proxy else None
            args = ["--noerrdialogs", "--no-sandbox"]
            if enable_chrome_ext:
                extensions = _extension_dirs()
                LOGGER.info("Chrome extensions loaded: %s", extensions)
                if extensions:
                    args += [
                        "--disable-extensions-except=" + ",".join(extensions),
                        "--load-extension=" + ",".join(extensions),
                    ]

            LOGGER.info("Starting Chromium, viewport=%dx%d, proxy=%s", self.width, self.height, proxy)
            try:
                self._playwright = await async_playwright().start()
                self._context = await self._playwright.chromium.launch_persistent_context(
                    user_data_dir=str(browser_data_dir()),
                    headless=False,
                    viewport={"width": self.width, "height": self.height},
                    proxy=proxy_object,
                    ignore_default_args=["--enable-automation"],
                    args=args,
                )
            except Exception as exc:
                self.last_error = str(exc)
                LOGGER.error("Failed to launch the browser: %s", exc, exc_info=True)
                await self._shutdown()
                return False

            try:
                self._page = await self._context.new_page()
                if self._page is not None:
                    self._page.set_default_timeout(10_000)
            except Exception as exc:
                self.last_error = str(exc)
                LOGGER.error("Failed to open a browser page: %s", exc, exc_info=True)
                await self._shutdown()
                return False

            try:
                await self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except Exception as exc:
                # Certificate / DNS errors are common here; the monitor will keep checking.
                LOGGER.error("Error opening page. Check if the certificate is installed.\n%s", exc)

            await self._refresh_page_info()
            self._monitor_task = asyncio.create_task(self._monitor(), name="BrowserMonitor")
            return True

    async def _refresh_page_info(self) -> None:
        page = self._page
        if page is None:
            return
        try:
            self._page_title = await page.title()
            self.zoomlevel_check = await page.evaluate("() => window.devicePixelRatio")
        except Exception as exc:
            LOGGER.debug("Cannot refresh page info: %s", exc)

    async def _monitor(self) -> None:
        """Periodically refresh page title / zoom and detect a closed browser."""
        try:
            while self._page is not None:
                await asyncio.sleep(1.0)
                page = self._page
                if page is None:
                    return
                try:
                    if page.is_closed():
                        LOGGER.info("Browser page was closed.")
                        break
                    self._page_title = await page.title()
                    self.zoomlevel_check = await page.evaluate("() => window.devicePixelRatio")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    LOGGER.warning("Page error %s. exiting browser.", exc)
                    break
        except asyncio.CancelledError:
            return
        # Page/context closed from outside: clean up everything.
        if self._page is not None:
            LOGGER.debug("Closing browser after page error.")
            await self._shutdown()

    async def stop(self) -> None:
        """Close the browser and release all resources."""
        async with self._lock:
            task = self._monitor_task
            self._monitor_task = None
            if task is not None and task is not asyncio.current_task():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            await self._shutdown()

    async def _shutdown(self) -> None:
        page, context, playwright = self._page, self._context, self._playwright
        self._page = None
        self._context = None
        self._playwright = None
        self._page_title = None
        self.zoomlevel_check = None
        self._overlay_on = False
        self._last_guide = _UNSET
        self._last_status = _UNSET

        if page is not None:
            try:
                if not page.is_closed():
                    await page.close()
            except Exception as exc:
                LOGGER.debug("Error closing page: %s", exc)
        if context is not None:
            try:
                await context.close()
            except Exception as exc:
                LOGGER.debug("Error closing browser context: %s", exc)
        if playwright is not None:
            with contextlib.suppress(Exception):
                await playwright.stop()

    # ------------------------------------------------------------------
    # Input
    # ------------------------------------------------------------------

    async def mouse_move(self, x: float, y: float, steps: int = 5) -> None:
        await self._page.mouse.move(x=float(x), y=float(y), steps=max(1, int(steps)))

    async def mouse_down(self) -> None:
        await self._page.mouse.down()

    async def mouse_up(self) -> None:
        await self._page.mouse.up()

    async def mouse_wheel(self, dx: float, dy: float) -> None:
        await self._page.mouse.wheel(dx, dy)

    # ------------------------------------------------------------------
    # HUD overlay
    # ------------------------------------------------------------------

    async def start_overlay(self) -> None:
        """Inject the HUD canvas into the game page (no-op if already active)."""
        page = self._page
        if page is None or self._overlay_on:
            return
        await page.evaluate(_overlay_script())
        await page.evaluate(
            "(size) => window.__mcOverlay.start(size.width, size.height)",
            {"width": self.width, "height": self.height},
        )
        self._overlay_on = True
        self._last_guide = _UNSET
        self._last_status = _UNSET

    async def stop_overlay(self) -> None:
        """Remove the HUD canvas from the game page."""
        page = self._page
        if page is None or not self._overlay_on:
            self._overlay_on = False
            return
        with contextlib.suppress(Exception):
            await page.evaluate("() => window.__mcOverlay && window.__mcOverlay.stop()")
        self._overlay_on = False
        self._last_guide = _UNSET
        self._last_status = _UNSET

    async def overlay_update_guidance(
        self, text: str, subtitle: str, options: list[tuple[str, float]]
    ) -> None:
        """Draw the AI recommendation box. Skips identical consecutive updates."""
        if not self.is_overlay_working():
            return
        key = (text, subtitle, tuple(options))
        if key == self._last_guide:
            return
        payload = {
            "text": text,
            "subtitle": subtitle,
            "options": [[label, f"{prob * 100:4.0f}%"] for label, prob in options],
        }
        await self._page.evaluate("(p) => window.__mcOverlay && window.__mcOverlay.showGuide(p)", payload)
        self._last_guide = key

    async def overlay_clear_guidance(self) -> None:
        """Clear the AI recommendation box."""
        if not self.is_overlay_working():
            return
        if self._last_guide is None:
            return
        await self._page.evaluate("() => window.__mcOverlay && window.__mcOverlay.clearGuide()")
        self._last_guide = None

    async def overlay_set_status(self, text: str) -> None:
        """Set the bottom-left status text (``None`` clears it). Skips identical updates."""
        if not self.is_overlay_working():
            return
        value = text or ""
        if value == self._last_status:
            return
        await self._page.evaluate("(t) => window.__mcOverlay && window.__mcOverlay.setStatus(t)", value)
        self._last_status = value

    # ------------------------------------------------------------------
    # Screenshots
    # ------------------------------------------------------------------

    async def screenshot(self, timeout_ms: int = 5000) -> bytes | None:
        """Capture the page viewport as PNG bytes, or ``None`` on failure."""
        if not self.is_page_normal():
            return None
        page = self._page
        if page is None:
            return None
        try:
            data: bytes = await page.screenshot(timeout=timeout_ms)
            return data
        except Exception as exc:
            LOGGER.error("Error taking screenshot: %s", exc)
            return None

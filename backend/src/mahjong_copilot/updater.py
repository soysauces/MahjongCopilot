"""Version check, update download and online help fetching.

The update protocol is compatible with the original MahjongCopilot update server:

* ``GET {update_url}/version`` returns the latest version string (e.g. ``0.6.1``).
* ``GET {update_url}/MahjongCopilot.zip`` returns a zip archive that is extracted over the
  application folder by a small restart script.

Self-update installation only makes sense for a packaged build (PyInstaller or Tauri), so
``install()`` raises :class:`ApiError` with ``ERR_UPDATE_UNSUPPORTED`` when running from source.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from . import __version__
from .errors import ApiError
from .logging_setup import LOGGER
from .paths import temp_dir, update_dir

WEBSITE = "https://mjcopilot.com"
HELP_PATH = "/help"
VERSION_FILE = "version"
UPDATE_FILE = "MahjongCopilot.zip"


class UpdatePhase(StrEnum):
    """Lifecycle of the updater."""

    IDLE = "idle"
    CHECKING = "checking"
    UP_TO_DATE = "up_to_date"
    AVAILABLE = "available"
    DOWNLOADING = "downloading"
    UNZIPPING = "unzipping"
    PREPARED = "prepared"
    ERROR = "error"


class UpdateState(BaseModel):
    """JSON-serializable snapshot of the updater."""

    phase: UpdatePhase = UpdatePhase.IDLE
    current_version: str = __version__
    latest_version: str | None = None
    progress: str = ""
    percent: float = 0.0
    error: str = ""
    supported: bool = True
    can_download: bool = False
    can_install: bool = False


def parse_version(value: str) -> tuple[int, ...] | None:
    """Parse a dotted version string into an int tuple (``None`` if malformed)."""
    parts: list[int] = []
    for part in value.strip().split("."):
        match = re.match(r"\d+", part.strip())
        if match is None:
            return None
        parts.append(int(match.group()))
    return tuple(parts) if parts else None


def is_newer_version(remote: str, local: str) -> bool:
    """True if ``remote`` is strictly newer than ``local`` (numeric dotted comparison)."""
    remote_parts = parse_version(remote)
    local_parts = parse_version(local)
    if remote_parts is None or local_parts is None:
        return False
    length = max(len(remote_parts), len(local_parts))
    remote_parts += (0,) * (length - len(remote_parts))
    local_parts += (0,) * (length - len(local_parts))
    return remote_parts > local_parts


def sanitize_help_html(html: str) -> str:
    """Remove scripts/navigation from fetched help HTML (same rules as the original app)."""
    remove_patterns = [
        r"<script[^>]*>.*?</script>",
        r"<meta[^>]*>",
        r"<title[^>]*>.*?</title>",
        r"<link[^>]*>",
        r"<img[^>]*>",
        r"<nav[^>]*>",
    ]
    for pattern in remove_patterns:
        html = re.sub(pattern, "", html, flags=re.DOTALL)
    return re.sub(r"<code[^>]*>(.*?)</code>", lambda m: f"<i>{m.group(1)}</i>", html, flags=re.DOTALL)


def is_update_supported() -> bool:
    """Whether ``install()`` can restart the app on this platform."""
    return sys.platform in ("win32", "darwin")


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


class Updater:
    """Checks for updates, downloads/unzips them and fetches the online help page."""

    def __init__(
        self,
        update_url: str,
        on_event: Callable[[str, Any], None] | None = None,
        exit_callback: Callable[[], None] | None = None,
        current_version: str | None = None,
    ) -> None:
        self.update_url = update_url.rstrip("/") + "/"
        self._on_event = on_event
        self._exit_callback = exit_callback
        self.current_version = current_version or __version__
        self.supported = is_update_supported()

        self._phase: UpdatePhase = UpdatePhase.IDLE
        self._latest_version: str | None = None
        self._progress: str = ""
        self._percent: float = 0.0
        self._error: str = ""

        self._task: asyncio.Task[None] | None = None
        self._help_task: asyncio.Task[None] | None = None
        self.help_html: str | None = None
        self.help_error: str | None = None
        self.help_loading: bool = False

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    @property
    def phase(self) -> UpdatePhase:
        return self._phase

    def state(self) -> UpdateState:
        return UpdateState(
            phase=self._phase,
            current_version=self.current_version,
            latest_version=self._latest_version,
            progress=self._progress,
            percent=round(self._percent, 1),
            error=self._error,
            supported=self.supported,
            can_download=self._phase == UpdatePhase.AVAILABLE and self.supported,
            can_install=self._phase == UpdatePhase.PREPARED and self.supported,
        )

    def _set_phase(self, phase: UpdatePhase, *, error: str = "") -> None:
        self._phase = phase
        self._error = error
        self._emit()

    def _emit(self) -> None:
        if self._on_event is not None:
            with contextlib.suppress(Exception):
                self._on_event("update", self.state().model_dump(mode="json"))

    def set_update_url(self, url: str) -> None:
        self.update_url = url.rstrip("/") + "/"

    # ------------------------------------------------------------------
    # Help page
    # ------------------------------------------------------------------

    def help_state(self) -> dict[str, Any]:
        return {
            "html": self.help_html,
            "error": self.help_error,
            "loading": self.help_loading,
        }

    def start_help_load(self) -> None:
        """Fetch the online help page in the background."""
        if self._help_task is not None and not self._help_task.done():
            return
        self.help_loading = True
        self._help_task = asyncio.create_task(self._load_help_impl(), name="HelpLoader")

    async def reload_help(self) -> dict[str, Any]:
        """Fetch the online help page and return its state."""
        task = self._help_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self.help_loading = True
        self._help_task = asyncio.create_task(self._load_help_impl(), name="HelpLoader")
        await asyncio.shield(self._help_task)
        return self.help_state()

    async def _load_help_impl(self) -> None:
        url = WEBSITE + HELP_PATH
        LOGGER.info("Loading help html from %s", url)
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
                response = await client.get(url)
                response.raise_for_status()
                self.help_html = sanitize_help_html(response.text)
            self.help_error = None
            LOGGER.info("Finished loading help html")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.help_error = str(exc)
            self.help_html = None
            LOGGER.warning("Failed to load help html from %s: %s", url, exc)
        finally:
            self.help_loading = False
            if self._on_event is not None:
                with contextlib.suppress(Exception):
                    self._on_event("help", self.help_state())

    # ------------------------------------------------------------------
    # Update check / download
    # ------------------------------------------------------------------

    async def check(self) -> UpdateState:
        """Check the update server for a newer version."""
        if self._phase in (UpdatePhase.CHECKING, UpdatePhase.DOWNLOADING, UpdatePhase.UNZIPPING):
            return self.state()
        self._set_phase(UpdatePhase.CHECKING)
        try:
            async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                response = await client.get(self.update_url + VERSION_FILE)
                response.raise_for_status()
                latest = response.text.strip()
            self._latest_version = latest or None
            LOGGER.debug(
                "Check update: local version=%s, web version=%s", self.current_version, latest
            )
            if latest and is_newer_version(latest, self.current_version):
                self._set_phase(UpdatePhase.AVAILABLE)
            else:
                self._set_phase(UpdatePhase.UP_TO_DATE)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOGGER.error("Failed to check for updates: %s", exc)
            self._set_phase(UpdatePhase.ERROR, error=str(exc))
        return self.state()

    def start_prepare(self) -> UpdateState:
        """Start downloading and extracting the update archive in the background."""
        if not self.supported:
            raise ApiError("ERR_UPDATE_UNSUPPORTED", status_code=400)
        if self._phase in (UpdatePhase.DOWNLOADING, UpdatePhase.UNZIPPING):
            return self.state()
        if self._phase != UpdatePhase.AVAILABLE:
            raise ApiError("ERR_UPDATE_NOT_READY", status_code=409)
        self._task = asyncio.create_task(self._prepare_impl(), name="UpdatePrepare")
        return self.state()

    async def _prepare_impl(self) -> None:
        try:
            self._percent = 0.0
            self._progress = ""
            self._set_phase(UpdatePhase.DOWNLOADING)
            archive = await self._download_update()
            self._set_phase(UpdatePhase.UNZIPPING)
            await asyncio.to_thread(self._unzip_update, archive)
            self._progress = "100%"
            self._percent = 100.0
            self._set_phase(UpdatePhase.PREPARED)
            LOGGER.info("Update prepared at %s", update_dir())
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOGGER.error("Failed to prepare update: %s", exc, exc_info=True)
            self._set_phase(UpdatePhase.ERROR, error=str(exc))

    async def _download_update(self) -> Path:
        LOGGER.info("Downloading update: %s", self.update_url + UPDATE_FILE)
        target = temp_dir() / UPDATE_FILE
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client, client.stream(
            "GET", self.update_url + UPDATE_FILE
        ) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length") or 0)
            downloaded = 0
            with target.open("wb") as file:
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    file.write(chunk)
                    downloaded += len(chunk)
                    pct = downloaded / total * 100 if total > 0 else 0.0
                    self._percent = pct
                    self._progress = (
                        f"{downloaded / 1_000_000:.1f}/{total / 1_000_000:.1f} MB ({pct:.1f}%)"
                    )
                    self._emit()
        return target

    @staticmethod
    def _unzip_update(archive: Path) -> Path:
        target = update_dir()
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "r") as zip_ref:
            try:
                zip_ref.extractall(target, filter="data")  # type: ignore[call-arg]
            except TypeError:  # pragma: no cover - older Python without extraction filters
                zip_ref.extractall(target)
        return target

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------

    async def install(self) -> None:
        """Spawn the restart script that replaces the app files and restarts the app."""
        if not self.supported:
            raise ApiError("ERR_UPDATE_UNSUPPORTED", status_code=400)
        if self._phase != UpdatePhase.PREPARED or not update_dir().exists():
            raise ApiError("ERR_UPDATE_NOT_READY", status_code=409)
        if not _is_frozen():
            raise ApiError(
                "ERR_UPDATE_UNSUPPORTED",
                detail="Self-update is only available in packaged builds",
                status_code=400,
            )
        await asyncio.to_thread(self._spawn_restart_script)
        loop = asyncio.get_running_loop()
        loop.call_later(0.2, self._request_exit)

    def _request_exit(self) -> None:
        if self._exit_callback is not None:
            with contextlib.suppress(Exception):
                self._exit_callback()

    def _spawn_restart_script(self) -> None:
        exe_path = Path(sys.executable).resolve()
        exe_name = exe_path.name
        root_folder = exe_path.parent
        source = update_dir()
        if sys.platform == "win32":
            script_text = (
                "@echo off\r\n"
                f"echo Updating {exe_name} ...\r\n"
                "timeout /t 3 /nobreak\r\n"
                f"echo Closing {exe_name}...\r\n"
                f'taskkill /IM "{exe_name}" /F\r\n'
                "timeout /t 2 /nobreak\r\n"
                "echo Copying new files...\r\n"
                f'xcopy "{source}\\*" "{root_folder}\\" /s /e /y\r\n'
                "echo Update completed. Restarting...\r\n"
                f'start "" "{exe_path}"\r\n'
            )
            batch_file = temp_dir() / "update.bat"
            batch_file.write_text(script_text, encoding="utf-8")
            LOGGER.info("Starting update script: %s", batch_file)
            subprocess.Popen(
                ["cmd.exe", "/c", str(batch_file)],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                close_fds=True,
            )
            return
        if sys.platform == "darwin":
            script_text = (
                "#!/bin/bash\n"
                'echo "Updating in 3 seconds..."\n'
                "sleep 3\n"
                f'pkill -f "{exe_name}"\n'
                "sleep 2\n"
                f'cp -R "{source}/"* "{root_folder}/"\n'
                f'open "{exe_path}"\n'
            )
            script_file = temp_dir() / "update.sh"
            script_file.write_text(script_text, encoding="utf-8")
            script_file.chmod(0o755)
            LOGGER.info("Starting update script: %s", script_file)
            subprocess.Popen(["/bin/sh", str(script_file)], start_new_session=True)
            return
        raise ApiError("ERR_UPDATE_UNSUPPORTED", status_code=400)

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def aclose(self) -> None:
        """Cancel background tasks (called on shutdown)."""
        for task in (self._task, self._help_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._task = None
        self._help_task = None

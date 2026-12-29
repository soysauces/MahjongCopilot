"""Filesystem layout helpers.

Runtime data (settings, logs, downloaded models, browser profile, MITM config) lives in a
per-user data directory by default:

- Windows: ``%LOCALAPPDATA%\\MahjongCopilot``
- macOS:   ``~/Library/Application Support/MahjongCopilot``
- Linux:   ``$XDG_DATA_HOME/mahjong-copilot`` (or ``~/.local/share/mahjong-copilot``)

Set ``MC_DATA_DIR`` to override the location, or ``MC_PORTABLE=1`` to keep everything in
the current working directory.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

APP_DIR_NAME = "MahjongCopilot"
APP_DIR_NAME_LINUX = "mahjong-copilot"

SETTINGS_FILE = "settings.json"


def package_dir() -> Path:
    """Directory containing the ``mahjong_copilot`` package."""
    return Path(__file__).resolve().parent


def resources_dir() -> Path:
    """Bundled read-only resources (templates, overlay script, locales)."""
    return package_dir() / "resources"


def vendor_dir() -> Path:
    """Bundled third-party binaries (riichi engine, proxinject)."""
    return package_dir() / "_vendor"


@lru_cache(maxsize=1)
def data_dir() -> Path:
    """Writable application data directory."""
    env = os.environ.get("MC_DATA_DIR")
    if env:
        base = Path(env).expanduser()
    elif os.environ.get("MC_PORTABLE") == "1":
        base = Path.cwd()
    elif sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local_app_data) / APP_DIR_NAME
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_DIR_NAME_LINUX
    base.mkdir(parents=True, exist_ok=True)
    return base


def data_subdir(name: str) -> Path:
    """Return (and create) a subdirectory of :func:`data_dir`."""
    path = data_dir() / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return data_dir() / SETTINGS_FILE


def models_dir() -> Path:
    return data_subdir("models")


def logs_dir() -> Path:
    return data_subdir("logs")


def browser_data_dir() -> Path:
    return data_subdir("browser_data")


def mitm_conf_dir() -> Path:
    return data_subdir("mitm_config")


def temp_dir() -> Path:
    return data_subdir("temp")


def update_dir() -> Path:
    return data_subdir("update")


def chrome_ext_dir() -> Path:
    return data_subdir("chrome_ext")


def template_path(name: str) -> Path:
    return resources_dir() / name

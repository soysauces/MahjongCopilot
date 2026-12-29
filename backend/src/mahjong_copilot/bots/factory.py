"""Create the configured bot instance."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import MODEL_TYPES, Settings
from ..errors import ConfigError
from ..paths import models_dir
from ..protocol.mjai import GameMode
from .base import Bot

MODEL_TYPE_STRINGS = list(MODEL_TYPES)


def resolve_model_path(value: str) -> Path:
    """Resolve a configured model file name against the per-user models folder."""
    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    candidate = models_dir() / path
    if not candidate.exists() and path.exists():
        return path.resolve()
    return candidate


def create_bot(settings: Settings, persist: Callable[[dict[str, Any]], Any] | None = None) -> Bot:
    """Instantiate the bot selected in ``settings``.

    May perform network or disk I/O (model loading, MJAPI login) and should be called from a
    worker thread. Raises :class:`ConfigError` or a backend specific exception on failure.
    """
    if settings.model_type == "Local":
        from .local import BotMortalLocal

        model_files: dict[GameMode, Path | None] = {
            GameMode.MJ4P: resolve_model_path(settings.model_file) if settings.model_file else None,
            GameMode.MJ3P: resolve_model_path(settings.model_file_3p) if settings.model_file_3p else None,
        }
        return BotMortalLocal(model_files)
    if settings.model_type == "AkagiOT":
        from .akagiot import BotAkagiOt

        return BotAkagiOt(settings.akagi_ot_url, settings.akagi_ot_apikey)
    if settings.model_type == "MJAPI":
        from .mjapi import BotMjapi

        return BotMjapi(settings, persist)
    raise ConfigError(f"Unknown model type: {settings.model_type}")

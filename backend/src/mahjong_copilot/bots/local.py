"""Local Mortal bot: runs the Mortal PyTorch model on the user's machine.

Weights are loaded lazily, when a game in the matching mode starts, so an idle backend does
not import torch or keep model memory resident. Only one mode's engine is kept in memory.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..errors import LocalModelError
from ..logging_setup import LOGGER
from ..protocol.mjai import GameMode
from .base import BotMjai


def _load_engine(mode: GameMode, model_path: str) -> Any:
    # Imported lazily: torch takes seconds and hundreds of MB, only needed for a real game.
    from .mortal_net import load_mortal_engine
    from .riichi_loader import load_riichi, load_riichi_3p

    if mode == GameMode.MJ4P:
        return load_mortal_engine(model_path, load_riichi().consts)
    if mode == GameMode.MJ3P:
        return load_mortal_engine(model_path, load_riichi_3p().consts)
    raise ValueError(f"Unsupported mode: {mode}")


class BotMortalLocal(BotMjai):
    """Mortal model based MJAI bot (4-player and, when available, 3-player)."""

    def __init__(self, model_files: Mapping[GameMode, str | Path | None]) -> None:
        """``model_files`` maps each game mode to its checkpoint path."""
        super().__init__("Local Mortal Bot")
        self._model_files: dict[GameMode, Path] = {}
        for mode, path in model_files.items():
            if not path:
                continue
            resolved = Path(path)
            if not resolved.is_file():
                LOGGER.warning("Cannot find model file for mode %s: %s", mode.name, resolved)
                continue
            self._model_files[mode] = resolved
        if not self._model_files:
            searched = ", ".join(str(p) for p in model_files.values() if p) or "(no model configured)"
            raise LocalModelError(
                "No valid model files found. Put mortal.pth / mortal_3p.pth into the models folder "
                f"(searched: {searched})."
            )
        self._engines: dict[GameMode, Any] = {}
        self._lock = threading.Lock()

    @property
    def supported_modes(self) -> list[GameMode]:
        return list(self._model_files)

    def _get_engine(self, mode: GameMode) -> Any:
        with self._lock:
            engine = self._engines.get(mode)
            if engine is not None:
                return engine
            path = self._model_files.get(mode)
            if path is None:
                return None
            # Re-import here: torch is only pulled in when a game actually starts.
            engine = _load_engine(mode, str(path))
            if self._engines and mode not in self._engines:
                LOGGER.debug("Releasing model engines of other modes: %s", list(self._engines))
            self._engines = {mode: engine}
            return engine

    def warmup(self) -> None:
        """Load the preferred mode's engine now (explicit 'Reload model' action)."""
        mode = GameMode.MJ4P if GameMode.MJ4P in self._model_files else next(iter(self._model_files))
        engine = self._get_engine(mode)
        if engine is not None:
            LOGGER.info("Model ready for %s: %s", mode.name, self._model_files[mode])

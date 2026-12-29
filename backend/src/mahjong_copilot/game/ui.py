"""Enums shared by the game manager and the API layer."""

from __future__ import annotations

from enum import Enum, StrEnum


class UiState(Enum):
    """Where the game UI currently is (used by lobby automation)."""

    NOT_RUNNING = 0
    MAIN_MENU = 1
    IN_GAME = 10
    GAME_ENDING = 20


class GameClientType(StrEnum):
    """Which client is currently connected to the bridge."""

    PLAYWRIGHT = "playwright"
    PROXY = "proxy"

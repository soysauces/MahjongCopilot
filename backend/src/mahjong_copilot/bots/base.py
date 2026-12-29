"""MJAI bot interfaces.

A bot receives MJAI events (``dict`` with a ``type`` key) and returns a MJAI reaction
(another ``dict``) when it wants to act, or ``None``. See https://mjai.app/docs/highlevel-api
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any

from ..errors import BotNotSupportingMode
from ..logging_setup import LOGGER
from ..protocol.mjai import GameMode, MjaiType


class Bot(ABC):
    """Base class for all bots.

    Note: a ``reach`` reaction produced by :class:`BotMjai` carries an extra ``reach_dahai``
    key holding the ``dahai`` message that follows the riichi declaration.
    """

    def __init__(self, name: str = "Bot") -> None:
        self.name = name
        self._initialized: bool = False
        self.seat: int = 0

    @property
    def supported_modes(self) -> list[GameMode]:
        """Game modes this bot supports."""
        return [GameMode.MJ4P]

    @property
    def info_str(self) -> str:
        """Short description shown in the UI."""
        return self.name

    def init_bot(self, seat: int, mode: GameMode = GameMode.MJ4P) -> None:
        """Initialize the bot for a new game (must be called before every game)."""
        if mode not in self.supported_modes:
            raise BotNotSupportingMode(mode)
        self.seat = seat
        self._init_bot_impl(mode)
        self._initialized = True

    @property
    def initialized(self) -> bool:
        return self._initialized

    def close(self) -> None:  # noqa: B027 - optional hook, subclasses may override
        """Release remote resources (logout, stop remote bot, ...)."""

    def warmup(self) -> None:  # noqa: B027 - optional hook, subclasses may override
        """Pre-load heavy resources (model weights). No-op for bots that load nothing locally."""

    @abstractmethod
    def _init_bot_impl(self, mode: GameMode = GameMode.MJ4P) -> None:
        """Initialize the bot implementation for the game."""

    @abstractmethod
    def react(self, input_msg: dict[str, Any]) -> dict[str, Any] | None:
        """Feed one MJAI message; return the bot output if any."""

    def react_batch(self, input_list: list[dict[str, Any]]) -> dict[str, Any] | None:
        """Feed a batch of messages and return the last reaction, if any."""
        if not input_list:
            return None
        for msg in input_list[:-1]:
            msg["can_act"] = False
            self.react(msg)
        return self.react(input_list[-1])


class BotMjai(Bot):
    """Base class for bots backed by a ``riichi``-style ``mjai.Bot`` engine."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.mjai_bot: Any = None
        self.ignore_next_turn_self_reach: bool = False

    @property
    def info_str(self) -> str:
        return f"{self.name}: [{','.join([m.value for m in self.supported_modes])}]"

    def _get_engine(self, mode: GameMode) -> Any:
        """Return the MortalEngine-like object for ``mode``."""
        raise NotImplementedError

    def _init_bot_impl(self, mode: GameMode = GameMode.MJ4P) -> None:
        from .riichi_loader import load_riichi, load_riichi_3p

        engine = self._get_engine(mode)
        if not engine:
            raise BotNotSupportingMode(mode)
        self.ignore_next_turn_self_reach = False
        if mode == GameMode.MJ4P:
            self.mjai_bot = load_riichi().mjai.Bot(engine, self.seat)
        elif mode == GameMode.MJ3P:
            self.mjai_bot = load_riichi_3p().mjai.Bot(engine, self.seat)
        else:
            raise BotNotSupportingMode(mode)

    def react(self, input_msg: dict[str, Any]) -> dict[str, Any] | None:
        if self.mjai_bot is None:
            return None
        if self.ignore_next_turn_self_reach:  # only ignore the very next message
            if input_msg["type"] == MjaiType.REACH and input_msg["actor"] == self.seat:
                LOGGER.debug("Ignoring repetitive self reach msg, reach msg already sent to AI last turn")
                return None
            self.ignore_next_turn_self_reach = False

        react_str = self.mjai_bot.react(json.dumps(input_msg))
        if react_str is None:
            return None
        reaction: dict[str, Any] = json.loads(react_str)

        # mjai only outputs a dahai reaction right after the reach; run the bot once more on a
        # synthetic reach to learn which tile it intends to discard and attach it as reach_dahai.
        if reaction["type"] == MjaiType.REACH and reaction["actor"] == self.seat:
            LOGGER.debug("Send reach msg to get reach_dahai.")
            reach_msg = {"type": MjaiType.REACH, "actor": self.seat}
            reach_dahai_str = self.mjai_bot.react(json.dumps(reach_msg))
            reaction["reach_dahai"] = json.loads(reach_dahai_str)
            self.ignore_next_turn_self_reach = True
        return reaction

"""Tests for the lazily-loaded local Mortal bot."""

from __future__ import annotations

import pytest

from mahjong_copilot import errors
from mahjong_copilot.bots import local as local_module
from mahjong_copilot.bots.local import BotMortalLocal
from mahjong_copilot.protocol.mjai import GameMode


def _stub(tmp_path, name: str):
    path = tmp_path / name
    path.write_bytes(b"stub")
    return path


def test_missing_models_raise(tmp_path) -> None:
    with pytest.raises(errors.LocalModelError):
        BotMortalLocal({GameMode.MJ4P: tmp_path / "missing.pth"})


def test_engines_load_lazily_and_only_one_mode_stays_resident(tmp_path, monkeypatch) -> None:
    loaded: list[GameMode] = []

    def fake_load(mode: GameMode, path: str):
        loaded.append(mode)
        return {"mode": mode, "path": path}

    monkeypatch.setattr(local_module, "_load_engine", fake_load)
    p4 = _stub(tmp_path, "mortal.pth")
    p3 = _stub(tmp_path, "mortal_3p.pth")
    bot = BotMortalLocal({GameMode.MJ4P: p4, GameMode.MJ3P: p3})

    # Constructing the bot (app start-up) does not import torch or read weights.
    assert bot.supported_modes == [GameMode.MJ4P, GameMode.MJ3P]
    assert loaded == []

    first = bot._get_engine(GameMode.MJ4P)
    assert first == {"mode": GameMode.MJ4P, "path": str(p4)}
    assert bot._get_engine(GameMode.MJ4P) is first
    assert loaded == [GameMode.MJ4P]

    bot._get_engine(GameMode.MJ3P)
    assert loaded == [GameMode.MJ4P, GameMode.MJ3P]
    assert list(bot._engines) == [GameMode.MJ3P]

    solo = BotMortalLocal({GameMode.MJ4P: p4})
    assert solo.supported_modes == [GameMode.MJ4P]
    assert solo._get_engine(GameMode.MJ3P) is None


def test_warmup_loads_preferred_mode(tmp_path, monkeypatch) -> None:
    loaded: list[GameMode] = []

    def fake_load(mode: GameMode, path: str):
        loaded.append(mode)
        return {"mode": mode}

    monkeypatch.setattr(local_module, "_load_engine", fake_load)
    p4 = _stub(tmp_path, "mortal.pth")
    p3 = _stub(tmp_path, "mortal_3p.pth")

    both = BotMortalLocal({GameMode.MJ4P: p4, GameMode.MJ3P: p3})
    both.warmup()
    assert loaded == [GameMode.MJ4P]

    only3p = BotMortalLocal({GameMode.MJ3P: p3})
    only3p.warmup()
    assert loaded == [GameMode.MJ4P, GameMode.MJ3P]

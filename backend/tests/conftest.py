"""Shared pytest fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Point every runtime folder (settings, models, logs, temp) at a per-test temp dir."""
    from mahjong_copilot import paths

    data = tmp_path / "data"
    monkeypatch.setenv("MC_DATA_DIR", str(data))
    paths.data_dir.cache_clear()
    yield data
    paths.data_dir.cache_clear()

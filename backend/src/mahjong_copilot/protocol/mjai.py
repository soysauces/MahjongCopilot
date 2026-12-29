"""MJAI protocol constants and conversion helpers.

Ref: https://mjai.app/docs/mjai-protocol
"""

from __future__ import annotations

import math
from enum import IntEnum, StrEnum
from typing import Any

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Tile conversion
# ---------------------------------------------------------------------------

TILES_MS_2_MJAI = {
    "0m": "5mr",
    "0p": "5pr",
    "0s": "5sr",
    "1z": "E",
    "2z": "S",
    "3z": "W",
    "4z": "N",
    "5z": "P",
    "6z": "F",
    "7z": "C",
}
TILES_MJAI_2_MS = {v: k for k, v in TILES_MS_2_MJAI.items()}


def cvt_ms2mjai(ms_tile: str) -> str:
    """Convert a Majsoul tile string to MJAI notation."""
    return TILES_MS_2_MJAI.get(ms_tile, ms_tile)


def cvt_mjai2ms(mjai_tile: str) -> str:
    """Convert an MJAI tile string to Majsoul notation."""
    return TILES_MJAI_2_MS.get(mjai_tile, mjai_tile)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class GameMode(StrEnum):
    """Game modes supported by bots/models."""

    MJ4P = "4P"
    MJ3P = "3P"


class MSType(IntEnum):
    """Majsoul operation types."""

    NONE = 0  # synthetic Pass button, not sent by Majsoul
    DAHAI = 1
    CHI = 2
    PON = 3
    ANKAN = 4
    DAIMINKAN = 5
    KAKAN = 6
    REACH = 7
    ZIMO = 8
    HORA = 9
    RYUKYOKU = 10
    NUKIDORA = 11


class ChiPengGang(IntEnum):
    """Majsoul ChiPengGang action types."""

    CHI = 0
    PENG = 1
    GANG = 2


class MSGangType(IntEnum):
    """Majsoul AnGangAddGang types."""

    ADD_GANG = 2  # kakan
    AN_GANG = 3  # ankan


class MjaiType(StrEnum):
    """MJAI message type strings."""

    NONE = "none"
    START_GAME = "start_game"
    START_KYOKU = "start_kyoku"
    DORA = "dora"
    TSUMO = "tsumo"
    DAHAI = "dahai"
    PON = "pon"
    CHI = "chi"
    KAKAN = "kakan"
    DAIMINKAN = "daiminkan"
    ANKAN = "ankan"
    REACH = "reach"
    REACH_ACCEPTED = "reach_accepted"
    HORA = "hora"
    RYUKYOKU = "ryukyoku"
    NUKIDORA = "nukidora"  # extra: 3P mahjong only
    END_KYOKU = "end_kyoku"
    END_GAME = "end_game"


# ---------------------------------------------------------------------------
# Action space (for decoding Mortal `meta` into human readable options)
# ---------------------------------------------------------------------------

MJAI_MASK_LIST = [
    "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m",
    "1p", "2p", "3p", "4p", "5p", "6p", "7p", "8p", "9p",
    "1s", "2s", "3s", "4s", "5s", "6s", "7s", "8s", "9s",
    "E", "S", "W", "N", "P", "F", "C",
    "5mr", "5pr", "5sr",
    "reach", "chi_low", "chi_mid", "chi_high", "pon", "kan_select", "hora", "ryukyoku", "none",
]

MJAI_MASK_LIST_3P = [
    "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m",
    "1p", "2p", "3p", "4p", "5p", "6p", "7p", "8p", "9p",
    "1s", "2s", "3s", "4s", "5s", "6s", "7s", "8s", "9s",
    "E", "S", "W", "N", "P", "F", "C",
    "5mr", "5pr", "5sr",
    "reach", "pon", "kan_select", "nukidora", "hora", "ryukyoku", "none",
]

MJAI_TILES_34 = [
    "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m",
    "1p", "2p", "3p", "4p", "5p", "6p", "7p", "8p", "9p",
    "1s", "2s", "3s", "4s", "5s", "6s", "7s", "8s", "9s",
    "E", "S", "W", "N", "P", "F", "C", "?",
]

MJAI_AKA_DORAS = ["5mr", "5pr", "5sr"]

MJAI_TILES_SORTED = [
    "1m", "2m", "3m", "4m", "5mr", "5m", "6m", "7m", "8m", "9m",
    "1p", "2p", "3p", "4p", "5pr", "5p", "6p", "7p", "8p", "9p",
    "1s", "2s", "3s", "4s", "5sr", "5s", "6s", "7s", "8s", "9s",
    "E", "S", "W", "N", "P", "F", "C", "?",
]
_SORT_INDEX = {tile: i for i, tile in enumerate(MJAI_TILES_SORTED)}

MJAI_TILES_19 = ["1m", "9m", "1p", "9p", "1s", "9s", "E", "S", "W", "N", "P", "F", "C"]
MJAI_TILES_28 = ["2m", "8m", "2p", "8p", "2s", "8s"]
MJAI_WINDS = ["E", "S", "W", "N"]

MJAI_TILE_2_UNICODE = {
    "1m": "\U0001f007", "2m": "\U0001f008", "3m": "\U0001f009", "4m": "\U0001f00a", "5mr": "\U0001f00b", "5m": "\U0001f00b", "6m": "\U0001f00c",
    "7m": "\U0001f00d", "8m": "\U0001f00e", "9m": "\U0001f00f", "1p": "\U0001f019", "2p": "\U0001f01a", "3p": "\U0001f01b", "4p": "\U0001f01c",
    "5pr": "\U0001f01d", "5p": "\U0001f01d", "6p": "\U0001f01e", "7p": "\U0001f01f", "8p": "\U0001f020", "9p": "\U0001f021", "1s": "\U0001f010",
    "2s": "\U0001f011", "3s": "\U0001f012", "4s": "\U0001f013", "5sr": "\U0001f014", "5s": "\U0001f014", "6s": "\U0001f015", "7s": "\U0001f016",
    "8s": "\U0001f017", "9s": "\U0001f018", "E": "\U0001f000", "S": "\U0001f001", "W": "\U0001f002", "N": "\U0001f003", "P": "\U0001f006",
    "F": "\U0001f005", "C": "\U0001f004", "?": "\U0001f02b",
}


class ActionUnicode:
    """Coloured unicode symbols for Majsoul actions."""

    PASS = "\u2716\ufe0f"
    CHI = "\U0001f7e9"
    PON = "\U0001f7e6"
    KAN = "\U0001f7ea"
    REACH = "\U0001f7e7"
    AGARI = "\U0001f7e5"
    RYUKYOKU = "\u2b1b"


def sort_mjai_tiles(mjai_tiles: list[str]) -> list[str]:
    """Sort tiles in the canonical MJAI order (red fives first)."""
    return sorted(mjai_tiles, key=lambda t: _SORT_INDEX.get(t, len(MJAI_TILES_SORTED)))


# ---------------------------------------------------------------------------
# Meta options helpers (pure python, no numpy)
# ---------------------------------------------------------------------------


def mask_bits_to_bool_list(mask_bits: int, n_bits: int = 46) -> list[bool]:
    """Decode a bitmask (LSB first) into a list of booleans."""
    return [bool((mask_bits >> i) & 1) for i in range(n_bits)]


def softmax(values: list[float] | tuple[float, ...], temperature: float = 1.0) -> list[float]:
    """Numerically stable softmax."""
    if not values:
        return []
    arr = [float(v) / temperature for v in values]
    max_val = max(arr)
    exps = [math.exp(v - max_val) for v in arr]
    total = sum(exps)
    return [e / total for e in exps]


def meta_to_options(meta: dict[str, Any], is_3p: bool = False) -> list[tuple[str, float]]:
    """Convert the `meta` block of a Mortal reaction into ``[(action, probability), ...]``.

    The returned list is sorted by probability in descending order.
    """
    mask_list = MJAI_MASK_LIST_3P if is_3p else MJAI_MASK_LIST
    q_values = meta["q_values"]
    mask = mask_bits_to_bool_list(meta["mask_bits"], len(mask_list))
    weights = softmax(q_values)

    options: list[tuple[str, float]] = []
    q_idx = 0
    for i, enabled in enumerate(mask):
        if enabled and q_idx < len(weights):
            options.append((mask_list[i], weights[q_idx]))
            q_idx += 1
    options.sort(key=lambda item: item[1], reverse=True)
    return options


def reaction_convert_meta(reaction: dict[str, Any], is_3p: bool = False) -> dict[str, Any]:
    """Attach ``meta_options`` to a reaction that carries ``meta``."""
    if "meta" in reaction:
        reaction["meta_options"] = meta_to_options(reaction["meta"], is_3p)
    return reaction


def decode_mjai_tehai(
    tehai34: list[int], akas: list[int], tsumohai: str | None
) -> tuple[list[str], str]:
    """Decode ``mjai.Bot`` internal hand arrays into (hand tiles, tsumohai)."""
    tile_list: list[str] = []
    for tile_id, tile_count in enumerate(tehai34):
        tile_list.extend([MJAI_TILES_34[tile_id]] * tile_count)
    for idx, aka_count in enumerate(akas):
        for _ in range(aka_count):
            regular = "5" + ["m", "p", "s"][idx]
            if regular in tile_list:
                tile_list[tile_list.index(regular)] = MJAI_AKA_DORAS[idx]
    if len(tile_list) % 3 == 2 and tsumohai is not None:
        if tsumohai in tile_list:
            tile_list.remove(tsumohai)
    else:
        tsumohai = "?"
    if len(tile_list) < 13:
        tile_list += ["?"] * (13 - len(tile_list))
    return tile_list, tsumohai


# ---------------------------------------------------------------------------
# Game info model (sent to the UI)
# ---------------------------------------------------------------------------


class GameInfo(BaseModel):
    """Snapshot of the current round, derived from the game state."""

    bakaze: str | None = None
    jikaze: str | None = None
    kyoku: int | None = None
    honba: int | None = None
    kyotaku: int = 0
    my_tehai: list[str] = Field(default_factory=list)
    my_tsumohai: str | None = None
    self_reached: bool = False
    self_seat: int = 0
    player_reached: list[bool] = Field(default_factory=lambda: [False] * 4)
    is_first_round: bool = False
    scores: list[int] = Field(default_factory=list)
    dora_markers: list[str] = Field(default_factory=list)
    mode: str | None = None

    def n_other_reach(self) -> int:
        """Number of other players currently in riichi."""
        return sum(1 for i, reached in enumerate(self.player_reached) if reached and i != self.self_seat)

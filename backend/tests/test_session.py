"""Tests for the Majsoul -> MJAI game session state machine."""

from __future__ import annotations

import base64
from typing import Any

from google.protobuf.json_format import ParseDict

from mahjong_copilot.game.session import GameSession
from mahjong_copilot.protocol import liqi_pb2 as pb
from mahjong_copilot.protocol.liqi import LiqiMethod, MsgType
from mahjong_copilot.protocol.mjai import (
    MJAI_WINDS,
    ChiPengGang,
    GameMode,
    MjaiType,
    MSGangType,
    MSType,
    sort_mjai_tiles,
)


class FakeBot:
    """Minimal bot double recording what the session sends."""

    name = "FakeBot"

    def __init__(self) -> None:
        self.init_args: tuple[int, GameMode] | None = None
        self.react_calls: list[dict[str, Any]] = []
        self.batch_calls: list[list[dict[str, Any]]] = []
        self.reaction: dict[str, Any] | None = None
        self.closed = False

    def init_bot(self, seat: int, mode: GameMode) -> None:
        self.init_args = (seat, mode)

    def react(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        self.react_calls.append(msg)
        return self.reaction

    def react_batch(self, msgs: list[dict[str, Any]]) -> dict[str, Any] | None:
        self.batch_calls.append(msgs)
        return self.reaction

    def close(self) -> None:
        self.closed = True

    def reset_calls(self) -> None:
        self.react_calls.clear()
        self.batch_calls.clear()


def auth_msg(account_id: int, seat_list: list[int], mode_id: int = 2) -> dict[str, Any]:
    return {
        "id": 1,
        "type": MsgType.RES,
        "method": LiqiMethod.authGame,
        "data": {"gameConfig": {"meta": {"modeId": mode_id}}, "seatList": seat_list},
    }


def proto(name: str, data: dict[str, Any], step: int) -> dict[str, Any]:
    """A parsed ActionPrototype message, as produced by LiqiProtocol."""
    return {
        "id": -1,
        "type": MsgType.NOTIFY,
        "method": LiqiMethod.ActionPrototype,
        "data": {"step": step, "name": name, "data": data},
    }


def start_session(
    bot: FakeBot | None = None, seat: int = 1, seats: list[int] | None = None
) -> tuple[GameSession, FakeBot]:
    bot = bot or FakeBot()
    sess = GameSession(bot)
    seats = seats or [101, 102, 103, 104]
    account = seats[seat]
    assert sess.input({"id": 1, "type": MsgType.REQ, "method": LiqiMethod.authGame, "data": {"accountId": account}}) is None
    assert sess.input(auth_msg(account, seats)) is None
    bot.reset_calls()
    return sess, bot


def new_round_data(tiles: list[str], *, chang: int = 0, ju: int = 0, ben: int = 2, liqibang: int = 1) -> dict[str, Any]:
    return {
        "chang": chang,
        "ju": ju,
        "ben": ben,
        "liqibang": liqibang,
        "doras": ["E"],
        "scores": [25000, 25000, 25000, 25000],
        "tiles": tiles,
        # The dealer's first-turn operation list makes the session flush the batch to the bot.
        "operation": {"seat": ju, "operationList": [{"type": int(MSType.DAHAI)}]},
    }


HAND_13 = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "E"]


def deal_tile_data(seat: int, tile: str, ops: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "seat": seat,
        "tile": tile,
        "operation": {"seat": seat, "operationList": ops or []},
    }


def discard_data(seat: int, tile: str, *, moqie: bool = True, is_liqi: bool = False) -> dict[str, Any]:
    return {"seat": seat, "tile": tile, "moqie": moqie, "isLiqi": is_liqi}


# ---------------------------------------------------------------------------
# Setup / auth
# ---------------------------------------------------------------------------


def test_auth_game_sets_mode_seat_and_starts_bot() -> None:
    bot = FakeBot()
    sess = GameSession(bot)
    assert sess.get_game_info() is None
    assert sess.input({"id": 1, "type": MsgType.REQ, "method": LiqiMethod.authGame, "data": {"accountId": 102}}) is None
    assert sess.account_id == 102

    assert sess.input(auth_msg(102, [101, 102, 103, 104], mode_id=7)) is None
    assert sess.mode_id == 7
    assert sess.seat == 1
    assert sess.game_mode == GameMode.MJ4P
    assert bot.init_args == (1, GameMode.MJ4P)
    assert bot.react_calls == [{"type": MjaiType.START_GAME, "id": 1}]
    assert sess.pending_inputs == []


def test_auth_game_3p_and_invalid_data() -> None:
    bot = FakeBot()
    sess = GameSession(bot)
    sess.input({"id": 1, "type": MsgType.REQ, "method": LiqiMethod.authGame, "data": {"accountId": 102}})
    assert sess.input(auth_msg(102, [102, 103, 104])) is None
    assert sess.game_mode == GameMode.MJ3P
    assert sess.seat == 0
    assert bot.init_args == (0, GameMode.MJ3P)

    # Seat list without our account
    other = GameSession(FakeBot())
    other.input({"id": 1, "type": MsgType.REQ, "method": LiqiMethod.authGame, "data": {"accountId": 999}})
    import pytest

    with pytest.raises(RuntimeError, match="not found in seat list"):
        other.input(auth_msg(999, [101, 102, 103, 104]))

    # Empty seat list means the game already ended
    ended = GameSession(FakeBot())
    ended.input({"id": 1, "type": MsgType.REQ, "method": LiqiMethod.authGame, "data": {"accountId": 101}})
    assert ended.input(auth_msg(101, [])) is None
    assert ended.is_game_ended is True


# ---------------------------------------------------------------------------
# Round start
# ---------------------------------------------------------------------------


def test_new_round_non_dealer_13_tiles() -> None:
    sess, bot = start_session(seat=1)
    msg = proto("ActionNewRound", new_round_data(HAND_13), step=1)

    assert sess.input(msg) is None
    assert sess.is_round_started is True
    assert sess.last_op_step == 1

    # start_kyoku and a placeholder tsumo for the dealer are sent together
    assert len(bot.batch_calls) == 1
    start_kyoku, tsumo = bot.batch_calls[0]
    assert start_kyoku["type"] == MjaiType.START_KYOKU
    assert start_kyoku["bakaze"] == "E"
    assert start_kyoku["dora_marker"] == "E"
    assert start_kyoku["honba"] == 2
    assert start_kyoku["kyoku"] == 1
    assert start_kyoku["kyotaku"] == 1
    assert start_kyoku["oya"] == 0
    assert start_kyoku["scores"] == [25000, 25000, 25000, 25000]
    assert start_kyoku["tehais"][1] == sort_mjai_tiles(HAND_13)
    assert start_kyoku["tehais"][0] == ["?"] * 13
    assert tsumo == {"type": MjaiType.TSUMO, "actor": 0, "pai": "?"}
    assert bot.react_calls == []

    gi = sess.get_game_info()
    assert gi is not None
    assert gi.bakaze == "E"
    assert gi.jikaze == "S"  # seat 1, dealer 0
    assert gi.kyoku == 1
    assert gi.honba == 2
    assert gi.kyotaku == 1
    assert gi.scores == [25000, 25000, 25000, 25000]
    assert gi.dora_markers == ["E"]
    assert gi.my_tehai == sort_mjai_tiles(HAND_13)
    assert gi.my_tsumohai is None
    assert gi.is_first_round is True
    assert gi.self_seat == 1
    assert gi.player_reached == [False, False, False, False]
    assert gi.mode == "4P"


def test_new_round_dealer_14_tiles_red_five_and_winds() -> None:
    sess, bot = start_session(seat=0)
    tiles = ["1m", "1m", "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "0p", "E", "S"]
    msg = proto("ActionNewRound", new_round_data(tiles, chang=2, ju=0, ben=0, liqibang=0), step=1)
    assert sess.input(msg) is None

    # Red five is converted and sorted before the drawn tile is split off
    sorted_hand = sort_mjai_tiles(["1m", "1m", "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "5pr", "E", "S"])
    expected_tsumohai = sorted_hand[-1]
    assert expected_tsumohai == "S"
    start_kyoku, tsumo = bot.batch_calls[0]
    assert start_kyoku["bakaze"] == "W"  # chang 2 -> West round
    assert start_kyoku["kyoku"] == 1  # ju 0
    assert start_kyoku["oya"] == 0
    assert start_kyoku["tehais"][0] == sorted_hand[:-1]
    assert "5pr" in start_kyoku["tehais"][0]
    assert tsumo == {"type": MjaiType.TSUMO, "actor": 0, "pai": "S"}

    gi = sess.get_game_info()
    assert gi is not None
    assert gi.jikaze == MJAI_WINDS[(0 - 0) % 4]  # "E"
    assert gi.my_tsumohai == "S"
    assert gi.my_tehai == sorted_hand[:-1]
    assert gi.is_first_round is True
    assert len(gi.my_tehai) == 13

    # An unexpected tile count is a protocol error
    import pytest

    broken = proto("ActionNewRound", new_round_data(tiles[:-2], chang=0, ju=0), step=2)
    with pytest.raises(RuntimeError, match="Unexpected tehai"):
        sess.input(broken)


def test_new_round_3p_pads_scores() -> None:
    sess, _bot = start_session(seat=1, seats=[101, 102, 103])
    assert sess.game_mode == GameMode.MJ3P
    data = new_round_data(HAND_13)
    data["scores"] = [35000, 35000, 35000]
    sess.input(proto("ActionNewRound", data, step=1))
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.mode == "3P"
    assert gi.scores == [35000, 35000, 35000, 0]


# ---------------------------------------------------------------------------
# In-round actions
# ---------------------------------------------------------------------------


def test_deal_tile_returns_reaction_with_meta_options() -> None:
    sess, bot = start_session(seat=1)
    sess.input(proto("ActionNewRound", new_round_data(HAND_13), step=1))
    bot.reaction = {
        "type": MjaiType.DAHAI,
        "actor": 1,
        "pai": "1z",
        "tsumogiri": False,
        "meta": {"q_values": [2.0, 1.0], "mask_bits": 0b11},
    }
    ops = [{"type": int(MSType.PON), "combination": ["4p|4p"]}]
    step2 = proto("ActionDealTile", deal_tile_data(1, "4p", ops), step=2)
    reaction = sess.input(step2)

    assert reaction is not None
    assert reaction["type"] == "dahai"
    assert reaction["pai"] == "1z"
    # meta_options names come from the MJAI mask list: bits 0,1 -> 1m, 2m (sorted by probability)
    assert [name for name, _prob in reaction["meta_options"]] == ["1m", "2m"]
    assert reaction["meta_options"][0][1] > reaction["meta_options"][1][1]

    assert sess.last_op_step == 2
    assert sess.last_operation == {"seat": 1, "operationList": ops}
    assert sess.last_reaction is reaction
    assert sess.last_reaction_pending is True
    assert sess.get_pending_reaction() is reaction
    assert sess.last_reaction_time is not None and sess.last_reaction_time >= 0
    assert sess.is_bot_calculating is False
    assert bot.react_calls[-1] == {"type": MjaiType.TSUMO, "actor": 1, "pai": "4p"}
    assert sess.pending_inputs == []

    gi = sess.get_game_info()
    assert gi is not None
    assert gi.my_tsumohai == "4p"

    # The next action supersedes the pending reaction
    step3 = proto("ActionDiscardTile", discard_data(2, "9m"), step=3)
    assert sess.input(step3) is None
    assert sess.last_op_step == 3
    assert sess.last_reaction_pending is False
    assert sess.get_pending_reaction() is None
    # Without an operation in the message the MJAI event is buffered, not sent to the bot
    assert bot.react_calls[-1] == {"type": MjaiType.TSUMO, "actor": 1, "pai": "4p"}
    assert sess.pending_inputs == [{"type": MjaiType.DAHAI, "actor": 2, "pai": "9m", "tsumogiri": True}]


def test_own_discard_updates_hand_and_reach() -> None:
    sess, _bot = start_session(seat=1)
    sess.input(proto("ActionNewRound", new_round_data(HAND_13), step=1))

    # Draw 4p then discard it (tsumogiri): the hand stays the original 13 sorted tiles
    sess.input(proto("ActionDealTile", deal_tile_data(1, "4p"), step=2))
    sess.input(proto("ActionDiscardTile", discard_data(1, "4p", moqie=True), step=3))
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.my_tsumohai is None
    assert gi.my_tehai == sort_mjai_tiles(HAND_13)
    assert len(gi.my_tehai) == 13

    # Other players' discards do not change our hand
    sess.input(proto("ActionDiscardTile", discard_data(0, "9s"), step=4))
    assert sess.get_game_info().my_tehai == sort_mjai_tiles(HAND_13)

    # Draw 5p and discard a tile from the hand (1z)
    sess.input(proto("ActionDealTile", deal_tile_data(1, "5p"), step=5))
    sess.input(proto("ActionDiscardTile", discard_data(1, "1z", moqie=False), step=6))
    gi = sess.get_game_info()
    assert gi is not None
    expected = sort_mjai_tiles([*HAND_13, "5p"])
    expected.remove("E")
    assert gi.my_tehai == expected
    assert gi.my_tsumohai is None
    assert "5p" in gi.my_tehai and "E" not in gi.my_tehai

    # Reach declaration: draw 6p and discard it with isLiqi; reach state is tracked
    sess.input(proto("ActionDealTile", deal_tile_data(1, "6p"), step=7))
    sess.input(proto("ActionDiscardTile", discard_data(1, "6p", moqie=True, is_liqi=True), step=8))
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.self_reached is True
    assert gi.player_reached == [False, True, False, False]
    assert sess.kyoku_state.pending_reach_acc == {"type": "reach_accepted", "actor": 1}
    assert {"type": "reach", "actor": 1} in sess.pending_inputs
    assert {"type": "dahai", "actor": 1, "pai": "6p", "tsumogiri": True} in sess.pending_inputs

    # The next non-win action confirms the pending reach acceptance
    sess.input(proto("ActionDiscardTile", discard_data(2, "9s"), step=9))
    assert sess.kyoku_state.pending_reach_acc is None
    assert {"type": "reach_accepted", "actor": 1} in sess.pending_inputs
    assert sess.kyoku_state.first_round is False

    # A win ends the round before acceptance is confirmed
    sess.input(proto("ActionDealTile", deal_tile_data(1, "7p"), step=10))
    sess.input(proto("ActionDiscardTile", discard_data(1, "7p", moqie=True, is_liqi=True), step=11))
    assert sess.kyoku_state.pending_reach_acc is not None
    sess.input(proto("ActionHule", {"seat": 1}, step=12))
    assert sess.kyoku_state.pending_reach_acc is not None  # not confirmed by Hule


def test_chi_peng_gang_own_pon() -> None:
    sess, bot = start_session(seat=1)
    hand = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "4p", "4p", "E", "S"]
    sess.input(proto("ActionNewRound", new_round_data(hand), step=1))
    ops = [{"type": int(MSType.PON), "combination": ["4p|4p"]}]
    data = {
        "seat": 1,
        "type": int(ChiPengGang.PENG),
        "froms": [0, 1, 1],
        "tiles": ["4p", "4p", "4p"],
        "operation": {"seat": 1, "operationList": ops},
    }
    assert sess.input(proto("ActionChiPengGang", data, step=2)) is None

    expected_hand = sort_mjai_tiles(hand)
    expected_hand.remove("4p")
    expected_hand.remove("4p")
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.my_tehai == expected_hand
    assert len(gi.my_tehai) == 11
    assert bot.react_calls[-1] == {
        "type": MjaiType.PON,
        "actor": 1,
        "target": 0,
        "pai": "4p",
        "consumed": ["4p", "4p"],
    }
    assert sess.last_operation == {"seat": 1, "operationList": ops}

    # Other players' pon does not touch our hand, and is still reported to the bot
    data_other = {
        "seat": 2,
        "type": int(ChiPengGang.PENG),
        "froms": [3, 2, 2],
        "tiles": ["9s", "9s", "9s"],
        "operation": {"seat": 1, "operationList": ops},
    }
    sess.input(proto("ActionChiPengGang", data_other, step=3))
    assert sess.get_game_info().my_tehai == expected_hand
    assert bot.react_calls[-1] == {
        "type": MjaiType.PON,
        "actor": 2,
        "target": 3,
        "pai": "9s",
        "consumed": ["9s", "9s"],
    }

    # Chi with a red five in the combination
    data_chi = {
        "seat": 1,
        "type": int(ChiPengGang.CHI),
        "froms": [1, 1, 0],
        "tiles": ["0m", "6m", "7m"],
        "operation": {"seat": 1, "operationList": ops},
    }
    sess.input(proto("ActionChiPengGang", data_chi, step=4))
    assert bot.react_calls[-1] == {
        "type": MjaiType.CHI,
        "actor": 1,
        "target": 0,
        "pai": "7m",
        "consumed": ["5mr", "6m"],
    }


def test_ankan_kakan_and_nukidora() -> None:
    sess, bot = start_session(seat=1)
    hand = ["1m", "1m", "1m", "1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "1p", "2p"]
    sess.input(proto("ActionNewRound", new_round_data(hand), step=1))
    ops = [{"type": int(MSType.ANKAN), "combination": ["1m|1m|1m|1m"]}]
    data = {
        "seat": 1,
        "type": int(MSGangType.AN_GANG),
        "tiles": "1m",
        "operation": {"seat": 1, "operationList": ops},
    }
    sess.input(proto("ActionAnGangAddGang", data, step=2))
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.my_tehai == sort_mjai_tiles(["2m", "3m", "4m", "5m", "6m", "7m", "8m", "1p", "2p"])
    assert bot.react_calls[-1] == {
        "type": MjaiType.ANKAN,
        "actor": 1,
        "consumed": ["1m", "1m", "1m", "1m"],
    }

    # Kakan: draw a tile, add it to an existing pon (removed from our tracked hand)
    sess2, bot2 = start_session(seat=1)
    hand2 = ["2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "4p", "5p"]
    sess2.input(proto("ActionNewRound", new_round_data(hand2), step=1))
    # The operation list flushes the draw to the bot on its own
    sess2.input(
        proto(
            "ActionDealTile",
            deal_tile_data(1, "4p", [{"type": int(MSType.PON), "combination": ["4p|4p"]}]),
            step=2,
        )
    )
    # After tsumo: hand has 13 + drawn 4p in tsumohai. AddGang uses the fourth 0m? use 5m instead.
    data_kan = {
        "seat": 1,
        "type": int(MSGangType.ADD_GANG),
        "tiles": "5m",
        "operation": {"seat": 1, "operationList": [{"type": int(MSType.KAKAN), "combination": ["5m|5m|5m|5m"]}]},
    }
    sess2.input(proto("ActionAnGangAddGang", data_kan, step=3))
    gi2 = sess2.get_game_info()
    assert gi2 is not None
    # The drawn 4p (tsumohai) was merged into the hand, and the drawn 5m removed for the kakan
    expected2 = sort_mjai_tiles([*hand2, "4p"])
    expected2.remove("5m")
    assert gi2.my_tehai == expected2
    assert gi2.my_tsumohai is None
    assert bot2.react_calls[-1] == {
        "type": MjaiType.KAKAN,
        "actor": 1,
        "pai": "5m",
        "consumed": ["5mr", "5m", "5m"],
    }

    # Nukidora (3p only): North is removed from the hand
    sess3, bot3 = start_session(seat=1)
    hand3 = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "N"]
    sess3.input(proto("ActionNewRound", new_round_data(hand3), step=1))
    sess3.input(
        proto(
            "ActionBaBei",
            {"seat": 1, "operation": {"seat": 1, "operationList": [{"type": int(MSType.NUKIDORA)}]}},
            step=2,
        )
    )
    gi3 = sess3.get_game_info()
    assert gi3 is not None
    assert "N" not in gi3.my_tehai
    assert gi3.my_tehai == sort_mjai_tiles(hand3[:-1])
    assert bot3.react_calls[-1] == {"type": MjaiType.NUKIDORA, "actor": 1, "pai": "N"}


def test_dora_reveal_and_unknown_action() -> None:
    sess, bot = start_session(seat=1)
    sess.input(proto("ActionNewRound", new_round_data(HAND_13), step=1))
    bot.reset_calls()
    ops = [{"type": int(MSType.ANKAN), "combination": ["9s|9s|9s|9s"]}]
    data = {"seat": 0, "type": int(MSGangType.AN_GANG), "tiles": "9s", "doras": ["E", "N"], "operation": {"seat": 0, "operationList": ops}}
    sess.input(proto("ActionAnGangAddGang", data, step=2))
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.dora_markers == ["E", "N"]
    # The dora reveal and the opponent's ankan are delivered together
    dora_msg, ankan_msg = bot.batch_calls[-1]
    assert dora_msg == {"type": MjaiType.DORA, "dora_marker": "N"}
    assert ankan_msg["type"] == MjaiType.ANKAN
    assert ankan_msg["actor"] == 0
    assert ankan_msg["consumed"] == ["9s", "9s", "9s", "9s"]
    assert bot.react_calls == []

    # Unknown action names are ignored
    assert sess.input(proto("ActionSomethingNew", {}, step=3)) is None


# ---------------------------------------------------------------------------
# Sync / end
# ---------------------------------------------------------------------------


def test_sync_game_replays_actions() -> None:
    sess, bot = start_session(seat=1)
    data = new_round_data(HAND_13, chang=1, ju=2, ben=3, liqibang=2)
    raw = ParseDict(data, pb.ActionNewRound()).SerializeToString()
    sync_data = {
        "gameRestore": {
            "actions": [{"step": 7, "name": "ActionNewRound", "data": base64.b64encode(raw).decode()}]
        }
    }
    res_msg = {"id": 3, "type": MsgType.RES, "method": LiqiMethod.syncGame, "data": sync_data}
    assert sess.input(res_msg) is None

    assert sess.is_ms_syncing is False
    assert sess.is_round_started is True
    assert sess.last_op_step == 7
    gi = sess.get_game_info()
    assert gi is not None
    assert gi.bakaze == "S"  # chang 1
    assert gi.kyoku == 3  # ju 2
    assert gi.honba == 3
    assert gi.kyotaku == 2
    start_kyoku, tsumo = bot.batch_calls[-1]
    assert start_kyoku["bakaze"] == "S"
    assert tsumo["type"] == MjaiType.TSUMO

    # finishSyncGame simply clears the syncing flag
    sess.is_ms_syncing = True
    assert sess.input({"id": 4, "type": MsgType.RES, "method": LiqiMethod.finishSyncGame, "data": {}}) is None
    assert sess.is_ms_syncing is False
    # While syncing, pending reactions are hidden and sync results are not reported as pending
    sess.is_ms_syncing = True
    assert sess.get_pending_reaction() is None


def test_game_end_and_terminate() -> None:
    sess, _bot = start_session(seat=1)
    assert sess.is_game_ended is False
    assert sess.input({"id": -1, "type": MsgType.NOTIFY, "method": LiqiMethod.NotifyGameEndResult, "data": {}}) is None
    assert sess.is_game_ended is True

    sess2, _bot2 = start_session(seat=1)
    assert sess2.input({"id": -1, "type": MsgType.NOTIFY, "method": LiqiMethod.NotifyGameTerminate, "data": {"reason": "x"}}) is None
    assert sess2.is_game_ended is True

    # No-effect messages are ignored silently
    assert sess2.input({"id": -1, "type": MsgType.NOTIFY, "method": LiqiMethod.NotifyGameBroadcast, "data": {}}) is None
    assert sess2.get_game_info() is None

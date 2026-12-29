"""Game session state for Majsoul.

Processes Majsoul ``liqi`` messages, translates them into MJAI events, feeds them to the
configured bot and returns the bot reaction (if any).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..errors import BotNotSupportingMode
from ..logging_setup import LOGGER
from ..protocol.liqi import LiqiAction, LiqiMethod, LiqiProtocol, MsgType
from ..protocol.mjai import (
    MJAI_WINDS,
    ChiPengGang,
    GameInfo,
    GameMode,
    MjaiType,
    MSGangType,
    cvt_ms2mjai,
    reaction_convert_meta,
    sort_mjai_tiles,
)

if TYPE_CHECKING:  # pragma: no cover
    from ..bots.base import Bot

NO_EFFECT_METHODS = frozenset(
    [
        ".lq.NotifyPlayerLoadGameReady",  # the game starts
        LiqiMethod.checkNetworkDelay,
        ".lq.FastTest.inputOperation",
        ".lq.FastTest.inputChiPengGang",
        ".lq.FastTest.confirmNewRound",
        ".lq.PlayerLeaving",
        ".lq.FastTest.clearLeaving",
        LiqiMethod.terminateGame,
        ".lq.NotifyGameFinishReward",
        ".lq.NotifyActivityReward",
        ".lq.NotifyLeaderboardPoint",
        ".lq.FastTest.broadcastInGame",
        LiqiMethod.NotifyGameBroadcast,
        ".lq.NotifyPlayerConnectionState",
    ]
)


@dataclass
class KyokuState:
    """Per-round information, reset on every ``ActionNewRound``."""

    bakaze: str | None = None
    jikaze: str | None = None
    kyoku: int | None = None
    honba: int | None = None
    my_tehai: list[str] = field(default_factory=list)
    my_tsumohai: str | None = None
    doras: list[str] = field(default_factory=list)  # MJAI dora markers (the first one is the indicator)
    pending_reach_acc: dict[str, Any] | None = None
    first_round: bool = True
    self_in_reach: bool = False
    player_reach: list[bool] = field(default_factory=lambda: [False] * 4)


class GameSession:
    """Majsoul game state machine bridging liqi messages and the MJAI bot."""

    def __init__(self, bot: Bot) -> None:
        if bot is None:
            raise ValueError("Bot is None")
        self.bot: Bot = bot
        self.pending_inputs: list[dict[str, Any]] = []
        self.game_mode: GameMode | None = None

        # game info
        self.account_id = 0
        self.mode_id: int = -1
        self.seat = 0
        self.player_scores: list[int] | None = None
        self.kyotaku: int = 0
        self.kyoku_state: KyokuState = KyokuState()

        # last reaction
        self.last_reaction: dict[str, Any] | None = None
        self.last_reaction_pending: bool = True
        self.last_reaction_time: float | None = None
        self.last_operation: dict[str, Any] | None = None
        self.last_op_step: int | None = None

        # status flags
        self.is_bot_calculating: bool = False
        self.is_ms_syncing: bool = False
        self.is_round_started: bool = False
        self.is_game_ended: bool = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_game_info(self) -> GameInfo | None:
        """Snapshot of the current round, or ``None`` if no round has started."""
        if not self.is_round_started:
            return None
        ks = self.kyoku_state
        return GameInfo(
            bakaze=ks.bakaze,
            jikaze=ks.jikaze,
            kyoku=ks.kyoku,
            honba=ks.honba,
            kyotaku=self.kyotaku,
            my_tehai=list(ks.my_tehai),
            my_tsumohai=ks.my_tsumohai,
            self_reached=ks.self_in_reach,
            self_seat=self.seat,
            player_reached=ks.player_reach.copy(),
            is_first_round=ks.first_round,
            scores=list(self.player_scores or []),
            dora_markers=list(ks.doras),
            mode=self.game_mode.value if self.game_mode else None,
        )

    def get_pending_reaction(self) -> dict[str, Any] | None:
        """The last reaction if it has not been superseded by a newer game action yet."""
        if self.is_ms_syncing:
            return None
        if self.last_reaction_pending:
            return self.last_reaction
        return None

    def input(self, liqi_msg: dict[str, Any]) -> dict[str, Any] | None:
        """Feed one parsed liqi message; returns the bot reaction (if any)."""
        self.is_bot_calculating = True
        started = time.perf_counter()
        try:
            reaction = self._input_inner(liqi_msg)
        finally:
            self.is_bot_calculating = False
        if reaction is not None:
            self.last_reaction = reaction
            self.last_reaction_pending = True
            self.last_reaction_time = time.perf_counter() - started
        return reaction

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def _input_inner(self, liqi_msg: dict[str, Any]) -> dict[str, Any] | None:
        liqi_type = liqi_msg["type"]
        liqi_method = liqi_msg["method"]
        liqi_data = liqi_msg["data"]

        if liqi_method in (LiqiMethod.syncGame, LiqiMethod.enterGame) and liqi_type == MsgType.RES:
            return self._ms_sync_game(liqi_data)

        if liqi_method == LiqiMethod.finishSyncGame:
            self.is_ms_syncing = False
            return None

        if liqi_method == LiqiMethod.fetchGamePlayerState:
            return None

        if liqi_method == LiqiMethod.authGame:
            if liqi_type == MsgType.REQ:
                self.account_id = liqi_data["accountId"]
                return None
            if liqi_type == MsgType.RES:
                return self._ms_auth_game(liqi_data)
            raise RuntimeError(f"Unexpected liqi message, method={liqi_method}, type={liqi_type}")

        if liqi_method == LiqiMethod.ActionPrototype:
            # A new action means the previous reaction is done or expired.
            self.last_reaction_pending = False
            if "step" in liqi_data:
                self.last_op_step = liqi_data["step"]
            inner = liqi_data.get("data")
            if inner:
                if "operation" in inner:
                    self.last_operation = inner["operation"]
                    if inner["operation"].get("seat", self.seat) != self.seat:
                        LOGGER.warning(
                            "operation seat %s != self.seat %s",
                            inner["operation"].get("seat"),
                            self.seat,
                        )
                    if "operationList" not in inner["operation"]:
                        LOGGER.warning("No operation list: %s", inner["operation"])
            else:
                LOGGER.warning("No data in liqi_data: %s", liqi_data)

            if liqi_data.get("name") == LiqiAction.NewRound:
                self.kyoku_state.first_round = True
                return self._ms_new_round(liqi_data)

            self.kyoku_state.first_round = False
            return self._ms_action_prototype(liqi_data)

        if liqi_method == LiqiMethod.NotifyGameEndResult:
            return self._ms_game_end_results(liqi_data)

        if liqi_method == LiqiMethod.NotifyGameTerminate:
            self.is_game_ended = True
            return None

        if liqi_method in NO_EFFECT_METHODS:
            return None

        LOGGER.warning("Other liqi msg (ignored): %s", liqi_msg)
        return None

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _ms_sync_game(self, liqi_data: dict[str, Any]) -> dict[str, Any] | None:
        self.is_ms_syncing = True
        LOGGER.debug("Start syncing game")
        protocol = LiqiProtocol()
        sync_msgs = protocol.parse_sync_game(liqi_data)
        reacts: list[dict[str, Any] | None] = []
        for msg in sync_msgs:
            LOGGER.debug("sync msg: %s", msg)
            reacts.append(self.input(msg))
        LOGGER.debug("Finished syncing game")
        self.is_ms_syncing = False
        return reacts[-1] if reacts else None

    def _ms_auth_game(self, liqi_data: dict[str, Any]) -> dict[str, Any] | None:
        try:
            self.mode_id = liqi_data["gameConfig"]["meta"]["modeId"]
        except Exception:
            LOGGER.warning("No modeId in liqi_data['gameConfig']['meta']['modeId']")
            self.mode_id = -1

        seat_list: list[int] = liqi_data.get("seatList") or []
        if not seat_list:
            LOGGER.debug("No seatList in liqi_data, game has likely ended")
            self.is_game_ended = True
            return None
        if len(seat_list) == 4:
            self.game_mode = GameMode.MJ4P
        elif len(seat_list) == 3:
            self.game_mode = GameMode.MJ3P
        else:
            raise RuntimeError(f"Unexpected seat len:{len(seat_list)}")
        LOGGER.info("Game Mode: %s", self.game_mode.name)

        try:
            self.seat = seat_list.index(self.account_id)
        except ValueError as exc:
            raise RuntimeError(
                f"Account {self.account_id} not found in seat list {seat_list}"
            ) from exc
        self.bot.init_bot(self.seat, self.game_mode)
        self.pending_inputs.append({"type": MjaiType.START_GAME, "id": self.seat})
        self._react_all()
        return None  # no reaction for start_game

    def _ms_new_round(self, liqi_data: dict[str, Any]) -> dict[str, Any] | None:
        self.kyoku_state = KyokuState()
        self.pending_inputs = []

        data = liqi_data["data"]
        ks = self.kyoku_state
        ks.bakaze = MJAI_WINDS[data["chang"]]
        dora_marker = cvt_ms2mjai(data["doras"][0])
        ks.doras = [dora_marker]
        ks.honba = data["ben"]
        oya = data["ju"]
        ks.kyoku = oya + 1
        ks.jikaze = MJAI_WINDS[(self.seat - oya) % 4]
        self.kyotaku = data["liqibang"]
        scores = list(data["scores"])
        if self.game_mode == GameMode.MJ3P:
            scores = [*scores, 0]
        self.player_scores = scores
        tehais_mjai: list[list[str]] = [["?"] * 13 for _ in range(4)]
        my_tehai_ms = data["tiles"]
        ks.my_tehai = sort_mjai_tiles([cvt_ms2mjai(tile) for tile in my_tehai_ms])

        # For the first hand, East receives 14 tiles and no separate tsumohai event:
        # Majsoul sorts the hand and the last tile is the drawn one.
        if len(ks.my_tehai) == 14:
            if self.seat != oya:
                raise RuntimeError("14 tiles starting hand but self is not the dealer")
            ks.my_tsumohai = ks.my_tehai[-1]
            ks.my_tehai.pop()
            tehais_mjai[self.seat] = ks.my_tehai
            tsumo_msg: dict[str, Any] | None = {
                "type": MjaiType.TSUMO,
                "actor": self.seat,
                "pai": ks.my_tsumohai,
            }
        elif len(ks.my_tehai) == 13:
            tehais_mjai[self.seat] = ks.my_tehai
            tsumo_msg = {"type": MjaiType.TSUMO, "actor": oya, "pai": "?"}
        else:
            raise RuntimeError(f"Unexpected tehai tiles: {len(my_tehai_ms)=}")

        self.pending_inputs.append(
            {
                "type": MjaiType.START_KYOKU,
                "bakaze": ks.bakaze,
                "dora_marker": dora_marker,
                "honba": ks.honba,
                "kyoku": ks.kyoku,
                "kyotaku": self.kyotaku,
                "oya": oya,
                "scores": scores,
                "tehais": tehais_mjai,
            }
        )
        if tsumo_msg:
            self.pending_inputs.append(tsumo_msg)

        self.is_round_started = True
        return self._react_all(data)

    def _ms_action_prototype(self, liqi_data: dict[str, Any]) -> dict[str, Any] | None:
        name = liqi_data["name"]
        # When a new action arrives, the pending reach acceptance is confirmed,
        # unless the action is a win (the hand ended before acceptance).
        if name != LiqiAction.Hule and self.kyoku_state.pending_reach_acc is not None:
            self.pending_inputs.append(self.kyoku_state.pending_reach_acc)
            self.kyoku_state.pending_reach_acc = None

        data = liqi_data.get("data") or {}
        # Dora reveals (ankan reveals first, before the replacement tsumo)
        if "doras" in data:
            doras = data["doras"]
            if len(doras) > len(self.kyoku_state.doras):
                self.pending_inputs.append(
                    {"type": MjaiType.DORA, "dora_marker": cvt_ms2mjai(doras[-1])}
                )
                self.kyoku_state.doras = list(doras)
                self.kyoku_state.doras = [cvt_ms2mjai(t) for t in self.kyoku_state.doras]

        ks = self.kyoku_state

        if name == LiqiAction.DealTile:
            actor = data["seat"]
            tile = data["tile"]
            if tile == "":
                tile_mjai = "?"
            else:
                tile_mjai = cvt_ms2mjai(tile)
                ks.my_tsumohai = tile_mjai
            self.pending_inputs.append({"type": MjaiType.TSUMO, "actor": actor, "pai": tile_mjai})
            return self._react_all(data)

        if name == LiqiAction.DiscardTile:
            actor = data["seat"]
            tile_mjai = cvt_ms2mjai(data["tile"])
            tsumogiri = data["moqie"]
            if actor == self.seat and ks.my_tehai:
                if ks.my_tsumohai:
                    ks.my_tehai.append(ks.my_tsumohai)
                    ks.my_tsumohai = None
                if tile_mjai in ks.my_tehai:
                    ks.my_tehai.remove(tile_mjai)
                else:
                    LOGGER.warning("Discarded tile %s not in self hand %s", tile_mjai, ks.my_tehai)
                ks.my_tehai = sort_mjai_tiles(ks.my_tehai)
            if data["isLiqi"]:
                if actor == self.seat:
                    ks.self_in_reach = True
                ks.player_reach[actor] = True
                self.pending_inputs.append({"type": MjaiType.REACH, "actor": actor})
                ks.pending_reach_acc = {"type": MjaiType.REACH_ACCEPTED, "actor": actor}
            self.pending_inputs.append(
                {"type": MjaiType.DAHAI, "actor": actor, "pai": tile_mjai, "tsumogiri": tsumogiri}
            )
            return self._react_all(data)

        if name == LiqiAction.ChiPengGang:
            actor = data["seat"]
            target = actor
            consumed_mjai: list[str] = []
            tile_mjai = ""
            for idx, source in enumerate(data["froms"]):
                converted = cvt_ms2mjai(data["tiles"][idx])
                if source != actor:
                    target = source
                    tile_mjai = converted
                else:
                    consumed_mjai.append(converted)
            if actor == self.seat:
                for tile in consumed_mjai:
                    if tile in ks.my_tehai:
                        ks.my_tehai.remove(tile)
                    else:
                        LOGGER.warning("Consumed tile %s not in self hand %s", tile, ks.my_tehai)
                ks.my_tehai = sort_mjai_tiles(ks.my_tehai)
            if target == actor or not consumed_mjai or not tile_mjai:
                LOGGER.warning("Malformed ChiPengGang data: %s", data)
                return self._react_all(data)
            cpg_type = data["type"]
            if cpg_type == ChiPengGang.CHI:
                event = MjaiType.CHI
            elif cpg_type == ChiPengGang.PENG:
                event = MjaiType.PON
            elif cpg_type == ChiPengGang.GANG:
                event = MjaiType.DAIMINKAN
            else:
                raise ValueError(f"Unknown ChiPengGang type {cpg_type}")
            self.pending_inputs.append(
                {
                    "type": event,
                    "actor": actor,
                    "target": target,
                    "pai": tile_mjai,
                    "consumed": consumed_mjai,
                }
            )
            return self._react_all(data)

        if name == LiqiAction.AnGangAddGang:
            actor = data["seat"]
            if data["type"] == MSGangType.AN_GANG:
                tile_mjai = cvt_ms2mjai(data["tiles"])
                consumed = [tile_mjai.replace("r", "")] * 4
                if tile_mjai[0] == "5" and tile_mjai[1] != "z":
                    consumed[0] += "r"
                if actor == self.seat:
                    self._apply_self_kan(consumed, remove_tile=None)
                self.pending_inputs.append(
                    {"type": MjaiType.ANKAN, "actor": actor, "consumed": consumed}
                )
            elif data["type"] == MSGangType.ADD_GANG:
                tile_mjai = cvt_ms2mjai(data["tiles"])
                consumed = [tile_mjai.replace("r", "")] * 3
                if tile_mjai[0] == "5" and not tile_mjai.endswith("r"):
                    consumed[0] = consumed[0] + "r"
                if actor == self.seat:
                    self._apply_self_kan(consumed, remove_tile=tile_mjai)
                self.pending_inputs.append(
                    {
                        "type": MjaiType.KAKAN,
                        "actor": actor,
                        "pai": tile_mjai,
                        "consumed": consumed,
                    }
                )
            else:
                LOGGER.warning("Unknown AnGangAddGang type: %s", data)
                return None
            return self._react_all(data)

        if name == LiqiAction.BaBei:
            actor = data["seat"]
            if actor == self.seat:
                if ks.my_tsumohai:
                    ks.my_tehai.append(ks.my_tsumohai)
                    ks.my_tsumohai = None
                if "N" in ks.my_tehai:
                    ks.my_tehai.remove("N")
                else:
                    LOGGER.warning("N not in self hand %s for BaBei", ks.my_tehai)
                ks.my_tehai = sort_mjai_tiles(ks.my_tehai)
            self.pending_inputs.append({"type": MjaiType.NUKIDORA, "actor": actor, "pai": "N"})
            return self._react_all(data)

        if name in (LiqiAction.Hule, LiqiAction.NoTile, LiqiAction.LiuJu):
            return self._ms_end_kyoku()

        if name == LiqiAction.MJStart:
            return None

        LOGGER.warning("Unknown liqi_data name %s", name)
        return None

    def _apply_self_kan(self, consumed: list[str], remove_tile: str | None) -> None:
        """Update the tracked own hand for an ankan (remove_tile=None) or kakan."""
        ks = self.kyoku_state
        if ks.my_tsumohai:
            ks.my_tehai.append(ks.my_tsumohai)
            ks.my_tsumohai = None
        if remove_tile is not None:
            # Kakan: the called tile is added to the existing pon (the other tiles were tracked
            # in hand before); Majsoul reports the tile that was drawn/added.
            if remove_tile in ks.my_tehai:
                ks.my_tehai.remove(remove_tile)
            else:
                LOGGER.warning("Kakan tile %s not in self hand %s", remove_tile, ks.my_tehai)
        else:
            for tile in consumed:
                plain = tile.replace("r", "")
                for candidate in (tile, plain, plain + "r"):
                    if candidate in ks.my_tehai:
                        ks.my_tehai.remove(candidate)
                        break
                else:
                    LOGGER.warning("Ankan tile %s not in self hand %s", tile, ks.my_tehai)
        ks.my_tehai = sort_mjai_tiles(ks.my_tehai)

    @staticmethod
    def _ms_end_kyoku() -> dict[str, Any] | None:
        return None  # no reaction for end_kyoku

    def _ms_game_end_results(self, liqi_data: dict[str, Any]) -> dict[str, Any] | None:
        self.is_game_ended = True
        return None  # no reaction for end_game

    # ------------------------------------------------------------------
    # Bot interaction
    # ------------------------------------------------------------------

    def _react_all(self, data: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Feed all pending events to the bot and return its last reaction (if any)."""
        if data:
            operation = data.get("operation")
            if not operation or not operation.get("operationList"):
                return None
        pending = self.pending_inputs
        self.pending_inputs = []
        if not pending:
            return None
        try:
            if len(pending) == 1:
                LOGGER.info("Bot in: %s", pending[0])
                output_reaction = self.bot.react(pending[0])
            else:
                LOGGER.info("Bot in (batch):\n%s", "\n".join(str(m) for m in pending))
                output_reaction = self.bot.react_batch(pending)
        except BotNotSupportingMode:
            raise
        except Exception as exc:
            LOGGER.error("Bot react error: %s", exc, exc_info=True)
            output_reaction = None

        if output_reaction is None:
            return None
        LOGGER.info("Bot out: %s", output_reaction)
        reaction_convert_meta(output_reaction, is_3p=self.game_mode == GameMode.MJ3P)
        return output_reaction

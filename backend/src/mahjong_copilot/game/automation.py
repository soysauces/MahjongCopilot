"""Convert MJAI reactions to browser automation steps and run them asynchronously.

Design
------
* An AI reaction is translated into a sequence of atomic :class:`ActionStep` objects
  (mouse move/click/wheel, delays, ...).
* Positions are defined in a virtual 16x9 screen and scaled to the browser viewport.
* Steps run inside an :class:`asyncio.Task` on the API event loop. Every step is awaited on
  the Playwright controller, so nothing blocks the event loop.
* For in-game actions the runner checks ``game_state.last_op_step`` before every step and
  aborts when it changed (e.g. another player pon'd while we were about to chi).
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import time
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass, field
from typing import ClassVar

from ..config import GAME_MODES, Settings
from ..logging_setup import LOGGER
from ..protocol.mjai import (
    MJAI_TILES_19,
    MJAI_TILES_28,
    MJAI_TILES_SORTED,
    GameInfo,
    MjaiType,
    MSType,
    cvt_ms2mjai,
    sort_mjai_tiles,
)
from .browser import GameBrowser
from .img_proc import GameVisual, ImgTemplate
from .session import GameSession
from .ui import UiState

END_GAME = "Auto_EndGame"
JOIN_GAME = "Auto_JoinGame"


class Positions:
    """Screen coordinates constants, in a virtual 16x9 resolution."""

    TEHAI_X: ClassVar[list[float]] = [
        2.23125, 3.021875, 3.8125, 4.603125, 5.39375, 6.184375, 6.975,
        7.765625, 8.55625, 9.346875, 10.1375, 10.928125, 11.71875, 12.509375,
    ]
    TEHAI_Y: ClassVar[float] = 8.3625
    TRUMO_SPACE: ClassVar[float] = 0.246875
    BUTTONS: ClassVar[list[tuple[float, float]]] = [
        (10.875, 7),  # 0 (None)
        (8.6375, 7),  # 1
        (6.4, 7),  # 2
        (10.875, 5.9),  # 3
        (8.6375, 5.9),  # 4
        (6.4, 5.9),  # 5
        (10.875, 4.8),  # Not used
        (8.6375, 4.8),  # Not used
        (6.4, 4.8),  # Not used
    ]
    """button layout::

        5   4   3
        2   1   0

    where an action with higher priority takes a lower position; None is always at 0.
    """

    CANDIDATES: ClassVar[list[tuple[float, float]]] = [
        (3.6625, 6.3), (4.49625, 6.3), (5.33, 6.3), (6.16375, 6.3), (6.9975, 6.3),
        (7.83125, 6.3),  # 5 mid
        (8.665, 6.3), (9.49875, 6.3), (10.3325, 6.3), (11.16625, 6.3), (12, 6.3),
    ]
    """chi/pon/daiminkan candidates (combinations); index = (-(len/2)+idx+0.5)*2+5"""

    CANDIDATES_KAN: ClassVar[list[tuple[float, float]]] = [
        (4.325, 6.3), (5.4915, 6.3), (6.6583, 6.3),
        (7.825, 6.3),  # 3 mid
        (8.9917, 6.3), (10.1583, 6.3), (11.325, 6.3),
    ]
    """kakan/ankan candidates (combinations); idx_kan = int((-(len/2)+idx+0.5)*2+3)"""

    EMOJI_BUTTON: ClassVar[tuple[float, float]] = (15.675, 4.9625)
    EMOJIS: ClassVar[list[tuple[float, float]]] = [
        (12.4, 3.5), (13.65, 3.5), (14.8, 3.5),  # 1 2 3
        (12.4, 5.0), (13.65, 5.0), (14.8, 5.0),  # 4 5 6
        (12.4, 6.5), (13.65, 6.5), (14.8, 6.5),  # 7 8 9
    ]
    """emoji positions::

        0 1 2
        3 4 5
        6 7 8
    """

    GAMEOVER: ClassVar[list[tuple[float, float]]] = [
        (14.35, 8.12),  # OK button
        (6.825, 6.8),  # affinity gift
    ]
    MENUS: ClassVar[list[tuple[float, float]]] = [
        (11.5, 2.75),  # Ranked
    ]
    LEVELS: ClassVar[list[tuple[float, float]]] = [
        (11.5, 3.375),  # Bronze
        (11.5, 4.825),  # Silver
        (11.5, 6.15),  # Gold
        (11.5, 5.425),  # Jade (wheel)
        (11.5, 6.825),  # Throne (wheel)
    ]
    MODES: ClassVar[list[tuple[float, float]]] = [
        (11.6, 3.325),  # 4E
        (11.6, 4.675),  # 4S
        (11.6, 6.1),  # 3E
        (11.6, 7.35),  # 3S
    ]


MJAI_2_MS_TYPE: dict[str, MSType] = {
    MjaiType.NONE: MSType.NONE,
    MjaiType.CHI: MSType.CHI,
    MjaiType.PON: MSType.PON,
    MjaiType.DAIMINKAN: MSType.DAIMINKAN,
    MjaiType.HORA: MSType.HORA,  # MJAI hora might also be mapped to zimo (see cvt_type_mjai_2_ms)
    MjaiType.ANKAN: MSType.ANKAN,
    MjaiType.KAKAN: MSType.KAKAN,
    MjaiType.REACH: MSType.REACH,
    MjaiType.RYUKYOKU: MSType.RYUKYOKU,
    MjaiType.NUKIDORA: MSType.NUKIDORA,
}
"""Map MJAI type to Majsoul operation type."""

ACTION_PRIORITY = [
    0,  # none
    99,  # Discard - no discard button; off the chart, positioned last in the operation list
    4,  # Chi
    3,  # Pon
    3,  # Ankan
    2,  # Daiminkan
    3,  # Kakan
    2,  # Reach
    1,  # Zimo
    1,  # Rong
    5,  # Ryukyoku
    4,  # Nukidora
]
"""Priority of the actions when allocated to buttons in Majsoul. None is always the lowest."""


def cvt_type_mjai_2_ms(mjai_type: str, gi: GameInfo) -> MSType:
    """Convert MJAI type str to MSType enum."""
    if gi.my_tsumohai and mjai_type == MjaiType.HORA:
        return MSType.ZIMO
    return MJAI_2_MS_TYPE[mjai_type]


@dataclass
class ActionStep:
    """An atomic action step like a single click / move / wheel / delay."""

    ignore_step_change: bool = field(default=False, init=False)


@dataclass
class ActionStepMove(ActionStep):
    """Move mouse to x,y (client resolution)."""

    x: float
    y: float
    steps: int = field(default=5)


@dataclass
class ActionStepClick(ActionStep):
    """Click mouse left at current position."""

    delay: float = field(default=80)  # ms between down and up


@dataclass
class ActionStepMouseDown(ActionStep):
    """Mouse down action."""


@dataclass
class ActionStepMouseUp(ActionStep):
    """Mouse up action."""


@dataclass
class ActionStepWheel(ActionStep):
    """Mouse wheel action."""

    dx: float
    dy: float


@dataclass
class ActionStepDelay(ActionStep):
    """Delay action (seconds)."""

    delay: float


async def _sync_to_async(steps: Iterable[ActionStep]) -> AsyncIterator[ActionStep]:
    for step in steps:
        yield step


class Automation:
    """Translate MJAI reactions into browser actions and execute them as asyncio tasks."""

    def __init__(self, browser: GameBrowser, settings: Callable[[], Settings]) -> None:
        if browser is None:
            raise ValueError("Browser is None")
        self.executor = browser
        self._settings = settings
        self.g_v = GameVisual(browser)

        self._task: asyncio.Task[None] | None = None
        self._task_name: str = ""
        self._task_desc: str = ""
        self.last_exe_time: float = -1.0

        self.ui_state: UiState = UiState.NOT_RUNNING
        self.last_emoji_time: float = 0.0

    @property
    def st(self) -> Settings:
        """Current settings snapshot."""
        return self._settings()

    # ------------------------------------------------------------------
    # Task management
    # ------------------------------------------------------------------

    def is_running_execution(self) -> bool:
        """True while an automation task is still running."""
        return self._task is not None and not self._task.done()

    def running_task_info(self) -> tuple[str, str] | None:
        """(name, desc) of the running task, or None."""
        if self.is_running_execution():
            return (self._task_name, self._task_desc)
        return None

    def stop_previous(self) -> None:
        """Cancel the previous task if it is still running."""
        task = self._task
        self._task = None
        if task is not None and not task.done():
            LOGGER.info("Stopping previous action: %s", self._task_name)
            task.cancel()

    async def shutdown(self) -> None:
        """Cancel the running task and wait for it to finish (used on app shutdown)."""
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def _start_steps(
        self,
        name: str,
        desc: str,
        steps: Iterable[ActionStep] | AsyncIterator[ActionStep],
        game_state: GameSession | None,
    ) -> None:
        self.stop_previous()
        self._task_name = name
        self._task_desc = desc
        self.last_exe_time = -1.0
        iterator: AsyncIterator[ActionStep] = (
            steps if isinstance(steps, AsyncIterator) else _sync_to_async(steps)
        )
        self._task = asyncio.create_task(
            self._run_task(name, iterator, game_state), name=name
        )

    async def _run_task(
        self,
        name: str,
        steps: AsyncIterator[ActionStep],
        game_state: GameSession | None,
    ) -> None:
        op_step = game_state.last_op_step if game_state is not None else None
        LOGGER.debug("Start executing task: %s, %s", name, self._task_desc)
        try:
            async for step in steps:
                if game_state is not None:
                    # A new liqi operation means the old action has expired.
                    new_step = game_state.last_op_step
                    if op_step != new_step and not step.ignore_step_change:
                        LOGGER.debug(
                            "Cancel executing %s due to step change(%s -> %s)", name, op_step, new_step
                        )
                        return
                await self._run_step(step)
            LOGGER.debug("Finished executing task: %s", name)
        except asyncio.CancelledError:
            LOGGER.debug("Cancel executing %s. Task cancelled", name)
        except Exception as exc:
            LOGGER.error("Error executing automation task %s: %s", name, exc, exc_info=True)
        finally:
            if self._task is asyncio.current_task():
                self._task = None

    async def _run_step(self, step: ActionStep) -> None:
        if isinstance(step, ActionStepMove):
            await self.executor.mouse_move(step.x, step.y, step.steps)
        elif isinstance(step, ActionStepClick):
            await self.executor.mouse_down()
            await asyncio.sleep(step.delay / 1000)
            await self.executor.mouse_up()
        elif isinstance(step, ActionStepMouseDown):
            await self.executor.mouse_down()
        elif isinstance(step, ActionStepMouseUp):
            await self.executor.mouse_up()
        elif isinstance(step, ActionStepWheel):
            await self.executor.mouse_wheel(step.dx, step.dy)
        elif isinstance(step, ActionStepDelay):
            await asyncio.sleep(step.delay)
        else:
            raise NotImplementedError(f"Execution not implemented for step type {type(step)}")
        self.last_exe_time = time.time()

    def _cancel_task_if(self, *names: str) -> None:
        info = self.running_task_info()
        if info is not None and info[0] in names:
            self.stop_previous()

    # ------------------------------------------------------------------
    # Guards and decision helpers
    # ------------------------------------------------------------------

    def can_automate(self, cancel_on_running: bool = False, limit_state: UiState | None = None) -> bool:
        """True if automation conditions are met."""
        if not self.st.enable_automation:
            return False
        if not self.executor.is_page_normal():
            return False
        if cancel_on_running and self.is_running_execution():
            return False
        return not (limit_state is not None and self.ui_state != limit_state)

    def get_delay(self, mjai_action: dict, gi: GameInfo, subtract: float = 0.0) -> float:
        """Initial delay before performing ``mjai_action`` based on its type and game info."""
        st = self.st
        mjai_type = mjai_action["type"]
        delay = random.uniform(st.delay_random_lower, st.delay_random_upper)
        if mjai_type == MjaiType.DAHAI:
            # extra time for first round and East
            if gi.is_first_round and gi.jikaze == "E":
                delay += 4.5
            extra_time = 0.0
            pai = mjai_action["pai"]
            if pai in MJAI_TILES_19 or pai == gi.my_tsumohai:
                extra_time += 0.0
            elif pai in MJAI_TILES_28:
                extra_time += 0.5
            else:
                extra_time += random.uniform(0.75, 1.0)
            if gi.n_other_reach() > 0:  # extra time for other reach
                extra_time += random.uniform(0.20, 0.30) * gi.n_other_reach()
            delay += min(extra_time, 3.0)
        elif mjai_type == MjaiType.REACH:
            delay += 1.0
        elif mjai_type in (MjaiType.HORA, MjaiType.NUKIDORA):
            delay += 0.0
        elif mjai_type == MjaiType.RYUKYOKU:
            if gi.jikaze == "E":
                delay += 1.5
            delay += 2.0
        else:  # chi/pon/kan/others
            delay += 0.5

        subtract = max(0.0, subtract - 0.5)
        return max(0.0, delay - subtract)

    def automate_action(self, mjai_action: dict, game_state: GameSession) -> bool:
        """Execute the action given by the MJAI message. Returns True if automation started."""
        if not self.can_automate():
            return False
        if game_state is None or mjai_action is None:
            return False

        self.stop_previous()
        gi = game_state.get_game_info()
        if gi is None:
            LOGGER.error("No game info for automation")
            return False
        op_step = game_state.last_op_step
        mjai_type = mjai_action["type"]

        if self.st.ai_randomize_choice:  # randomize choice
            mjai_action = self.randomize_action(mjai_action, gi)

        more_steps: list[ActionStep]
        if mjai_type == MjaiType.DAHAI:
            if gi.self_reached:
                # already in reach state, no need to automate dahai
                LOGGER.info("Skip automating dahai, already in REACH")
                game_state.last_reaction_pending = False  # cancel pending state so it won't be retried
                return False
            more_steps = self.steps_action_dahai(mjai_action, gi)
        elif mjai_type in [
            MjaiType.NONE, MjaiType.CHI, MjaiType.PON, MjaiType.DAIMINKAN, MjaiType.ANKAN,
            MjaiType.KAKAN, MjaiType.HORA, MjaiType.REACH, MjaiType.RYUKYOKU, MjaiType.NUKIDORA,
        ]:
            liqi_operation = game_state.last_operation or {}
            more_steps = self.steps_button_action(mjai_action, gi, liqi_operation)
        else:
            LOGGER.error("No automation for unrecognized mjai type: %s", mjai_type)
            return False

        delay = self.get_delay(mjai_action, gi, game_state.last_reaction_time or 0.0)
        action_steps: list[ActionStep] = [ActionStepDelay(delay), *more_steps]
        pai = mjai_action.get("pai", "")
        calc_time = game_state.last_reaction_time or 0.0
        desc = (
            f"Automating action {mjai_type} {pai}"
            f" (step={op_step}, calc_time={calc_time:.2f}s, delay={delay:.2f}s,"
            f" total_delay={calc_time + delay:.2f}s)"
        )
        self._start_steps(f"Auto_{mjai_type}_{pai}", desc, action_steps, game_state)
        return True

    def randomize_action(self, action: dict, gi: GameInfo) -> dict:
        """Pick a discard according to the AI probabilities from the top 3 options."""
        n = self.st.ai_randomize_choice
        if n == 0:
            return action
        if action["type"] != MjaiType.DAHAI:
            return action
        orig_pai = action["pai"]
        options: list[tuple[str, float]] = action.get("meta_options") or []
        # get dahai options (tile only) from the top 3
        top_ops = [(k, v) for k, v in options[:3] if k in MJAI_TILES_SORTED]
        if not top_ops:
            return action
        # pick from top3 according to probability, flattened by the randomization strength
        power = 1 / (0.2 * n)
        sum_probs = sum(v**power for _k, v in top_ops)
        top_ops_powered = [(k, v**power / sum_probs) for k, v in top_ops]

        cumulative_probs = [top_ops_powered[0][1]]
        for i in range(1, len(top_ops_powered)):
            cumulative_probs.append(cumulative_probs[-1] + top_ops_powered[i][1])

        rand_prob = random.random()
        chosen_pai = orig_pai  # default in case no option is selected
        prob = top_ops_powered[0][1]
        orig_prob = top_ops[0][1]
        for i, cum_prob in enumerate(cumulative_probs):
            if rand_prob < cum_prob:
                chosen_pai = top_ops_powered[i][0]
                prob = top_ops_powered[i][1]
                orig_prob = top_ops[i][1]
                break

        if chosen_pai == orig_pai:
            change_str = f"{action['pai']} Unchanged"
        else:
            change_str = f"{action['pai']} -> {chosen_pai}"

        tsugomiri = chosen_pai == gi.my_tsumohai
        new_action = {
            "type": MjaiType.DAHAI,
            "actor": action["actor"],
            "pai": chosen_pai,
            "tsumogiri": tsugomiri,
        }
        LOGGER.debug(
            "Randomized dahai: %s ([%s] %.1f%% -> %.1f%%)",
            change_str, n, orig_prob * 100, prob * 100,
        )
        return new_action

    def last_exec_time(self) -> float:
        """Timestamp of the last executed action step, or -1."""
        return self.last_exe_time

    def automate_retry_pending(self, game_state: GameSession | None) -> None:
        """Retry a pending reaction when the previous automation attempt did not go through."""
        if not self.can_automate(True, UiState.IN_GAME):
            return
        if time.time() - self.last_exec_time() < self.st.auto_retry_interval:
            return
        if game_state is None:
            return
        pending_action = game_state.get_pending_reaction()
        if pending_action is None:
            return
        LOGGER.info("Retry automating pending reaction: %s", pending_action["type"])
        self.automate_action(pending_action, game_state)

    def automate_send_emoji(self) -> None:
        """Send a random emoji, following the configured rate and interval."""
        if not self.can_automate(True, UiState.IN_GAME):
            return
        if time.time() - self.last_emoji_time < self.st.auto_emoji_intervel:
            return
        if random.random() > self.st.auto_reply_emoji_rate:
            return

        idx = random.randint(0, 8)
        x, y = Positions.EMOJI_BUTTON
        steps = [
            ActionStepDelay(random.uniform(1.5, 3.0)),
            ActionStepMove(x * self.scaler, y * self.scaler),
            ActionStepDelay(random.uniform(0.1, 0.2)),
            ActionStepClick(),
        ]
        x, y = Positions.EMOJIS[idx]
        steps += [
            ActionStepMove(x * self.scaler, y * self.scaler),
            ActionStepDelay(random.uniform(0.1, 0.2)),
            ActionStepClick(),
        ]
        self._start_steps(f"SendEmoji{idx}", f"Send emoji {idx}", steps, None)
        self.last_emoji_time = time.time()

    def automate_idle_mouse_move(self, prob: float) -> bool:
        """Move the mouse around with probability ``prob`` to avoid AFK detection."""
        if not self.can_automate(True, UiState.IN_GAME):
            return False
        if not self.st.auto_idle_move:
            return False
        if prob > random.random():
            action_steps = self.steps_move_to_center(False)
            action_steps += self.steps_move_to_center(False)
            action_steps += self.steps_move_to_center(False)
            self._start_steps("IdleMove", "Move mouse around in other's turn", action_steps, None)
            return True
        return False

    # ------------------------------------------------------------------
    # Step generators
    # ------------------------------------------------------------------

    def steps_action_dahai(self, mjai_action: dict, gi: GameInfo) -> list[ActionStep]:
        """Generate steps for a dahai (discard tile) action."""
        dahai = mjai_action["pai"]
        tsumogiri = mjai_action["tsumogiri"]
        if tsumogiri:  # tsumogiri: discard right most
            dahai_count = len([tile for tile in gi.my_tehai if tile != "?"])
            if dahai != gi.my_tsumohai:
                LOGGER.warning(
                    "tsumogiri but dahai %s != game tsumohai %s", dahai, gi.my_tsumohai
                )
            # Majsoul on East first round: 14-tile tehai + no tsumohai
            if gi.is_first_round and gi.jikaze == "E":
                x = Positions.TEHAI_X[min(dahai_count, len(Positions.TEHAI_X) - 1)]
            else:
                x = Positions.TEHAI_X[min(dahai_count, len(Positions.TEHAI_X) - 1)] + Positions.TRUMO_SPACE
            y = Positions.TEHAI_Y
            steps = self.steps_randomized_move(x, y)
        else:  # tedashi: find the index and discard
            try:
                idx = gi.my_tehai.index(dahai)
            except ValueError:
                LOGGER.error("Dahai tile %s not found in hand %s", dahai, gi.my_tehai)
                return []
            steps = self.steps_randomized_move(Positions.TEHAI_X[idx], Positions.TEHAI_Y)

        # drag or click to dahai
        if self.st.auto_dahai_drag:
            steps += self.steps_mouse_drag_to_center()
        else:
            steps += self.steps_mouse_click()
            steps += self.steps_move_to_center(True)  # avoid highlighting a tile
        return steps

    @staticmethod
    def _process_oplist_for_kan(mstype_from_mjai: MSType, op_list: list[dict]) -> list[dict]:
        """Merge ankan/kakan combinations into the operation type used by the AI.

        Ankan and kakan share one Kan button, so the candidates are merged and the other
        operation is removed from the list.
        """
        kan_combs: list[str] = []
        idx_to_keep = None
        idx_to_del = None
        for idx, op in enumerate(op_list):
            op_type = op["type"]
            if op_type in (MSType.KAKAN, MSType.ANKAN):
                if op_type == MSType.KAKAN:
                    kan_combs = list(op.get("combination", [])) + kan_combs
                elif op_type == MSType.ANKAN:
                    kan_combs = kan_combs + list(op.get("combination", []))
                if op_type == mstype_from_mjai:
                    idx_to_keep = idx
                else:
                    idx_to_del = idx

        if idx_to_keep is None:
            LOGGER.error("No matching type %s found in op list: %s", mstype_from_mjai, op_list)
            return op_list
        op_list[idx_to_keep]["combination"] = kan_combs
        if idx_to_del is not None:
            op_list.pop(idx_to_del)
        return op_list

    def steps_button_action(
        self, mjai_action: dict, gi: GameInfo, liqi_operation: dict
    ) -> list[ActionStep]:
        """Generate action steps for button actions (chi, pon, kan, reach, ...)."""
        if "operationList" not in liqi_operation:  # no liqi operations provided
            return []

        op_list = [dict(op) for op in liqi_operation["operationList"]]
        op_list.append({"type": 0})  # add None/Pass button
        op_list.sort(key=lambda x: ACTION_PRIORITY[x["type"]])

        mjai_type = mjai_action["type"]
        mstype_from_mjai = cvt_type_mjai_2_ms(mjai_type, gi)

        if mstype_from_mjai in (MSType.ANKAN, MSType.KAKAN):
            op_list = self._process_oplist_for_kan(mstype_from_mjai, op_list)

        steps: list[ActionStep] = []
        the_op = None
        for idx, op in enumerate(op_list):
            if op["type"] == mstype_from_mjai:
                x, y = Positions.BUTTONS[idx]
                steps += self.steps_randomized_move_click(x, y)
                the_op = op
                break
        if the_op is None:
            LOGGER.error("for mjai %s liqi msg has no matching op. Op list: %s", mjai_type, op_list)
            return steps

        if mstype_from_mjai == MSType.REACH:
            reach_dahai = mjai_action.get("reach_dahai")
            if reach_dahai:
                delay = self.get_delay(reach_dahai, gi)
                steps.append(ActionStepDelay(delay))
                steps += self.steps_action_dahai(reach_dahai, gi)
            return steps

        if mstype_from_mjai in (
            MSType.CHI, MSType.PON, MSType.DAIMINKAN, MSType.KAKAN, MSType.ANKAN
        ):
            mjai_consumed = sort_mjai_tiles(mjai_action["consumed"])
            combs = the_op.get("combination", [])
            if len(combs) == 1:  # only one option, the button click is enough
                return steps
            if len(combs) == 0:
                LOGGER.warning("mjai type %s, but no combination in liqi operation list", mjai_type)
                return steps
            # MJAI ``consumed`` lists only the tiles taken from the hand (e.g. 2 tiles for
            # chi/pon), while Majsoul combinations may include the called tile as well.
            # Accept both representations so the matching candidate is still found.
            pai = mjai_action.get("pai")
            consumed_with_pai = sort_mjai_tiles([*mjai_consumed, pai]) if pai else None
            for idx, comb in enumerate(combs):
                consumed_liqi = sort_mjai_tiles([cvt_ms2mjai(t) for t in comb.split("|")])
                if mjai_consumed == consumed_liqi or consumed_with_pai == consumed_liqi:
                    delay = len(combs) * (0.5 + random.random())
                    steps.append(ActionStepDelay(delay))
                    if mstype_from_mjai in (MSType.CHI, MSType.PON, MSType.DAIMINKAN):
                        candidate_idx = int((-(len(combs) / 2) + idx + 0.5) * 2 + 5)
                        x, y = Positions.CANDIDATES[candidate_idx]
                    else:
                        candidate_idx = int((-(len(combs) / 2) + idx + 0.5) * 2 + 3)
                        x, y = Positions.CANDIDATES_KAN[candidate_idx]
                    steps += self.steps_randomized_move_click(x, y)
                    return steps
        return steps

    @property
    def scaler(self) -> float:
        """Scaler for 16x9 -> game resolution."""
        return self.executor.width / 16

    def steps_randomized_move(self, x: float, y: float) -> list[ActionStep]:
        """Steps for a (optionally randomized) mouse move to x,y in 16x9 coordinates."""
        steps: list[ActionStep] = []
        if self.st.auto_random_move:
            for _ in range(3):
                rx = max(0.0, min(16.0, x + 16 * random.uniform(-0.5, 0.5)))
                ry = max(0.0, min(9.0, y + 9 * random.uniform(-0.5, 0.5)))
                steps.append(ActionStepMove(rx * self.scaler, ry * self.scaler, random.randint(2, 5)))
                steps.append(ActionStepDelay(random.uniform(0.05, 0.11)))
        steps.append(ActionStepMove(x * self.scaler, y * self.scaler, random.randint(2, 5)))
        return steps

    def steps_randomized_move_click(self, x: float, y: float) -> list[ActionStep]:
        """Steps for a randomized mouse move followed by a click."""
        steps = self.steps_randomized_move(x, y)
        steps.append(ActionStepDelay(random.uniform(0.3, 0.5)))
        steps.append(ActionStepClick(random.randint(60, 100)))
        return steps

    @staticmethod
    def steps_mouse_click() -> list[ActionStep]:
        """Steps for a simple click at the current position."""
        return [ActionStepDelay(random.uniform(0.2, 0.4)), ActionStepClick(random.randint(60, 100))]

    def steps_mouse_drag_to_center(self) -> list[ActionStep]:
        """Steps for dragging the mouse to the screen center (e.g. for dahai)."""
        steps: list[ActionStep] = [
            ActionStepDelay(random.uniform(0.1, 0.3)),
            ActionStepMouseDown(),
            *self.steps_move_to_center(False),
            ActionStepDelay(random.uniform(0.1, 0.3)),
            ActionStepMouseUp(),
        ]
        return steps

    def steps_move_to_center(self, ignore_step_change: bool = False) -> list[ActionStep]:
        """Steps for moving the mouse to a random point near the screen center."""
        delay_step = ActionStepDelay(random.uniform(0.2, 0.3))
        delay_step.ignore_step_change = ignore_step_change
        xmid, ymid = 16 * random.uniform(0.25, 0.75), 9 * random.uniform(0.25, 0.75)
        move_step = ActionStepMove(xmid * self.scaler, ymid * self.scaler, random.randint(2, 5))
        move_step.ignore_step_change = ignore_step_change
        return [delay_step, move_step]

    @staticmethod
    def steps_random_wheels(total_dx: float, total_dy: float) -> list[ActionStep]:
        """Steps for a smooth mouse wheel scroll."""
        steps: list[ActionStep] = []
        times = random.randint(4, 6)
        for _ in range(times):
            steps.append(ActionStepWheel(total_dx / times, total_dy / times))
            steps.append(ActionStepDelay(random.uniform(0.05, 0.10)))
        return steps

    # ------------------------------------------------------------------
    # Lobby / game lifecycle hooks
    # ------------------------------------------------------------------

    def on_lobby_login(self, _liqimsg: dict | None = None) -> None:
        """Lobby login handler."""
        if self.ui_state != UiState.IN_GAME:
            self.stop_previous()
            self.ui_state = UiState.MAIN_MENU

    def on_enter_game(self) -> None:
        """Enter game handler."""
        self.stop_previous()
        self.ui_state = UiState.IN_GAME

    def on_end_game(self) -> None:
        """End game handler (keeps automation state for the auto-join flow)."""
        self.stop_previous()
        if self.ui_state != UiState.NOT_RUNNING:
            self.ui_state = UiState.GAME_ENDING

    def on_exit_lobby(self) -> None:
        """Lobby websocket closed handler."""
        if self.ui_state != UiState.IN_GAME:
            self.stop_previous()
            self.ui_state = UiState.NOT_RUNNING

    def automate_end_game(self) -> bool:
        """Automate leaving the game result screen back to the main menu."""
        if not self.can_automate():
            return False
        if self.st.auto_join_game is False:
            return False
        self.stop_previous()
        self._start_steps(END_GAME, "Going back to main menu from game ending", self._end_game_iter(), None)
        return True

    async def _end_game_iter(self) -> AsyncIterator[ActionStep]:
        # generate action steps for exiting a match until the main menu is detected
        while True:
            res, diff = await self.g_v.comp_temp(ImgTemplate.MAIN_MENU)
            if res:  # stop on main menu
                LOGGER.debug("Visual sees main menu with diff %.1f", diff)
                self.ui_state = UiState.MAIN_MENU
                break
            yield ActionStepDelay(random.uniform(2, 3))
            x, y = Positions.GAMEOVER[0]
            for step in self.steps_randomized_move_click(x, y):
                yield step

    def automate_join_game(self) -> bool:
        """Automate joining the next game."""
        if not self.can_automate():
            return False
        if self.st.auto_join_game is False:
            return False
        self.stop_previous()
        desc = f"Joining game (level={self.st.auto_join_level}, mode={self.st.auto_join_mode})"
        self._start_steps(JOIN_GAME, desc, self._join_game_iter(), None)
        return True

    async def _join_game_iter(self) -> AsyncIterator[ActionStep]:
        # generate action steps for joining the next game
        while True:  # Wait for main menu
            res, _diff = await self.g_v.comp_temp(ImgTemplate.MAIN_MENU)
            if res:
                self.ui_state = UiState.MAIN_MENU
                break
            yield ActionStepDelay(random.uniform(0.5, 1))

        # click on Ranked Mode
        x, y = Positions.MENUS[0]
        for step in self.steps_randomized_move_click(x, y):
            yield step
        yield ActionStepDelay(random.uniform(0.5, 1.5))

        # click on level
        level = self.st.auto_join_level
        if level >= 3:  # jade/throne require mouse wheel
            wx, wy = Positions.LEVELS[1]
            for step in self.steps_randomized_move(wx, wy):
                yield step
            yield ActionStepDelay(random.uniform(0.5, 0.9))
            for step in self.steps_random_wheels(0, 1000):
                yield step
            yield ActionStepDelay(random.uniform(0.5, 1))
        x, y = Positions.LEVELS[level]
        for step in self.steps_randomized_move_click(x, y):
            yield step
        yield ActionStepDelay(random.uniform(0.5, 1.5))

        # click on mode
        mode_idx = GAME_MODES.index(self.st.auto_join_mode)
        x, y = Positions.MODES[mode_idx]
        for step in self.steps_randomized_move_click(x, y):
            yield step

    def decide_lobby_action(self) -> None:
        """Decide which lobby action (join / leave game) to execute based on the UI state."""
        if not self.can_automate(True):
            return
        if self.last_exe_time >= 0 and time.time() - self.last_exe_time < self.st.auto_retry_interval:
            return
        if self.ui_state == UiState.NOT_RUNNING:
            pass
        elif self.ui_state == UiState.MAIN_MENU:
            self.automate_join_game()
        elif self.ui_state == UiState.IN_GAME:
            pass
        elif self.ui_state == UiState.GAME_ENDING:
            self.automate_end_game()
        else:
            LOGGER.error("Unknown UI state: %s", self.ui_state)

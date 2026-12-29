"""Tests for the browser automation planner and runner (no real browser needed)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any

import pytest

import mahjong_copilot.game.automation as automation_module
from mahjong_copilot.config import GAME_MODES, Settings
from mahjong_copilot.game.automation import (
    ActionStepClick,
    ActionStepDelay,
    ActionStepMouseDown,
    ActionStepMouseUp,
    ActionStepMove,
    ActionStepWheel,
    Automation,
    Positions,
)
from mahjong_copilot.game.ui import UiState
from mahjong_copilot.protocol.mjai import GameInfo, MSType


class FakeBrowser:
    """Records mouse input instead of driving Playwright."""

    def __init__(self, width: int = 1280, height: int = 720) -> None:
        self.width = width
        self.height = height
        self.events: list[tuple[Any, ...]] = []

    def is_page_normal(self) -> bool:
        return True

    async def mouse_move(self, x: float, y: float, steps: int = 5) -> None:
        self.events.append(("move", round(x, 3), round(y, 3), steps))

    async def mouse_down(self) -> None:
        self.events.append(("down",))

    async def mouse_up(self) -> None:
        self.events.append(("up",))

    async def mouse_wheel(self, dx: float, dy: float) -> None:
        self.events.append(("wheel", dx, dy))

    async def screenshot(self, timeout_ms: int = 5000) -> bytes | None:
        return None


class FakeSession:
    def __init__(self, gi: GameInfo, operation: dict[str, Any] | None = None) -> None:
        self.gi = gi
        self.last_op_step = 1
        self.last_operation: dict[str, Any] | None = operation or {"operationList": []}
        self.last_reaction_time: float | None = 2.0
        self.last_reaction_pending = True

    def get_game_info(self) -> GameInfo:
        return self.gi


def make_gi(**overrides: Any) -> GameInfo:
    base: dict[str, Any] = {
        "bakaze": "E",
        "jikaze": "S",
        "kyoku": 1,
        "honba": 0,
        "kyotaku": 0,
        "my_tehai": ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "1p", "2p", "3p"],
        "my_tsumohai": "4p",
        "self_reached": False,
        "self_seat": 0,
        "player_reached": [False, False, False, False],
        "is_first_round": False,
        "scores": [25000, 25000, 25000, 25000],
        "dora_markers": ["1m"],
        "mode": "4P",
    }
    base.update(overrides)
    return GameInfo(**base)


def make_automation(settings: Settings | None = None) -> tuple[Automation, FakeBrowser]:
    settings = settings or Settings(
        enable_automation=True,
        auto_random_move=False,
        auto_dahai_drag=False,
        delay_random_lower=0.0,
        delay_random_upper=0.0,
    )
    browser = FakeBrowser()
    auto = Automation(browser, lambda: settings)  # type: ignore[arg-type]
    auto.ui_state = UiState.IN_GAME
    return auto, browser


@pytest.fixture
def fast_random(monkeypatch):
    """Make automation deterministic: every uniform(a, b)/randint(a, b) picks the low bound."""
    monkeypatch.setattr(automation_module.random, "uniform", lambda a, b: a)
    monkeypatch.setattr(automation_module.random, "randint", lambda a, b: a)


@pytest.fixture
def no_sleep(monkeypatch):
    real_sleep = asyncio.sleep

    async def _fake_sleep(_delay: float) -> None:
        await real_sleep(0)

    monkeypatch.setattr(automation_module.asyncio, "sleep", _fake_sleep)


# ---------------------------------------------------------------------------
# Delays
# ---------------------------------------------------------------------------


def test_get_delay_rules() -> None:
    settings = Settings(delay_random_lower=1.0, delay_random_upper=1.0)
    auto, _ = make_automation(settings)
    gi = make_gi()

    assert auto.get_delay({"type": "chi"}, gi) == pytest.approx(1.5)
    assert auto.get_delay({"type": "pon"}, gi) == pytest.approx(1.5)
    assert auto.get_delay({"type": "reach"}, gi) == pytest.approx(2.0)
    assert auto.get_delay({"type": "hora"}, gi) == pytest.approx(1.0)
    assert auto.get_delay({"type": "ryukyoku"}, gi) == pytest.approx(3.0)
    assert auto.get_delay({"type": "ryukyoku"}, make_gi(jikaze="E")) == pytest.approx(4.5)

    # dahai of a terminal/honor tile has no extra time
    assert auto.get_delay({"type": "dahai", "pai": "1m"}, gi) == pytest.approx(1.0)
    assert auto.get_delay({"type": "dahai", "pai": "2m"}, gi) == pytest.approx(1.5)
    simple = auto.get_delay({"type": "dahai", "pai": "3m"}, gi)
    assert 1.75 <= simple <= 2.0
    # tsumogiri of the freshly drawn tile also gets no extra time
    assert auto.get_delay({"type": "dahai", "pai": "4p"}, gi) == pytest.approx(1.0)
    # first round as East gets a large bonus
    assert auto.get_delay({"type": "dahai", "pai": "1m"}, make_gi(jikaze="E", is_first_round=True)) == pytest.approx(5.5)
    # other players in riichi
    gi_reach = make_gi(player_reached=[False, True, True, False])
    delay = auto.get_delay({"type": "dahai", "pai": "1m"}, gi_reach)
    assert 1.4 <= delay <= 1.6
    # subtract (with the -0.5 offset, never below zero)
    assert auto.get_delay({"type": "chi"}, gi, subtract=1.0) == pytest.approx(1.0)
    assert auto.get_delay({"type": "chi"}, gi, subtract=0.4) == pytest.approx(1.5)
    assert auto.get_delay({"type": "chi"}, gi, subtract=2.0) == 0.0
    assert auto.get_delay({"type": "chi"}, gi, subtract=10.0) == 0.0


# ---------------------------------------------------------------------------
# Randomizing AI choices
# ---------------------------------------------------------------------------


def test_randomize_action(monkeypatch) -> None:
    settings = Settings(ai_randomize_choice=1)
    auto, _ = make_automation(settings)
    gi = make_gi(my_tsumohai="4p")
    action = {
        "type": "dahai",
        "actor": 0,
        "pai": "1m",
        "tsumogiri": False,
        "meta_options": [("1m", 0.6), ("2m", 0.3), ("3m", 0.08), ("4m", 0.02)],
    }

    monkeypatch.setattr(automation_module.random, "random", lambda: 0.0)
    first = auto.randomize_action(action, gi)
    assert first["pai"] == "1m"
    assert first["tsumogiri"] is False
    assert first["type"] == "dahai"
    assert set(first) == {"type", "actor", "pai", "tsumogiri"}

    monkeypatch.setattr(automation_module.random, "random", lambda: 0.999)
    last = auto.randomize_action(action, gi)
    assert last["pai"] == "2m"  # only the top 3 options are eligible; 4m is never picked
    assert last["tsumogiri"] is False

    # The original action is never mutated
    assert action["pai"] == "1m"

    # Tsumogiri flag is recomputed against the drawn tile
    tsumo = auto.randomize_action(action, make_gi(my_tsumohai="2m"))
    assert tsumo["pai"] == "2m"
    assert tsumo["tsumogiri"] is True

    # Disabled / non-dahai actions pass through unchanged
    assert make_automation(Settings(ai_randomize_choice=0))[0].randomize_action(action, gi) is action
    chi = {"type": "chi", "actor": 0, "pai": "1m", "meta_options": [("1m", 1.0)]}
    assert auto.randomize_action(chi, gi) is chi


# ---------------------------------------------------------------------------
# Step generation
# ---------------------------------------------------------------------------


def test_steps_dahai_tedashi_click(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    steps = auto.steps_action_dahai({"type": "dahai", "pai": "1m", "tsumogiri": False}, gi)
    kinds = [type(s) for s in steps]
    assert kinds == [ActionStepMove, ActionStepDelay, ActionStepClick, ActionStepDelay, ActionStepMove]
    assert steps[0].x == pytest.approx(Positions.TEHAI_X[0] * 80)
    assert steps[0].y == pytest.approx(Positions.TEHAI_Y * 80)
    # last move returns to a random point in the middle of the screen
    assert steps[-1].x == pytest.approx(4.0 * 80)
    assert steps[-1].y == pytest.approx(2.25 * 80)
    assert steps[-1].ignore_step_change is True


def test_steps_dahai_drag(fast_random) -> None:
    auto, _ = make_automation(Settings(enable_automation=True, auto_dahai_drag=True))
    gi = make_gi()
    steps = auto.steps_action_dahai({"type": "dahai", "pai": "3m", "tsumogiri": False}, gi)
    kinds = [type(s) for s in steps]
    assert kinds == [
        ActionStepMove,
        ActionStepDelay,
        ActionStepMouseDown,
        ActionStepDelay,
        ActionStepMove,
        ActionStepDelay,
        ActionStepMouseUp,
    ]
    assert steps[0].x == pytest.approx(Positions.TEHAI_X[2] * 80)


def test_steps_dahai_tsumogiri_positions(fast_random) -> None:
    auto, _ = make_automation()
    # Normal round: 13 tiles in hand; tsumogiri is to the right of them by TRUMO_SPACE
    hand = ["1m", "2m", "3m", "4m", "5m", "6m", "7m", "8m", "9m", "1p", "2p", "3p", "4p"]
    gi = make_gi(my_tehai=hand, my_tsumohai="4p")
    steps = auto.steps_action_dahai({"type": "dahai", "pai": "4p", "tsumogiri": True}, gi)
    assert steps[0].x == pytest.approx((Positions.TEHAI_X[13] + Positions.TRUMO_SPACE) * 80)

    # First round as East: 14 tiles in hand, no separate tsumohai slot
    gi_east = make_gi(jikaze="E", is_first_round=True, my_tehai=[*hand, "7z"], my_tsumohai="4p")
    steps_east = auto.steps_action_dahai({"type": "dahai", "pai": "4p", "tsumogiri": True}, gi_east)
    assert steps_east[0].x == pytest.approx(Positions.TEHAI_X[13] * 80)


def test_steps_dahai_unknown_tile_returns_empty(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    assert auto.steps_action_dahai({"type": "dahai", "pai": "9s", "tsumogiri": False}, gi) == []


def test_steps_action_dahai_is_tsumogiri_vs_tedashi(fast_random) -> None:
    # A "tedashi" has to find the right index inside my_tehai
    auto, _ = make_automation()
    steps = auto.steps_action_dahai({"type": "dahai", "pai": "9m", "tsumogiri": False}, make_gi())
    assert steps[0].x == pytest.approx(Positions.TEHAI_X[8] * 80)


def test_process_oplist_for_kan() -> None:
    op_list = [
        {"type": int(MSType.KAKAN), "combination": ["1m|1m|1m|1m"]},
        {"type": int(MSType.ANKAN), "combination": ["9m|9m|9m|9m"]},
    ]
    merged = Automation._process_oplist_for_kan(MSType.ANKAN, op_list)
    assert len(merged) == 1
    assert merged[0]["type"] == MSType.ANKAN
    assert merged[0]["combination"] == ["1m|1m|1m|1m", "9m|9m|9m|9m"]


def test_steps_button_action_pon(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    operation = {
        "operationList": [
            {"type": int(MSType.CHI), "combination": ["1m|2m|3m"]},
            {"type": int(MSType.PON), "combination": ["5p|5p"]},
            {"type": int(MSType.ANKAN), "combination": ["9m|9m|9m|9m"]},
            {"type": int(MSType.KAKAN), "combination": ["1m|1m|1m|1m"]},
        ]
    }
    action = {"type": "pon", "actor": 0, "target": 1, "pai": "5p", "consumed": ["5p", "5p"]}
    steps = auto.steps_button_action(action, gi, operation)
    # Pass (priority 0) is always button 0; pon/ankan/kakan (priority 3) come next -> pon is button 1
    assert [type(s) for s in steps] == [ActionStepMove, ActionStepDelay, ActionStepClick]
    assert steps[0].x == pytest.approx(Positions.BUTTONS[1][0] * 80)
    assert steps[0].y == pytest.approx(Positions.BUTTONS[1][1] * 80)

    # No matching operation: no steps
    none_action = {"type": "hora", "actor": 0, "target": 0, "pai": None}
    assert auto.steps_button_action(none_action, gi, operation) == []
    # No operationList at all (e.g. our own turn)
    assert auto.steps_button_action(action, gi, {}) == []


def test_steps_button_action_chi_variants(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    operation = {
        "operationList": [
            {"type": int(MSType.CHI), "combination": ["1m|2m|3m", "2m|3m|4m", "3m|4m|5m"]},
            {"type": int(MSType.PON), "combination": ["1m|1m"]},
        ]
    }
    action = {"type": "chi", "actor": 0, "target": 3, "pai": "4m", "consumed": ["2m", "3m"]}
    steps = auto.steps_button_action(action, gi, operation)
    clicks = [s for s in steps if isinstance(s, ActionStepClick)]
    # One click for the Chi button and one for the matching combination
    assert len(clicks) == 2
    moves = [s for s in steps if isinstance(s, ActionStepMove)]
    # Sorted: pass idx0, pon idx1, chi idx2 -> BUTTONS[2]
    assert moves[0].x == pytest.approx(Positions.BUTTONS[2][0] * 80)
    # Combination index 1 of 3: int((-(3/2) + 1 + 0.5) * 2 + 5) = 5
    assert moves[-1].x == pytest.approx(Positions.CANDIDATES[5][0] * 80)
    assert moves[-1].y == pytest.approx(Positions.CANDIDATES[5][1] * 80)


def test_steps_button_action_kan_merge(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    operation = {
        "operationList": [
            {"type": int(MSType.KAKAN), "combination": ["1m|1m|1m|1m"]},
            {"type": int(MSType.ANKAN), "combination": ["9m|9m|9m|9m"]},
        ]
    }
    action = {"type": "ankan", "actor": 0, "consumed": ["9m", "9m", "9m", "9m"]}
    steps = auto.steps_button_action(action, gi, operation)
    moves = [s for s in steps if isinstance(s, ActionStepMove)]
    assert len(moves) == 2
    # Sorted: pass idx0, merged kan button idx1 (kakan is merged into ankan)
    assert moves[0].x == pytest.approx(Positions.BUTTONS[1][0] * 80)
    # Second combination of two: int((-(2/2) + 1 + 0.5) * 2 + 3) = 4
    assert moves[1].x == pytest.approx(Positions.CANDIDATES_KAN[4][0] * 80)
    assert moves[1].y == pytest.approx(Positions.CANDIDATES_KAN[4][1] * 80)


def test_steps_button_action_reach_includes_dahai(fast_random) -> None:
    auto, _ = make_automation()
    gi = make_gi()
    operation = {"operationList": [{"type": int(MSType.REACH)}]}
    action = {
        "type": "reach",
        "actor": 0,
        "reach_dahai": {"type": "dahai", "actor": 0, "pai": "1m", "tsumogiri": False},
    }
    steps = auto.steps_button_action(action, gi, operation)
    clicks = [s for s in steps if isinstance(s, ActionStepClick)]
    moves = [s for s in steps if isinstance(s, ActionStepMove)]
    assert len(clicks) == 2
    # Sorted: pass idx0, reach idx1 -> BUTTONS[1]
    assert moves[0].x == pytest.approx(Positions.BUTTONS[1][0] * 80)
    assert any(m.x == pytest.approx(Positions.TEHAI_X[0] * 80) for m in moves[1:])


def test_steps_random_wheels(fast_random) -> None:
    steps = Automation.steps_random_wheels(0, 1000)
    wheels = [s for s in steps if isinstance(s, ActionStepWheel)]
    assert len(wheels) == 4  # randint(4, 6) -> low bound
    assert sum(w.dy for w in wheels) == pytest.approx(1000)


def test_randomized_move(fast_random) -> None:
    settings = Settings(auto_random_move=True)
    auto, browser = make_automation(settings)
    steps = auto.steps_randomized_move(8.0, 4.0)
    moves = [s for s in steps if isinstance(s, ActionStepMove)]
    assert len(moves) == 4  # 3 random detours + final move
    assert moves[-1].x == pytest.approx(8.0 * browser.width / 16)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


async def test_automate_pon_clicks_button(fast_random, no_sleep) -> None:
    auto, browser = make_automation()
    operation = {"operationList": [{"type": int(MSType.PON), "combination": ["5p|5p"]}]}
    session = FakeSession(make_gi(), operation)
    action = {"type": "pon", "actor": 0, "target": 1, "pai": "5p", "consumed": ["5p", "5p"]}

    assert auto.automate_action(action, session) is True  # type: ignore[arg-type]
    assert auto.is_running_execution()
    info = auto.running_task_info()
    assert info is not None and info[0] == "Auto_pon_5p"
    assert auto._task is not None
    await asyncio.wait_for(auto._task, 2.0)

    assert browser.events == [
        ("move", round(Positions.BUTTONS[1][0] * 80, 3), round(Positions.BUTTONS[1][1] * 80, 3), 2),
        ("down",),
        ("up",),
    ]
    assert not auto.is_running_execution()
    assert auto.last_exec_time() > 0


async def test_automate_dahai_drag_runs_steps(fast_random, no_sleep) -> None:
    settings = Settings(
        enable_automation=True,
        auto_dahai_drag=True,
        delay_random_lower=0.0,
        delay_random_upper=0.0,
    )
    auto, browser = make_automation(settings)
    session = FakeSession(make_gi())
    action = {"type": "dahai", "actor": 0, "pai": "1m", "tsumogiri": False}

    assert auto.automate_action(action, session) is True  # type: ignore[arg-type]
    assert auto._task is not None
    await asyncio.wait_for(auto._task, 2.0)
    assert browser.events == [
        ("move", 178.5, round(Positions.TEHAI_Y * 80, 3), 2),
        ("down",),
        ("move", 320.0, 180.0, 2),
        ("up",),
    ]


async def test_step_change_cancels_running_task(fast_random, no_sleep) -> None:
    auto, browser = make_automation()
    session = FakeSession(make_gi())
    steps = [ActionStepDelay(0.05), ActionStepMove(100.0, 200.0), ActionStepMouseDown(), ActionStepMouseUp()]
    auto._start_steps("test", "desc", steps, session)  # type: ignore[arg-type]
    await asyncio.sleep(0)  # let the runner capture the initial operation step

    # Simulate a new game operation arriving while the delay step is in progress.
    session.last_op_step = 2
    assert auto._task is not None
    await asyncio.wait_for(auto._task, 2.0)
    assert browser.events == []
    assert not auto.is_running_execution()


async def test_step_with_ignore_step_change_still_runs(fast_random, no_sleep) -> None:
    auto, browser = make_automation()
    session = FakeSession(make_gi())
    move = ActionStepMove(100.0, 200.0)
    move.ignore_step_change = True
    steps = [ActionStepDelay(0.05), move]
    auto._start_steps("test", "desc", steps, session)  # type: ignore[arg-type]
    await asyncio.sleep(0)  # let the runner capture the initial operation step
    session.last_op_step = 2
    assert auto._task is not None
    await asyncio.wait_for(auto._task, 2.0)
    # The explicitly ignored move still executes even though the operation step changed.
    assert browser.events == [("move", 100.0, 200.0, 5)]


async def test_stop_previous_cancels_task(no_sleep) -> None:
    auto, browser = make_automation()
    session = FakeSession(make_gi())
    auto._start_steps("first", "desc", [ActionStepDelay(0.05), ActionStepMove(10.0, 10.0)], session)  # type: ignore[arg-type]
    first_task = auto._task
    assert first_task is not None
    auto._start_steps("second", "desc", [ActionStepMove(20.0, 20.0)], session)  # type: ignore[arg-type]
    second_task = auto._task
    assert second_task is not None
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait_for(first_task, 2.0)
    await asyncio.wait_for(second_task, 2.0)
    assert browser.events == [("move", 20.0, 20.0, 5)]


def test_automate_action_disabled_returns_false() -> None:
    auto, _ = make_automation(Settings(enable_automation=False))
    session = FakeSession(make_gi())
    assert auto.automate_action({"type": "hora", "actor": 0, "target": 0}, session) is False  # type: ignore[arg-type]


async def test_automate_skips_dahai_after_self_reach(fast_random) -> None:
    auto, browser = make_automation()
    session = FakeSession(make_gi(self_reached=True))
    action = {"type": "dahai", "actor": 0, "pai": "1m", "tsumogiri": False}
    assert auto.automate_action(action, session) is False  # type: ignore[arg-type]
    assert session.last_reaction_pending is False
    assert auto._task is None
    assert browser.events == []


async def test_retry_pending_reaction(fast_random, no_sleep) -> None:
    auto, _ = make_automation()
    session = FakeSession(make_gi())
    pending = {"type": "hora", "actor": 0, "target": 1, "pai": "1m"}
    session.get_pending_reaction = lambda: pending  # type: ignore[method-assign]

    # First attempt: last_exe_time is -1, so retry is allowed immediately
    auto.automate_retry_pending(session)  # type: ignore[arg-type]
    assert auto._task is not None
    await asyncio.wait_for(auto._task, 2.0)
    assert auto._task is None
    assert auto.last_exec_time() > 0

    # A second attempt within the retry interval is skipped
    auto.automate_retry_pending(session)  # type: ignore[arg-type]
    assert auto._task is None


async def test_emoji_and_idle_move(fast_random, no_sleep) -> None:
    settings = Settings(enable_automation=True, auto_idle_move=True, auto_emoji_intervel=5.0, auto_reply_emoji_rate=1.0)
    auto, browser = make_automation(settings)
    auto.last_emoji_time = time.time() - 10
    auto.automate_send_emoji()
    assert auto._task is not None and auto._task_name == "SendEmoji0"
    await asyncio.wait_for(auto._task, 2.0)
    clicks = [e for e in browser.events if e == ("down",)]
    assert len(clicks) == 2
    # Emoji button then first emoji (fixed steps default to 5)
    moves = [e for e in browser.events if e[0] == "move"]
    assert moves[0][1:] == (round(15.675 * 80, 3), round(4.9625 * 80, 3), 5)
    assert moves[1][1:] == (round(12.4 * 80, 3), round(3.5 * 80, 3), 5)

    browser.events.clear()
    assert auto.automate_idle_mouse_move(1.0) is True
    assert auto._task is not None and auto._task_name == "IdleMove"
    await asyncio.wait_for(auto._task, 2.0)
    assert len([e for e in browser.events if e[0] == "move"]) == 3

    assert auto.automate_idle_mouse_move(0.0) is False


def test_ui_state_transitions() -> None:
    auto, _ = make_automation()
    auto.ui_state = UiState.NOT_RUNNING
    auto.on_exit_lobby()
    assert auto.ui_state == UiState.NOT_RUNNING
    auto.on_lobby_login()
    assert auto.ui_state == UiState.MAIN_MENU
    auto.on_enter_game()
    assert auto.ui_state == UiState.IN_GAME
    # Leaving / logging in to the lobby while in a game keeps the in-game state
    auto.on_exit_lobby()
    assert auto.ui_state == UiState.IN_GAME
    auto.on_lobby_login()
    assert auto.ui_state == UiState.IN_GAME
    auto.on_end_game()
    assert auto.ui_state == UiState.GAME_ENDING
    # Lobby login during the ending screen moves back to the main menu
    auto.on_lobby_login()
    assert auto.ui_state == UiState.MAIN_MENU
    auto.on_enter_game()
    auto.on_end_game()
    auto.on_exit_lobby()
    assert auto.ui_state == UiState.NOT_RUNNING
    auto.on_lobby_login()
    assert auto.ui_state == UiState.MAIN_MENU


def test_auto_join_modes_and_positions_cover_all_modes() -> None:
    assert len(Positions.MODES) == len(GAME_MODES)
    assert len(Positions.LEVELS) == 5
    assert len(Positions.TEHAI_X) == 14

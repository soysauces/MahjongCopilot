"""Turn MJAI reactions into human readable guidance (used by the HUD and the web UI)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..i18n import LocaleBundle
from ..protocol.mjai import (
    MJAI_AKA_DORAS,
    MJAI_TILE_2_UNICODE,
    MJAI_TILES_34,
    ActionUnicode,
    MjaiType,
)

__all__ = ["Guide", "GuideOption", "build_guide", "mjai_reaction_2_guide"]


class GuideOption(BaseModel):
    """One alternative action with its probability."""

    label: str
    probability: float


class Guide(BaseModel):
    """Structured recommendation derived from a pending MJAI reaction."""

    action_type: str
    text: str
    options: list[GuideOption] = Field(default_factory=list)
    pai: str | None = None
    tsumogiri: bool | None = None


def _tile_label(mjai_tile: str, locale: LocaleBundle) -> str:
    """Unicode tile glyph followed by the localized tile name."""
    return MJAI_TILE_2_UNICODE.get(mjai_tile, "") + locale.mjai(mjai_tile)


def mjai_reaction_2_guide(
    reaction: dict[str, Any], max_options: int = 3, locale: LocaleBundle | None = None
) -> tuple[str, list[tuple[str, float]]]:
    """Convert a MJAI reaction to ``(action_text, [(option_label, probability), ...])``.

    Sample output for Chinese::

        ("立直,切[西]", [("[西]", 0.911), ("立直", 0.078), ("[一索]", 0.006)])
    """
    if reaction is None:
        raise ValueError("Input reaction is None")
    if locale is None:  # pragma: no cover - defensive default
        from ..i18n import get_locale

        locale = get_locale()

    re_type = reaction["type"]
    pai = reaction.get("pai")
    tile_str = _tile_label(pai, locale) if pai else ""

    if re_type == MjaiType.DAHAI:
        action_str = f"{locale.t('DISCARD')}{tile_str}"
    elif re_type == MjaiType.NONE:
        action_str = ActionUnicode.PASS + locale.t("PASS")
    elif re_type == MjaiType.PON:
        action_str = f"{ActionUnicode.PON}{locale.t('PON')}{tile_str}"
    elif re_type == MjaiType.CHI:
        consumed = reaction["consumed"]
        consumed_strs = "".join(_tile_label(x, locale) for x in consumed)
        action_str = f"{ActionUnicode.CHI}{locale.t('CHI')}{tile_str}({consumed_strs})"
    elif re_type == MjaiType.KAKAN:
        action_str = f"{ActionUnicode.KAN}{locale.t('KAN')}{tile_str}({locale.t('KAKAN')})"
    elif re_type == MjaiType.DAIMINKAN:
        action_str = f"{ActionUnicode.KAN}{locale.t('KAN')}{tile_str}({locale.t('DAIMINKAN')})"
    elif re_type == MjaiType.ANKAN:
        tile_str = _tile_label(reaction["consumed"][1], locale)
        action_str = f"{ActionUnicode.KAN}{locale.t('KAN')}{tile_str}({locale.t('ANKAN')})"
    elif re_type == MjaiType.REACH:
        reach_dahai = reaction["reach_dahai"]
        dahai_action_str, _ = mjai_reaction_2_guide(reach_dahai, 0, locale)
        action_str = f"{ActionUnicode.REACH}{locale.t('RIICHI')},{dahai_action_str}"
    elif re_type == MjaiType.HORA:
        if reaction["actor"] == reaction["target"]:
            action_str = f"{ActionUnicode.AGARI}{locale.t('AGARI')}({locale.t('TSUMO')})"
        else:
            action_str = f"{ActionUnicode.AGARI}{locale.t('AGARI')}({locale.t('RON')})"
    elif re_type == MjaiType.RYUKYOKU:
        action_str = f"{ActionUnicode.RYUKYOKU}{locale.t('RYUKYOKU')}"
    elif re_type == MjaiType.NUKIDORA:
        action_str = f"{locale.t('NUKIDORA')}{MJAI_TILE_2_UNICODE['N']}"
    else:
        action_str = locale.mjai(re_type)

    options: list[tuple[str, float]] = []
    if max_options > 0 and reaction.get("meta_options"):
        for code, prob in reaction["meta_options"][:max_options]:
            if code in MJAI_TILES_34 or code in MJAI_AKA_DORAS:
                name = _tile_label(code, locale)
            elif code == MjaiType.NUKIDORA:
                name = locale.mjai(code) + MJAI_TILE_2_UNICODE["N"]
            else:
                name = locale.mjai(code)
            options.append((name, float(prob)))
    return action_str, options


def build_guide(reaction: dict[str, Any], max_options: int, locale: LocaleBundle) -> Guide:
    """Build the API/UI guidance model for a reaction."""
    text, options = mjai_reaction_2_guide(reaction, max_options, locale)
    return Guide(
        action_type=str(reaction["type"]),
        text=text,
        options=[GuideOption(label=label, probability=prob) for label, prob in options],
        pai=reaction.get("pai"),
        tsumogiri=reaction.get("tsumogiri"),
    )

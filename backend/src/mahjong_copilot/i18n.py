"""Localization support.

All UI and overlay strings live in ``locales/<code>.json`` and are served to the web UI by
the API, so there is exactly one source of truth for translations.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from .paths import package_dir

LOCALES_DIR = package_dir() / "locales"
DEFAULT_LANGUAGE = "ZHS"
LANGUAGE_ORDER = ["ZHS", "EN"]

# Legacy language code aliases (kept for API clients talking to old versions)
LANGUAGE_ALIASES = {"zh-CN": "ZHS", "zh": "ZHS", "en": "EN", "en-US": "EN", "zh-Hans": "ZHS"}


@dataclass(frozen=True)
class LocaleBundle:
    """A single locale."""

    code: str
    name: str
    html_lang: str
    strings: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)
    mjai2str: dict[str, str] = field(default_factory=dict)
    help_sections: list[dict[str, str]] = field(default_factory=list)

    def t(self, key: str, default: str | None = None) -> str:
        if key in self.strings:
            return self.strings[key]
        return default if default is not None else key

    def get_list(self, key: str) -> list[str]:
        return list(self.lists.get(key, []))

    def mjai(self, option: str) -> str:
        return self.mjai2str.get(option, option)

    def to_api(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "name": self.name,
            "htmlLang": self.html_lang,
            "strings": self.strings,
            "lists": self.lists,
            "mjai2str": self.mjai2str,
            "helpSections": self.help_sections,
        }


@lru_cache(maxsize=1)
def load_locales() -> dict[str, LocaleBundle]:
    """Load all ``locales/*.json`` files (cached)."""
    locales: dict[str, LocaleBundle] = {}
    for path in sorted(LOCALES_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        bundle = LocaleBundle(
            code=data["code"],
            name=data["name"],
            html_lang=data.get("html_lang", "en"),
            strings=dict(data.get("strings", {})),
            lists={k: list(v) for k, v in data.get("lists", {}).items()},
            mjai2str=dict(data.get("mjai2str", {})),
            help_sections=[dict(section) for section in data.get("help_sections", [])],
        )
        locales[bundle.code] = bundle
    return locales


def available_languages() -> list[str]:
    """Language codes in display order."""
    codes = list(load_locales().keys())
    order = {code: i for i, code in enumerate(LANGUAGE_ORDER)}
    codes.sort(key=lambda c: (order.get(c, len(order)), c))
    return codes


def normalize_language(code: str | None) -> str | None:
    """Resolve a language code or alias to a known locale code."""
    if not code:
        return None
    code = LANGUAGE_ALIASES.get(code, code)
    return code if code in load_locales() else None


def get_locale(code: str | None = None) -> LocaleBundle:
    """Get a locale by code, falling back to the default language."""
    locales = load_locales()
    normalized = normalize_language(code)
    if normalized:
        return locales[normalized]
    return locales[DEFAULT_LANGUAGE]

"""Application settings: validation, persistence and migration of legacy ``settings.json``."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .errors import ConfigError
from .i18n import available_languages, get_locale, normalize_language
from .logging_setup import LOGGER
from .paths import settings_path

GAME_MODES = ["4E", "4S", "3E", "3S"]
MODEL_TYPES = ["Local", "AkagiOT", "MJAPI"]

#: Changing any of these requires restarting the bridge (MITM proxy / proxy injector).
RESTART_FIELDS = ("mitm_port", "upstream_proxy", "enable_proxinject", "inject_process_name")
#: Changing any of these reloads the AI bot before the next game.
BOT_RELOAD_FIELDS = (
    "model_type",
    "model_file",
    "model_file_3p",
    "akagi_ot_url",
    "akagi_ot_apikey",
    "mjapi_url",
    "mjapi_user",
    "mjapi_secret",
    "mjapi_model_select",
)


def _valid_url(value: str) -> str:
    if not (value.startswith("http://") or value.startswith("https://")):
        raise ValueError("URL must start with http:// or https://")
    return value


def _valid_optional_url(value: str) -> str:
    if value == "":
        return value
    if not value.startswith(("http://", "https://", "socks5://")):
        raise ValueError("URL must start with http://, https:// or socks5://")
    return value


def _valid_language(value: str) -> str:
    normalized = normalize_language(value)
    if normalized is None or normalized not in available_languages():
        raise ValueError(f"Unsupported language: {value!r}")
    return normalized


def _valid_model_type(value: str) -> str:
    if value not in MODEL_TYPES:
        raise ValueError(f"Unsupported model type: {value!r}")
    return value


def _valid_game_mode(value: str) -> str:
    if value not in GAME_MODES:
        raise ValueError(f"Unsupported game mode: {value!r}")
    return value


HttpUrl = Annotated[str, AfterValidator(_valid_url)]
OptionalProxyUrl = Annotated[str, AfterValidator(_valid_optional_url)]
LanguageCode = Annotated[str, AfterValidator(_valid_language)]
ModelType = Annotated[str, AfterValidator(_valid_model_type)]
GameModeCode = Annotated[str, AfterValidator(_valid_game_mode)]
BrowserDimension = Annotated[int, Field(gt=0, lt=20000)]
MitmPort = Annotated[int, Field(ge=1000, le=65535)]
GameLevel = Annotated[int, Field(ge=0, le=4)]
Rate = Annotated[float, Field(ge=0.0, le=1.0)]
EmojiInterval = Annotated[float, Field(gt=1.0, lt=30.0)]
RetryInterval = Annotated[float, Field(gt=0.5, lt=30.0)]
DelaySeconds = Annotated[float, Field(ge=0.0, le=120.0)]
RandomChoice = Annotated[int, Field(ge=0, le=5)]


class Settings(BaseModel):
    """Persisted user settings. Field names match the legacy ``settings.json`` keys."""

    model_config = ConfigDict(extra="ignore")

    # UI / general
    language: LanguageCode = "ZHS"
    auto_launch_browser: bool = False
    update_url: HttpUrl = "https://update.mjcopilot.com"

    # Browser
    ms_url: HttpUrl = "https://game.maj-soul.com/1/"
    browser_width: BrowserDimension = 1280
    browser_height: BrowserDimension = 720
    enable_chrome_ext: bool = False

    # Bridge / proxy
    mitm_port: MitmPort = 10999
    upstream_proxy: OptionalProxyUrl = ""
    enable_proxinject: bool = False
    inject_process_name: str = "jantama_mahjongsoul"

    # AI model
    model_type: ModelType = "Local"
    model_file: str = "mortal.pth"
    model_file_3p: str = "mortal_3p.pth"
    akagi_ot_url: str = ""
    akagi_ot_apikey: str = ""
    mjapi_url: HttpUrl = "https://mjai.7xcnnw11phu.eu.org"
    mjapi_user: str = ""
    mjapi_secret: str = ""
    mjapi_models: list[str] = Field(default_factory=list)
    mjapi_model_select: str = "baseline"
    mjapi_usage: int = 0

    # Live controls (persisted)
    enable_overlay: bool = True
    enable_automation: bool = False
    auto_join_game: bool = False
    auto_join_level: GameLevel = 1
    auto_join_mode: GameModeCode = "4E"

    # Autoplay tuning
    auto_idle_move: bool = False
    auto_random_move: bool = False
    auto_reply_emoji_rate: Rate = 0.3
    auto_emoji_intervel: EmojiInterval = 5.0
    auto_dahai_drag: bool = True
    ai_randomize_choice: RandomChoice = 1
    delay_random_lower: DelaySeconds = 1.0
    delay_random_upper: DelaySeconds = 2.0
    auto_retry_interval: RetryInterval = 1.5

    @model_validator(mode="before")
    @classmethod
    def _fix_delay_range(cls, data: Any) -> Any:
        if isinstance(data, dict):
            lower = data.get("delay_random_lower")
            upper = data.get("delay_random_upper")
            if isinstance(lower, (int, float)) and isinstance(upper, (int, float)) and upper < lower:
                data = {**data, "delay_random_upper": max(2.0, float(lower))}
        return data

    def lan(self) -> Any:
        """Return the locale bundle for the configured language."""
        return get_locale(self.language)

    def restart_required_from(self, other: Settings) -> bool:
        """True if transitioning from ``other`` to ``self`` requires a bridge restart."""
        return any(getattr(self, name) != getattr(other, name) for name in RESTART_FIELDS)

    def bot_reload_required_from(self, other: Settings) -> bool:
        """True if transitioning from ``other`` to ``self`` requires reloading the AI bot."""
        return any(getattr(self, name) != getattr(other, name) for name in BOT_RELOAD_FIELDS)


class SettingsPatch(BaseModel):
    """Partial settings update accepted by the API (fields omitted stay unchanged)."""

    model_config = ConfigDict(extra="ignore")

    language: LanguageCode | None = None
    auto_launch_browser: bool | None = None
    update_url: HttpUrl | None = None
    ms_url: HttpUrl | None = None
    browser_width: BrowserDimension | None = None
    browser_height: BrowserDimension | None = None
    enable_chrome_ext: bool | None = None
    mitm_port: MitmPort | None = None
    upstream_proxy: OptionalProxyUrl | None = None
    enable_proxinject: bool | None = None
    inject_process_name: str | None = None
    model_type: ModelType | None = None
    model_file: str | None = None
    model_file_3p: str | None = None
    akagi_ot_url: str | None = None
    akagi_ot_apikey: str | None = None
    mjapi_url: HttpUrl | None = None
    mjapi_user: str | None = None
    mjapi_secret: str | None = None
    mjapi_models: list[str] | None = None
    mjapi_model_select: str | None = None
    enable_overlay: bool | None = None
    enable_automation: bool | None = None
    auto_join_game: bool | None = None
    auto_join_level: GameLevel | None = None
    auto_join_mode: GameModeCode | None = None
    auto_idle_move: bool | None = None
    auto_random_move: bool | None = None
    auto_reply_emoji_rate: Rate | None = None
    auto_emoji_intervel: EmojiInterval | None = None
    auto_dahai_drag: bool | None = None
    ai_randomize_choice: RandomChoice | None = None
    delay_random_lower: DelaySeconds | None = None
    delay_random_upper: DelaySeconds | None = None
    auto_retry_interval: RetryInterval | None = None


def _validate_lenient(raw: Any) -> Settings:
    """Build Settings from an arbitrary dict, falling back to defaults for invalid fields."""
    defaults = Settings().model_dump()
    if not isinstance(raw, dict):
        return Settings()
    current = dict(defaults)
    for key, value in raw.items():
        if key not in Settings.model_fields:
            continue
        try:
            candidate = Settings.model_validate({**current, key: value})
            current = candidate.model_dump()
        except (ValidationError, ValueError, TypeError) as exc:
            LOGGER.warning("Ignoring invalid value for setting %s=%r: %s", key, value, exc)
    try:
        return Settings.model_validate(current)
    except ValidationError:  # pragma: no cover - defensive fallback
        return Settings()


class ConfigStore:
    """Thread-safe settings store backed by a JSON file."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path: Path = Path(path) if path else settings_path()
        self._lock = threading.RLock()
        self._settings = self._load()

    # -- properties --------------------------------------------------------

    @property
    def settings(self) -> Settings:
        """Current settings (treat as read-only; mutate through :meth:`update`)."""
        return self._settings

    # -- persistence -------------------------------------------------------

    def _load(self) -> Settings:
        raw: Any = None
        source: Path | None = None
        if self.path.exists():
            source = self.path
        else:
            # Legacy layout: settings.json lived next to the executable / in the cwd.
            legacy = Path.cwd() / "settings.json"
            if legacy.exists() and legacy.resolve() != self.path.resolve():
                source = legacy
        if source is not None:
            try:
                raw = json.loads(source.read_text(encoding="utf-8"))
                LOGGER.info("Loaded settings from %s", source)
            except Exception as exc:
                LOGGER.warning("Failed to read settings from %s: %s. Using defaults.", source, exc)
                raw = None
        else:
            LOGGER.info("No settings file found; creating defaults at %s", self.path)
        settings = _validate_lenient(raw)
        self._settings = settings
        try:
            self._write(settings)
        except OSError as exc:  # pragma: no cover - unwritable disk
            LOGGER.error("Cannot write settings to %s: %s", self.path, exc)
        return settings

    def _write(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(settings.model_dump(), indent=4, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        os.replace(tmp, self.path)

    def save(self) -> None:
        """Persist the current settings."""
        with self._lock:
            self._write(self._settings)

    # -- mutation ----------------------------------------------------------

    def update(self, patch: SettingsPatch) -> tuple[Settings, bool, bool]:
        """Apply a settings patch.

        Returns ``(new_settings, restart_required, bot_reload_required)``.
        """
        with self._lock:
            old = self._settings
            changes = patch.model_dump(exclude_none=True)
            merged = {**old.model_dump(), **changes}
            try:
                new = Settings.model_validate(merged)
            except ValidationError as exc:
                raise ConfigError(str(exc)) from exc
            self._settings = new
            try:
                self._write(new)
            except OSError as exc:
                raise ConfigError(f"Failed to save settings: {exc}") from exc
            return (
                new,
                new.restart_required_from(old),
                new.bot_reload_required_from(old),
            )

    def apply_internal(self, **changes: Any) -> Settings:
        """Apply a partial change coming from internal code (e.g. MJAPI credential bootstrap)."""
        with self._lock:
            merged = {**self._settings.model_dump(), **changes}
            try:
                new = Settings.model_validate(merged)
            except ValidationError as exc:  # pragma: no cover - internal values are always valid
                LOGGER.warning("Ignoring invalid internal settings update %r: %s", changes, exc)
                return self._settings
            self._settings = new
            try:
                self._write(new)
            except OSError as exc:  # pragma: no cover
                LOGGER.warning("Failed to persist settings: %s", exc)
            return new

    def replace(self, new: Settings) -> tuple[Settings, bool, bool]:
        """Replace all settings with ``new`` (used by reset-to-defaults)."""
        with self._lock:
            old = self._settings
            self._settings = new
            try:
                self._write(new)
            except OSError as exc:
                raise ConfigError(f"Failed to save settings: {exc}") from exc
            return (
                new,
                new.restart_required_from(old),
                new.bot_reload_required_from(old),
            )

"""Tests for settings validation, persistence and legacy migration."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from mahjong_copilot.config import ConfigStore, Settings, SettingsPatch
from mahjong_copilot.errors import ConfigError


def test_defaults() -> None:
    st = Settings()
    assert st.language == "ZHS"
    assert st.model_type == "Local"
    assert st.mitm_port == 10999
    assert st.auto_join_level == 1
    assert st.auto_join_mode == "4E"
    assert st.auto_emoji_intervel == 5.0
    assert st.mitm_port != 0
    assert st.lan().code == "ZHS"


def test_language_alias_and_validation() -> None:
    assert Settings(language="en").language == "EN"
    assert Settings(language="zh-CN").language == "ZHS"
    with pytest.raises(ValidationError):
        Settings(language="fr")


def test_delay_range_is_fixed_up() -> None:
    st = Settings(delay_random_lower=3.0, delay_random_upper=1.0)
    assert st.delay_random_lower == 3.0
    assert st.delay_random_upper == 3.0


def test_invalid_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(mitm_port=80)
    with pytest.raises(ValidationError):
        Settings(model_type="Unknown")
    with pytest.raises(ValidationError):
        Settings(upstream_proxy="ftp://example.com")
    with pytest.raises(ValidationError):
        Settings(auto_reply_emoji_rate=2.0)
    # Non-empty proxy URLs are accepted for http(s) and socks5
    assert Settings(upstream_proxy="socks5://127.0.0.1:1080").upstream_proxy == "socks5://127.0.0.1:1080"


def test_legacy_settings_migration(tmp_path) -> None:
    cfg = tmp_path / "data" / "settings.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    legacy = {
        "language": "zh-CN",
        "mitm_port": "not-a-port",  # invalid -> default
        "auto_emoji_intervel": 8.0,  # legacy key kept
        "auto_reply_emoji_rate": 0.5,
        "delay_random_lower": 5.0,
        "delay_random_upper": 1.0,  # fixed up to >= lower
        "some_removed_option": True,
        "model_type": "AkagiOT",
        "akagi_ot_url": "https://example.com",
    }
    cfg.write_text(json.dumps(legacy), encoding="utf-8")

    store = ConfigStore(cfg)
    st = store.settings
    assert st.language == "ZHS"
    assert st.mitm_port == 10999
    assert st.auto_emoji_intervel == 8.0
    assert st.auto_reply_emoji_rate == 0.5
    assert st.delay_random_lower == 5.0
    assert st.delay_random_upper == 5.0
    assert st.model_type == "AkagiOT"
    assert not hasattr(st, "some_removed_option")

    # The migrated settings were rewritten in the new format
    saved = json.loads(cfg.read_text(encoding="utf-8"))
    assert saved["language"] == "ZHS"
    assert "some_removed_option" not in saved


def test_update_flags_and_persistence(tmp_path) -> None:
    cfg = tmp_path / "data" / "settings.json"
    store = ConfigStore(cfg)
    assert cfg.exists()

    new, restart, reload_ = store.update(SettingsPatch(mitm_port=11000))
    assert new.mitm_port == 11000
    assert restart is True
    assert reload_ is False

    new, restart, reload_ = store.update(SettingsPatch(model_type="AkagiOT"))
    assert new.model_type == "AkagiOT"
    assert restart is False
    assert reload_ is True

    new, restart, reload_ = store.update(SettingsPatch(enable_overlay=False, language="EN"))
    assert new.enable_overlay is False
    assert new.language == "EN"
    assert restart is False
    assert reload_ is False

    saved = json.loads(cfg.read_text(encoding="utf-8"))
    assert saved["mitm_port"] == 11000
    assert saved["model_type"] == "AkagiOT"
    assert saved["enable_overlay"] is False
    assert saved["language"] == "EN"


def test_invalid_update_raises_config_error(tmp_path) -> None:
    store = ConfigStore(tmp_path / "data" / "settings.json")
    bad_patch = SettingsPatch.model_construct(mitm_port=99999)
    with pytest.raises(ConfigError):
        store.update(bad_patch)
    # Original settings are untouched
    assert store.settings.mitm_port == 10999


def test_apply_internal_and_replace(tmp_path) -> None:
    store = ConfigStore(tmp_path / "data" / "settings.json")
    st = store.apply_internal(mjapi_user="abc", mjapi_usage=7)
    assert st.mjapi_user == "abc"
    assert st.mjapi_usage == 7
    assert json.loads(store.path.read_text(encoding="utf-8"))["mjapi_user"] == "abc"

    # Invalid internal change is ignored without raising
    assert store.apply_internal(mitm_port=-1).mitm_port == 10999

    new, restart, _reload = store.replace(Settings(mitm_port=12345))
    assert new.mitm_port == 12345
    assert restart is True
    assert store.settings.mitm_port == 12345


def test_patch_roundtrip() -> None:
    patch = SettingsPatch.model_validate({"enable_automation": True, "auto_join_mode": "3S"})
    dumped = patch.model_dump(exclude_none=True)
    assert dumped == {"enable_automation": True, "auto_join_mode": "3S"}

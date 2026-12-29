"""Bot backed by the AkagiOT remote inference API."""

from __future__ import annotations

import gzip
import json
from typing import Any

import httpx

from ..errors import BotNotSupportingMode, ConfigError
from ..logging_setup import LOGGER
from ..protocol.mjai import GameMode
from .base import BotMjai


class MortalEngineAkagiOt:
    """Engine that forwards observation batches to an AkagiOT compatible server."""

    def __init__(
        self,
        api_key: str,
        server: str,
        mode: GameMode = GameMode.MJ4P,
        timeout: float = 3.0,
        retries: int = 3,
    ) -> None:
        self.name = "MortalEngineAkagiOt"
        self.is_oracle = False
        self.version = 4
        self.enable_quick_eval = False
        self.enable_rule_based_agari_guard = False

        self.api_key = api_key
        self.server = server.rstrip("/")
        self.mode = mode
        self.timeout = timeout
        self.retries = retries

        if self.mode == GameMode.MJ4P:
            self.api_path = "/react_batch"
        elif self.mode == GameMode.MJ3P:
            self.api_path = "/react_batch_3p"
        else:
            raise BotNotSupportingMode(self.mode)

    def react_batch(self, obs, masks, _invisible_obs):
        """Called by the riichi mjai bot."""
        payload = {
            "obs": [_as_list(o) for o in obs],
            "masks": [_as_list(m) for m in masks],
        }
        compressed = gzip.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        headers = {"Authorization": self.api_key, "Content-Encoding": "gzip"}

        response: httpx.Response | None = None
        with httpx.Client(timeout=self.timeout) as client:
            for attempt in range(self.retries):
                try:
                    response = client.post(f"{self.server}{self.api_path}", headers=headers, content=compressed)
                    break
                except httpx.TimeoutException:
                    LOGGER.warning("AkagiOT api timeout, attempt %d/%d", attempt + 1, self.retries)
        if response is None:
            raise RuntimeError("AkagiOT API all retries failed.")
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data["actions"], data["q_out"], data["masks"], data["is_greedy"]


def _as_list(value: Any) -> Any:
    tolist = getattr(value, "tolist", None)
    return tolist() if callable(tolist) else list(value)


class BotAkagiOt(BotMjai):
    """Bot implementation for the Akagi online-trained API."""

    def __init__(self, url: str, apikey: str, timeout: float = 5.0) -> None:
        super().__init__("Akagi OT API Bot")
        if not url or not apikey:
            raise ConfigError("AkagiOT requires both a server URL and an API key")
        self.url = url.rstrip("/")
        self.apikey = apikey
        self.timeout = timeout
        self._check()

    def _check(self) -> None:
        """Verify the API key and address (`POST /check`)."""
        response = httpx.post(
            f"{self.url}/check", headers={"Authorization": self.apikey}, timeout=self.timeout
        )
        response.raise_for_status()
        result = response.json()
        if result.get("result") != "success":
            raise ConfigError(f"AkagiOT check failed: {result}")
        LOGGER.info("Akagi OT API check success")

    @property
    def supported_modes(self) -> list[GameMode]:
        return [GameMode.MJ4P, GameMode.MJ3P]

    def _get_engine(self, mode: GameMode) -> MortalEngineAkagiOt:
        return MortalEngineAkagiOt(self.apikey, self.url, mode)

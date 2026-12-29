"""MJAPI client and bot (online MJAI inference service)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx

from ..config import Settings
from ..errors import ConfigError
from ..logging_setup import LOGGER
from ..platform_utils import random_str
from ..protocol.mjai import GameMode, MjaiType
from .base import Bot

PersistFn = Callable[[dict[str, Any]], Any]


class MjapiClient:
    """Thin wrapper around the MJAPI HTTP endpoints."""

    def __init__(self, base_url: str, timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None
        self.headers: dict[str, str] = {}

    def set_bearer_token(self, token: str) -> None:
        self.token = token
        self.headers["Authorization"] = f"Bearer {token}"

    def post_req(self, path: str, json: Any = None, raise_error: bool = True) -> Any:
        return self._request("POST", path, json=json, raise_error=raise_error)

    def get_req(self, path: str, raise_error: bool = True) -> Any:
        return self._request("GET", path, raise_error=raise_error)

    def _request(self, method: str, path: str, json: Any = None, raise_error: bool = True) -> Any:
        try:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                json=json,
                headers=self.headers,
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            if raise_error:
                raise
            return None
        return self._process_res(response, raise_error)

    @staticmethod
    def _process_res(response: httpx.Response, raise_error: bool) -> Any:
        body: Any = None
        if response.content:
            try:
                body = response.json()
            except ValueError:
                body = None
        if response.is_success:
            return body
        if isinstance(body, dict) and "error" in body:
            if raise_error:
                raise RuntimeError(f"Error in response {response.status_code}: {body['error']}")
            return body
        raise RuntimeError(f"Unexpected API response {response.status_code}: {response.text}")

    # -- user --------------------------------------------------------------

    def register(self, name: str) -> dict[str, Any]:
        return self.post_req("/user/register", json={"name": name})

    def login(self, name: str, secret: str) -> None:
        res = self.post_req("/user/login", json={"name": name, "secret": secret})
        if isinstance(res, dict) and "id" in res:
            self.set_bearer_token(res["id"])
        else:
            raise RuntimeError(f"Error login: {res}")

    def get_user_info(self) -> Any:
        return self.get_req("/user")

    def logout(self) -> Any:
        return self.post_req("/user/logout")

    # -- mjai --------------------------------------------------------------

    def list_models(self) -> list[str]:
        res = self.get_req("/mjai/list")
        return list(res["models"])

    def get_usage(self) -> int:
        res = self.get_req("/mjai/usage", raise_error=False)
        return int(res["used"]) if isinstance(res, dict) and "used" in res else 0

    def get_limit(self) -> Any:
        return self.get_req("/mjai/limit", raise_error=False)

    def start_bot(self, bot_id: int, bound: int, model: str) -> Any:
        return self.post_req("/mjai/start", json={"id": bot_id, "bound": bound, "model": model})

    def act(self, seq: int, data: dict[str, Any]) -> dict[str, Any] | None:
        return self._post_act("/mjai/act", {"seq": seq, "data": data})

    def batch(self, actions: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not actions:
            return None
        return self._post_act("/mjai/batch", actions)

    def _post_act(self, path: str, payload: Any) -> dict[str, Any] | None:
        response = httpx.post(
            f"{self.base_url}{path}", json=payload, headers=self.headers, timeout=self.timeout
        )
        body: Any = None
        if response.content:
            body = response.json()
            if response.status_code == 200:
                if isinstance(body, dict) and "act" in body:
                    return body["act"]
                return None
            if isinstance(body, dict) and "error" in body:
                return body
            raise ValueError(f"status code {response.status_code}; {response.text}")
        if response.status_code != 200:
            raise ValueError(f"status code {response.status_code}")
        return None

    def stop_bot(self) -> Any:
        return self.post_req("/mjai/stop", None)


class BotMjapi(Bot):
    """MJAPI based MJAI bot."""

    batch_size = 24
    retries = 3
    retry_interval = 1.0
    bound = 256

    def __init__(self, settings: Settings, persist: PersistFn | None = None) -> None:
        super().__init__("MJAPI Bot")
        self.st = settings
        self._persist = persist
        self.api_usage: int | None = None
        self.model_name = settings.mjapi_model_select
        self.mjapi = MjapiClient(settings.mjapi_url)
        self._lock = threading.Lock()
        self._closed = False
        self._login_or_reg()
        self.id = -1
        self.ignore_next_turn_self_reach = False

    @property
    def info_str(self) -> str:
        return f"{self.name} [{self.st.mjapi_model_select}] (Usage: {self.api_usage})"

    def _save(self, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(self.st, key, value)
        if self._persist is not None:
            try:
                self._persist(dict(changes))
            except Exception as exc:
                LOGGER.warning("Failed to persist MJAPI settings: %s", exc)

    def _login_or_reg(self) -> None:
        if not self.st.mjapi_user:
            user = random_str(6)
            LOGGER.info("Created random mjapi username: %s", user)
            self._save(mjapi_user=user)
        if self.st.mjapi_secret:  # login
            LOGGER.debug("Logging in with user: %s", self.st.mjapi_user)
            self.mjapi.login(self.st.mjapi_user, self.st.mjapi_secret)
        else:  # register a new user
            LOGGER.debug("Registering with user: %s", self.st.mjapi_user)
            res_reg = self.mjapi.register(self.st.mjapi_user)
            if not isinstance(res_reg, dict) or "secret" not in res_reg:
                raise ConfigError(f"Unexpected MJAPI register response: {res_reg}")
            self._save(mjapi_secret=res_reg["secret"])
            LOGGER.info(
                "Registered new user [%s] with MJAPI. User name and secret saved to settings.",
                self.st.mjapi_user,
            )
            self.mjapi.login(self.st.mjapi_user, self.st.mjapi_secret)

        model_list = self.mjapi.list_models()
        if not model_list:
            raise RuntimeError("No models available in MJAPI")
        if self.st.mjapi_model_select in model_list:
            selected = self.st.mjapi_model_select
        else:
            selected = model_list[-1]
            LOGGER.debug(
                "mjapi selected model %s N/A, using last one from available list %s",
                self.st.mjapi_model_select,
                model_list,
            )
        self.model_name = selected
        self.api_usage = self.mjapi.get_usage()
        self._save(mjapi_models=model_list, mjapi_model_select=selected, mjapi_usage=self.api_usage)
        LOGGER.info(
            "Login to MJAPI successful with user: %s, model_name=%s", self.st.mjapi_user, self.model_name
        )

    def close(self) -> None:
        """Stop the remote bot and log out (releases the remote session)."""
        if self._closed:
            return
        self._closed = True
        LOGGER.debug("Closing bot %s", self.name)
        try:
            if self.initialized:
                self.mjapi.stop_bot()
        except Exception as exc:
            LOGGER.warning("MJAPI stop_bot failed: %s", exc)
        if self.mjapi.token:  # update usage and logout when closing
            try:
                self._save(mjapi_usage=self.mjapi.get_usage())
                self.mjapi.logout()
            except Exception as exc:
                LOGGER.warning("MJAPI logout failed: %s", exc)

    def _init_bot_impl(self, _mode: GameMode = GameMode.MJ4P) -> None:
        self.mjapi.start_bot(self.seat, BotMjapi.bound, self.model_name)
        self.id = -1
        self.ignore_next_turn_self_reach = False

    def _process_reaction(
        self, reaction: dict[str, Any] | None, recurse: bool
    ) -> dict[str, Any] | None:
        if not reaction:
            return None
        # process self reach
        if recurse and reaction.get("type") == MjaiType.REACH and reaction.get("actor") == self.seat:
            LOGGER.debug("Send reach msg to get reach_dahai.")
            reach_msg = {"type": MjaiType.REACH, "actor": self.seat}
            reach_dahai = self._react(reach_msg, recurse=False)
            reaction["reach_dahai"] = self._process_reaction(reach_dahai, False)
            self.ignore_next_turn_self_reach = True
        return reaction

    def react(self, input_msg: dict[str, Any]) -> dict[str, Any] | None:
        return self._react(input_msg, recurse=True)

    def _react(self, input_msg: dict[str, Any], recurse: bool) -> dict[str, Any] | None:
        msg_type = input_msg.get("type")
        if self.ignore_next_turn_self_reach:
            if msg_type == MjaiType.REACH and input_msg.get("actor") == self.seat:
                LOGGER.debug("Ignoring repetitive self reach msg, reach msg already sent to AI last turn")
                return None
            self.ignore_next_turn_self_reach = False

        with self._lock:
            old_id = self.id
            err: Exception | None = None
            self.id = (self.id + 1) % BotMjapi.bound
            reaction = None
            for _ in range(BotMjapi.retries):
                try:
                    reaction = self.mjapi.act(self.id, input_msg)
                    err = None
                    break
                except Exception as exc:
                    err = exc
                    time.sleep(BotMjapi.retry_interval)
            if err is not None:
                self.id = old_id
                raise err
        return self._process_reaction(reaction, recurse)

    def react_batch(self, input_list: list[dict[str, Any]]) -> dict[str, Any] | None:
        if self.ignore_next_turn_self_reach and input_list:
            if input_list[0].get("type") == MjaiType.REACH and input_list[0].get("actor") == self.seat:
                LOGGER.debug("Ignoring repetitive self reach msg, reach msg already sent to AI last turn")
                input_list = input_list[1:]
            self.ignore_next_turn_self_reach = False
        if not input_list:
            return None
        num_batches = (len(input_list) - 1) // BotMjapi.batch_size + 1
        reaction = None
        for i, start in enumerate(range(0, len(input_list), BotMjapi.batch_size)):
            reaction = self._react_batch_impl(
                input_list[start : start + BotMjapi.batch_size], can_act=i + 1 == num_batches
            )
        return reaction

    def _react_batch_impl(
        self, input_list: list[dict[str, Any]], can_act: bool
    ) -> dict[str, Any] | None:
        if not input_list:
            return None
        batch_data: list[dict[str, Any]] = []
        with self._lock:
            old_id = self.id
            err: Exception | None = None
            for i, msg in enumerate(input_list):
                self.id = (self.id + 1) % BotMjapi.bound
                if i + 1 == len(input_list) and not can_act:
                    msg = msg.copy()
                    msg["can_act"] = False
                batch_data.append({"seq": self.id, "data": msg})
            reaction = None
            for _ in range(BotMjapi.retries):
                try:
                    reaction = self.mjapi.batch(batch_data)
                    err = None
                    break
                except Exception as exc:
                    err = exc
                    time.sleep(BotMjapi.retry_interval)
            if err is not None:
                self.id = old_id
                raise err
        return self._process_reaction(reaction, True)

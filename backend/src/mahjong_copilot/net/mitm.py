"""Local MITM proxy that intercepts Mahjong Soul websocket traffic.

mitmproxy runs its own asyncio event loop in a dedicated thread. Intercepted websocket
messages are handed to a sink callback (usually ``loop.call_soon_threadsafe(queue.put_nowait,
msg)``) or, when no sink is set, queued in ``ws_data_addon.message_queue``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import IntEnum
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..logging_setup import LOGGER
from ..paths import mitm_conf_dir
from .certs import install_root_cert, is_certificate_installed

SOCKS5 = "socks5"
HTTP = "http"

#: Domains used by Mahjong Soul clients (proxy setting only offers one URL, but assets and
#: websockets may be served from related hosts).
MAJSOUL_DOMAINS = [
    "maj-soul.com",  # China
    "majsoul.com",
    "mahjongsoul.com",  # Japan
    "yo-star.com",  # English
]


class WsType(IntEnum):
    """Websocket message type."""

    START = 1
    END = 2
    MESSAGE = 3


@dataclass
class WSMessage:
    """Websocket event passed from the mitm thread to the manager."""

    flow_id: str
    timestamp: float | None = None
    content: bytes | None = None
    type: int = WsType.MESSAGE


class WSDataInterceptor:
    """mitmproxy addon that intercepts websocket data."""

    def __init__(
        self,
        allowed_domains: list[str] | None = None,
        sink: Callable[[WSMessage], None] | None = None,
    ) -> None:
        self.allowed_domains: list[str] | None = list(allowed_domains) if allowed_domains else None
        self.sink: Callable[[WSMessage], None] | None = sink
        self.message_queue: queue.Queue[WSMessage] = queue.Queue()

    def _publish(self, msg: WSMessage) -> None:
        sink = self.sink
        if sink is not None:
            try:
                sink(msg)
                return
            except Exception as exc:
                LOGGER.warning("MITM sink failed: %s", exc)
        self.message_queue.put(msg)

    def allow_url(self, url: str) -> bool:
        """True if the websocket URL is allowed to be intercepted."""
        if not self.allowed_domains:
            return True
        return any(domain in url for domain in self.allowed_domains)

    def websocket_start(self, flow: Any) -> None:
        if self.allow_url(flow.request.pretty_url):
            self._publish(WSMessage(flow.id, flow.timestamp_start, None, WsType.START))
        else:
            flow.kill()
            LOGGER.info("Killing flow since it is not in allowed domains: %s", flow.request.pretty_url)

    def websocket_message(self, flow: Any) -> None:
        msg = flow.websocket.messages[-1]
        if self.allow_url(flow.request.pretty_url):
            self._publish(WSMessage(flow.id, msg.timestamp, msg.content, WsType.MESSAGE))

    def websocket_end(self, flow: Any) -> None:
        if self.allow_url(flow.request.pretty_url):
            self._publish(WSMessage(flow.id, flow.timestamp_start, None, WsType.END))

    def request(self, flow: Any) -> None:
        """Filter Majsoul Aliyun error log reports (they break the game client)."""
        parsed_url = urlparse(flow.request.url)
        if parsed_url.hostname != "majsoul-hk-client.cn-hongkong.log.aliyuncs.com":
            return
        qs = parse_qs(parsed_url.query)
        try:
            content = json.loads(qs["content"][0])
            if content.get("type") == "re_err":
                LOGGER.warning("Majsoul Aliyun Error (killed): %s", str(qs))
                flow.kill()
            else:
                LOGGER.debug("Majsoul Aliyun Log: %s", qs)
        except Exception:
            return


class MitmController:
    """Runs the mitmproxy DumpMaster in a background thread and manages its lifecycle."""

    def __init__(self, allowed_domains: list[str] | None = None) -> None:
        self.mitm_config_folder = mitm_conf_dir()
        self.cert_file = self.mitm_config_folder / "mitmproxy-ca-cert.cer"

        self.mitm_thread: threading.Thread | None = None
        self.dump_master: Any = None
        self.proxy_port: int | None = None
        self.mode: str | None = None
        self.upstream_proxy: str | None = None
        self.proxy_str: str | None = None

        self.ws_data_addon = WSDataInterceptor(allowed_domains)
        self._ready = threading.Event()
        self._start_error: Exception | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def start_error(self) -> Exception | None:
        """Exception that stopped the proxy thread (e.g. port in use), if any."""
        return self._start_error

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(
        self,
        port: int,
        mode: str = HTTP,
        upstream_proxy: str | None = None,
        sink: Callable[[WSMessage], None] | None = None,
    ) -> None:
        """Start the mitm server in a background thread."""
        if self.is_running():
            LOGGER.debug("MITM server already running")
            return
        self.proxy_port = port
        self.upstream_proxy = upstream_proxy or None
        self.mode = mode
        self.ws_data_addon.sink = sink
        self._start_error = None
        self._ready.clear()
        self.mitm_thread = threading.Thread(name="MitmThread", target=self._run_mitm_task, daemon=True)
        self.mitm_thread.start()

    def wait_ready(self, timeout: float = 10.0) -> bool:
        """Block until the proxy is listening or failed to start."""
        return self._ready.wait(timeout)

    def _run_mitm_task(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._run_mitm_async())
        except Exception as exc:
            self._start_error = exc
            LOGGER.error("MITM thread error: %s", exc, exc_info=True)
        finally:
            with contextlib.suppress(Exception):
                loop.close()
            self._loop = None
            self.proxy_str = None

    async def _run_mitm_async(self) -> None:
        from mitmproxy import options
        from mitmproxy.tools.dump import DumpMaster

        ip_port = f"127.0.0.1:{self.proxy_port}"
        up_log_str = ""
        try:
            if self.mode == HTTP:
                if self.upstream_proxy:
                    opts = options.Options(
                        listen_port=self.proxy_port,
                        confdir=str(self.mitm_config_folder),
                        mode=[f"upstream:{self.upstream_proxy}"],
                    )
                    up_log_str = f" (upstream_proxy={self.upstream_proxy})"
                else:
                    opts = options.Options(
                        listen_port=self.proxy_port,
                        confdir=str(self.mitm_config_folder),
                    )
                self.proxy_str = f"{HTTP}://{ip_port}"
            elif self.mode == SOCKS5:
                opts = options.Options(
                    listen_port=self.proxy_port,
                    confdir=str(self.mitm_config_folder),
                    mode=[SOCKS5],
                )
                self.proxy_str = f"{SOCKS5}://{ip_port}"
            else:
                raise ValueError(f"Unsupported mitm mode: {self.mode}")

            self.dump_master = DumpMaster(opts, with_termlog=False, with_dumper=False)
            self.dump_master.addons.add(self.ws_data_addon)
            LOGGER.info("Starting mitm server%s, proxy=%s", up_log_str, self.proxy_str)
            self._ready.set()
            await self.dump_master.run()
        except Exception as exc:
            self._start_error = exc
            LOGGER.error("Exception in starting MITM server: %s", exc, exc_info=True)
        finally:
            if not self._ready.is_set():
                self._ready.set()
            self.proxy_str = None
        LOGGER.debug("mitm thread exiting")

    def stop(self, timeout: float = 5.0) -> None:
        """Shut down the proxy server and join the thread."""
        thread = self.mitm_thread
        master = self.dump_master
        if thread is not None and thread.is_alive():
            if master is not None:
                try:
                    master.shutdown()
                except Exception as exc:
                    LOGGER.debug("Error while shutting down MITM: %s", exc)
            thread.join(timeout=timeout)
        self.mitm_thread = None
        self.dump_master = None
        self.proxy_str = None

    def is_running(self) -> bool:
        """True while the proxy thread is alive."""
        return bool(self.mitm_thread and self.mitm_thread.is_alive())

    # ------------------------------------------------------------------
    # Messages / certificates
    # ------------------------------------------------------------------

    def get_message(self, block: bool = False, timeout: float | None = None) -> WSMessage:
        """Pop a websocket message from the queue (raises ``queue.Empty``)."""
        return self.ws_data_addon.message_queue.get(block, timeout)

    def wait_for_cert_file(self, timeout: float = 5.0) -> bool:
        """Wait until mitmproxy has generated its CA certificate file."""
        deadline = time.monotonic() + timeout
        while not self.cert_file.exists():
            if time.monotonic() > deadline:
                LOGGER.error("MITM certificate not found: %s", self.cert_file)
                return False
            time.sleep(0.1)
        return True

    def install_mitm_cert(self, timeout: float = 5.0) -> bool:
        """Check the MITM certificate and install it into the trust store if needed."""
        if not self.wait_for_cert_file(timeout):
            return False
        installed, text = is_certificate_installed(self.cert_file)
        if installed:
            LOGGER.info("MITM certificate already installed: %s", self.cert_file)
            return True
        LOGGER.info("MITM cert not installed:\n%s", text)
        LOGGER.info("Installing MITM certificate: %s", self.cert_file)
        success, msg = install_root_cert(self.cert_file)
        if success:
            LOGGER.info("Installed MITM certificate successfully. Output:\n%s", msg)
            return True
        LOGGER.error("Failed to install MITM certificate. Please install manually. Output:\n%s", msg)
        return False

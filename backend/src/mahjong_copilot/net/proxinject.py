"""Inject a SOCKS5 proxy into the native Windows Mahjong Soul client process.

Uses the bundled ``proxinjector-cli.exe`` (from the proxinject project, see
``_vendor/proxinject/LICENSE``). The injector is restarted whenever the game client is
launched, so it keeps running in a daemon thread until stopped.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from ..logging_setup import LOGGER
from ..paths import vendor_dir
from ..platform_utils import hidden_subprocess_kwargs


class ProxyInjector:
    """Injects a SOCKS5 proxy into a Windows process using proxinjector-cli.exe."""

    def __init__(self) -> None:
        self.p_name: str | None = None
        self.proxy_ip: str | None = None
        self.proxy_port: int | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self, process_name: str, proxy_ip: str, proxy_port: int) -> None:
        """Start injecting the socks5 proxy into ``process_name``."""
        if sys.platform != "win32":
            LOGGER.warning("Proxy inject only supports windows. skip start")
            return
        if self.is_running():
            LOGGER.debug("Already running. skip start")
            return
        self.p_name = process_name
        self.proxy_ip = proxy_ip
        self.proxy_port = proxy_port
        self._stop_event.clear()
        self._thread = threading.Thread(name="ProxyInjectThread", target=self.run, daemon=True)
        self._thread.start()

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stop(self, join_thread: bool = False) -> None:
        self._stop_event.set()
        thread = self._thread
        if join_thread and thread is not None:
            thread.join(timeout=5)
        self._thread = None

    def run(self) -> None:
        """Keep the injector process alive while the game client is running."""
        process: subprocess.Popen[bytes] | None = None
        try:
            proxy = f"{self.proxy_ip}:{self.proxy_port}"
            LOGGER.info("Start injecting, process=%s, proxy(socks5)=%s", self.p_name, proxy)
            exe = vendor_dir() / "proxinject" / "proxinjector-cli.exe"
            if not exe.is_file():
                raise FileNotFoundError(f"Not found: {exe}")
            cmd = [str(exe), "-n", str(self.p_name), "-p", proxy]
            while not self._stop_event.is_set():
                if process is None or process.poll() is not None:
                    if process is not None:
                        process.terminate()
                        process.wait()
                    process = subprocess.Popen(
                        cmd,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        cwd=str(exe.parent),
                        **hidden_subprocess_kwargs(),
                    )
                time.sleep(0.5)
        except Exception as exc:
            LOGGER.error("ProxyInjector Error: %s", exc)
        finally:
            if process is not None and process.poll() is None:
                process.kill()
            LOGGER.info("Proxy injection stopped.")

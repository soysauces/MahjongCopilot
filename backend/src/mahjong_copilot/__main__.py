"""Command line entry point: ``mahjong-copilot [--host HOST] [--port PORT]``.

Runs the FastAPI backend (API + websocket + optional bundled web UI) with uvicorn.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from collections.abc import Sequence

from . import __version__

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _default_port() -> int:
    raw = os.environ.get("MC_PORT")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_PORT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mahjong-copilot",
        description="Mahjong Copilot backend: AI assistant bridge for Mahjong Soul.",
    )
    parser.add_argument("--host", default=os.environ.get("MC_HOST", DEFAULT_HOST), help="Bind address")
    parser.add_argument("--port", type=int, default=_default_port(), help="Listen port")
    parser.add_argument(
        "--open",
        action="store_true",
        help="Open the bundled web UI (or API root) in the default browser once the server is up",
    )
    parser.add_argument(
        "--log-level",
        default="info",
        choices=["critical", "error", "warning", "info", "debug", "trace"],
        help="uvicorn log level",
    )
    parser.add_argument("--version", action="version", version=f"Mahjong Copilot {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    import uvicorn

    from .api.app import create_app
    from .logging_setup import LOGGER, setup_logging

    setup_logging(console=True, file=True)
    app = create_app(log_file=False, console_logging=False)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        access_log=False,
        loop="asyncio",
    )
    server = uvicorn.Server(config)

    def request_exit() -> None:
        LOGGER.info("Exit requested through the API")
        server.should_exit = True

    app.state.exit_callback = request_exit

    if args.open:
        host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
        url = f"http://{host}:{args.port}/"
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    LOGGER.info("Starting Mahjong Copilot %s on http://%s:%s", __version__, args.host, args.port)
    server.run()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

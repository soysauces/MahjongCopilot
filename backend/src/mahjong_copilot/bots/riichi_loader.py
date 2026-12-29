"""Load the vendored ``riichi`` (4-player) and optional ``libriichi3p`` engines.

The upstream ``riichi`` wheel prints a promotional banner to the process stdout when it is
imported. Desktop apps shipped with a GUI have no console, and the banner would also pollute
the API server output, so the import is performed with fd 1 temporarily sent to ``os.devnull``.
"""

from __future__ import annotations

import contextlib
import os
import sys
import threading
from typing import Any

from ..logging_setup import LOGGER

_lock = threading.Lock()
_riichi: Any = None
_riichi_3p: Any = None
_import_error: str | None = None
_import_error_3p: str | None = None


@contextlib.contextmanager
def _silence_native_stdout():
    """Redirect fd 1 to devnull while a native extension is being imported."""
    with contextlib.suppress(Exception):  # stdout may be missing in windowed mode
        sys.stdout.flush()
    saved_fd: int | None = None
    devnull_fd: int | None = None
    try:
        saved_fd = os.dup(1)
        devnull_fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull_fd, 1)
    except Exception:  # pragma: no cover - non standard streams
        if saved_fd is not None:
            os.close(saved_fd)
        if devnull_fd is not None:
            os.close(devnull_fd)
        saved_fd = devnull_fd = None
    try:
        yield
    finally:
        if saved_fd is not None:
            with contextlib.suppress(Exception):
                sys.stdout.flush()
            os.dup2(saved_fd, 1)
            os.close(saved_fd)
        if devnull_fd is not None:
            os.close(devnull_fd)


def load_riichi() -> Any:
    """Return the vendored 4-player ``riichi`` module (raises ImportError when unavailable)."""
    global _riichi, _import_error
    if _riichi is not None:
        return _riichi
    with _lock:
        if _riichi is not None:
            return _riichi
        if _import_error:
            raise ImportError(_import_error)
        try:
            with _silence_native_stdout():
                from .._vendor import riichi as module
        except Exception as exc:  # pragma: no cover - depends on platform/arch
            _import_error = (
                "The 4-player riichi engine is not available for this Python/platform "
                f"({sys.version.split()[0]}). Original error: {exc}"
            )
            LOGGER.error(_import_error)
            raise ImportError(_import_error) from exc
        _riichi = module
        return _riichi


def load_riichi_3p() -> Any:
    """Return a 3-player ``libriichi3p`` module if the user provided one.

    There is no public 3-player engine wheel, so this tries, in order: the vendored
    ``_vendor/libriichi3p`` package and an installed ``libriichi3p`` distribution.
    """
    global _riichi_3p, _import_error_3p
    if _riichi_3p is not None:
        return _riichi_3p
    with _lock:
        if _riichi_3p is not None:
            return _riichi_3p
        if _import_error_3p:
            raise ImportError(_import_error_3p)
        errors: list[str] = []
        for importer in (
            lambda: __import__("mahjong_copilot._vendor.libriichi3p", fromlist=["libriichi3p"]),
            lambda: __import__("libriichi3p"),
        ):
            try:
                with _silence_native_stdout():
                    module = importer()
            except Exception as exc:
                errors.append(str(exc))
                continue
            _riichi_3p = module
            return _riichi_3p
        _import_error_3p = (
            "The 3-player engine (libriichi3p) is not installed. Place a compatible "
            "libriichi3p package with its native extension into the vendor folder. "
            f"Details: {'; '.join(errors)}"
        )
        LOGGER.warning(_import_error_3p)
        raise ImportError(_import_error_3p)

"""Small platform helpers (sleep prevention, opening files, subprocess flags)."""

from __future__ import annotations

import os
import random
import string
import subprocess
import sys

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


def prevent_sleep(enable: bool = True) -> None:
    """Prevent the system from sleeping / turning off the display while we are running."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        flags = _ES_CONTINUOUS
        if enable:
            flags |= _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:  # pragma: no cover - best effort only
        pass


def open_in_os(path: str | os.PathLike[str]) -> bool:
    """Open a file or URL with the default system application."""
    target = str(path)
    if not os.path.exists(target) and "://" not in target:
        return False
    try:
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except Exception:
        return False


def hidden_subprocess_kwargs() -> dict:
    """Keyword arguments that hide the console window on Windows."""
    if sys.platform != "win32":
        return {}
    startup_info = subprocess.STARTUPINFO()
    startup_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup_info.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": startup_info}


def random_str(length: int) -> str:
    """Random alphanumeric string."""
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))

"""Application exceptions and their mapping to localized error messages."""

from __future__ import annotations

import httpx


class CopilotError(Exception):
    """Base class for domain errors."""


class ConfigError(CopilotError):
    """Invalid or incomplete configuration."""


class LocalModelError(CopilotError):
    """Local Mortal model could not be loaded."""


class BotNotSupportingMode(CopilotError):
    """The selected bot/model does not support the requested game mode."""

    def __init__(self, mode: object) -> None:
        super().__init__(str(mode))
        self.mode = mode


class MitmServiceError(CopilotError):
    """The local MITM proxy stopped unexpectedly."""


class MitmCertNotInstalled(CopilotError):
    """The MITM root certificate is not trusted by the system."""


class ApiError(CopilotError):
    """Error raised by API handlers; serialized as ``{'error': {'code', 'detail'}}``."""

    def __init__(self, code: str, detail: str | None = None, status_code: int = 400) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or ""
        self.status_code = status_code


def describe_error(error: BaseException) -> dict[str, str]:
    """Convert an exception into ``{'key': <locale key>, 'detail': <text>}``."""
    if isinstance(error, LocalModelError):
        return {"key": "LOCAL_MODEL_ERROR", "detail": str(error)}
    if isinstance(error, MitmCertNotInstalled):
        return {"key": "MITM_CERT_NOT_INSTALLED", "detail": str(error)}
    if isinstance(error, MitmServiceError):
        return {"key": "MITM_SERVER_ERROR", "detail": str(error)}
    if isinstance(error, BotNotSupportingMode):
        return {"key": "MODEL_NOT_SUPPORT_MODE_ERROR", "detail": f"{error.mode}"}
    if isinstance(error, httpx.HTTPError):
        return {"key": "CONNECTION_ERROR", "detail": str(error)}
    return {"key": "", "detail": str(error)}

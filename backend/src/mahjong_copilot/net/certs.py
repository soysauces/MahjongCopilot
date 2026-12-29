"""Helpers to check/install the mitmproxy root certificate in the OS trust store."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from ..logging_setup import LOGGER
from ..platform_utils import hidden_subprocess_kwargs


def _run(cmd: list[str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        **hidden_subprocess_kwargs(),
    )


def get_cert_serial_number(cert_file: str | Path) -> str:
    """Extract the serial number as an upper-case hex string from a PEM certificate."""
    from cryptography import x509
    from cryptography.hazmat.backends import default_backend

    cert_data = Path(cert_file).read_bytes()
    cert = x509.load_pem_x509_certificate(cert_data, default_backend())
    return format(cert.serial_number, "X").lstrip("0")


def is_certificate_installed(cert_file: str | Path) -> tuple[bool, str]:
    """Check whether the certificate is in the system trust store.

    Returns ``(installed, command_output)``.
    """
    try:
        serial_number = get_cert_serial_number(cert_file)
        if sys.platform == "win32":
            result = _run(["certutil", "-store", "Root", serial_number])
            output = (result.stdout or "") + (result.stderr or "")
            found = result.returncode == 0 and (
                serial_number in output or serial_number.lower() in output.lower()
            )
            return found, output
        if sys.platform == "darwin":
            result = _run(
                [
                    "security",
                    "find-certificate",
                    "-c",
                    serial_number,
                    "/Library/Keychains/System.keychain",
                ]
            )
            output = (result.stdout or "") + (result.stderr or "")
            return result.returncode == 0, output
        # Linux and others: cannot check automatically.
        return False, "Unsupported platform for automatic certificate check"
    except Exception as exc:
        return False, str(exc)


def install_root_cert(cert_file: str | Path) -> tuple[bool, str]:
    """Install the certificate as a trusted root. Returns ``(success, output)``."""
    cert_path = str(Path(cert_file).resolve())
    try:
        if sys.platform == "win32":
            result = _run(["certutil", "-addstore", "Root", cert_path])
            output = f"{result.stdout}\n{result.stderr}"
            return result.returncode == 0, output
        if sys.platform == "darwin":
            result = subprocess.run(
                [
                    "sudo",
                    "security",
                    "add-trusted-cert",
                    "-d",
                    "-r",
                    "trustRoot",
                    "-k",
                    "/Library/Keychains/System.keychain",
                    cert_path,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            return result.returncode == 0, f"{result.stdout}\n{result.stderr}"
        LOGGER.info("Please install the MITM certificate manually: %s", cert_path)
        return False, ""
    except Exception as exc:
        return False, str(exc)

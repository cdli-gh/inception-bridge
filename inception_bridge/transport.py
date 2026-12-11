"""Minimal HTTP transport shared by the AERO and CDLI clients.

A transport is any callable
``(method, url, headers, body) -> (status, body_bytes)``; tests inject
fakes, production uses ``urllib_transport``. 4xx/5xx are returned, not
raised, so callers decide what a status means.
"""

from __future__ import annotations

import secrets
import urllib.error
import urllib.request

TIMEOUT_SECONDS = 60


def urllib_transport(method: str, url: str, headers: dict[str, str],
                     body: bytes | None) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request,
                                    timeout=TIMEOUT_SECONDS) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()


class TransportError(Exception):
    """Network-level failure or an unexpected status from a backend."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def multipart(fields: dict[str, str],
              files: dict[str, tuple[str, bytes]]) -> tuple[bytes, str]:
    """Encode a multipart/form-data body; returns (body, content_type)."""
    boundary = "bridge" + secrets.token_hex(16)
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
             f"{value}\r\n").encode("utf-8"))
    for name, (filename, content) in files.items():
        parts.append(
            (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="{name}"; '
             f'filename="{filename}"\r\n'
             "Content-Type: application/octet-stream\r\n\r\n"
             ).encode("utf-8") + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"

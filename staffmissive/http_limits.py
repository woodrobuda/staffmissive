"""Bounded HTTP response reading for outbound clients (FIND-20261101-008).

httpx buffers the whole body by default and enforces no size ceiling, so a misconfigured
or hostile upstream (guidopress, the IdP's JWKS endpoint) could exhaust memory. These helpers
stream the body and abort as soon as the configured byte limit is exceeded.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

DEFAULT_MAX_RESPONSE_BYTES = 1024 * 1024  # 1 MiB


class ResponseTooLarge(ValueError):
    pass


def read_capped(resp: httpx.Response, max_bytes: int) -> bytes:
    """Read a *streamed* response body, raising ResponseTooLarge past ``max_bytes``."""
    declared = resp.headers.get("content-length")
    if declared is not None and declared.strip().isdigit() and int(declared) > max_bytes:
        raise ResponseTooLarge(f"Response exceeds {max_bytes} bytes")
    # A missing or malformed Content-Length falls through to the streaming check below.
    buf = bytearray()
    for chunk in resp.iter_bytes():
        buf += chunk
        if len(buf) > max_bytes:
            raise ResponseTooLarge(f"Response exceeds {max_bytes} bytes")
    return bytes(buf)


def get_json_capped(client: httpx.Client, url: str, max_bytes: int, **kwargs: Any) -> tuple[int, Any]:
    """GET ``url`` with streaming; return ``(status_code, parsed_json_or_None)``.

    The body is only read (and parsed) for 200 responses; others are closed unread.
    """
    with client.stream("GET", url, **kwargs) as resp:
        if resp.status_code != 200:
            return resp.status_code, None
        raw = read_capped(resp, max_bytes)
    return 200, json.loads(raw)

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("staffmissive.access")

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), interest-cohort=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"cache-control", b"no-store"),
    (b"strict-transport-security", b"max-age=63072000; includeSubDomains"),
]


async def _send_json(send: Send, status: int, body: bytes) -> None:
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), *SECURITY_HEADERS],
        }
    )
    await send({"type": "http.response.body", "body": body})


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = uuid.uuid4().hex
        start = time.perf_counter()
        status_holder = {"status": 500}

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                existing = {k.lower() for k, _ in message.get("headers", [])}
                headers = list(message.get("headers", []))
                headers += [h for h in SECURITY_HEADERS if h[0] not in existing]
                headers.append((b"x-request-id", rid.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = scope.get("route")
            log.info(
                "request",
                extra={
                    "request_id": rid,
                    "method": scope.get("method"),
                    "route": getattr(route, "path", "unmatched"),
                    "status": status_holder["status"],
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        for k, v in scope.get("headers", []):
            if k == b"content-length":
                try:
                    too_big = int(v) > self.max_bytes
                except ValueError:
                    too_big = True
                if too_big:
                    await _send_json(send, 413, b'{"detail":"Request body too large"}')
                    return
        # Buffer (bounded) so the limit also applies to chunked bodies without Content-Length.
        chunks: list[bytes] = []
        received = 0
        more = True
        while more:
            msg = await receive()
            if msg["type"] != "http.request":
                break
            body = msg.get("body", b"")
            received += len(body)
            if received > self.max_bytes:
                await _send_json(send, 413, b'{"detail":"Request body too large"}')
                return
            chunks.append(body)
            more = msg.get("more_body", False)
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class RateLimitMiddleware:
    """Fixed-window per-client limiter (in-process). Use a shared store / gateway when scaled out."""

    def __init__(
        self, app: ASGIApp, per_minute: int, trust_forwarded_for: bool = False, trusted_proxy_hops: int = 1
    ) -> None:
        if trusted_proxy_hops < 1:
            raise ValueError("trusted_proxy_hops must be >= 1")
        self.app, self.limit, self.trust_xff = app, per_minute, trust_forwarded_for
        self.hops = trusted_proxy_hops
        self._buckets: dict[str, tuple[int, int]] = {}
        self._lock = threading.Lock()

    def _client(self, scope: Scope) -> str:
        """Client key for rate limiting.

        With ``trust_forwarded_for``, each of the ``hops`` trusted proxies appends the address it
        received the request from, so the real client is the ``hops``-th entry from the RIGHT.
        Anything to its left is client-supplied and must not be trusted (FIND-20261101-009).
        If the header has fewer entries than expected, fall back to the socket peer.
        """
        client: Any = scope.get("client")
        peer = str(client[0]) if client else "unknown"
        if not self.trust_xff:
            return peer
        entries: list[str] = []
        for k, v in scope.get("headers", []):
            if k == b"x-forwarded-for":  # multiple headers are concatenated in order (RFC 9110 5.3)
                entries.extend(e.strip() for e in v.decode("latin-1").split(","))
        entries = [e for e in entries if e]
        if len(entries) < self.hops:
            return peer
        return entries[-self.hops]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") in ("/health", "/ready"):
            await self.app(scope, receive, send)
            return
        window = int(time.time() // 60)
        key = self._client(scope)
        with self._lock:
            w, n = self._buckets.get(key, (window, 0))
            if w != window:
                w, n = window, 0
            n += 1
            self._buckets[key] = (w, n)
            if len(self._buckets) > 100_000:
                self._buckets = {k: v for k, v in self._buckets.items() if v[0] == window}
        if n > self.limit:
            await send(
                {
                    "type": "http.response.start",
                    "status": 429,
                    "headers": [(b"content-type", b"application/json"), (b"retry-after", b"60"), *SECURITY_HEADERS],
                }
            )
            await send({"type": "http.response.body", "body": b'{"detail":"Too many requests"}'})
            return
        await self.app(scope, receive, send)

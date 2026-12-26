"""Optional client for guidopress's public read API (the intended content publisher).

Contract (guidopress `GET /api/public/content/{slug}`) returns the *currently published* revision:
  {"slug", "title", "topic", "audience", "revision", "body", "metadata", "published_at"}
staffmissive pins an exact revision: a pin succeeds only if guidopress currently serves that revision,
and staffmissive stores an immutable snapshot (title, body, sha256). Later guidopress edits/withdrawals
never change what patients see until an admin re-pins.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

import httpx

from .http_limits import DEFAULT_MAX_RESPONSE_BYTES, ResponseTooLarge, get_json_capped


class GuidopressError(RuntimeError):
    pass


@dataclass(frozen=True)
class PublishedContent:
    slug: str
    revision: int
    title: str
    body: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Recall:
    slug: str
    revision: int
    recalled_at: datetime


class GuidopressClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> None:
        self._max = max_response_bytes
        if not base_url:
            raise GuidopressError("Guidopress base URL not configured")
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, follow_redirects=False, transport=transport
        )

    def fetch_published(self, slug: str) -> PublishedContent:
        try:
            status, d = get_json_capped(self._client, f"/api/public/content/{quote(slug, safe='')}", self._max)
        except httpx.HTTPError as exc:
            raise GuidopressError("Guidopress unavailable") from exc
        except ResponseTooLarge as exc:
            raise GuidopressError("Guidopress response too large") from exc
        except ValueError as exc:
            raise GuidopressError("Malformed guidopress response") from exc
        if status == 404:
            raise GuidopressError("Content not published")
        if status != 200:
            raise GuidopressError(f"Guidopress error {status}")
        try:
            out = PublishedContent(str(d["slug"]), int(d["revision"]), str(d["title"])[:300], str(d["body"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise GuidopressError("Malformed guidopress response") from exc
        if out.slug != slug:
            raise GuidopressError("Slug mismatch")
        return out

    def fetch_recalls(self, since: datetime | None) -> list[Recall]:
        params = {"since": since.isoformat()} if since else {}
        try:
            status, body = get_json_capped(self._client, "/api/public/recalls", self._max, params=params)
        except httpx.HTTPError as exc:
            raise GuidopressError("Guidopress unavailable") from exc
        except ResponseTooLarge as exc:
            raise GuidopressError("Guidopress response too large") from exc
        except ValueError as exc:
            raise GuidopressError("Malformed guidopress response") from exc
        if status != 200:
            raise GuidopressError(f"Guidopress error {status}")
        try:
            return [
                Recall(str(d["slug"]), int(d["revision"]), datetime.fromisoformat(str(d["recalled_at"]))) for d in body
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise GuidopressError("Malformed guidopress response") from exc

    def fetch_pinned(self, slug: str, revision: int) -> PublishedContent:
        c = self.fetch_published(slug)
        if c.revision != revision:
            raise GuidopressError(f"Guidopress currently publishes revision {c.revision}, not {revision}")
        return c

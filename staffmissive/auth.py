"""Authentication.

Production: OIDC access tokens validated against the IdP's JWKS (cached), strict iss/aud/exp/nbf/iat,
pinned asymmetric algorithms. The token only proves *who* the caller is (iss + sub); role and
organization are loaded from the server-side `people` table, never trusted from token claims.

Development/test only: X-Demo-User header. Startup refuses to run with demo identity in production.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .http_limits import read_capped
from .models import Person

JwksFetcher = Callable[[str], dict[str, Any]]


def http_fetch_jwks(
    url: str, max_bytes: int = 256 * 1024, transport: httpx.BaseTransport | None = None
) -> dict[str, Any]:
    """Fetch the IdP JWKS, streaming with a byte ceiling (FIND-20261101-008)."""
    with (
        httpx.Client(timeout=5.0, follow_redirects=False, transport=transport) as client,
        client.stream("GET", url) as resp,
    ):
        resp.raise_for_status()
        raw = read_capped(resp, max_bytes)
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
        raise ValueError("Malformed JWKS")
    return data


class JWKSCache:
    def __init__(self, url: str, ttl: int, fetcher: JwksFetcher = http_fetch_jwks, min_refresh: int = 10) -> None:
        self.url, self.ttl, self.fetcher, self.min_refresh = url, ttl, fetcher, min_refresh
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        data = self.fetcher(self.url)
        keys: dict[str, jwt.PyJWK] = {}
        for jwk in data.get("keys", []):
            kid = jwk.get("kid")
            if not kid or jwk.get("use", "sig") != "sig":
                continue
            try:
                keys[kid] = jwt.PyJWK(jwk)
            except jwt.PyJWTError:
                continue
        self._keys = keys
        self._fetched_at = time.monotonic()

    def get(self, kid: str) -> jwt.PyJWK | None:
        with self._lock:
            age = time.monotonic() - self._fetched_at
            if not self._keys or age > self.ttl:
                self._refresh()
            elif kid not in self._keys and age > self.min_refresh:
                self._refresh()  # key rotation at IdP; rate-limited refetch
            return self._keys.get(kid)


@dataclass(frozen=True)
class Principal:
    id: str
    role: str
    organization_id: str
    # True when the token carries an RFC 8693 `act` claim, i.e. an automated actor acting for a human.
    delegated: bool = False


class TokenValidator:
    def __init__(self, settings: Settings, jwks: JWKSCache) -> None:
        self.s = settings
        self.jwks = jwks

    def validate(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise HTTPException(401, "Invalid token") from exc
        alg = header.get("alg")
        if alg not in self.s.algorithms:  # also rejects "none" and HS* confusion
            raise HTTPException(401, "Invalid token")
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise HTTPException(401, "Invalid token")
        try:
            key = self.jwks.get(kid)
        except Exception as exc:
            raise HTTPException(503, "Identity provider unavailable") from exc
        if key is None:
            raise HTTPException(401, "Invalid token")
        try:
            return jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=self.s.staffmissive_oidc_audience,
                issuer=self.s.staffmissive_oidc_issuer,
                leeway=self.s.staffmissive_oidc_leeway_seconds,
                options={"require": ["exp", "iat", "iss", "aud", "sub"], "verify_nbf": True},
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(401, "Invalid token") from exc


def _get_db(request: Request) -> Any:
    yield from request.app.state.db.session()


def get_principal(request: Request, db: Session = Depends(_get_db)) -> Principal:
    settings: Settings = request.app.state.settings
    authz = request.headers.get("authorization")
    if authz:
        scheme, _, token = authz.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "Authentication required")
        validator: TokenValidator | None = request.app.state.token_validator
        if validator is None:
            raise HTTPException(503, "OIDC is not configured")
        claims = validator.validate(token.strip())
        person = db.scalars(
            select(Person).where(Person.oidc_issuer == claims["iss"], Person.oidc_subject == claims["sub"])
        ).first()
        if not person or not person.is_active:
            raise HTTPException(403, "Account not provisioned")
        # Optional org hint in token must agree with server-side membership; never grants access.
        hinted = claims.get("org_id")
        if hinted is not None and hinted != person.organization_id:
            raise HTTPException(403, "Organization mismatch")
        return Principal(person.id, person.role, person.organization_id, delegated="act" in claims)

    demo_user = request.headers.get("x-demo-user")
    if demo_user and settings.staffmissive_allow_demo_identity and not settings.is_production:
        person = db.get(Person, demo_user[:80])
        if not person or not person.is_active:
            raise HTTPException(401, "Unknown or inactive demo identity")
        return Principal(person.id, person.role, person.organization_id)
    raise HTTPException(401, "Authentication required")


def require_role(*roles: str) -> Callable[..., Principal]:
    def dependency(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(403, "Insufficient role")
        return p

    return dependency


def reject_delegated(p: Principal) -> None:
    """Locked minimum: automated (delegated) actors can never send patient-facing messages."""
    if p.delegated:
        raise HTTPException(403, "Automated actors cannot send messages; a human must press Send")

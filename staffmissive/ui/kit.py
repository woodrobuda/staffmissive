# Copyright 2026 Roy Woods
"""Server-rendered web UI kit for the FastAPI services (shared by guidopress and staffmissive).

The UI is a separate ASGI app (a backend-for-frontend). It never touches the database: every page calls the
existing JSON API in-process (``httpx.ASGITransport``) with the signed-in user's credentials, so the API's
authentication, role checks, object-level authorization, separation of duties, validation and audit apply
unchanged. The browser never sees the access token: it is held server-side in an in-memory session and the
browser only gets a random session id (``HttpOnly; SameSite=Strict``; ``Secure`` behind TLS).

Also: CSRF token on every POST plus Fetch-Metadata/Origin checks, Jinja2 autoescaping, a strict CSP with no
script source, Host allow-list, form size cap, login rate limit, and access logs with route names only.
"""

from __future__ import annotations

import hmac
import html
import logging
import secrets
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("webui.access")

SESSION_COOKIE = "ui_session"
MAX_FORM_BYTES = 262_144
IDLE_TIMEOUT_SECONDS = 15 * 60
ABSOLUTE_TIMEOUT_SECONDS = 8 * 60 * 60
LOGIN_ATTEMPTS_PER_MINUTE = 10
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
CSP = (
    "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
)
SECURITY_HEADERS = {
    "content-security-policy": CSP,
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "cross-origin-opener-policy": "same-origin",
    "cross-origin-resource-policy": "same-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


# ------------------------------------------------------------------------------------------------ identity
@dataclass(frozen=True)
class UIUser:
    user_id: str
    roles: frozenset[str]
    label: str = ""
    extra: tuple[tuple[str, Any], ...] = ()

    def has(self, *roles: str) -> bool:
        return bool(self.roles & set(roles))

    def get(self, key: str, default: Any = None) -> Any:
        return dict(self.extra).get(key, default)


@dataclass
class Session:
    sid: str
    user: UIUser
    credentials: dict[str, str]
    csrf: str
    created: float
    last_seen: float
    flash: list[tuple[str, str]] = field(default_factory=list)


class SessionStore:
    def __init__(
        self,
        idle: int = IDLE_TIMEOUT_SECONDS,
        absolute: int = ABSOLUTE_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.idle, self.absolute, self.clock = idle, absolute, clock
        self._items: dict[str, Session] = {}
        self._lock = threading.Lock()

    def create(self, user: UIUser, credentials: dict[str, str]) -> Session:
        now = self.clock()
        session = Session(secrets.token_urlsafe(32), user, credentials, secrets.token_urlsafe(32), now, now)
        with self._lock:
            for key in [k for k, s in self._items.items() if self._expired(s, now)]:
                del self._items[key]
            self._items[session.sid] = session
        return session

    def _expired(self, session: Session, now: float) -> bool:
        return now - session.last_seen > self.idle or now - session.created > self.absolute

    def get(self, sid: str | None) -> Session | None:
        if not sid or len(sid) > 128:
            return None
        now = self.clock()
        with self._lock:
            session = self._items.get(sid)
            if session is None:
                return None
            if self._expired(session, now):
                del self._items[sid]
                return None
            session.last_seen = now
            return session

    def delete(self, sid: str | None) -> None:
        with self._lock:
            self._items.pop(sid or "", None)


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute, self.clock = per_minute, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True


# -------------------------------------------------------------------------------------------------- errors
class UIError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


class ApiError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _detail(payload: Any) -> str:
    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, list):
        return "; ".join(
            f"{'.'.join(str(p) for p in d.get('loc', [])[1:]) or 'input'}: {d.get('msg', '')}"
            for d in detail
            if isinstance(d, dict)
        )
    return str(detail or "Request failed")


def require_confirmation(form: Mapping[str, str], reason_required: bool = True, max_length: int = 500) -> str:
    """Consequential actions need a ticked confirmation box and (by default) a written reason."""
    if form.get("confirm") != "yes":
        raise UIError(400, "Tick the confirmation box to confirm this action.")
    reason = (form.get("reason") or "").strip()
    if reason_required and not reason:
        raise UIError(400, "A reason is required for this action.")
    if len(reason) > max_length:
        raise UIError(400, f"The reason must be at most {max_length} characters.")
    return reason


# ---------------------------------------------------------------------------------------------- the app
@dataclass(frozen=True)
class NavItem:
    href: str
    label: str
    visible: Callable[[UIUser], bool]


@dataclass
class LoginMode:
    """How people sign in. ``token`` = paste an OIDC access token; ``dev`` = development identity headers."""

    dev_enabled: bool
    dev_fields: tuple[tuple[str, str], ...]  # (form field, label)
    dev_headers: Callable[[Mapping[str, str]], dict[str, str]]


Handler = Callable[["Ctx"], Awaitable[Response]]


@dataclass
class UIConfig:
    title: str
    api_app: ASGIApp
    template_dir: Path
    static_css: Path
    whoami: Callable[[ApiClient], Awaitable[UIUser]]
    login: LoginMode
    nav: tuple[NavItem, ...] = ()
    banner: str = "Synthetic data only. Research and non-clinical use only."
    allowed_hosts: frozenset[str] = LOOPBACK_HOSTS
    secure_cookies: bool = False


class ApiClient:
    """Calls the JSON API in-process as the signed-in user."""

    def __init__(self, app: ASGIApp, host: str, client_ip: str, credentials: Mapping[str, str]) -> None:
        self.app, self.host, self.client_ip, self.credentials = app, host, client_ip, dict(credentials)

    async def call(
        self,
        method: str,
        path: str,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        transport = httpx.ASGITransport(app=self.app, client=(self.client_ip, 0))
        clean = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        async with httpx.AsyncClient(transport=transport, base_url=f"http://{self.host}") as client:
            resp = await client.request(method, path, json=json, params=clean, headers=self.credentials)
        try:
            payload = resp.json() if resp.content else None
        except ValueError:
            payload = None
        if resp.status_code >= 400:
            raise ApiError(resp.status_code, _detail(payload))
        return payload


@dataclass
class Ctx:
    request: Request
    session: Session
    form: dict[str, str]
    api: ApiClient
    kit: UIKit

    @property
    def user(self) -> UIUser:
        return self.session.user

    def flash(self, message: str, kind: str = "info") -> None:
        self.session.flash.append((kind, message))

    def render(self, template: str, title: str, status: int = 200, **values: Any) -> HTMLResponse:
        return self.kit.render(self.request, template, title, self.session, status, **values)

    def path_int(self, name: str) -> int:
        try:
            value = int(self.request.path_params[name])
        except (KeyError, ValueError) as exc:
            raise UIError(404, "That record does not exist or is not visible to you.") from exc
        if value < 1 or value > 2**31 - 1:
            raise UIError(404, "That record does not exist or is not visible to you.")
        return value


def redirect(path: str, **query: Any) -> RedirectResponse:
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("redirects must be same-origin paths")
    if query:
        path += "?" + urlencode({k: v for k, v in query.items() if v not in (None, "")})
    return RedirectResponse(path, status_code=303)


def unescape(value: Any) -> str:
    """The staffmissive API HTML-escapes some text for legacy consumers; undo it once so autoescape is not doubled."""
    return html.unescape(str(value)) if value is not None else ""


class SecurityHeaders:
    def __init__(self, app: ASGIApp, hsts: bool) -> None:
        self.app, self.hsts = app, hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"server"]
                headers += [(k.encode(), v.encode()) for k, v in SECURITY_HEADERS.items()]
                if self.hsts:
                    headers.append((b"strict-transport-security", b"max-age=31536000"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, wrapped)


class UIKit:
    def __init__(self, config: UIConfig) -> None:
        self.config = config
        # httpx logs every request URL at INFO; UI->API paths carry record ids, so keep them out of the logs.
        logging.getLogger("httpx").setLevel(logging.WARNING)
        self.sessions = SessionStore()
        self.login_limiter = RateLimiter(LOGIN_ATTEMPTS_PER_MINUTE)
        self.env = Environment(
            loader=FileSystemLoader(str(config.template_dir)),
            autoescape=select_autoescape(enabled_extensions=("html",), default=True),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.env.filters["unescape"] = unescape
        self.routes: list[Route] = []

    # -- rendering -------------------------------------------------------------------------------------------
    def render(
        self, request: Request, template: str, title: str, session: Session | None, status: int = 200, **values: Any
    ) -> HTMLResponse:
        flash: list[tuple[str, str]] = []
        nav: list[tuple[str, str, bool]] = []
        if session is not None:
            flash, session.flash = list(session.flash), []
            nav = [(n.href, n.label, request.url.path == n.href) for n in self.config.nav if n.visible(session.user)]
        body = self.env.get_template(template).render(
            title=title,
            app_title=self.config.title,
            banner=self.config.banner,
            user=session.user if session else None,
            csrf=session.csrf if session else "",
            nav=nav,
            flash=flash,
            login=self.config.login,
            **values,
        )
        return HTMLResponse(body, status_code=status)

    def error(self, request: Request, status: int, message: str, session: Session | None) -> HTMLResponse:
        titles = {
            400: "Request not accepted",
            403: "Not permitted",
            404: "Not found",
            405: "Method not allowed",
            409: "Conflict",
            413: "Too large",
            415: "Unsupported form",
            429: "Too many attempts",
            500: "Something went wrong",
            503: "Service unavailable",
        }
        return self.render(request, "error.html", titles.get(status, "Error"), session, status, message=message)

    # -- request plumbing ------------------------------------------------------------------------------------
    def _host_ok(self, request: Request) -> bool:
        host = (request.headers.get("host") or "").strip().lower()
        name = host[1:].split("]", 1)[0] if host.startswith("[") else host.rsplit(":", 1)[0]
        return bool(host) and ("*" in self.config.allowed_hosts or name in self.config.allowed_hosts)

    @staticmethod
    def _same_origin(request: Request) -> bool:
        fetch_site = request.headers.get("sec-fetch-site")
        if fetch_site and fetch_site not in ("same-origin", "none"):
            return False
        origin = request.headers.get("origin")
        if origin == "null":
            return fetch_site == "same-origin"
        if origin:
            return urlparse(origin).netloc == (request.headers.get("host") or "")
        return True

    @staticmethod
    async def _form(request: Request) -> dict[str, str]:
        declared = request.headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_FORM_BYTES):
            raise UIError(413, "The submitted form is too large.")
        ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        if ctype != "application/x-www-form-urlencoded":
            raise UIError(415, "Forms must be submitted as application/x-www-form-urlencoded.")
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_FORM_BYTES:
                raise UIError(413, "The submitted form is too large.")
        try:
            parsed = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=200)
        except (UnicodeDecodeError, ValueError) as exc:
            raise UIError(400, "Invalid form encoding.") from exc
        return {k: v[-1] for k, v in parsed.items()}

    def _client(self, request: Request, credentials: Mapping[str, str]) -> ApiClient:
        ip = request.client.host if request.client else "127.0.0.1"
        return ApiClient(self.config.api_app, request.headers.get("host") or "127.0.0.1", ip, credentials)

    def _cookie(self, value: str, max_age: int | None = None) -> str:
        cookie = f"{SESSION_COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict"
        if self.config.secure_cookies:
            cookie += "; Secure"
        if max_age is not None:
            cookie += f"; Max-Age={max_age}"
        return cookie

    # -- routes ----------------------------------------------------------------------------------------------
    def page(self, path: str, handler: Handler, methods: tuple[str, ...] = ("GET",), name: str = "") -> None:
        route_name = name or path

        async def endpoint(request: Request) -> Response:
            session: Session | None = None
            status = 500
            try:
                if not self._host_ok(request):
                    status = 400
                    return Response("Invalid Host header", status_code=400, media_type="text/plain")
                session = self.sessions.get(request.cookies.get(SESSION_COOKIE))
                if session is None:
                    status = 303
                    return redirect("/login")
                form: dict[str, str] = {}
                if request.method == "POST":
                    if not self._same_origin(request):
                        raise UIError(403, "Cross-site form submissions are refused.")
                    form = await self._form(request)
                    if not hmac.compare_digest(form.get("csrf", ""), session.csrf):
                        raise UIError(403, "Your form expired or was not sent from this site. Reload and try again.")
                ctx = Ctx(request, session, form, self._client(request, session.credentials), self)
                response = await handler(ctx)
                status = response.status_code
                return response
            except UIError as exc:
                status = exc.status
                return self.error(request, exc.status, exc.message, session)
            except ApiError as exc:
                if exc.status == 401 and session is not None:
                    self.sessions.delete(session.sid)
                    status = 303
                    return redirect("/login")
                status = {422: 400}.get(exc.status, exc.status)
                message = {
                    403: "Your role does not allow this page or action.",
                    404: "That record does not exist or is not visible to you.",
                }.get(exc.status, exc.detail if exc.status in (400, 409, 422, 429) else "Request failed.")
                if exc.status == 403 and exc.detail.startswith("Separation of duties"):
                    message = exc.detail
                return self.error(request, status, message, session)
            except Exception as exc:  # generic page; only the exception type reaches the server log
                logging.getLogger("webui.error").error("unhandled %s on %s", type(exc).__name__, route_name)
                return self.error(request, 500, "The request could not be completed.", session)
            finally:
                log.info("%s %s %s", request.method, route_name, status)

        self.routes.append(Route(path, endpoint, methods=list(methods), name=route_name))

    async def _login(self, request: Request) -> Response:
        if not self._host_ok(request):
            return Response("Invalid Host header", status_code=400, media_type="text/plain")
        session = self.sessions.get(request.cookies.get(SESSION_COOKIE))
        if request.method == "GET":
            if session is not None:
                return redirect("/")
            return self.render(request, "login.html", "Sign in", None, error="")
        try:
            if not self._same_origin(request):
                raise UIError(403, "Cross-site form submissions are refused.")
            ip = request.client.host if request.client else "unknown"
            if not self.login_limiter.allow(ip):
                return self.render(
                    request, "login.html", "Sign in", None, 429, error="Too many attempts. Wait a minute."
                )
            form = await self._form(request)
        except UIError as exc:
            return self.error(request, exc.status, exc.message, None)
        credentials = self._credentials(form)
        user = await self._whoami(request, credentials) if credentials else None
        if user is None:
            log.info("POST login 401")
            return self.render(request, "login.html", "Sign in", None, 401, error="Sign-in failed. Check the token.")
        if session is not None:
            self.sessions.delete(session.sid)
        fresh = self.sessions.create(user, credentials)
        log.info("POST login 303")
        return RedirectResponse("/", status_code=303, headers={"set-cookie": self._cookie(fresh.sid)})

    def _credentials(self, form: Mapping[str, str]) -> dict[str, str]:
        token = (form.get("token") or "").strip()
        if token and len(token) <= 8192:
            return {"authorization": f"Bearer {token}"}
        if self.config.login.dev_enabled and form.get("mode") == "dev":
            return self.config.login.dev_headers(form)
        return {}

    async def _whoami(self, request: Request, credentials: Mapping[str, str]) -> UIUser | None:
        try:
            return await self.config.whoami(self._client(request, credentials))
        except ApiError:
            return None

    async def _logout(self, request: Request) -> Response:
        session = self.sessions.get(request.cookies.get(SESSION_COOKIE))
        if session is None:
            return redirect("/login")
        try:
            if not self._same_origin(request):
                raise UIError(403, "Cross-site form submissions are refused.")
            form = await self._form(request)
            if not hmac.compare_digest(form.get("csrf", ""), session.csrf):
                raise UIError(403, "Your form expired. Reload and try again.")
        except UIError as exc:
            return self.error(request, exc.status, exc.message, session)
        self.sessions.delete(session.sid)
        return RedirectResponse("/login", status_code=303, headers={"set-cookie": self._cookie("", 0)})

    async def _css(self, _request: Request) -> Response:
        return Response(self.config.static_css.read_text(encoding="utf-8"), media_type="text/css; charset=utf-8")

    def build(self) -> Starlette:
        routes = [
            Route("/login", self._login, methods=["GET", "POST"]),
            Route("/logout", self._logout, methods=["POST"]),
            Route("/static/ui.css", self._css, methods=["GET"]),
            *self.routes,
        ]
        app = Starlette(routes=routes)
        app.add_middleware(SecurityHeaders, hsts=self.config.secure_cookies)
        return app

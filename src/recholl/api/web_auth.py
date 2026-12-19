"""Web access needs a token the bot issued (`/web`). Only the token's sha256 is stored. The
token comes as `Authorization: Bearer` or in the `recholl_token` cookie that `/api/session`
sets; a page and every `/api` route answer 401 without a valid one.

A cookie is sent by the browser on its own, so an unsafe request that carries one and an
`Origin` from another site is refused (403): another page can't answer the owner's quiz."""

import hashlib
import secrets
import threading
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from recholl.api.schemas import SessionIn
from recholl.store.protocol import Store, WebTokenRow
from recholl.store.sqlite import SqliteStore

_bearer = HTTPBearer(auto_error=False)
COOKIE = "recholl_token"
LIFETIME = timedelta(days=30)
UNSAFE = frozenset({"POST", "PATCH", "PUT", "DELETE"})
_DEFAULT_PORT = {"http": 80, "https": 443}
_opening = threading.Lock()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue(store: Store, now: datetime) -> str:
    """A new token, valid for 30 days. Only its hash is stored; earlier tokens stay valid."""
    token = secrets.token_urlsafe(32)
    created = now.astimezone(UTC)
    row = WebTokenRow(token_hash(token), created.isoformat(), (created + LIFETIME).isoformat())
    store.save_web_token(row)
    return token


def revoke_all(store: Store) -> int:
    """Turn off every token at once; returns how many were still on."""
    return store.revoke_web_tokens()


def get_store(request: Request) -> Store:
    """The app's store, opened on first use (`/health` needs no database)."""
    state = request.app.state
    with _opening:
        if state.store is None:
            state.store = SqliteStore.open_default()
    return state.store


def now(request: Request) -> datetime:
    return request.app.state.clock()


def _row(request: Request, token: str | None) -> WebTokenRow | None:
    """The token's row while it is valid, else None."""
    if not token:
        return None
    row = get_store(request).web_token(token_hash(token))
    if row is None or row.revoked or datetime.fromisoformat(row.expires_at) <= now(request):
        return None
    return row


def valid(request: Request, token: str | None) -> bool:
    return _row(request, token) is not None


def _bearer_token(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def presented(request: Request) -> str | None:
    """The token the request carries: a Bearer header first, else the cookie."""
    return _bearer_token(request) or request.cookies.get(COOKIE)


def _host_port(netloc: str, scheme: str) -> tuple[str | None, int | None]:
    """`host[:port]` with the scheme's port filled in; (None, None) if it can't be read."""
    try:
        parts = urlsplit(f"//{netloc}")
        return parts.hostname, parts.port or _DEFAULT_PORT.get(scheme)
    except ValueError:
        return None, None


def same_origin(request: Request) -> bool:
    """True without an `Origin` header (not a browser's cross-site request), or when the
    Origin is this server: the request's Host, or the configured WEB_BASE_URL (a reverse
    proxy may rewrite Host)."""
    origin = request.headers.get("origin")
    if origin is None:
        return True
    parts = urlsplit(origin)
    if parts.scheme not in _DEFAULT_PORT or not parts.netloc:
        return False  # "null" and the like: a sandboxed or opaque origin
    seen = _host_port(parts.netloc, parts.scheme)
    if seen[0] is None:
        return False
    allowed = [_host_port(request.headers.get("host", ""), parts.scheme)]
    base = urlsplit(request.app.state.web_base_url or "")
    if base.netloc:
        allowed.append(_host_port(base.netloc, base.scheme))
    return seen in allowed


def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    del credentials  # declared so the scheme is HTTP Bearer; `presented` reads it
    if not valid(request, presented(request)):
        raise HTTPException(401, "a valid token is required", {"WWW-Authenticate": "Bearer"})
    by_cookie = _bearer_token(request) is None
    if by_cookie and request.method in UNSAFE and not same_origin(request):
        raise HTTPException(403, "cross-site request refused")


def _no_cross_site(request: Request) -> None:
    if not same_origin(request):
        raise HTTPException(403, "cross-site request refused")


# No token needed here: this is how the page gets its cookie from the `/login#<token>` link.
session_router = APIRouter(prefix="/api", dependencies=[Depends(_no_cross_site)])
_NO_STORE = {"Cache-Control": "no-store"}


def _secure(request: Request) -> bool:
    return (request.app.state.web_base_url or "").startswith("https://")


@session_router.post("/session", status_code=204)
def open_session(body: SessionIn, request: Request) -> Response:
    row = _row(request, body.token)
    if row is None:
        raise HTTPException(401, "a valid token is required")
    left = datetime.fromisoformat(row.expires_at) - now(request)
    response = Response(status_code=204, headers=_NO_STORE)
    response.set_cookie(
        COOKIE,
        body.token,
        max_age=int(left.total_seconds()),
        path="/",
        secure=_secure(request),
        httponly=True,
        samesite="strict",
    )
    return response


@session_router.delete("/session", status_code=204)
def close_session(request: Request) -> Response:
    response = Response(status_code=204, headers=_NO_STORE)
    response.delete_cookie(
        COOKIE, path="/", secure=_secure(request), httponly=True, samesite="strict"
    )
    return response

"""Web access needs a token the bot issued (`/web`). Only the token's sha256 is stored. The
token comes as `Authorization: Bearer` or in the `recholl_token` cookie that `/api/session`
sets; a page and every `/api` route answer 401 without a valid one."""

import hashlib
import threading
from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from recholl.store.protocol import Store
from recholl.store.sqlite import SqliteStore

_bearer = HTTPBearer(auto_error=False)
COOKIE = "recholl_token"
_opening = threading.Lock()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def get_store(request: Request) -> Store:
    """The app's store, opened on first use (`/health` needs no database)."""
    state = request.app.state
    with _opening:
        if state.store is None:
            state.store = SqliteStore.open_default()
    return state.store


def now(request: Request) -> datetime:
    return request.app.state.clock()


def valid(request: Request, token: str | None) -> bool:
    if not token:
        return False
    row = get_store(request).web_token(token_hash(token))
    return not (
        row is None or row.revoked or datetime.fromisoformat(row.expires_at) <= now(request)
    )


def presented(request: Request) -> str | None:
    """The token the request carries: a Bearer header first, else the cookie."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value.strip():
        return value.strip()
    return request.cookies.get(COOKIE)


def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    del credentials  # declared so the scheme is HTTP Bearer; `presented` reads it
    if not valid(request, presented(request)):
        raise HTTPException(401, "a valid token is required", {"WWW-Authenticate": "Bearer"})

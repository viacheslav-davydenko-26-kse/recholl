"""Web access needs a token the bot issued (M6 `/web`). Until then no token exists, so every
`/api` route answers 401. Only the token's sha256 is stored."""

import hashlib
import threading
from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from recholl.store.protocol import Store
from recholl.store.sqlite import SqliteStore

_bearer = HTTPBearer(auto_error=False)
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


def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    denied = HTTPException(401, "a valid token is required", {"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise denied
    row = get_store(request).web_token(token_hash(credentials.credentials))
    if row is None or row.revoked or datetime.fromisoformat(row.expires_at) <= now(request):
        raise denied

"""FastAPI application: `/health`, the `/api` routes and the web pages."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from recholl import __version__
from recholl.ai.adapter import Adapter
from recholl.api.agent import router as agent_router
from recholl.api.routes import router
from recholl.api.web_auth import presented, session_router, valid
from recholl.store.protocol import Store

WEB = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 1_000_000  # bytes; the largest real one, an agent's grades, is far smaller
PAGES = ("today", "history")  # need a token; `/login` doesn't
# No framing: a meta CSP can't say `frame-ancestors`. A Mini App (Telegram Web shows it in a
# frame) will need this relaxed for Telegram's origin.
NO_STORE = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
DENIED = """<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Recholl</title></head>
<body><p>This link has expired or was revoked. Send /web to the bot for a new one.</p>
<p>Посилання застаріло або відкликане. Надішліть боту /web, щоб отримати нове.</p></body></html>
"""


class BodyLimit:
    """413 for a body over MAX_BODY. Bodies are read before the token is checked, so without
    this anyone who reaches the page could fill the memory."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "request body too large")
            return message

        await self.app(scope, limited if scope["type"] == "http" else receive, send)


def create_app(
    store: Store | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    adapter: Adapter | None = None,
    web_base_url: str | None = None,
) -> FastAPI:
    """`adapter` grades open answers after a web submit; None without an AI key.
    `web_base_url` (WEB_BASE_URL) marks the cookie Secure when it is https, and is an allowed
    Origin besides the request's own Host."""
    # No /docs or /openapi.json: nothing but /health, /login, static files and /api/session
    # (which takes a token) answers without a token, and those hold no data.
    app = FastAPI(
        title="Recholl", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(BodyLimit)
    app.state.store = store
    app.state.clock = clock
    app.state.adapter = adapter
    app.state.web_base_url = web_base_url

    @app.exception_handler(RequestValidationError)
    def refuse(_: Request, exc: RequestValidationError) -> JSONResponse:
        """422 without the refused values: NaN can't be put in the reply, and they are private."""
        found = [{k: e[k] for k in ("loc", "msg", "type")} for e in exc.errors()]
        return JSONResponse({"detail": found}, 422)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse("/today")

    @app.get("/login")
    def login() -> FileResponse:
        return FileResponse(WEB / "pages" / "login.html", headers=NO_STORE)

    def page(name: str) -> Callable[[Request], Response]:
        def show(request: Request) -> Response:
            if not valid(request, presented(request)):
                return HTMLResponse(DENIED, 401, headers=NO_STORE)
            return FileResponse(WEB / "pages" / f"{name}.html", headers=NO_STORE)

        return show

    for name in PAGES:
        app.add_api_route(f"/{name}", page(name), methods=["GET"], include_in_schema=False)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    app.include_router(session_router)
    app.include_router(router)
    app.include_router(agent_router)
    return app


app = create_app()

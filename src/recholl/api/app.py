"""FastAPI application."""

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI

from recholl import __version__
from recholl.api.routes import router
from recholl.store.protocol import Store


def create_app(
    store: Store | None = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> FastAPI:
    # No /docs or /openapi.json: nothing but /health answers without a token.
    app = FastAPI(
        title="Recholl", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.store = store
    app.state.clock = clock

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router)
    return app


app = create_app()

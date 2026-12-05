"""FastAPI application."""

from fastapi import FastAPI

from recholl import __version__

app = FastAPI(title="Recholl", version=__version__)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

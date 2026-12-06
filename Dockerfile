# syntax=docker/dockerfile:1

# --- build: resolve the locked runtime dependencies into /app/.venv ---
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md LICENSE ./
COPY src ./src
# The wheel ships the agent skill as recholl/_skill (pyproject force-include).
COPY skill ./skill
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- runtime: slim Python, only the venv, non-root ---
FROM python:3.12-slim-bookworm AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
# git + ssh for `recholl sync` (read-only deploy key; design §4 "git CLI").
RUN apt-get update \
    && apt-get install -y --no-install-recommends git openssh-client \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 recholl \
    && useradd --system --uid 10001 --gid recholl --no-create-home recholl \
    && mkdir /data && chown recholl:recholl /data
# The database and the notes checkout (/data/notes) live here; compose mounts a volume.
ENV DATA_DIR=/data
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
USER recholl
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "recholl.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

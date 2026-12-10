# One image for every backend process: API, search service, relay, and the three workers.
# compose.yaml (profile "app") picks the process with `command:`.
FROM python:3.12-slim AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EMARKET_LOG_FORMAT=json \
    EMARKET_MODEL_CACHE=/models/minilm \
    EMARKET_CLIP_CACHE=/models/clip

WORKDIR /app
# Dependencies first so code edits reuse the cached layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY backend ./backend
COPY scripts ./scripts
COPY database ./database

RUN useradd --system --uid 10001 --home-dir /app emarket \
    && mkdir -p /models && chown emarket /models
USER emarket

EXPOSE 8000 8001
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["/opt/venv/bin/python", "-c", "import os, urllib.request; urllib.request.urlopen(os.environ.get('HEALTHCHECK_URL', 'http://127.0.0.1:8000/api/v1/health'), timeout=2)"]
# Behind the web container (nginx), the only client that can reach this port.
CMD ["/opt/venv/bin/uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--no-access-log", "--proxy-headers", "--forwarded-allow-ips", "*"]

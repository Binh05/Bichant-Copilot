FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 10001 giovang \
    && useradd --system --uid 10001 --gid giovang --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin giovang \
    && install -d -o giovang -g giovang -m 0700 /data/storage /data/giovang

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app/backend

RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=backend/pyproject.toml,target=/app/backend/pyproject.toml \
    --mount=type=bind,source=backend/uv.lock,target=/app/backend/uv.lock \
    --mount=type=bind,source=agent/pyproject.toml,target=/app/agent/pyproject.toml \
    uv sync --frozen --no-dev --no-install-package giovang-agent

COPY agent/ /app/agent/
COPY backend/ /app/backend/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

ENV PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PDF_FONT_PATH=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf \
    STORAGE_LOCAL_ROOT=/data/storage \
    GIOVANG_USAGE_LOG=/data/giovang/usage.jsonl \
    VISION_PROVIDER=giovang \
    VISION_TIMEOUT_SECONDS=120

USER 10001:10001

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=4)"]

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

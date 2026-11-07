FROM ghcr.io/astral-sh/uv:0.12.19 AS uv

FROM python:3.12-slim-trixie
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
        fonts-noto-core \
        tesseract-ocr \
        tesseract-ocr-eng \
        tesseract-ocr-hin \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONPATH=/app/backend
WORKDIR /app
COPY --from=uv /uv /uvx /bin/
# Docker's network resolves IPv6 addresses it cannot reach; try IPv4 first so downloads
# do not fail at random with "client error (Connect)".
RUN echo 'precedence ::ffff:0:0/96  100' >> /etc/gai.conf
# Dependencies before the code: a code-only change reuses this layer and downloads nothing.
COPY backend/pyproject.toml backend/uv.lock /app/backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --project /app/backend --locked --no-dev --no-install-project
COPY backend/alembic.ini /app/backend/alembic.ini
COPY backend/migrations /app/backend/migrations
COPY backend/reconbench_core /app/backend/reconbench_core
COPY backend/reconbench_app /app/backend/reconbench_app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --project /app/backend --locked --no-dev
EXPOSE 8000
CMD ["/app/backend/.venv/bin/uvicorn", "reconbench_app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

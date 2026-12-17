# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder

ARG UV_DEFAULT_INDEX=""
ARG UV_HTTP_TIMEOUT="180"
ARG PIP_INDEX_URL=""
ARG PIP_TRUSTED_HOST=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_HTTP_TIMEOUT=${UV_HTTP_TIMEOUT}

RUN INDEX_URL="${PIP_INDEX_URL:-${UV_DEFAULT_INDEX}}" \
    && if [ -n "${INDEX_URL}" ]; then \
         TRUSTED_ARGS=""; \
         if [ -n "${PIP_TRUSTED_HOST}" ]; then TRUSTED_ARGS="--trusted-host ${PIP_TRUSTED_HOST}"; fi; \
         pip install --no-cache-dir --default-timeout="${UV_HTTP_TIMEOUT}" \
           -i "${INDEX_URL}" ${TRUSTED_ARGS} uv; \
       else \
         pip install --no-cache-dir --default-timeout="${UV_HTTP_TIMEOUT}" uv; \
       fi

WORKDIR /app
COPY pyproject.toml uv.lock ./
# `uv sync --frozen` fetches directly from hardcoded files.pythonhosted.org URLs in uv.lock,
# ignoring UV_DEFAULT_INDEX. When UV_DEFAULT_INDEX is set (e.g. domestic PyPI mirror), export the
# frozen dependency set with SHA-256 hashes and install via `uv pip install --require-hashes`
# so wheels are downloaded from the configured mirror while preserving strict lockfile integrity.
RUN if [ -n "${UV_DEFAULT_INDEX}" ]; then \
      export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX}" \
      && uv export -q --frozen --no-dev --no-emit-project --no-annotate --output-file /tmp/requirements.txt \
      && uv venv /opt/venv \
      && uv pip install --python /opt/venv/bin/python --no-deps --require-hashes \
           --default-index "${UV_DEFAULT_INDEX}" -r /tmp/requirements.txt \
      && rm -f /tmp/requirements.txt; \
    else \
      uv sync --frozen --no-dev --no-install-project; \
    fi


FROM python:3.12-slim AS runtime

ARG APT_MIRROR=""

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Install CA certificates (required for Neon Postgres TLS & cloud APIs) and WeasyPrint + Noto CJK runtime libs
RUN if [ -n "${APT_MIRROR}" ]; then \
      if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i "s|deb.debian.org|${APT_MIRROR}|g; s|security.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources; \
      fi; \
      if [ -f /etc/apt/sources.list ]; then \
        sed -i "s|deb.debian.org|${APT_MIRROR}|g; s|security.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list; \
      fi; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    fonts-noto-cjk \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libffi8 \
    shared-mime-info \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 1001 app \
    && useradd --system --uid 1001 --gid app --home-dir /app --shell /usr/sbin/nologin app

WORKDIR /app
COPY --from=builder --chown=app:app /opt/venv /opt/venv
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app app ./app
COPY --chown=app:app scripts ./scripts

USER app


FROM runtime AS api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]


FROM runtime AS worker
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import asyncio, sys; from app.core.redis_client import check_redis_connection; ok, _ = asyncio.run(check_redis_connection()); sys.exit(0 if ok else 1)"]
CMD ["arq", "app.worker.WorkerSettings"]

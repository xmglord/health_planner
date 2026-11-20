# Python 3.13.18 on Debian trixie, pinned by digest; published 2026-11-08 (seven-day rule, ADR 0006).
FROM python:3.13.18-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app
RUN useradd --create-home --uid 10001 app

COPY requirements.txt ./
RUN pip install --require-hashes --no-deps -r requirements.txt

# --- Litestream 0.5.18 (published 2026-11-03), checked against the release's checksums.txt ----
FROM base AS litestream
ARG LITESTREAM_VERSION=0.5.18
ARG LITESTREAM_SHA256=d3687b9fd0f2e9426bbd3da828429ff3f1dfc5c9b74d54fdf028e4ee510e7dea
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/benbjohnson/litestream/releases/download/v${LITESTREAM_VERSION}/litestream-${LITESTREAM_VERSION}-linux-x86_64.tar.gz', '/tmp/litestream.tar.gz')" \
 && echo "${LITESTREAM_SHA256}  /tmp/litestream.tar.gz" | sha256sum -c - \
 && tar -xzf /tmp/litestream.tar.gz -C /usr/local/bin litestream

# --- development: tools and tests, run with the repository mounted at /app -------------------
FROM base AS dev
COPY requirements-dev.txt ./
RUN pip install --require-hashes --no-deps -r requirements-dev.txt
ENV MYPY_CACHE_DIR=/tmp/mypy_cache RUFF_CACHE_DIR=/tmp/ruff_cache
# CI runs the checks on this copy; locally, compose mounts the repository over it.
COPY . .
USER app

# --- runtime ---------------------------------------------------------------------------------
FROM base AS runtime
COPY --from=litestream /usr/local/bin/litestream /usr/local/bin/litestream
COPY alembic.ini ./
COPY migrations ./migrations
COPY deploy ./deploy
COPY src ./src
RUN mkdir -p /data && chown app:app /data
EXPOSE 8000
USER app
ENTRYPOINT ["/app/deploy/start.sh"]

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
COPY alembic.ini ./
COPY migrations ./migrations
COPY src ./src
EXPOSE 8000
USER app
CMD ["python", "-m", "health_planner"]

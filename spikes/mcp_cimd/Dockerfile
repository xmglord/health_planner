# Same pinned image as spikes/mcp_oauth. Reported: uv 0.9.30, Python 3.13.
FROM ghcr.io/astral-sh/uv@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY server.py test_flow.py ./
ENV PATH="/app/.venv/bin:$PATH"

CMD ["python", "server.py"]

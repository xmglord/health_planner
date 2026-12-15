# Spike 5 (see README.md): the repository's pinned Python base plus the community Garmin client.
FROM python:3.13.18-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
# 0.3.22 was published 2026-12-06 (ADR 0006: exact versions, at least 7 days old).
RUN pip install --no-cache-dir "garminconnect[workout]==0.3.22"
WORKDIR /app
COPY spike.py .
# The machine idles; each run is `fly ssh console -C "python /app/spike.py"`.
CMD ["sleep", "infinity"]

#!/bin/sh
# Container entry point. The server runs under Litestream, which restores the database when the
# volume is empty (a new host: rule 3) and replicates every change (ADR 0003, R5.13).
set -eu

if [ "${REPLICATION:-on}" = "off" ]; then
  # Only for local runs and tests; production never sets it.
  exec python -m health_planner "$@"
fi

: "${DATABASE_PATH:?DATABASE_PATH is required}"
: "${LITESTREAM_REPLICA_URL:?LITESTREAM_REPLICA_URL is required, or REPLICATION=off}"
exec litestream replicate -config /app/deploy/litestream.yml -restore-if-db-not-exists \
  -exec "python -m health_planner $*"

#!/bin/sh
# CI host-move test (requirements R5.14, R5.15): the path of the restore runbook, on a file replica.
#
# Host A starts empty through the real entry point, gets synthetic data and is stopped with SIGINT
# right after the write, as Fly stops a machine. Host B starts on an empty volume, restores from
# the replica at startup, writes one more row and is stopped the same way. A final restore must
# hold both writes. Measured on 2026-11-20 (five runs): Litestream uploads pending writes on
# SIGINT; only an -exec child that exits at once leaves them behind (scripts/restore_test.sh).
#
# Known limit (Litestream 0.5.18, read in its source on 2026-11-28): if its first initialization
# meets the migrations' write lock (SQLITE_BUSY), it retries about two seconds later, and a stop
# before that retry uploads nothing (DB.Close syncs only an initialized database). Host A therefore
# waits for its first upload before the write, so the test measures the stop, not that window.
set -eu
IMAGE="${1:-hp-runtime}"
WORK="$(mktemp -d)"
A="" B=""
cleanup() {
  docker rm -f $A $B >/dev/null 2>&1 || true
  docker run --rm -v "$WORK:/w" --user 0 --entrypoint sh "$IMAGE" -c "rm -rf /w/*"
  rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$WORK/a" "$WORK/b" "$WORK/replica" "$WORK/out"
chmod 777 "$WORK/a" "$WORK/b" "$WORK/replica" "$WORK/out"

host() {  # $1: data directory; starts the runtime image as production does
  docker run -d \
    -e DATABASE_PATH=/data/hp.db -e DATABASE_URL=sqlite:////data/hp.db \
    -e LITESTREAM_REPLICA_URL=file:///replica \
    -e PUBLIC_URL=http://localhost:8000 -e OWNER_EMAIL=owner@example.test \
    -e GOOGLE_CLIENT_ID=unused -e GOOGLE_CLIENT_SECRET=unused \
    -v "$1:/data" -v "$WORK/replica:/replica" -v "$WORK/out:/out" \
    -v "$PWD/test_vectors:/vectors:ro" -v "$PWD/tests/restore:/restore:ro" \
    "$IMAGE"
}
ready() {
  for _ in $(seq 1 60); do
    docker exec "$1" python -c \
      "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" \
      2>/dev/null && return 0
    sleep 0.5
  done
  echo "host did not become ready" >&2
  docker logs "$1" >&2
  return 1
}
stop() {  # SIGINT, as Fly sends it; the entry point must exit cleanly
  docker kill -s INT "$1" >/dev/null
  code=$(docker wait "$1")
  [ "$code" = 0 ] || { echo "host exited with $code" >&2; docker logs "$1" >&2; exit 1; }
}
diagnose() {  # $1: message; both hosts' logs and the replica's files, to tell a lost upload apart
  echo "$1" >&2
  for c in $A $B; do echo "--- logs of $c" >&2; docker logs "$c" >&2 2>&1 || true; done
  echo "--- replica" >&2
  ls -lR "$WORK/replica" >&2 || true
  exit 1
}
replicated() {  # $1: container; waits until Litestream has uploaded its first snapshot
  for _ in $(seq 1 60); do
    [ -n "$(find "$WORK/replica" -name '*.ltx' 2>/dev/null)" ] && return 0
    sleep 0.5
  done
  diagnose "host $1 never replicated"
}
sql() {  # $1: container, $2: one SQL statement or query on the live database
  docker exec "$1" python -c "import sqlite3, sys
c = sqlite3.connect('/data/hp.db'); r = c.execute(sys.argv[1]).fetchone(); c.commit()
print(r[0] if r else '')" "$2"
}

A=$(host "$WORK/a")
ready "$A"
replicated "$A"
docker exec "$A" python /restore/seed.py
stop "$A"

B=$(host "$WORK/b")
ready "$B"
products=$(sql "$B" "SELECT count(*) FROM product")
[ "$products" -gt 0 ] || diagnose "host B did not restore at startup"
sql "$B" "INSERT INTO day (date, planned_type) VALUES ('2026-11-17', 'rest')" >/dev/null
stop "$B"

docker run --rm -e DATABASE_PATH=/data/hp.db -e LITESTREAM_REPLICA_URL=file:///replica \
  -v "$WORK/replica:/replica:ro" -v "$WORK/out:/out" --entrypoint sh "$IMAGE" -c "
  litestream restore -config /app/deploy/litestream.yml -o /out/final.db \
    -integrity-check full /data/hp.db >/dev/null 2>&1
  python -c \"
import sqlite3, sys
c = sqlite3.connect('/out/final.db')
products, days = (c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('product', 'day'))
ok = products == $products and days == 2
print(f'host move {\\\"ok\\\" if ok else \\\"FAILED\\\"}: {products} products, {days} days')
sys.exit(0 if ok else 1)
\"" || diagnose "the final restore lacks a write"

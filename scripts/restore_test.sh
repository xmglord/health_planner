#!/bin/sh
# CI restore test (ADR 0003, requirements R5.15): write synthetic data under Litestream to a file
# replica, restore it in a fresh container, compare. Never touches production credentials.
set -eu
IMAGE="${1:-hp-runtime}"
WORK="$(mktemp -d)"
# Files written in the containers belong to their user; remove them from a container too.
trap 'docker run --rm -v "$WORK:/w" --user 0 --entrypoint sh "$IMAGE" -c "rm -rf /w/*"; rm -rf "$WORK"' EXIT
mkdir -p "$WORK/data" "$WORK/replica" "$WORK/out"
chmod 777 "$WORK/data" "$WORK/replica" "$WORK/out"

# Litestream does not upload pending writes when the -exec process exits at once (measured
# 2026-11-20: an immediate exit left the replica empty); three sync intervals of 1 s let it upload.
docker run --rm \
  -e DATABASE_PATH=/data/hp.db -e DATABASE_URL=sqlite:////data/hp.db \
  -e LITESTREAM_REPLICA_URL=file:///replica \
  -v "$WORK/data:/data" -v "$WORK/replica:/replica" -v "$WORK/out:/out" \
  -v "$PWD/test_vectors:/vectors:ro" -v "$PWD/tests/restore:/restore:ro" \
  --entrypoint litestream "$IMAGE" \
  replicate -config /app/deploy/litestream.yml -exec "sh -c 'python /restore/seed.py && sleep 3'"

docker run --rm \
  -e DATABASE_PATH=/data/hp.db -e LITESTREAM_REPLICA_URL=file:///replica \
  -v "$WORK/replica:/replica:ro" -v "$WORK/out:/out" -v "$PWD/tests/restore:/restore:ro" \
  --entrypoint sh "$IMAGE" -c \
  "litestream restore -config /app/deploy/litestream.yml -o /out/restored.db -integrity-check full /data/hp.db \
   && python /restore/check.py"

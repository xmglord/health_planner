#!/bin/sh
# The app's own session, network and database code against the real server, over HTTP.
#
#     sh scripts/phone_e2e.sh
#
# Uses the development images and a private Docker network, removed at the end. Synthetic data.
set -eu
cd "$(dirname "$0")/.."
name="hp-e2e-$$"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true; docker network rm "$name" >/dev/null 2>&1 || true' EXIT
docker network create "$name" >/dev/null
docker run -d --name "$name" --network "$name" --network-alias server --tmpfs /tmp \
  -v "$PWD:/app:ro" -e DATABASE_URL=sqlite:////tmp/e2e.db -e PUBLIC_URL=https://health.example.test \
  "${HP_DEV_IMAGE:-health-planner-dev}" python -m tests.phone_server >/dev/null
for _ in $(seq 60); do
  docker exec "$name" python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')" 2>/dev/null && break
  sleep 0.5
done
docker run --rm --network "$name" -u "$(id -u):$(id -g)" -v "$PWD:/app" -v "${HP_GRADLE_HOME:-health-planner_gradle_home}:/gradle" \
  -e E2E_SERVER=server "${HP_ANDROID_IMAGE:-health-planner-android}" \
  ./gradlew --no-daemon :app:testDebugUnitTest --tests '*EndToEndTest*' || {
    docker logs "$name" 2>&1 | tail -20
    exit 1
  }

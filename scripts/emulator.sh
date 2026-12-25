#!/bin/sh
# The app on an emulated phone, signed in to a test server with invented data.
#
#     sh scripts/emulator.sh start     # build the app, boot the phone, install and open it
#     sh scripts/emulator.sh reset     # the same day from the beginning: new server data, clean app
#     sh scripts/emulator.sh install   # build and install again, keeping the data
#     sh scripts/emulator.sh stop
#     docker exec hp-emulator phone    # how to use it: see, tap, type, swipe, shot
#
# Needs /dev/kvm. Nothing here reaches production, Google or a model.
set -eu
cd "$(dirname "$0")/.."
app=com.xmglord.healthplanner

on_phone() { docker exec hp-emulator adb shell "$@"; }

server() {
  docker rm -f hp-emulator-server >/dev/null 2>&1 || true
  # Shares the emulator's network; `adb reverse` takes the phone's own port 8000 to it.
  docker run -d --name hp-emulator-server --network container:hp-emulator --tmpfs /tmp -v "$PWD:/app:ro" \
    -e CLOCK_RUNS=1 -e DATABASE_URL=sqlite:////tmp/e2e.db -e PUBLIC_URL=https://health.example.test \
    "${HP_DEV_IMAGE:-health-planner-dev}" python -m tests.phone_server >/dev/null
  for _ in $(seq 60); do
    docker exec hp-emulator-server python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')" \
      2>/dev/null && return
    sleep 0.5
  done
  docker logs hp-emulator-server | tail -20
  exit 1
}

build() {
  docker compose run --rm -T android ./gradlew --no-daemon -q -Ptrial -PserverHost=health.example.test :app:assembleTrial
}

put() {
  docker exec hp-emulator adb reverse tcp:8000 tcp:8000 >/dev/null
  docker cp -q android/app/build/outputs/apk/trial/app-trial.apk hp-emulator:/phone/app.apk
  docker exec hp-emulator adb install -r /phone/app.apk
}

today() {  # the day of tests/phone_world.py, at its hour
  on_phone "cmd alarm set-timezone America/Mexico_City; settings put global auto_time 0; su 0 date -u 031320152030.00" >/dev/null
}

case "${1:-}" in
  start)
    # Built once: about 12 GB, twenty minutes. To renew it: docker rmi hp-emulator
    docker image inspect hp-emulator >/dev/null 2>&1 || {
      docker compose build -q android
      docker build -q -t hp-emulator android/emulator >/dev/null
    }
    build  # before the phone starts: together they are slower than one after the other
    docker rm -f hp-emulator >/dev/null 2>&1 || true
    docker run -d --name hp-emulator --device /dev/kvm --tmpfs /tmp \
      -v "$PWD/android/emulator/phone.py:/usr/local/bin/phone:ro" hp-emulator >/dev/null
    server
    docker exec hp-emulator timeout 240 sh -c \
      'adb wait-for-device; until [ "$(adb shell getprop sys.boot_completed)" = 1 ]; do sleep 2; done'
    on_phone "settings put global window_animation_scale 0; settings put global transition_animation_scale 0; \
      settings put global animator_duration_scale 0; settings put secure show_ime_with_hard_keyboard 0; \
      settings put global captive_portal_mode 0"
    put
    on_phone "cmd locale set-app-locales $app --locales es-MX"
    today
    docker exec hp-emulator phone open
    ;;
  reset)
    server
    on_phone "pm clear $app; cmd locale set-app-locales $app --locales es-MX" >/dev/null
    today
    docker exec hp-emulator phone open
    ;;
  install)
    build
    put
    docker exec hp-emulator phone open
    ;;
  stop) docker rm -f hp-emulator-server hp-emulator >/dev/null ;;
  *) sed -n '2,11p' "$0"; exit 2 ;;
esac

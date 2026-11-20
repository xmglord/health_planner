#!/bin/sh
# flyctl from its official image, pinned by digest (v0.5.10, published 2026-11-12; ADR 0006).
# Its login lives in ~/.fly on the host. Usage: scripts/fly.sh <flyctl arguments>
set -eu
mkdir -p "$HOME/.fly"
tty=""
[ -t 0 ] && tty="-t"
# The image sets no HOME and has no shell: point HOME at the mounted directory, and run as the
# host user, or the login is written outside the mount and lost with the container.
exec docker run --rm -i $tty \
  --user "$(id -u):$(id -g)" -e HOME=/flyhome --tmpfs /tmp:rw,mode=1777 \
  -v "$HOME/.fly:/flyhome/.fly" -v "$PWD:/workspace" -w /workspace \
  flyio/flyctl:v0.5.10@sha256:807d1cb00ba3024d9e73f7d46aabd0c9824d191c2736d5b8a9b0cda5713a6558 "$@"

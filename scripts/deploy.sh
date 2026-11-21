#!/bin/sh
# Deploy to Fly only what CI passed (requirements D7). CI holds no production credentials (R5.17),
# so the deploy runs from a workstation; this gate is what ties it to a green CI run.
#
#     sh scripts/deploy.sh [extra flyctl deploy arguments]
#
# Refuses unless the working tree is clean, HEAD is origin/main, and the ci workflow finished
# successfully on that exact commit. The image is labelled with the commit. Calling
# `scripts/fly.sh deploy` directly skips the gate; keep that for the restore runbook.
set -eu
cd "$(dirname "$0")/.."

fail() { echo "deploy refused: $*" >&2; exit 1; }

[ -z "$(git status --porcelain)" ] || fail "the working tree has uncommitted changes"
git fetch -q origin main
sha=$(git rev-parse HEAD)
short=$(git rev-parse --short=12 HEAD)
[ "$sha" = "$(git rev-parse origin/main)" ] || fail "HEAD is not origin/main (push or pull first)"

run=$(gh run list --workflow ci --commit "$sha" --limit 1 --json status,conclusion,url \
  -q '.[0] // empty | "\(.status) \(.conclusion) \(.url)"')
[ -n "$run" ] || fail "no CI run for $short yet"
read -r status conclusion url <<EOF_RUN
$run
EOF_RUN
[ "$status" = completed ] || fail "CI is still $status for $short: $url (gh run watch)"
[ "$conclusion" = success ] || fail "CI ended in $conclusion for $short: $url"

echo "CI green for $short; deploying"
exec scripts/fly.sh deploy -a xmglord-health --image-label "git-$short" "$@"

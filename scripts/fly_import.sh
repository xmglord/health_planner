#!/bin/sh
# Runs the import (requirements §4.3) on the Fly machine, against the production database.
#
#   scripts/fly_import.sh DESPENSA REGISTRO OVERRIDES RECOUNT OUT_DIR [--apply --cutover YYYY-MM-DD]
#
# Without --apply it is the dry run: nothing is written to the database. The four inputs are
# uploaded to a scratch directory on the machine (outside the volume), the import runs there as
# the app's user, and the report and the refreshed recount list come back to OUT_DIR. The
# scratch directory is removed at the end, whatever the result. Run it from the repository root.
set -eu
[ $# -ge 5 ] || { sed -n 4p "$0"; exit 2; }
despensa=$1 registro=$2 overrides=$3 recount=$4 out=$5
shift 5
for f in "$despensa" "$registro" "$overrides" "$recount"; do
  [ -f "$f" ] || { echo "not a file: $f" >&2; exit 2; }
done
mkdir -p "$out"

fly=scripts/fly.sh
remote=/tmp/health_planner_import
# fly.sh mounts only the working directory, so the files pass through a scratch directory in it.
stage=.fly_import
rm -rf "$stage" && mkdir "$stage"
cleanup() {
  rm -rf "$stage"
  "$fly" ssh console -C "rm -rf $remote" >/dev/null 2>&1 || echo "warning: $remote not removed" >&2
}
trap cleanup EXIT INT TERM

cp "$despensa" "$stage/despensa.xlsx"
cp "$registro" "$stage/registro.xlsx"
cp "$overrides" "$stage/overrides.toml"
cp "$recount" "$stage/recount.csv"

"$fly" ssh console -C "sh -c 'rm -rf $remote && mkdir -m 700 $remote'"
for f in despensa.xlsx registro.xlsx overrides.toml recount.csv; do
  "$fly" ssh sftp put -m 0600 "$stage/$f" "$remote/$f"
done
"$fly" ssh console -C "chown -R app:app $remote"

# su keeps the machine's environment (DATABASE_URL, TIME_ZONE, DAY_CUTOFF) for the app's user.
status=0
"$fly" ssh console -C "su app -s /bin/sh -c 'cd /app && python -m health_planner import \
  $remote/despensa.xlsx $remote/registro.xlsx $remote/overrides.toml \
  --report $remote/report.md --recount $remote/recount.csv $*'" || status=$?

rm -f "$stage"/*
for f in report.md recount.csv; do
  "$fly" ssh sftp get "$remote/$f" "$stage/$f" >/dev/null
  cp "$stage/$f" "$out/$f"
done
echo "report and recount list in $out; import exit status $status"
exit "$status"

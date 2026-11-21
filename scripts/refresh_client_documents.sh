#!/bin/sh
# Refresh the pinned Claude client metadata documents (ADR 0005, amendment of 2026-11-20).
#
#     sh scripts/refresh_client_documents.sh
#
# Run it from a workstation, not from the Fly machine: claude.ai answers requests from Fly with a
# Cloudflare challenge (HTTP 403, measured 2026-11-20). Rewrites the pinned file in place; review
# the diff, run the tests (they validate every document) and commit it. Uses curl and python3 only.
set -eu
pinned="src/health_planner/auth/claude_clients.json"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
i=0
for id in $(python3 -I -c 'import json, sys; print("\n".join(sorted(json.load(open(sys.argv[1])))))' "$pinned"); do
  i=$((i + 1))
  curl -fsS --max-time 10 --max-filesize 65536 -H 'Accept: application/json' -o "$tmp/$i.json" "$id"
  printf '%s\n' "$id" > "$tmp/$i.id"
done
python3 -I - "$tmp" "$pinned" <<'EOF'
import json, pathlib, sys
tmp, pinned = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
documents = {}
for id_file in sorted(tmp.glob("*.id")):
    client_id = id_file.read_text().strip()
    documents[client_id] = json.loads(id_file.with_suffix(".json").read_text())
pinned.write_text(json.dumps(documents, indent=2, sort_keys=True) + "\n")
print(f"{len(documents)} documents written to {pinned}")
EOF
git --no-pager diff --stat -- "$pinned"

# Runbook: restore the database onto a new machine or host

Requirements R5.14 (under 2 hours, rehearsed before cutover), R5.15 and ADR 0003. The database is
SQLite on a volume, replicated continuously by Litestream to Cloudflare R2. Restoring means
starting the same image on an empty volume: the entry point (`deploy/start.sh`) restores from the
replica before the server starts, then keeps replicating to the same place.

## The one rule: never two writers

Only one machine may replicate to the replica at a time. Before starting a replacement, the old
machine must be **gone, not just stopped**: stop it first, so Litestream uploads what is pending
(SIGINT), then destroy it at once (`scripts/fly.sh machine destroy ID -a APP --force`). Fly's
proxy starts a stopped machine again as soon as a request arrives, and `--autostart=false` did
not prevent it (seen twice in the rehearsal of 2026-11-21, the event log reading `start │
proxy`): while DNS still points at the old app, Claude's clients keep sending requests. Its
volume stays, a copy to fall back on until the new host is verified. A drill
that must run beside production uses `REPLICATION=restore-only` (below), which reads the replica
once and never writes to it.

## What you need

| Item | Where |
|---|---|
| Docker and this repository | any workstation |
| Fly login | `scripts/fly.sh auth login` (flyctl from its pinned image; the login lands in `~/.fly`) |
| R2 credentials, bucket and endpoint | `pass show <r2-entry>` |
| Google OAuth client | `pass show <google-entry>` |
| Healthchecks.io ping URLs | `pass show <healthchecks-entry>` |
| DNS for `xmglord.com` | Cloudflare dashboard |

The connector URL `https://health.xmglord.com/mcp` and the Google redirect URI
(`https://health.xmglord.com/auth/google/callback`) do not change with the host, so neither
Claude nor Google Cloud needs any change. Restored OAuth tokens keep the existing Claude
connections working.

## A. The machine or its volume is lost, the Fly app is fine

1. Stop the machine, then destroy it (the one rule, above); destroy the volume too, since a
   volume that holds a database is not restored over (`-restore-if-db-not-exists`).
2. `scripts/fly.sh volumes create hp_data -r iad -s 1 -a xmglord-health -y`
3. `scripts/fly.sh deploy -a xmglord-health --image registry.fly.io/xmglord-health:git-SHORT`,
   the image CI passed (`scripts/fly.sh releases -a xmglord-health --image` lists them). The
   new machine restores at startup.
4. Verify (below).

## B. A new Fly app (the app, the region or the account is lost)

Replace `NEW` with the new app's name.

```sh
scripts/fly.sh apps create NEW --org personal
scripts/fly.sh volumes create hp_data -r iad -s 1 -a NEW -y
R=<r2-entry>; f() { pass show $R | sed -n "s/^$1: *//p"; }
G=<google-entry>; H=<healthchecks-entry>
{ printf 'LITESTREAM_ACCESS_KEY_ID=%s\n' "$(f access_key_id)"
  printf 'LITESTREAM_SECRET_ACCESS_KEY=%s\n' "$(pass show $R | head -1)"
  printf 'LITESTREAM_REPLICA_URL=s3://%s/health_planner.db?endpoint=%s&region=auto\n' \
    "$(f bucket)" "$(f endpoint | sed 's#^https://##')"
  printf 'GOOGLE_CLIENT_ID=%s\n' "$(pass show $G | sed -n 's/^client_id: *//p')"
  printf 'GOOGLE_CLIENT_SECRET=%s\n' "$(pass show $G | head -1)"
  printf 'OWNER_EMAIL=%s\n' "<the owner's Google account>"
  printf 'HC_PING_DAILY=%s\n' "$(pass show $H | sed -n 's/^daily: *//p')"
  printf 'HC_PING_WEEKLY=%s\n' "$(pass show $H | sed -n 's/^weekly: *//p')"
  printf 'ANTHROPIC_API_KEY=%s\n' "$(pass show <anthropic-entry> | head -1)"
} | scripts/fly.sh secrets import -a NEW --stage
scripts/fly.sh deploy -a NEW
scripts/fly.sh certs add health.xmglord.com -a NEW
```

- The replica URL takes the endpoint **without** `https://`; with it, the URL differs from the one
  production was replicating to (measured 2026-11-20 by comparing hashes).
- In Cloudflare, point the `health` `CNAME` at `NEW.fly.dev`, **DNS only** (grey cloud: with the
  proxy on, Fly cannot issue the certificate). Then
  `scripts/fly.sh certs check health.xmglord.com -a NEW` until it reports `Issued`.
- Update `app` in `fly.toml` and commit, so later deploys go to the new app.

## C. Another provider (the exit plan of ADR 0004)

Not rehearsed. The same runtime image runs anywhere with a persistent volume mounted at `/data`,
port 8000 exposed behind HTTPS, the `[env]` values of `fly.toml` and the secrets of section B.
The DNS step is the same, pointed at the new provider's hostname.

## Verify

1. `curl https://health.xmglord.com/health` returns `{"status": "ok"}`.
2. `scripts/fly.sh ssh console -a <app> -C "su app -s /bin/sh -c 'cd /app && python -m health_planner ops-check weekly'"`
   prints `"ok": true` with `tables_differing: []`; the same with `daily`. Both ping Healthchecks.io.
3. Ask Claude for today's day (`get_day`); it answers without a new sign-in.

## Point in time

To recover from a bad write rather than a lost host, restore to a moment before it (30 days of
history, R5.13) into a file, inspect it, then replace the live database with the machine stopped:
`litestream restore -config /app/deploy/litestream.yml -timestamp 2026-11-20T21:00:00Z -o /tmp/before.db /data/health_planner.db`
(or `-txid <hex>`). Not rehearsed.

## Rehearsal (restore drill)

`fly.drill.toml` describes a throwaway app, `xmglord-health-drill`, with
`REPLICATION=restore-only`: it restores the production replica at startup and never replicates,
so it can run while production does. Create the app and the volume `hp_drill_data`, import the
secrets of section B without the ping URLs and with `PUBLIC_URL` left to `fly.drill.toml`, then
`scripts/fly.sh deploy -c fly.drill.toml -a xmglord-health-drill`. Compare with production:

```sh
for app in xmglord-health xmglord-health-drill; do scripts/fly.sh ssh console -a $app -C "python -c \"
from health_planner.ops import read_database
print(read_database('/data/health_planner.db'))\""; done
```

Then `scripts/fly.sh apps destroy xmglord-health-drill -y`.

**Rehearsed 2026-11-20:** from creating the app to a restored, serving server took **49 s** with
the image already built; integrity `ok`, revision `0002`, and all twelve tables matched
production. The weekly check on production passed afterwards. Not part of the drill: the DNS
repoint and certificate, which were done for the first time on the same day and took minutes.
The host-move path itself (restore at startup, then keep replicating to the same replica) runs in
CI on a file replica, `scripts/host_move_test.sh`. Known limit (Litestream 0.5.18, read in its
source on 2026-11-28): when a start's first initialization meets the migrations' write lock, it
retries about 2 s later, and a stop before that retry uploads nothing. Do not stop a machine
within seconds of starting it; one that has run longer uploads its pending writes on SIGINT.

**Host move rehearsed 2026-11-21, before the cutover, on test data (18 rows):** section B to a new
app, `xmglord-health-b`, with the DNS repoint, then back by section A. 39 minutes in all, most
of them waiting for the two DNS edits in Cloudflare; each restore took about 3 s, the
certificate on the new app was issued within a minute of the CNAME change, and Claude Code
called `get_day` on each host without a new sign-in (the restored OAuth tokens). Found: a
stopped machine restarts on traffic (the one rule now says destroy); `OWNER_EMAIL` is in no
password entry, so it was typed in.

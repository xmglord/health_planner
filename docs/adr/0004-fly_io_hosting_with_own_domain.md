# ADR 0004 — Fly.io hosting behind the user's own domain

**Status:** accepted, 2026-11-18

## Context

ADR 0003 requires a persistent volume. The task 4 spike requires an always-on HTTPS endpoint that
tolerates a held-open subscription stream and restarts. Task 5 compared hosts on 2026-11-18
(`docs/01-research.md`). The cost goal is below 10 USD/month (`CLAUDE.md`).

| Host | Cost/month for 512 MB + 1 GB | Notes |
|---|---|---|
| Fly.io | $3.84 | Docker image as is; volumes with daily snapshots; personal organizations' bills under $5 are currently waived |
| Render | ~$7.25 | Familiar to the user; needs a personal account, separate from the employer's workspace |
| Railway | ~$5–7 | Usage-based; 5 GB volume cap on Hobby |
| Hetzner VPS | ~€6.6 | The user operates the server |

## Decision

1. The backend runs on **Fly.io**: one machine (shared CPU, 512 MB) with one volume (1 GB) in a
   US region, holding the SQLite file of ADR 0003.
2. **Autostop is off** (`auto_stop_machines = "off"`, `min_machines_running = 1`). The service is
   always on.
3. The connector URL is a **subdomain of the user's own domain**, registered at Cloudflare
   Registrar with Cloudflare DNS. It points to Fly through a CNAME, and Fly issues the
   certificate. The provider's `*.fly.dev` name is never given to the connector.
4. **Off-site backup** is the Litestream replica in Cloudflare R2 (ADR 0003). Fly's volume
   snapshots, at the default 5-day retention, are a second layer.
5. The exit plan is **Render**: push the same image, restore from R2, repoint the CNAME. All
   Fly-specific configuration stays in `fly.toml`; the application only reads environment
   variables.

## Consequences

- Expected cost: **~$4.70/month** (Fly $3.84 + domain ~$0.90; R2 $0 at this size), budgeted
  without counting on the waiver. *(2026-11-20: the account is on Fly's **Free** plan, card on
  file, which includes $5 of usage a month and moves to Pay As You Go without stopping above it,
  per `fly.io/pricing`; Fly's docs page on pricing still says new organizations have no free
  allowance, so the first invoice settles it. The budget above stays as the planning figure.)*
- The trial without a card stops every Machine **5 minutes after it starts**, whatever
  `auto_stop_machines` says (measured three times on 2026-11-20, `requested_stop=true`; the
  documented trial rule). It ended once the card was added: the next start stayed up.
- Each deploy restarts the only machine, so there are a few seconds without service. Claude's
  client reconnects within a second of a restart (measured in task 4), so this is acceptable for
  one user. Zero-downtime deploys are not a goal.
- Pricing churn is the main risk: Fly raised RAM prices on 2026-10-01. If the cost crosses the
  goal, the exit plan applies; rule 3 keeps that a restore, not a rewrite.
- A first deploy needs, from the user: the domain bought, a Fly.io account, and an R2 bucket with
  an API token. Account creation and payment details are the user's actions.
- Proxy timeouts on the held-open stream have not been measured on Fly. The first deploy includes
  a smoke test like the task 4 spike (connect, call a tool, wait past an hour, call again).

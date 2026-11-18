# ADR 0003 — SQLite with continuous replication to object storage

**Status:** accepted, 2026-11-18

## Context

The system has one user and, per ADR 0002, one Python process. Rule 3 requires a database in a
volume with a tested backup and restore, and a host move reduced to "push the image, restore the
dump, point DNS". The operating cost goal is below 10 USD/month (`CLAUDE.md`). The data is health
data, so every additional provider holding it is a cost of its own.

Options compared on 2026-11-18 (`docs/01-research.md`, task 5, for hosting prices):

| Option | Extra cost/month | Backup and restore | Main risk |
|---|---|---|---|
| SQLite on the volume, Litestream to Cloudflare R2 | $0 (R2 free tier: 10 GB-month, free egress) | Continuous; point-in-time restore to the second | Litestream is pre-1.0 (v0.5.18, 2026-11-03, maintained; R2 officially supported) |
| Postgres in a container next to the app | ~$3, from a larger machine (not confirmed) | Nightly `pg_dump`; up to a day of loss without extra tooling | More memory and more parts to operate at 5–10 h/week |
| Neon free tier | $0 | 6-hour history; own off-site dump still needed | Another processor of health data; free-tier terms can change |
| Render Postgres | from $6 | 3-day point-in-time recovery | Second provider; doubles the hosting cost |

## Decision

1. The database is **SQLite**, in a file on the host's persistent volume, in WAL mode.
2. **Litestream** runs next to the application and streams changes to a **Cloudflare R2** bucket
   in an account the user owns. It is the off-site copy that task 5 requires; the host's volume
   snapshots are a convenience, not the backup.
3. A **restore test runs in CI**: restore the replica into a fresh container, run the migrations'
   check and a known query, and fail the pipeline on any mismatch. "Backup tested" means this test
   is green, not that replication is configured.
4. Data access goes through **SQLAlchemy Core**, with migrations under **Alembic**, written as
   portable SQL: no SQLite-only features unless an ADR accepts them.
5. If Litestream fails or is abandoned, the fallback is a scheduled `sqlite3 .backup` uploaded to
   the same bucket, which accepts up to a day of loss.

## Consequences

- Backup costs nothing at this size, and a host move is a file restore.
- One writer and one machine. That fits a single user, and it is the explicit limit of this ADR.
  If the product ever serves more users, moving to Postgres is a planned migration, made cheap by
  decision 4, not a rewrite. That move needs its own ADR.
- Litestream is a second process in the container and a pre-1.0 dependency. It is pinned to an
  exact version, and the CI restore test catches a broken upgrade.
- The R2 bucket credentials are secrets supplied through environment variables (rule 3), never
  committed.
- The host must provide a persistent volume. This is a hard requirement for decision 3 (hosting)
  and rules out hosts without one.

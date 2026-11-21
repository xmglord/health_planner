# health_planner

A single-user domain backend for diet and training, exposed over MCP to the user's Claude client.
Arithmetic, inventory and history live in code; the model only maps what the user says to tool
calls (`CLAUDE.md`, rule 1).

## Where things are

| Path | Content |
|---|---|
| `docs/00-phase-plan.md` | Phases, tasks and current state |
| `docs/01-research.md`, `docs/02-architecture.md`, `docs/03-requirements.md` | Research, architecture and requirements of increment 1 |
| `docs/adr/` | Architecture decisions, one per file |
| `src/health_planner/` | The backend |
| `tests/` | Tests, including the shared test vectors |
| `test_vectors/` | Shared test vectors and their reference implementation |
| `spikes/` | Measured experiments, outside the product |

## Development

Everything runs in containers (ADR 0006); the host needs Docker and, for the git hooks,
pre-commit.

```sh
docker compose build dev
docker compose run --rm dev pytest -p no:cacheprovider
docker compose run --rm dev ruff format .
docker compose run --rm dev ruff check .
docker compose run --rm dev mypy
pre-commit install
```

Dependencies are declared in `requirements.in` and `requirements-dev.in` and compiled with hashes:

```sh
docker compose run --rm dev pip-compile --generate-hashes --strip-extras --no-header \
  --pip-args='--uploaded-prior-to=P7D' requirements.in -o requirements.txt
docker compose run --rm dev pip-compile --generate-hashes --strip-extras --no-header --allow-unsafe \
  --pip-args='--uploaded-prior-to=P7D' requirements-dev.in -o requirements-dev.txt
python3 scripts/check_pin_age.py requirements.txt requirements-dev.txt
```

## Deploy

```sh
sh scripts/deploy.sh
```

It deploys `origin/main` to Fly only when the tree is clean and CI passed on that exact commit
(requirements D7). After a deploy that adds or changes tools, use "Refresh tool list" in the
connector's settings in Claude: Claude caches the list and does not ask the server again by
itself (seen 2026-11-20). The restore runbook, `docs/runbook_restore.md`, is the only place that calls
`scripts/fly.sh deploy` directly.

## Pinned versions

A version is pinned only once it has been published for at least seven days (ADR 0006):
`--uploaded-prior-to=P7D` makes the resolver ignore newer releases, and `check_pin_age.py`
checks every pin against PyPI in pre-commit and CI.

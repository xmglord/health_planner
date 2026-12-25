# health_planner

> **Work in progress.** The diet backend is in daily use by its one user; training and the
> Android client are not built yet.

A single-user domain backend for diet (and later training), exposed as a remote
[MCP](https://modelcontextprotocol.io) server to the user's own Claude client. It replaces a
workflow where chat agents kept the books in a spreadsheet: they summed calories, tracked the
pantry and estimated targets themselves, and drifted.

## How the model is used

The rule the whole design follows: **the language model never produces a number.**

- The model reads what the user writes or photographs and maps it to tool calls: which catalog
  product, which meal, what quantity, and how confident it is when the quantity is an estimate.
- The code does all the arithmetic: day totals with coverage, what remains against the target,
  unit and state conversions, stock from movements, plan solving and target bounds. Every write
  returns the recomputed day, so the model never has to add anything up.
- Estimates from a photo or a description are stored as estimates, with their confidence, and
  never mixed silently with weighed food.
- Nutrition values come from the user's catalog of transcribed labels. A transcription is a
  proposal the user confirms before it can be logged.

## Status

| Part | State |
|---|---|
| Diet over MCP (increment 1): catalog, plans, logging, corrections, pantry, shopping list, weigh-ins, day closing | In daily use |
| Weight trend: moving averages and the smoothed trend the target estimator reads | In use |
| Import of the old spreadsheets | Done once, at the cutover |
| Agent evaluation: a labelled set of real conversations replayed against the tools | Built and run; the data stays private |
| Target estimation from the weight trend (`propose_targets`) | Specified and tested as pure functions, not exposed as tools |
| Training over MCP (increment 2) | Strength rules implemented and tested as pure functions; requirements in draft |
| Android client (increment 3) | First version for diet, working offline and tested against the server; not deployed yet |

## Architecture

| Decision | Choice |
|---|---|
| [ADR 0001](docs/adr/0001-domain_backend_with_mcp_first.md) | A domain backend exposed over MCP first, diet before training, Android after |
| [ADR 0002](docs/adr/0002-python_backend_on_the_mcp_sdk.md) | Python 3.13 on the official `mcp` SDK; arithmetic the Android client will repeat offline is specified once as shared test vectors |
| [ADR 0003](docs/adr/0003-sqlite_with_continuous_replication.md) | SQLite on a volume, replicated continuously with Litestream; restore tested in CI; portable SQL through SQLAlchemy Core and Alembic |
| [ADR 0004](docs/adr/0004-fly_io_hosting_with_own_domain.md) | One always-on Fly.io machine behind a domain the user owns, so the OAuth resource does not depend on the host |
| [ADR 0005](docs/adr/0005-in_process_authorization_with_cimd_and_google_sign_in.md) | An OAuth server in the same process: client ID metadata documents with an allowlist of Claude's clients, dynamic registration off, Google sign-in for a single account |
| [ADR 0006](docs/adr/0006-development_tooling.md) | pip-tools with hashes, Ruff, mypy `--strict`, pytest and gitleaks, all in containers; pins at least seven days old |
| [ADR 0007](docs/adr/0007-training_progression_rules.md) | Training progression as rules in code: double progression, variation ladders, a stall triggers a lighter week; RIR logged before it steers anything |

Rows are never edited in place: a correction writes a new row and points the old one at it, and
stock is always the sum of movements. Details in [`docs/02-architecture.md`](docs/02-architecture.md)
and the tool contracts in [`docs/03-requirements.md`](docs/03-requirements.md).

## The Android client

<p>
<img src="docs/images/android_craving.png" width="230" alt="Trying a craving: it shows in the ring, and the app says by how much it goes over and what the plan would go down to">
<img src="docs/images/android_today.png" width="230" alt="The day as a ring filled by its meals, with what is left and how large a craving still fits">
<img src="docs/images/android_progress.png" width="230" alt="Weight as a 7-day average over each weigh-in, and how much of what was lost is fat">
</p>

Invented data. It shows the plan and takes every daily write without a connection; the totals it
computes offline are checked against the server's own answers (ADR 0009).

## Where things are

| Path | Content |
|---|---|
| `docs/` | Plan, research, architecture, requirements and runbooks |
| `docs/adr/` | Architecture decisions, one per file |
| `src/health_planner/` | The backend: domain rules, services, MCP server, authorization, import |
| `test_vectors/` | Shared test vectors and the reference implementation they are generated from |
| `android/` | The Android client: the offline rules in Kotlin, the app, and the contract it shares with the server |
| `tests/` | Tests, including the shared vectors, migrations and a restore check |
| `evaluation/` | The agent evaluation runner; its labelled conversations are not in this repository |
| `spikes/` | Measured experiments outside the product |

The test vectors and examples use a synthetic catalog and invented values. The user's real data
lives only in the production database and a private repository.

## Development

Everything runs in containers (ADR 0006); the host needs Docker and, for the git hooks,
pre-commit. One hook keeps personal data out of this public repository against a private
denylist (`scripts/check_public.py`); without that list it fails, so outside the owner's machines
skip it with `SKIP=public-data,public-data-message`.

```sh
docker compose build dev
docker compose run --rm dev pytest -p no:cacheprovider
docker compose run --rm dev ruff format .
docker compose run --rm dev ruff check .
docker compose run --rm dev mypy
docker compose run --rm android        # the Kotlin rules, the app and its lint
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

CI runs the pin-age check, Ruff, mypy, the vector check, the tests in Python and Kotlin, a restore of the replica
into a fresh container and a move to a new host.

## Deploy

For the owner only: it needs the owner's Fly login, the `xmglord-health` app and the domain.

```sh
sh scripts/deploy.sh
```

It deploys `origin/main` to Fly only when the tree is clean and CI passed on that exact commit.
After a deploy that adds or changes tools, refresh the tool list in the connector's settings in
Claude, and start a new conversation: one already open keeps the tools it started with. The
restore runbook, `docs/runbook_restore.md`, is the only place that calls `scripts/fly.sh deploy`
directly.

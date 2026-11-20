# ADR 0006 — Development tooling

**Status:** accepted, 2026-11-20

## Context

ADR 0002 left the development tooling (dependency manager, linting, type checking) to the first
increment, to run in containers, as the Phase 0 rigor decision requires. The spikes used uv.
Since then, OpenAI announced on 2026-03-19 that it would acquire Astral, the company behind uv,
Ruff and ty. Concentrating the whole toolchain under one owner is a risk the user chose to limit.
The user's Odoo repository already lints with Ruff.

Compared on 2026-11-20:

| Role | Options | Chosen |
|---|---|---|
| Dependencies | uv (Astral); **pip + pip-tools** (PyPA, Jazzband); Poetry | pip + pip-tools: community-maintained, `requirements.txt` with hashes is understood by every tool, and the speed difference is seconds at this size |
| Lint and format | **Ruff** (Astral); Black + flake8 + isort (PSF, PyCQA) | Ruff: the one Astral tool, for consistency with the user's other repositories; MIT-licensed, so a fork or the classic trio remain the fallback |
| Types | **mypy** (community); pyright (Microsoft, needs Node); ty (Astral, 0.0.107, beta) | mypy in strict mode: stable rules, pure Python in the image. ty is still in beta, and a beta checker can break CI on an upgrade |
| Tests | pytest | The standard; the `anyio` plugin the MCP SDK already brings covers async tests |
| Secret scan | **gitleaks**; detect-secrets | gitleaks: a single binary with no baseline file to maintain |

## Decision

1. **Dependencies** are declared in `requirements.in` (runtime) and `requirements-dev.in`
   (development), compiled by `pip-compile --generate-hashes` into `requirements.txt` and
   `requirements-dev.txt`, and installed with `pip install --require-hashes`. Python 3.13 is fixed
   by the container's base image, pinned by digest.
2. **Ruff** formats and lints; **mypy `--strict`** checks types; **pytest** runs the tests. They
   run in a development container built from `requirements-dev.txt`, locally and in CI.
3. **pre-commit**, installed on the user's machine, runs only the fast checks: Ruff, gitleaks,
   the standard hygiene hooks and `test_vectors/generate.py --check`. Types and tests run in the
   container and in CI.
4. **Every version is pinned exactly**, and a version is pinned only once it has been published
   for **at least seven days**, so a compromised or broken release is likely to be caught by others
   first. Upgrades are deliberate commits. The rule covers transitive dependencies too, and is
   enforced, not remembered: `pip-compile` resolves with pip's `--uploaded-prior-to=P7D`, and
   `scripts/check_pin_age.py` checks every pin against PyPI in pre-commit and CI. The first
   compile without the cutoff pinned six transitive releases younger than a week.
5. Versions at the time of this decision, within the seven-day rule: Python 3.13.18 on
   `python:3.13.18-slim-trixie` (published 2026-11-08) with the pip it ships (26.2.2), pip-tools 7.6.2,
   Ruff 0.17.5, mypy 2.4.1, pytest 9.2.0, `mcp` 2.3.0, SQLAlchemy 2.1.8, Alembic 1.20.1,
   anyio 4.16.0, gitleaks 8.30.1, Litestream 0.5.18, pre-commit-hooks 6.0.0. The lockfiles, not
   this list, are the source of truth from the first commit of code.

## Consequences

- The spikes keep uv; they are disposable and are not migrated.
- Two compiled files per dependency group, regenerated with `pip-compile` in the container. A
  missing hash fails the install, which is the point.
- Ruff keeps one dependency on Astral. If its ownership or licence changes for the worse, Black,
  flake8 and isort replace it with configuration changes only.
- If pip-tools lags a new pip release, pip stays at the newest version pip-tools supports; the
  image pins both.
- The seven-day rule delays security fixes by up to a week; a fix for a known exploited
  vulnerability may skip it, with the reason in the commit.

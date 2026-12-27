"""Run the server, or a maintenance command.

python -m health_planner              # migrate and serve on port 8000
python -m health_planner revoke-all   # revoke every token (R5.9)
python -m health_planner ops-check daily|weekly   # run one replication check now and ping
python -m health_planner import DESPENSA REGISTRO [OVERRIDES] --report PATH [--recount CSV]
    # the dry run (§4.2); with --apply --cutover YYYY-MM-DD it writes to DATABASE_URL
python -m health_planner targets protein --from YYYY-MM-DD --per-kg X --reason TEXT [--apply]
python -m health_planner targets restore --from YYYY-MM-DD --like YYYY-MM-DD --reason TEXT [--apply]
    # a manual target set from a future day: protein per kg of trend weight under R5.23, or the
    # values in force on an earlier day; prints the change, and writes it only with --apply
python -m health_planner program FILE [--from YYYY-MM-DD] [--apply]
    # load the training program (§8.6); FILE is JSON, or - for the standard input; prints what
    # changes, and writes it only with --apply
python -m health_planner training-history SNAPSHOT ANSWERS --report PATH [--apply]
    # the strength history of the watch (§8.7): a report with what is still to be answered, and
    # with --apply the sessions, once each; the program is loaded first
python -m health_planner run-history SNAPSHOT ANSWERS [--apply]
    # the runs of the past, the heart-rate settings and the usual week (R8.35), once each
python -m health_planner request-stats [--since YYYY-MM-DD]
    # per tool: calls, p95 and maximum time, refusals by code, from the kept request log (§7.4)
"""

import asyncio
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx2
import sqlalchemy as sa
import uvicorn
from alembic import command
from alembic.config import Config

from health_planner.app import build_app
from health_planner.auth.provider import revoke_all
from health_planner.config import Settings
from health_planner.db.engine import create_engine
from health_planner.ops import CHECKS, OpsSettings, run_job
from health_planner.request_log import keep_on_disk, kept_files, report, summarize
from health_planner.service.adapt import ClaudeTrainer
from health_planner.service.eating_out import ClaudeDishReader
from health_planner.service.garmin import seed_tokens
from health_planner.service.labels import ClaudeReader
from health_planner.service.model_calls import Claude
from health_planner.service.week_ideas import ClaudeHelper

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def at_head(engine: sa.Engine) -> bool:
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    if current != head:
        print(f"refused: the database is at revision {current}, not {head}; migrate it first")
    return current == head


def targets_command(args: list[str], now: datetime | None = None) -> int:
    import argparse
    from datetime import UTC, date
    from zoneinfo import ZoneInfo

    from health_planner.domain.errors import DomainError
    from health_planner.service import targets

    parser = argparse.ArgumentParser(prog="python -m health_planner targets")
    parser.add_argument("action", choices=["protein", "restore"])
    parser.add_argument("--from", dest="effective_from", type=date.fromisoformat, required=True)
    parser.add_argument("--per-kg", type=float, help="protein, g/kg of trend weight (protein)")
    parser.add_argument("--like", type=date.fromisoformat, help="the day to copy (restore)")
    parser.add_argument("--reason", required=True)
    parser.add_argument("--apply", action="store_true", help="write to DATABASE_URL")
    a = parser.parse_args(args)
    if a.action == "protein" and a.per_kg is None:
        parser.error("protein needs --per-kg")
    if a.action == "restore" and a.like is None:
        parser.error("restore needs --like")
    now = now or datetime.now(UTC)
    zone = ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City"))
    today = now.astimezone(zone).date()
    engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"))
    if not at_head(engine):
        return 1
    try:
        with engine.begin() as conn:
            if a.action == "protein":
                planned = targets.plan_protein(conn, a.effective_from, a.per_kg, today)
            else:
                planned = targets.plan_restore(conn, a.effective_from, a.like, today)
            print(f"from {a.effective_from}: {planned['inputs']}")
            for day_type, after in sorted(planned["after"].items()):
                before = planned["before"].get(day_type, {})
                print(
                    f"  {day_type}: protein {before.get('protein_g')} -> {after['protein_g']} g, "
                    f"max {before.get('protein_g_max')} -> {after['protein_g_max']}, "
                    f"kcal {after['kcal']}"
                )
            print(f"  adjustments: {planned['adjustments']}")
            if not a.apply:
                print("dry run: nothing written (add --apply)")
                return 0
            set_id = targets.write_set(conn, a.effective_from, planned, a.reason, now)
    except DomainError as e:
        print(f"refused, nothing written: {e.code}: {e}")
        return 1
    print(f"written: target set {set_id}")
    return 0


def program_command(args: list[str], now: datetime | None = None) -> int:
    import argparse
    from datetime import UTC, date
    from zoneinfo import ZoneInfo

    from pydantic import ValidationError

    from health_planner.domain.errors import DomainError
    from health_planner.service.program import ProgramIn, load_program

    parser = argparse.ArgumentParser(prog="python -m health_planner program")
    parser.add_argument("file")
    parser.add_argument("--from", dest="day", type=date.fromisoformat, help="default: today")
    parser.add_argument("--apply", action="store_true", help="write to DATABASE_URL")
    a = parser.parse_args(args)
    now = now or datetime.now(UTC)
    day = (
        a.day or now.astimezone(ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City"))).date()
    )
    try:
        text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
        program = ProgramIn.model_validate_json(text)
    except ValidationError as e:
        for x in e.errors(include_url=False, include_input=False):
            print(f"refused: {'.'.join(str(k) for k in x['loc'])}: {x['msg']}")
        return 1
    engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"))
    if not at_head(engine):
        return 1
    with engine.connect() as conn, conn.begin() as transaction:
        try:
            changes = load_program(conn, program, day, now)
        except DomainError as e:
            transaction.rollback()
            print(f"refused, nothing written: {e}")
            return 1
        if not a.apply:
            transaction.rollback()
    for change in changes:
        print(change)
    print(f"{len(changes)} changes, {'written' if a.apply else 'not written: add --apply'}")
    return 0


def training_history_command(args: list[str], now: datetime | None = None) -> int:
    import argparse
    from datetime import UTC, timedelta
    from zoneinfo import ZoneInfo

    from pydantic import ValidationError

    from health_planner.domain.errors import DomainError
    from health_planner.importer import training as history

    parser = argparse.ArgumentParser(prog="python -m health_planner training-history")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="write to DATABASE_URL")
    a = parser.parse_args(args)
    now = now or datetime.now(UTC)
    zone = ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City"))
    engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"))
    if not at_head(engine):
        return 1
    try:
        activities, answers = history.read_files(a.snapshot, a.answers)
        with engine.connect() as conn, conn.begin() as transaction:
            p = history.plan(conn, activities, answers)
            sessions, sets = (0, 0) if p.questions else history.apply(conn, p, now)
            tomorrow = now.astimezone(zone).date() + timedelta(days=1)
            a.report.write_text(history.report(conn, p, tomorrow), encoding="utf-8")
            if p.questions or not a.apply:
                transaction.rollback()
    except (DomainError, ValidationError) as e:
        print(f"refused, nothing written: {e}")
        return 1
    if p.questions:
        print(f"{p.questions} questions, nothing written: see {a.report}")
        return 1
    print(f"{sessions} sessions, {sets} sets {'written' if a.apply else 'to write: add --apply'}")
    return 0


def run_history_command(args: list[str], now: datetime | None = None) -> int:
    import argparse
    from datetime import UTC
    from zoneinfo import ZoneInfo

    from pydantic import ValidationError

    from health_planner.domain.errors import DomainError
    from health_planner.importer import runs

    parser = argparse.ArgumentParser(prog="python -m health_planner run-history")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--apply", action="store_true", help="write to DATABASE_URL")
    a = parser.parse_args(args)
    zone = ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City"))
    today = (now or datetime.now(UTC)).astimezone(zone).date()
    engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"))
    if not at_head(engine):
        return 1
    try:
        found, answers = runs.read_files(a.snapshot, a.answers)
        with engine.connect() as conn, conn.begin() as transaction:
            changes = runs.apply(conn, found, answers, today)
            if not a.apply:
                transaction.rollback()
    except (DomainError, ValidationError) as e:
        print(f"refused, nothing written: {e}")
        return 1
    for change in changes:
        print(change)
    print(f"{len(changes)} changes, {'written' if a.apply else 'not written: add --apply'}")
    return 0


def import_command(args: list[str]) -> int:
    import argparse
    from datetime import UTC, date, datetime, time
    from zoneinfo import ZoneInfo

    from health_planner.domain.errors import DomainError
    from health_planner.importer.apply import ApplyError, apply
    from health_planner.importer.run import dry_run

    parser = argparse.ArgumentParser(prog="python -m health_planner import")
    parser.add_argument("despensa", type=Path)
    parser.add_argument("registro", type=Path)
    parser.add_argument("overrides", type=Path, nargs="?")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--recount", type=Path, help="the recount list (R4.7)")
    parser.add_argument("--apply", action="store_true", help="write to DATABASE_URL (R4.2)")
    parser.add_argument("--cutover", type=date.fromisoformat, help="day D, YYYY-MM-DD (§4.3)")
    a = parser.parse_args(args)
    if a.apply and (a.recount is None or a.cutover is None):
        parser.error("--apply needs --recount and --cutover")
    if a.apply and not a.recount.exists():
        parser.error(f"{a.recount} does not exist: run the dry run first and fill it in")
    plan = dry_run(a.despensa, a.registro, a.overrides, a.report, a.recount)
    print(f"report written to {a.report}; clean: {plan.clean}; recount: {plan.recount.ready}")
    if not a.apply:
        return 0 if plan.clean and (a.recount is None or plan.recount.ready) else 1
    engine = create_engine(os.environ.get("DATABASE_URL", "sqlite:////data/health_planner.db"))
    if not at_head(engine):
        return 1
    try:
        done = apply(
            engine,
            plan,
            plan.recount,
            a.cutover,
            ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City")),
            time.fromisoformat(os.environ.get("DAY_CUTOFF", "04:00")),
            datetime.now(UTC),
        )
    except (ApplyError, DomainError) as e:
        print(f"refused, nothing written: {e}")
        return 1
    print(f"applied: {done}")
    return 0


def request_stats_command(args: list[str]) -> int:
    from zoneinfo import ZoneInfo

    path = os.environ.get("REQUEST_LOG_PATH")
    if not path:
        print("the request log is not kept: REQUEST_LOG_PATH is not set")
        return 2
    since = None
    if args[:1] == ["--since"] and len(args) == 2:
        zone = ZoneInfo(os.environ.get("TIME_ZONE", "America/Mexico_City"))
        since = datetime.fromisoformat(args[1]).replace(tzinfo=zone)
    elif args:
        print(__doc__)
        return 2
    lines = (line for f in kept_files(path) for line in f.read_text(encoding="utf-8").splitlines())
    print(report(summarize(lines, since)))
    return 0


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if argv[1:2] == ["request-stats"]:
        return request_stats_command(argv[2:])
    if argv[1:2] == ["import"]:
        return import_command(argv[2:])
    if argv[1:2] == ["training-history"]:
        return training_history_command(argv[2:])
    if argv[1:2] == ["run-history"]:
        return run_history_command(argv[2:])
    if argv[1:2] == ["program"]:
        return program_command(argv[2:])
    if argv[1:2] == ["targets"]:
        return targets_command(argv[2:])
    # httpx2 logs every outgoing URL at INFO; the server needs none of them (R5.17).
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    settings = Settings.from_env()
    engine = create_engine(settings.database_url)
    if argv[1:] == ["revoke-all"]:
        print(f"revoked {revoke_all(engine)} tokens")
        return 0
    ops = OpsSettings.from_env(settings.time_zone)
    if len(argv) == 3 and argv[1] == "ops-check" and argv[2] in CHECKS:
        if ops is None:
            print("ops checks are off: HC_PING_DAILY and HC_PING_WEEKLY are not set")
            return 2

        async def once(name: str, ops: OpsSettings) -> bool:
            async with httpx2.AsyncClient() as http:
                return await run_job(name, ops, http)

        return 0 if asyncio.run(once(argv[2], ops)) else 1
    if argv[1:]:
        print(__doc__)
        return 2
    if settings.garmin_tokens:
        seed_tokens(settings.garmin_tokens, os.environ.get("GARMIN_TOKENS_SEED"))
    command.upgrade(Config(str(ALEMBIC_INI)), "head")
    if path := os.environ.get("REQUEST_LOG_PATH"):
        keep_on_disk(path, int(os.environ.get("REQUEST_LOG_DAYS", "35")))
    key = settings.anthropic_api_key
    claude = Claude(key, settings.label_model) if key else None
    uvicorn.run(
        build_app(
            settings,
            engine,
            ops=ops,
            label_reader=ClaudeReader(claude) if claude else None,
            week_helper=ClaudeHelper(claude) if claude else None,
            dish_reader=ClaudeDishReader(claude) if claude else None,
            trainer=ClaudeTrainer(claude) if claude else None,
        ),
        host="0.0.0.0",  # noqa: S104 - inside the container, behind the host's proxy
        port=8000,
        proxy_headers=True,
        forwarded_allow_ips="*",
        # Uvicorn's access log prints query strings, which carry authorization codes (R5.17).
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

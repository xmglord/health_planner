"""Run the server, or a maintenance command.

python -m health_planner              # migrate and serve on port 8000
python -m health_planner revoke-all   # revoke every token (R5.9)
python -m health_planner ops-check daily|weekly   # run one replication check now and ping
python -m health_planner import DESPENSA REGISTRO [OVERRIDES] --report PATH [--recount CSV]
    # the dry run (§4.2); with --apply --cutover YYYY-MM-DD it writes to DATABASE_URL
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

import httpx2
import uvicorn
from alembic import command
from alembic.config import Config

from health_planner.app import build_app
from health_planner.auth.provider import revoke_all
from health_planner.config import Settings
from health_planner.db.engine import create_engine
from health_planner.ops import CHECKS, OpsSettings, run_job

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def import_command(args: list[str]) -> int:
    import argparse
    from datetime import UTC, date, datetime, time
    from zoneinfo import ZoneInfo

    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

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
    head = ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    if current != head:
        print(f"refused: the database is at revision {current}, not {head}; migrate it first")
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


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if argv[1:2] == ["import"]:
        return import_command(argv[2:])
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
    command.upgrade(Config(str(ALEMBIC_INI)), "head")
    uvicorn.run(
        build_app(settings, engine, ops=ops),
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

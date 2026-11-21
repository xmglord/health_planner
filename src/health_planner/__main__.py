"""Run the server, or a maintenance command.

python -m health_planner              # migrate and serve on port 8000
python -m health_planner revoke-all   # revoke every token (R5.9)
python -m health_planner ops-check daily|weekly   # run one replication check now and ping
python -m health_planner import DESPENSA REGISTRO [OVERRIDES] --report PATH   # dry run (§4.2)
"""

import asyncio
import logging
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
    from health_planner.importer.run import dry_run

    if "--report" not in args:
        print(__doc__)
        return 2
    i = args.index("--report")
    report = Path(args[i + 1])
    paths = [Path(a) for a in args[:i] + args[i + 2 :]]
    if len(paths) not in (2, 3):
        print(__doc__)
        return 2
    plan = dry_run(paths[0], paths[1], paths[2] if len(paths) == 3 else None, report)
    print(f"report written to {report}; clean: {plan.clean}")
    return 0 if plan.clean else 1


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

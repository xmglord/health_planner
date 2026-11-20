"""Run the server, or a maintenance command.

python -m health_planner              # migrate and serve on port 8000
python -m health_planner revoke-all   # revoke every token (R5.9)
"""

import logging
import sys
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config

from health_planner.app import build_app
from health_planner.auth.provider import revoke_all
from health_planner.config import Settings
from health_planner.db.engine import create_engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # httpx2 logs every outgoing URL at INFO; the server needs none of them (R5.17).
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    settings = Settings.from_env()
    engine = create_engine(settings.database_url)
    if argv[1:] == ["revoke-all"]:
        print(f"revoked {revoke_all(engine)} tokens")
        return 0
    if argv[1:]:
        print(__doc__)
        return 2
    command.upgrade(Config(str(ALEMBIC_INI)), "head")
    uvicorn.run(
        build_app(settings, engine),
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

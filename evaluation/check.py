"""Checks labelled days against the real import before any paid run (R6.6).

    python -m evaluation.check DESPENSA REGISTRO OVERRIDES LABEL... [--work DIR]

Each day is seeded in a fresh SQLite database under DIR (a temporary one by default), migrated
like production, and every setup and labelled write is applied through the tools at its turn's
time. A label the server refuses is reported with the write that failed.
"""

import argparse
import asyncio
import logging
import os
import sys
import tempfile
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config

from evaluation.labels import DayLabel, LabelError, Write, load
from evaluation.replay import replay
from evaluation.seed import seed
from health_planner.config import Settings
from health_planner.db.engine import create_engine
from health_planner.importer.run import Plan, plan

ROOT = Path(__file__).resolve().parents[1]
TIME_ZONE = ZoneInfo("America/Mexico_City")
CUTOFF = time(4, 0)
USUAL_CONDITION = "morning, after the bathroom"  # fly.toml, 2026-11-20


def settings_for(url: str) -> Settings:
    return Settings(
        database_url=url,
        time_zone=TIME_ZONE,
        day_cutoff=CUTOFF,
        auth=None,
        usual_weigh_in_condition=USUAL_CONDITION,
    )


def fresh_database(path: Path) -> str:
    url = f"sqlite:///{path}"
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url  # migrations/env.py reads it, as in production
    try:
        command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    finally:
        if previous is None:
            del os.environ["DATABASE_URL"]
        else:
            os.environ["DATABASE_URL"] = previous
    return url


def _run(
    import_plan: Plan, label: DayLabel, path: Path, turns: list[int] | None,
    instead: tuple[int, tuple[Write, ...]] | None,
) -> None:  # fmt: skip
    url = fresh_database(path)
    engine = create_engine(url)
    try:
        ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
        asyncio.run(replay(engine, settings_for(url), label, ids, turns, instead))
    finally:
        engine.dispose()


def check_day(import_plan: Plan, label: DayLabel, work: Path) -> None:
    """The whole day as labelled, then each alternative in its own database, after the turns
    before it as labelled."""
    _run(import_plan, label, work / f"{label.day}.db", None, None)
    for n, turn in enumerate(label.turns, start=1):
        for k, writes in enumerate(turn.alternatives):
            path = work / f"{label.day}_turn{n}_alt{k}.db"
            _run(import_plan, label, path, list(range(1, n + 1)), (n, writes))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.check")
    parser.add_argument("despensa", type=Path)
    parser.add_argument("registro", type=Path)
    parser.add_argument("overrides", type=Path)
    parser.add_argument("labels", type=Path, nargs="+")
    parser.add_argument("--work", type=Path, help="keep the seeded databases here")
    a = parser.parse_args(argv)
    logging.getLogger("alembic").setLevel(logging.WARNING)  # one migration per database
    import_plan = plan(a.despensa, a.registro, a.overrides)
    if not import_plan.clean:
        print("the import has needs_decision rows; settle them first")
        return 1
    failed = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = a.work or Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        for path in a.labels:
            try:
                label = load(path, TIME_ZONE, CUTOFF)
                check_day(import_plan, label, work)
            except LabelError as e:
                failed += 1
                print(f"FAIL {path.name}: {e}")
                continue
            writes = sum(len(t.writes) for t in label.turns)
            alternatives = sum(len(t.alternatives) for t in label.turns)
            print(f"ok   {path.name}: {len(label.turns)} turns, {writes} writes, "
                  f"{alternatives} alternatives, {len(label.setup)} setup")  # fmt: skip
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

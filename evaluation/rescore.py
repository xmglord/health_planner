"""Scores a saved run again against the labels and the scorer as they stand, without the model.

    python -m evaluation.rescore DESPENSA REGISTRO OVERRIDES RUN_DIR LABEL...

A run keeps every call and reply (records.jsonl) and each turn's database after the model's
writes (databases/). Rescoring replays the labels to rebuild the names the scorer resolves, then
scores each recorded turn as the runner would today, so a change to the labels or the scorer can
be told apart from a change in the model or its instructions. The report goes to RUN_DIR as
rescore.md.
"""

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evaluation.check import CUTOFF, TIME_ZONE, fresh_database, settings_for
from evaluation.labels import DayLabel, LabelError, load
from evaluation.replay import replay
from evaluation.run import TurnRecord, TurnRun, Usage, report, score_run
from evaluation.scoring import Call
from evaluation.seed import seed
from health_planner.db.engine import create_engine
from health_planner.importer.run import Plan, plan


async def rescore_day(
    import_plan: Plan, label: DayLabel, saved: dict[str, dict[str, Any]], run_dir: Path, work: Path
) -> list[TurnRecord]:
    work.mkdir(parents=True, exist_ok=True)
    url = fresh_database(work / f"{label.day}.db")
    engine = create_engine(url)
    try:
        ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
        await replay(engine, settings_for(url), label, ids, turns=[])
    finally:
        engine.dispose()
    records = []
    for n, turn in enumerate(label.turns, start=1):
        old = saved.get(turn.id)
        if old is None:
            raise LabelError(f"{turn.id}: not in the saved run")
        calls = [Call(c["tool"], c["args"], c["is_error"], c["result"]) for c in old["calls"]]
        run = TurnRun(calls, old["reply"], Usage(**old["usage"]), old["stop"])
        turn_db = run_dir / "databases" / f"{label.day}_turn{n}.db"
        score = score_run(label, n, ids, run, f"sqlite:///{turn_db}")
        records.append(TurnRecord(**{**old, "labelled": [w.tool for w in turn.writes],
                                     "score": asdict(score)}))  # fmt: skip
        engine = create_engine(url)
        try:  # the next turn's names, from the labelled writes (R6.2)
            await replay(engine, settings_for(url), label, ids, turns=[n], setup=False)
        finally:
            engine.dispose()
    return records


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.rescore")
    parser.add_argument("despensa", type=Path)
    parser.add_argument("registro", type=Path)
    parser.add_argument("overrides", type=Path)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("labels", type=Path, nargs="+")
    a = parser.parse_args(argv)
    logging.getLogger("alembic").setLevel(logging.WARNING)
    lines = (a.run_dir / "records.jsonl").read_text(encoding="utf-8").splitlines()
    saved = {r["id"]: r for r in map(json.loads, lines)}
    model, effort = a.run_dir.name.split("_")[1:3]
    # A run made with --instructions says so in its name; the file it used is in its report.
    source = "project instructions" if a.run_dir.name.endswith("_instructions") else None
    import_plan = plan(a.despensa, a.registro, a.overrides)
    records: list[TurnRecord] = []
    with tempfile.TemporaryDirectory() as tmp:
        for path in a.labels:
            label = load(path, TIME_ZONE, CUTOFF)
            records += asyncio.run(rescore_day(import_plan, label, saved, a.run_dir, Path(tmp)))
    text = report(records, model, effort, datetime.now(UTC), source or "the runner's own").replace(
        "# Evaluation run", "# Rescored run", 1
    )
    (a.run_dir / "rescore.md").write_text(text, encoding="utf-8")
    print(f"report: {a.run_dir / 'rescore.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

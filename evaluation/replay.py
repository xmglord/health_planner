"""Labelled writes applied through the server's tools, at the time of their turn (R6.2).

The runner replays a day's setup and the writes of every earlier turn before asking the model
about the next one; checking a label does the same for the whole day, so a write the server
refuses is found while labelling, not during a paid run.
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from mcp import Client

from evaluation.labels import DayLabel, LabelError, Write, resolve, weigh_in_name
from health_planner.config import Settings
from health_planner.server import build_server


def key_for(where: str, index: int) -> str:
    return f"label:{where}:{index}"


async def call(
    engine: sa.Engine, settings: Settings, when: datetime, write: Write, ids: dict[str, int],
    key: str, where: str,
) -> dict[str, Any]:  # fmt: skip
    args = resolve(write.args, ids, where) | {"key": key}
    server = build_server(settings, engine, now=lambda: when)
    async with Client(server) as client:
        result = await client.call_tool(write.tool, args)
    data: dict[str, Any] = result.structured_content or {}
    if result.is_error:
        raise LabelError(f"{where}: {write.tool} refused: {data or result.content}")
    return data


def name_results(
    write: Write, data: dict[str, Any], at: datetime, settings: Settings, ids: dict[str, int]
) -> None:
    """What a labelled write created, named for the writes after it, setup included."""
    if write.tool == "propose_product":
        # A product proposed this day is named in later turns, to confirm, buy or log it once
        # confirmed. A correction keeps the name to the product it corrects.
        ids.setdefault(data["product"]["name"], data["product"]["id"])
        # The product itself, a correction included, for a confirmation in the same turn.
        ids[f"proposed {data['product']['name']}"] = data["product"]["id"]
    for entry in [*data.get("entries", []), data.get("new_entry") or {}]:
        if entry:  # named for `correct_entry(entry_id=...)`; the latest of a name wins
            ids[f"entry {entry['name']}"] = entry["id"]
    if write.tool == "log_body_measurement":
        # Named by when it was measured, for `update_day(counting_weigh_in=...)`.
        ids[weigh_in_name(write, at, settings.time_zone)] = data["measurement"]["id"]


async def replay(
    engine: sa.Engine,
    settings: Settings,
    label: DayLabel,
    ids: dict[str, int],
    turns: Iterable[int] | None = None,
    instead: tuple[int, tuple[Write, ...]] | None = None,
    setup: bool = True,
) -> None:
    """The setup, then the writes of the given turns (1-based; every turn when None). With
    `instead`, turn n applies those writes, one of its alternatives, in place of its own."""
    start = label.start(settings.time_zone, settings.day_cutoff)
    for i, write in enumerate(label.setup if setup else ()):
        where = f"{label.day} setup {i}"
        data = await call(engine, settings, start, write, ids, key_for(where, i), where)
        name_results(write, data, start, settings, ids)
    chosen = set(turns) if turns is not None else None
    for n, turn in enumerate(label.turns, start=1):
        if chosen is not None and n not in chosen:
            continue
        alternative = instead is not None and instead[0] == n
        writes = instead[1] if instead is not None and alternative else turn.writes
        steps = [(f"{turn.id} write {i}", w) for i, w in enumerate(writes)]
        if not alternative:  # the user's yes to what the first reading did, never scored
            steps += [(f"{turn.id} then {j}", w) for j, w in enumerate(turn.then)]
        for i, (where, write) in enumerate(steps):
            data = await call(engine, settings, turn.at, write, ids, key_for(turn.id, i), where)
            name_results(write, data, turn.at, settings, ids)

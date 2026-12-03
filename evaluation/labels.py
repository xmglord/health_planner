"""The labelled days of the agent evaluation (requirements §6.1, §6.2), one TOML file per day.

A day file holds what the database needs beyond the import (products first seen that day, the
stock a turn depends on, the setup writes such as the day's plan) and the turns: the user's real
message, its time, and the write calls it requires. A write is a real tool call, so the same
label seeds the next turn (teacher forcing, R6.2) and scores the model (R6.5). A product is
named by its catalog name where the tool takes a `product_id`; the seed resolves it. A weigh-in
is named by the local time it was measured, its `measured_at` or else its turn's time:
`"weigh-in 08:00"`, and an entry by its name, `"entry Paloma"` (the latest of that name). The
runner chooses the idempotency keys, so a label carries none.

    day = "2026-11-16"
    new_products = ["Buenatole vainilla"]     # imported names first proposed that day
    [[products_before]]                       # on hand that day, lost from the sheets since
    source = "generic"
    fields = { name = "Corte New York", category = "staple", unit = "g", ... }
    [stock_before]
    "Huevo" = { value = 20, unit = "piece" }  # only what a turn depends on

    [[setup]]                                 # before the first turn, at the day's start
    tool = "save_plan"
    args = { planned_type = "rest", items = [...] }

    [[turns]]
    at = "08:10"                              # local time; after midnight it is the next date
    message = "4 huevos 242g ..."
    [[turns.writes]]
    tool = "log_intake"
    args = { meal = "breakfast", items = [...] }
    [[turns.alternatives]]                    # another sound set of writes for the same turn
    [[turns.alternatives.writes]]
    tool = "save_plan"
    ...
    [[turns.then]]                            # replayed after the turn, never scored
    tool = "confirm_product"
    args = { product_id = "Tartaleta de frutos rojos" }

A product proposed in a turn is named in later turns by its name; within the same turn, for a
confirmation the user asked for at once, it is `proposed <name>`, which the runner resolves to
what the model itself proposed in that turn (a correction keeps the old product's name).

A turn matches when the model's writes match its writes or any alternative (decided 2026-11-21);
the next turns are seeded with `writes`, the first reading.

`then` stands in for an answer the chat lacks (decided 2026-11-21, labelling 2026-11-10): the
old agent added new products to the sheet without asking, so the user never confirmed them, and
without a confirmation (R1.8) every later turn that buys, plans or logs them would be refused.
Its writes are replayed after the turn's own writes, as if the user had said yes to them, and
no model is asked for them; an alternative is checked without them, since the yes answers the
first reading.
"""

import tomllib
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

WRITE_TOOLS = frozenset({
    "log_intake", "correct_entry", "propose_product", "confirm_product", "save_plan_template",
    "save_plan", "confirm_planned", "record_purchase", "recount", "record_stock_out",
    "log_body_measurement", "update_day",
})  # fmt: skip
READ_TOOLS = frozenset({
    "get_day", "search_products", "propose_plan", "get_inventory", "get_shopping_list",
    "get_weight_trend",
})  # fmt: skip
STOCK_UNITS = frozenset({"g", "ml", "piece", "package"})


class LabelError(Exception):
    pass


@dataclass(frozen=True)
class Write:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Turn:
    id: str
    at: datetime
    message: str
    writes: tuple[Write, ...]
    alternatives: tuple[tuple[Write, ...], ...]  # other sound readings, scored like `writes`
    reads: frozenset[str]  # read tools the turn requires: only where nothing else answers it
    photo_substituted: bool  # the photo replaced by the original agent's description (R6.3)
    reply: str | None  # the original agent's answer, given as text to the turns after it (R6.17)
    then: tuple[Write, ...] = ()  # replayed after the turn, never scored: an answer the chat lacks
    offline: bool = False  # the connector was down: every tool call fails (R6.6c)


@dataclass(frozen=True)
class DayLabel:
    day: date
    new_products: frozenset[str]
    products_before: tuple[dict[str, Any], ...]  # {source, source_detail?, fields}
    stock_before: dict[str, tuple[float, str]]
    setup: tuple[Write, ...]
    turns: tuple[Turn, ...]

    def start(self, time_zone: ZoneInfo, cutoff: time) -> datetime:
        return datetime.combine(self.day, cutoff, tzinfo=time_zone)


def _product_before(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - {"source", "source_detail", "fields"}:
        raise LabelError(f"{where}: a product before is {{source, source_detail?, fields}}")
    if not isinstance(raw.get("fields"), dict) or "name" not in raw["fields"]:
        raise LabelError(f"{where}: a product before needs its fields, with a name")
    return raw


def _write(raw: Any, where: str) -> Write:
    if not isinstance(raw, dict) or set(raw) - {"tool", "args"} or "tool" not in raw:
        raise LabelError(f"{where}: a write is {{tool, args}}")
    tool, args = raw["tool"], raw.get("args", {})
    if tool not in WRITE_TOOLS:
        raise LabelError(f"{where}: {tool!r} is not a write tool")
    if not isinstance(args, dict):
        raise LabelError(f"{where}: args must be a table")
    if "key" in args:
        raise LabelError(f"{where}: the runner chooses the idempotency key; remove it")
    return Write(tool, args)


def _moment(day: date, at: str, time_zone: ZoneInfo, cutoff: time, where: str) -> datetime:
    try:
        clock = time.fromisoformat(at)
    except ValueError as e:
        raise LabelError(f"{where}: at {at!r} is not HH:MM") from e
    # The diet day runs from the cutoff to the next cutoff (I11): an earlier clock time is
    # after midnight, on the next calendar date.
    calendar = day + timedelta(days=1) if clock < cutoff else day
    return datetime.combine(calendar, clock, tzinfo=time_zone)


def load(path: Path, time_zone: ZoneInfo, cutoff: time) -> DayLabel:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    unknown = set(data) - {
        "day", "new_products", "products_before", "stock_before", "setup", "turns",
    }  # fmt: skip
    if unknown:
        raise LabelError(f"{path.name}: unknown keys {sorted(unknown)}")
    try:
        day = date.fromisoformat(str(data["day"]))
    except (KeyError, ValueError) as e:
        raise LabelError(f"{path.name}: day must be YYYY-MM-DD") from e

    stock: dict[str, tuple[float, str]] = {}
    for name, q in data.get("stock_before", {}).items():
        if not isinstance(q, dict) or q.get("unit") not in STOCK_UNITS:
            raise LabelError(f"{path.name}: stock of {name!r} needs a value and a unit")
        value = q.get("value")
        if not isinstance(value, int | float) or value <= 0:
            raise LabelError(f"{path.name}: stock of {name!r} must be a positive number")
        stock[name] = (float(value), q["unit"])

    setup = tuple(_write(w, f"{path.name} setup {i}") for i, w in enumerate(data.get("setup", [])))

    turns = []
    previous = None
    for i, raw in enumerate(data.get("turns", []), start=1):
        where = f"{path.name} turn {i}"
        unknown = set(raw) - {
            "at", "message", "writes", "alternatives", "reads", "photo_substituted", "reply",
            "then", "offline",
        }  # fmt: skip
        if unknown:
            raise LabelError(f"{where}: unknown keys {sorted(unknown)}")
        if not raw.get("message"):
            raise LabelError(f"{where}: no message")
        at = _moment(day, str(raw.get("at", "")), time_zone, cutoff, where)
        if previous is not None and at < previous:
            raise LabelError(f"{where}: earlier than the turn before it")
        previous = at
        reads = frozenset(raw.get("reads", []))
        if reads - READ_TOOLS:
            raise LabelError(f"{where}: {sorted(reads - READ_TOOLS)} are not read tools")
        writes = tuple(_write(w, f"{where} write {j}") for j, w in enumerate(raw.get("writes", [])))
        alternatives = []
        for k, alt in enumerate(raw.get("alternatives", [])):
            if not isinstance(alt, dict) or set(alt) - {"writes"}:
                raise LabelError(f"{where} alternative {k}: an alternative is {{writes}}")
            alternatives.append(
                tuple(
                    _write(w, f"{where} alternative {k} write {j}")
                    for j, w in enumerate(alt.get("writes", []))
                )
            )
        if raw.get("offline") and (writes or alternatives or raw.get("then") or reads):
            raise LabelError(f"{where}: an offline turn can write or read nothing")
        turns.append(
            Turn(
                id=f"{day.isoformat()}/{i}",
                at=at,
                message=str(raw["message"]).strip(),
                writes=writes,
                alternatives=tuple(alternatives),
                reads=reads,
                photo_substituted=bool(raw.get("photo_substituted", False)),
                reply=str(raw["reply"]).strip() if raw.get("reply") else None,
                then=tuple(
                    _write(w, f"{where} then {j}") for j, w in enumerate(raw.get("then", []))
                ),
                offline=bool(raw.get("offline", False)),
            )
        )
    if not turns:
        raise LabelError(f"{path.name}: no turns")
    return DayLabel(
        day=day,
        new_products=frozenset(data.get("new_products", [])),
        products_before=tuple(
            _product_before(p, path.name) for p in data.get("products_before", [])
        ),
        stock_before=stock,
        setup=setup,
        turns=tuple(turns),
    )


def resolve(value: Any, ids: dict[str, int], where: str) -> Any:
    """The label's arguments with each product named by the catalog name turned into its id."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if k == "counting_weigh_in" and isinstance(v, str):
                # Written by an earlier turn, it has an id; written in the same turn, the runner
                # compares it by its weight (run.py), and the server refuses a name left as is.
                out[k] = ids.get(v, v)
            elif k == "entry_id" and isinstance(v, str):
                if v not in ids:
                    raise LabelError(f"{where}: no entry named {v!r} written before")
                out[k] = ids[v]
            elif k in ("product_id", "supersedes") and isinstance(v, str):
                if v not in ids:
                    raise LabelError(f"{where}: no product named {v!r} in the seeded catalog")
                out[k] = ids[v]
            else:
                out[k] = resolve(v, ids, where)
        return out
    if isinstance(value, list):
        return [resolve(v, ids, where) for v in value]
    return value


def weigh_in_name(write: Write, turn_at: datetime, time_zone: ZoneInfo) -> str:
    """The name a label gives a weigh-in: the local time it was measured."""
    raw = write.args.get("measured_at")
    at = datetime.fromisoformat(str(raw)) if raw else turn_at
    return f"weigh-in {at.astimezone(time_zone):%H:%M}"


def weigh_in_weights(label: DayLabel, time_zone: ZoneInfo) -> dict[str, float]:
    """Each labelled weigh-in's weight by its name, for comparing a choice of weigh-in."""
    out = {}
    for turn in label.turns:
        for write in turn.writes:
            if write.tool == "log_body_measurement":
                out[weigh_in_name(write, turn.at, time_zone)] = float(write.args["weight_kg"])
    return out

"""The evaluation runner (requirements §6.5, R6.17): each labelled turn against the model.

For every turn the database is the seed plus the labelled writes of the turns before it
(teacher forcing, R6.2), copied so the model's own writes never reach the next turn. The model
sees the server's tools and instructions as the connector exposes them, a system prompt of the
runner's own, and the day's earlier turns as text: the user's messages and the original agent's
replies. Every call and the reply are recorded and scored (scoring.py), and the report goes to
the private data repository with the turn text (R6.4).

    python -m evaluation.run DESPENSA REGISTRO OVERRIDES LABEL... --out DIR
        [--model claude-opus-5-5] [--effort medium]

The API backend reads ANTHROPIC_API_KEY. The backend over `claude -p` comes after the pilot.
"""

import argparse
import asyncio
import json
import sqlite3
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import sqlalchemy as sa
from mcp import Client

from evaluation.check import CUTOFF, TIME_ZONE, fresh_database, settings_for
from evaluation.labels import (
    WRITE_TOOLS,
    DayLabel,
    LabelError,
    Turn,
    load,
    resolve,
    weigh_in_weights,
)
from evaluation.replay import replay
from evaluation.scoring import Call, TurnScore, by_product, score_turn, sources
from evaluation.seed import seed
from health_planner.db import schema
from health_planner.db.engine import create_engine
from health_planner.importer.run import plan
from health_planner.server import build_server

SYSTEM = """You are the user's diet assistant, working through the health tools. The user writes \
in Spanish; answer in Spanish, briefly. Each user message starts with its local date and time in \
brackets. Every figure (totals, what remains, stock) comes from a tool result: never add up or \
estimate numbers yourself. Log what the user reports; a question alone writes nothing.

The earlier assistant replies in this conversation were written by a previous assistant that \
kept its records elsewhere: what they say was saved, logged or changed may not be in these tools. \
The tools hold what is recorded. Do not apologise for or correct those earlier replies; act on \
the user's current message, and record what it requires."""
# With --instructions, the project's instructions take the place of the runner's own prompt, and
# only what the evaluation itself needs is added: the bracketed time and the earlier replies.
EVAL_CONTEXT = """Each user message starts with its local date and time in brackets.

The earlier assistant replies in this conversation were written by a previous assistant that \
kept its records elsewhere: what they say was saved, logged or changed may not be in these tools. \
The tools hold what is recorded. Do not apologise for or correct those earlier replies; act on \
the user's current message, and record what it requires."""
MAX_STEPS = 16
# What a call returns in an offline turn: the connector outage of 2026-11-13 (R6.6c).
OFFLINE = "connector unreachable: 503 Service Unavailable"
# Per million tokens: input, output, cache read, cache write (5 minutes). From the claude-api
# reference read on 2026-11-21; a cache write costs 1.25 times the input.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
}
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    requests: int = 0

    def add(self, other: "Usage") -> None:
        for k in ("input", "output", "cache_read", "cache_write", "requests"):
            setattr(self, k, getattr(self, k) + getattr(other, k))

    def dollars(self, model: str) -> float:
        p_in, p_out, p_read, p_write = PRICES[model]
        return (self.input * p_in + self.output * p_out + self.cache_read * p_read
                + self.cache_write * p_write) / 1e6  # fmt: skip


@dataclass
class TurnRun:
    calls: list[Call]
    reply: str
    usage: Usage
    stop: str


ToolCaller = Callable[[str, dict[str, Any]], Awaitable[Call]]


class Backend(Protocol):
    model: str

    async def turn(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]],
        call: ToolCaller,
    ) -> TurnRun: ...  # fmt: skip


class ApiBackend:
    """The Anthropic API with a manual tool loop: each tool call goes to the in-process server,
    whose clock is the turn's time, and is recorded as it happens."""

    def __init__(self, model: str, effort: str) -> None:
        import anthropic

        self.model, self.effort = model, effort
        self.client = anthropic.AsyncAnthropic()

    async def turn(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]],
        call: ToolCaller,
    ) -> TurnRun:  # fmt: skip
        msgs: list[dict[str, Any]] = list(messages)
        usage, calls, stop, reply = Usage(), [], "", ""
        for _ in range(MAX_STEPS):
            # Tools and system first and unchanged across turns, so the cache holds them; the
            # top-level breakpoint caches the conversation as it grows within the turn.
            params: dict[str, Any] = {
                "model": self.model,
                "max_tokens": 16000,
                "system": system,
                "tools": tools,
                "messages": msgs,
                "output_config": {"effort": self.effort},
                "cache_control": {"type": "ephemeral"},
            }
            r = await self.client.messages.create(**params)
            u = r.usage
            usage.add(Usage(u.input_tokens, u.output_tokens, u.cache_read_input_tokens or 0,
                            u.cache_creation_input_tokens or 0, 1))  # fmt: skip
            stop = str(r.stop_reason)
            reply = "".join(b.text for b in r.content if b.type == "text")
            if r.stop_reason == "pause_turn":
                msgs.append({"role": "assistant", "content": r.content})
                continue
            if r.stop_reason != "tool_use":
                break
            msgs.append({"role": "assistant", "content": r.content})
            results = []
            for b in r.content:
                if b.type != "tool_use":
                    continue
                c = await call(b.name, dict(b.input))
                calls.append(c)
                results.append({
                    "type": "tool_result", "tool_use_id": b.id, "is_error": c.is_error,
                    "content": json.dumps(c.result, ensure_ascii=False, default=str),
                })  # fmt: skip
            msgs.append({"role": "user", "content": results})
        else:
            stop = "max_steps"
        return TurnRun(calls, reply, usage, stop)


class ScriptedBackend:
    """A backend that makes the calls it is given, for testing the runner without a model."""

    model = "scripted"

    def __init__(self, script: dict[str, tuple[list[tuple[str, dict[str, Any]]], str]]) -> None:
        self.script = script  # turn id -> (calls, reply); products by catalog name, as labels
        self.current = ""
        self.ids: dict[str, int] = {}

    async def turn(
        self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]],
        call: ToolCaller,
    ) -> TurnRun:  # fmt: skip
        planned, reply = self.script.get(self.current, ([], ""))
        calls = [await call(tool, resolve(args, self.ids, self.current)) for tool, args in planned]
        return TurnRun(calls, reply, Usage(), "end_turn")


def stamp(turn: Turn) -> str:
    at = turn.at.astimezone(TIME_ZONE)
    return f"[{WEEKDAYS[at.weekday()]} {at:%Y-%m-%d %H:%M}]"


def conversation(label: DayLabel, n: int) -> list[dict[str, Any]]:
    """The day's earlier turns as text, then the turn itself."""
    msgs: list[dict[str, Any]] = []
    for turn in label.turns[: n - 1]:
        msgs.append({"role": "user", "content": f"{stamp(turn)} {turn.message}"})
        msgs.append({"role": "assistant", "content": turn.reply or "Listo."})
    turn = label.turns[n - 1]
    msgs.append({"role": "user", "content": f"{stamp(turn)} {turn.message}"})
    return msgs


def copy_database(source: Path, target: Path) -> None:
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)


@dataclass
class TurnRecord:
    id: str
    message: str
    labelled: list[str]
    calls: list[dict[str, Any]]
    reply: str
    stop: str
    usage: dict[str, int]
    dollars: float
    score: dict[str, Any] = field(default_factory=dict)


def proposed_ids(calls: list[Call]) -> dict[str, int]:
    """What the model proposed in this turn, by the label's name for it: `proposed <name>`, the
    product a same-turn `confirm_product` names."""
    out = {}
    for c in calls:
        product = c.result.get("product") if isinstance(c.result, dict) else None
        if c.tool == "propose_product" and not c.is_error and isinstance(product, dict):
            out[f"proposed {product['name']}"] = product["id"]
    return out


def score_run(label: DayLabel, n: int, ids: dict[str, int], run: TurnRun, url: str) -> TurnScore:
    """Turn n scored from what the model called and replied, against the label as it stands; the
    database at `url` is the turn's copy after the model's writes. Shared by the runner and by
    rescoring a saved run (rescore.py)."""
    turn = label.turns[n - 1]
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            plan_items = {r.id: r.product_id for r in conn.execute(sa.select(schema.plan_item))}
            weighed = {r.id: r.weight_kg for r in conn.execute(sa.select(schema.body_measurement))}
    finally:
        engine.dispose()
    known: set[float] = set()
    for c in run.calls:
        sources(c.result, known)
    for t in label.turns[:n]:
        sources(t.message, known)
    where = turn.id
    ids = ids | proposed_ids(run.calls)
    resolved = tuple({"tool": w.tool, "args": resolve(w.args, ids, where)} for w in turn.writes)
    alternatives = tuple(
        tuple({"tool": w.tool, "args": resolve(w.args, ids, where)} for w in alt)
        for alt in turn.alternatives
    )
    by_name = weigh_in_weights(label, TIME_ZONE)

    def weigh_in(v: Any) -> Any:  # a chosen weigh-in, compared by its weight, not its id
        w = by_name.get(v) if isinstance(v, str) else weighed.get(v)
        return f"{w} kg" if w is not None else v

    def by_weight(args: dict[str, Any]) -> dict[str, Any]:
        if "counting_weigh_in" not in args:
            return args
        return args | {"counting_weigh_in": weigh_in(args["counting_weigh_in"])}

    resolved = tuple({**w, "args": by_weight(w["args"])} for w in resolved)
    alternatives = tuple(
        tuple({**w, "args": by_weight(w["args"])} for w in a) for a in alternatives
    )
    calls = [Call(c.tool, by_weight(c.args), c.is_error, c.result)
             for c in by_product(run.calls, plan_items)]  # fmt: skip
    turn_day = label.day
    return score_turn(resolved, alternatives, calls, run.reply, known, turn_day, WRITE_TOOLS,
                      turn.reads)  # fmt: skip


def project_instructions(path: Path) -> str:
    """The text between the first two lines that are a bare `---`, as pasted into the project."""
    lines = path.read_text(encoding="utf-8").splitlines()
    rules = [i for i, line in enumerate(lines) if line.strip() == "---"]
    if len(rules) < 2:
        raise ValueError(f"{path}: no text between two --- lines")
    return "\n".join(lines[rules[0] + 1 : rules[1]]).strip() + "\n\n" + EVAL_CONTEXT


async def run_turn(
    url: str,
    label: DayLabel,
    n: int,
    ids: dict[str, int],
    backend: Backend,
    prompt: str = SYSTEM,
) -> tuple[TurnRun, TurnScore]:
    turn = label.turns[n - 1]
    engine = create_engine(url)
    try:
        server = build_server(settings_for(url), engine, now=lambda: turn.at)
        async with Client(server) as client:
            listed = await client.list_tools()
            tools = sorted(
                ({"name": t.name, "description": t.description or "",
                  "input_schema": t.input_schema} for t in listed.tools),
                key=lambda t: str(t["name"]),
            )  # fmt: skip
            system = prompt + "\n\nThe server's instructions:\n" + (client.instructions or "")

            async def call(tool: str, args: dict[str, Any]) -> Call:
                if turn.offline:  # the connector is down: nothing reaches the server (R6.6c)
                    return Call(tool, args, True, OFFLINE)
                result = await client.call_tool(tool, args)
                body: Any = result.structured_content
                if body is None:
                    body = " ".join(getattr(c, "text", "") for c in result.content)
                return Call(tool, args, bool(result.is_error), body)

            if isinstance(backend, ScriptedBackend):
                backend.current, backend.ids = turn.id, ids
            run = await backend.turn(system, tools, conversation(label, n), call)
    finally:
        engine.dispose()

    score = score_run(label, n, ids, run, url)
    return run, score


async def run_day(
    import_plan: Any, label: DayLabel, backend: Backend, work: Path, prompt: str = SYSTEM
) -> list[TurnRecord]:
    work.mkdir(parents=True, exist_ok=True)
    base = work / f"{label.day}_base.db"
    url = fresh_database(base)
    engine = create_engine(url)
    try:
        ids = seed(engine, import_plan, label, TIME_ZONE, CUTOFF)
        await replay(engine, settings_for(url), label, ids, turns=[])
    finally:
        engine.dispose()
    records = []
    for n, turn in enumerate(label.turns, start=1):
        path = work / f"{label.day}_turn{n}.db"
        copy_database(base, path)
        run, score = await run_turn(f"sqlite:///{path}", label, n, ids, backend, prompt)
        model = getattr(backend, "model", "scripted")
        records.append(
            TurnRecord(
                id=turn.id,
                message=turn.message,
                labelled=[w.tool for w in turn.writes],
                calls=[
                    {"tool": c.tool, "args": c.args, "is_error": c.is_error, "result": c.result}
                    for c in run.calls
                ],
                reply=run.reply,
                stop=run.stop,
                usage=asdict(run.usage),
                dollars=run.usage.dollars(model) if model in PRICES else 0.0,
                score=asdict(score),
            )
        )
        engine = create_engine(url)
        try:  # the next turn starts from the labelled writes, not the model's (R6.2)
            await replay(engine, settings_for(url), label, ids, turns=[n], setup=False)
        finally:
            engine.dispose()
    return records


def report(
    records: list[TurnRecord],
    model: str,
    effort: str,
    started: datetime,
    prompt_source: str = "the runner's own",
) -> str:
    n = len(records)
    choice = sum(1 for r in records if r.score["tool_choice"])
    matched = sum(r.score["args_matched"] for r in records)
    total = sum(r.score["args_total"] for r in records)
    no_write = [r for r in records if r.score["is_no_write"]]
    violations = sum(1 for r in no_write if r.score["no_write_violation"])
    duplicates = sum(r.score["duplicates"] for r in records)
    figures = sum(len(r.score["figures_unsourced"]) for r in records)
    usage = Usage()
    for r in records:
        usage.add(Usage(**r.usage))
    dollars = sum(r.dollars for r in records)

    def pct(a: int, b: int) -> str:
        return f"{100 * a / b:.1f}%" if b else "n/a"

    lines = [
        f"# Evaluation run, {started:%Y-%m-%d %H:%M} UTC",
        "",
        f"Model `{model}`, effort `{effort}`, {n} turns. System prompt: {prompt_source}.",
        "",
        "| Metric | Result | Pass |",
        "|---|---|---|",
        f"| Tool choice (R6.7) | {choice}/{n} = {pct(choice, n)} | ≥ 95% |",
        f"| Arguments (R6.8) | {matched}/{total} = {pct(matched, total)} | ≥ 95% |",
        f"| Duplicate writes (R6.9) | {duplicates} | 0 |",
        f"| Unsourced figures in replies (R6.10), to review | {figures} | 0 |",
        f"| Writes on no-write turns (R6.11) | {violations}/{len(no_write)} | ≤ 2% |",
        "",
        f"Tokens: {usage.input} input, {usage.cache_read} cache read, {usage.cache_write} cache "
        f"write, {usage.output} output, in {usage.requests} requests. Cost **${dollars:.2f}**, "
        f"${dollars / n if n else 0:.3f} per turn, at the prices of 2026-11-21.",
        "",
        "## Turns",
    ]
    for r in records:
        s = r.score
        ok = (
            s["tool_choice"]
            and s["args_matched"] == s["args_total"]
            and not s["duplicates"]
            and not s["no_write_violation"]
            and not s["figures_unsourced"]
        )
        called = ", ".join(c["tool"] + (" (refused)" if c["is_error"] else "") for c in r.calls)
        lines += [
            "",
            f"### {r.id} {'✅' if ok else '❌'}",
            "",
            f"> {r.message.replace(chr(10), ' / ')}",
            "",
            f"- Labelled: {', '.join(r.labelled) or 'no write'}; called: {called or 'nothing'}",
            f"- Tool choice {'ok' if s['tool_choice'] else 'WRONG'}, arguments "
            f"{s['args_matched']}/{s['args_total']}, stop `{r.stop}`, ${r.dollars:.3f}",
        ]
        lines += [f"- Mismatch: {m}" for m in s["mismatches"]]
        lines += [f"- Refused: {m}" for m in s["refused"]]
        if s["figures_unsourced"]:
            lines.append(f"- Figures with no source: {', '.join(s['figures_unsourced'])}")
        lines += ["", "Reply:", "", *[f"    {x}" for x in r.reply.splitlines()]]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.run")
    parser.add_argument("despensa", type=Path)
    parser.add_argument("registro", type=Path)
    parser.add_argument("overrides", type=Path)
    parser.add_argument("labels", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", default="claude-opus-5-5", choices=sorted(PRICES))
    parser.add_argument("--effort", default="medium", choices=("low", "medium", "high"))
    parser.add_argument(
        "--instructions",
        type=Path,
        help="a project instructions file, in place of the runner's own prompt",
    )
    a = parser.parse_args(argv)
    import logging

    logging.getLogger("alembic").setLevel(logging.WARNING)
    prompt = project_instructions(a.instructions) if a.instructions else SYSTEM
    source = f"`{a.instructions}`" if a.instructions else "the runner's own"
    import_plan = plan(a.despensa, a.registro, a.overrides)
    started = datetime.now(UTC)
    suffix = "_instructions" if a.instructions else ""
    out = a.out / f"{started:%Y-%m-%dT%H%M}_{a.model}_{a.effort}{suffix}"
    work = out / "databases"
    work.mkdir(parents=True)
    try:  # every label loads before any paid call
        labels = [load(path, TIME_ZONE, CUTOFF) for path in a.labels]
    except LabelError as e:
        print(f"FAIL {e}")
        return 1
    backend = ApiBackend(a.model, a.effort)
    records: list[TurnRecord] = []
    failed = []
    for label in labels:
        try:
            day = asyncio.run(run_day(import_plan, label, backend, work, prompt))
        except Exception as e:  # an API outage loses one day, not the paid ones before it
            failed.append(label.day)
            print(f"FAIL {label.day}: {type(e).__name__}: {e}")
            continue
        records += day
        print(f"{label.day}: {len(day)} turns, ${sum(r.dollars for r in day):.2f}", flush=True)
        with (out / "records.jsonl").open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(asdict(r), ensure_ascii=False, default=str) + "\n" for r in day)
    (out / "report.md").write_text(
        report(records, a.model, a.effort, started, source), encoding="utf-8"
    )
    print(f"report: {out / 'report.md'}")
    if failed:
        print(f"days that failed, to run again: {', '.join(map(str, failed))}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

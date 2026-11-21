"""Replication checks on the host (requirements R5.15, R5.16).

Two jobs run inside the server process, on the only machine that mounts the live database:

- **daily**: the replica holds every transaction the local database has (`litestream status`
  against `litestream ltx`);
- **weekly**: the production replica restores into a temporary file, passes
  `PRAGMA integrity_check`, and has the same revision and row counts as the live database.

Each job pings a dead-man's switch with pass or fail only, never data. The log line carries
counts and transaction IDs, which are not health data (R5.18).
"""

import asyncio
import json
import logging
import os
import sqlite3
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2

from health_planner.db import schema as t

log = logging.getLogger("health_planner.ops")

LITESTREAM_CONFIG = "/app/deploy/litestream.yml"
COMMAND_TIMEOUT_S = 300.0
RETRY_AFTER_S = 15.0
TICK_S = 300.0
SUNDAY = 6

# (exit code, stdout) of a command; injectable so tests run without Litestream.
Runner = Callable[[list[str]], Awaitable[tuple[int, str]]]


@dataclass(frozen=True)
class Job:
    name: str
    at: time
    weekday: int | None  # None: every day


DAILY = Job("daily", time(8, 0), None)
WEEKLY = Job("weekly", time(9, 0), SUNDAY)
JOBS = (DAILY, WEEKLY)


@dataclass(frozen=True)
class OpsSettings:
    database_path: str
    ping_urls: dict[str, str]  # job name -> the switch's ping URL (a secret)
    time_zone: ZoneInfo
    state_path: str  # last run per job, on the volume so a restart does not repeat a job

    @classmethod
    def from_env(cls, time_zone: ZoneInfo) -> "OpsSettings | None":
        """Production sets both ping URLs; anywhere else the jobs stay off."""
        daily, weekly = os.environ.get("HC_PING_DAILY"), os.environ.get("HC_PING_WEEKLY")
        if not (daily and weekly) or os.environ.get("REPLICATION", "on") == "off":
            return None
        database_path = os.environ["DATABASE_PATH"]
        return cls(
            database_path=database_path,
            ping_urls={DAILY.name: daily, WEEKLY.name: weekly},
            time_zone=time_zone,
            state_path=str(Path(database_path).parent / ".ops_state.json"),
        )


@dataclass(frozen=True)
class Result:
    ok: bool
    detail: dict[str, object]


# Schedule ----------------------------------------------------------------------------------


def last_slot(job: Job, now: datetime) -> datetime:
    """The most recent time at or before `now` when the job was due, in `now`'s zone."""
    slot = now.replace(hour=job.at.hour, minute=job.at.minute, second=0, microsecond=0)
    if job.weekday is None:
        return slot if slot <= now else slot - timedelta(days=1)
    slot -= timedelta(days=(now.weekday() - job.weekday) % 7)
    return slot if slot <= now else slot - timedelta(days=7)


def due(job: Job, now: datetime, last_run: datetime | None) -> bool:
    return last_run is None or last_run < last_slot(job, now)


def read_state(path: str) -> dict[str, datetime]:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {name: datetime.fromisoformat(value) for name, value in raw.items()}


def write_state(path: str, state: dict[str, datetime]) -> None:
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps({name: value.isoformat() for name, value in state.items()}))
    tmp.replace(path)


# Checks ------------------------------------------------------------------------------------


async def run_command(argv: list[str]) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), COMMAND_TIMEOUT_S)
    except TimeoutError:
        process.kill()
        await process.wait()
        return 124, "timed out"
    return process.returncode or 0, stdout.decode(errors="replace")


def parse_local_txid(status_output: str, database_path: str) -> int | None:
    """`litestream status`: database, status, local txid, wal size. None unless status is ok."""
    for line in status_output.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] == database_path:
            return int(fields[2], 16) if fields[1] == "ok" else None
    return None


def parse_replica_txid(ltx_output: str) -> int | None:
    """`litestream ltx`: level, min txid, max txid, size, created; the highest max txid."""
    txids = [
        int(fields[2], 16)
        for fields in (line.split() for line in ltx_output.splitlines())
        if len(fields) >= 3 and fields[0].isdigit()
    ]
    return max(txids, default=None)


async def check_replication(database_path: str, run: Runner) -> Result:
    config = ["-config", LITESTREAM_CONFIG]
    _, status = await run(["litestream", "status", *config])
    _, ltx = await run(["litestream", "ltx", *config, database_path])
    local, replica = parse_local_txid(status, database_path), parse_replica_txid(ltx)
    ok = local is not None and replica is not None and replica >= local
    return Result(ok, {"local_txid": local, "replica_txid": replica})


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        name: conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]  # noqa: S608 - schema names
        for name in t.metadata.tables
    }


def read_database(path: str) -> tuple[str, str, dict[str, int]]:
    """Integrity, Alembic revision and row counts, read only."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        revision = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        return integrity, revision, table_counts(conn)
    finally:
        conn.close()


async def check_restore(database_path: str, run: Runner) -> Result:
    _, live_revision, live_counts = read_database(database_path)
    with tempfile.TemporaryDirectory() as tmp:
        restored = str(Path(tmp) / "restored.db")
        code, _ = await run(
            [
                "litestream",
                "restore",
                "-config",
                LITESTREAM_CONFIG,
                "-o",
                restored,
                "-integrity-check",
                "full",
                database_path,
            ]
        )
        if code != 0:
            return Result(False, {"restore_exit": code})
        integrity, revision, counts = read_database(restored)
    ok = integrity == "ok" and revision == live_revision and counts == live_counts
    return Result(
        ok,
        {
            "integrity": integrity,
            "revision_matches": revision == live_revision,
            "rows_restored": sum(counts.values()),
            "rows_live": sum(live_counts.values()),
            "tables_differing": sorted(n for n in live_counts if counts.get(n) != live_counts[n]),
        },
    )


CHECKS: dict[str, Callable[[str, Runner], Awaitable[Result]]] = {
    DAILY.name: check_replication,
    WEEKLY.name: check_restore,
}


async def run_job(
    name: str,
    settings: OpsSettings,
    http: httpx2.AsyncClient,
    run: Runner = run_command,
    retry_after_s: float = RETRY_AFTER_S,
) -> bool:
    """Run one check, retrying once (a write may land between the two reads), then ping."""
    check = CHECKS[name]
    try:
        result = await check(settings.database_path, run)
        if not result.ok:
            await asyncio.sleep(retry_after_s)
            result = await check(settings.database_path, run)
    except Exception as exc:  # any failure is a failed check, reported, never silent
        result = Result(False, {"error": type(exc).__name__})
    log.info(json.dumps({"event": "ops_check", "job": name, "ok": result.ok, **result.detail}))
    url = settings.ping_urls[name]
    try:
        await http.get(url if result.ok else f"{url}/fail", timeout=10.0)
    except httpx2.HTTPError as exc:
        # The switch then alerts on the missing ping, which is the point of it.
        log.info(json.dumps({"event": "ops_ping_failed", "job": name, "error": type(exc).__name__}))
    return result.ok


async def run_forever(
    settings: OpsSettings,
    http: httpx2.AsyncClient,
    now: Callable[[], datetime] | None = None,
) -> None:
    clock = now or (lambda: datetime.now(settings.time_zone))
    while True:
        state = read_state(settings.state_path)
        for job in JOBS:
            current = clock()
            if due(job, current, state.get(job.name)):
                await run_job(job.name, settings, http)
                state[job.name] = current
                write_state(settings.state_path, state)
        await asyncio.sleep(TICK_S)

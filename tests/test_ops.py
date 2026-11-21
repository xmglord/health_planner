"""Replication checks (R5.15, R5.16) without Litestream: its output is the one measured on the
production machine on 2026-11-20, and restore is a file copy."""

import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2
import pytest

from health_planner import ops
from health_planner.db import schema as t

pytestmark = pytest.mark.anyio

MX = ZoneInfo("America/Mexico_City")
DB = "/data/health_planner.db"
STATUS = """database                 status  local txid        wal size
/data/health_planner.db  ok      0000000000000006  25 kB
"""
LTX = """level  min_txid          max_txid          size  created
1      0000000000000001  0000000000000004  9000  2026-11-21T02:10:00Z
0      0000000000000005  0000000000000005  1193  2026-11-21T02:44:09Z
0      0000000000000006  0000000000000006  191   2026-11-21T02:44:09Z
"""


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=MX)


# Schedule ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("job", "now", "slot"),
    [
        (ops.DAILY, "2026-11-20 09:00", "2026-11-20 08:00"),
        (ops.DAILY, "2026-11-20 07:59", "2026-11-19 08:00"),
        (ops.WEEKLY, "2026-11-22 09:00", "2026-11-22 09:00"),  # a Sunday, at the slot
        (ops.WEEKLY, "2026-11-22 08:59", "2026-11-15 09:00"),
        (ops.WEEKLY, "2026-11-20 12:00", "2026-11-15 09:00"),  # a Friday
    ],
)
def test_last_slot(job: ops.Job, now: str, slot: str) -> None:
    assert ops.last_slot(job, at(now)) == at(slot)


def test_due_runs_once_per_slot_and_catches_up() -> None:
    assert ops.due(ops.DAILY, at("2026-11-20 08:30"), None)  # never ran
    assert not ops.due(ops.DAILY, at("2026-11-20 09:00"), at("2026-11-20 08:05"))
    assert ops.due(ops.DAILY, at("2026-11-21 08:00"), at("2026-11-20 08:05"))
    # The machine was down on Sunday: the weekly job runs at the next start.
    assert ops.due(ops.WEEKLY, at("2026-11-23 15:00"), at("2026-11-15 09:01"))


def test_state_survives_a_restart_and_a_bad_file(tmp_path: Path) -> None:
    path = str(tmp_path / ".ops_state.json")
    assert ops.read_state(path) == {}
    ops.write_state(path, {"daily": at("2026-11-20 08:00")})
    assert ops.read_state(path) == {"daily": at("2026-11-20 08:00")}
    Path(path).write_text("not json")
    assert ops.read_state(path) == {}


# Daily: replication ------------------------------------------------------------------------


def test_parse_litestream_output() -> None:
    assert ops.parse_local_txid(STATUS, DB) == 6
    assert ops.parse_local_txid(STATUS.replace(" ok ", " err "), DB) is None
    assert ops.parse_local_txid(STATUS, "/data/other.db") is None
    assert ops.parse_replica_txid(LTX) == 6
    assert ops.parse_replica_txid(LTX.splitlines()[0]) is None


def fake_litestream(status: str, ltx: str) -> ops.Runner:
    async def run(argv: list[str]) -> tuple[int, str]:
        return 0, status if argv[1] == "status" else ltx

    return run


@pytest.mark.parametrize(
    ("ltx", "ok"),
    [
        (LTX, True),
        ("\n".join(LTX.splitlines()[:-1]), False),  # the replica is one transaction behind
        ("level  min_txid  max_txid  size  created\n", False),  # an empty replica
    ],
)
async def test_check_replication(ltx: str, ok: bool) -> None:
    result = await ops.check_replication(DB, fake_litestream(STATUS, ltx))
    assert result.ok is ok


# Weekly: restore ---------------------------------------------------------------------------


@pytest.fixture
def live_db(tmp_path: Path) -> str:
    path = str(tmp_path / "live.db")
    conn = sqlite3.connect(path)
    for name in t.metadata.tables:
        conn.execute(f'CREATE TABLE "{name}" (x)')
    conn.execute("CREATE TABLE alembic_version (version_num TEXT)")
    conn.execute("INSERT INTO alembic_version VALUES ('0001')")
    first = next(iter(t.metadata.tables))
    conn.executemany(f'INSERT INTO "{first}" VALUES (?)', [(1,), (2,)])  # noqa: S608
    conn.commit()
    conn.close()
    return path


def fake_restore(live_db: str, drop_a_row: bool = False, exit_code: int = 0) -> ops.Runner:
    async def run(argv: list[str]) -> tuple[int, str]:
        assert argv[:2] == ["litestream", "restore"]
        out = argv[argv.index("-o") + 1]
        shutil.copy(live_db, out)
        if drop_a_row:
            conn = sqlite3.connect(out)
            conn.execute(f'DELETE FROM "{next(iter(t.metadata.tables))}" WHERE x = 2')  # noqa: S608
            conn.commit()
            conn.close()
        return exit_code, ""

    return run


async def test_restore_matches_the_live_database(live_db: str) -> None:
    result = await ops.check_restore(live_db, fake_restore(live_db))
    assert result.ok
    assert result.detail["rows_restored"] == result.detail["rows_live"] == 2


async def test_restore_with_a_missing_row_fails(live_db: str) -> None:
    result = await ops.check_restore(live_db, fake_restore(live_db, drop_a_row=True))
    assert not result.ok
    assert result.detail["tables_differing"] == [next(iter(t.metadata.tables))]


async def test_restore_that_exits_with_an_error_fails(live_db: str) -> None:
    result = await ops.check_restore(live_db, fake_restore(live_db, exit_code=1))
    assert not result.ok


# The switch --------------------------------------------------------------------------------


@pytest.mark.parametrize(("ltx", "suffix"), [(LTX, ""), ("", "/fail")])
async def test_run_job_pings_pass_or_fail_only(
    ltx: str, suffix: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200)

    settings = ops.OpsSettings(
        database_path=DB,
        ping_urls={"daily": "https://hc.example.test/d", "weekly": "https://hc.example.test/w"},
        time_zone=MX,
        state_path=str(tmp_path / "state.json"),
    )
    caplog.set_level("INFO")
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle)) as http:
        ok = await ops.run_job(
            "daily", settings, http, run=fake_litestream(STATUS, ltx), retry_after_s=0
        )
    assert ok is (suffix == "")
    assert [str(r.url) for r in seen] == [f"https://hc.example.test/d{suffix}"]
    assert seen[0].method == "GET"
    assert seen[0].content == b""  # pass or fail only, never data (R5.16)
    assert any('"event": "ops_check"' in r.getMessage() for r in caplog.records)


async def test_an_exception_is_a_failed_check(tmp_path: Path) -> None:
    async def broken(argv: list[str]) -> tuple[int, str]:
        raise OSError("litestream missing")

    urls: list[str] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        urls.append(str(request.url))
        return httpx2.Response(200)

    settings = ops.OpsSettings(DB, {"daily": "https://hc.example.test/d"}, MX, "unused")
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handle)) as http:
        assert not await ops.run_job("daily", settings, http, run=broken, retry_after_s=0)
    assert urls == ["https://hc.example.test/d/fail"]

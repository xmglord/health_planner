"""The request log names the tool of a tools/call and nothing from other methods' names (R5.18)."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from health_planner.request_log import (
    RequestLog,
    keep_on_disk,
    kept_files,
    log_refusal,
    report,
    summarize,
)


@pytest.fixture
def client() -> TestClient:
    async def ok(request: object) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/mcp", ok, methods=["POST"])])
    app.add_middleware(RequestLog)
    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "name", "tool"),
    [
        ("tools/call", "log_intake", "log_intake"),
        ("resources/read", "file:///private/note", None),  # a URI could carry data
        ("tools/list", None, None),
    ],
)
def test_tool_name_only_for_tools_call(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    method: str,
    name: str | None,
    tool: str | None,
) -> None:
    caplog.set_level("INFO", logger="health_planner.request")
    headers = {"mcp-method": method} | ({"mcp-name": name} if name else {})
    client.post("/mcp?code=secret", headers=headers)
    line = json.loads(caplog.records[-1].getMessage())
    assert line["tool"] == tool
    assert line["mcp_method"] == method
    assert line["path"] == "/mcp"  # never the query string


def test_refusal_logs_the_code_only(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="health_planner.request")
    log_refusal("log_intake", "invalid_argument")
    assert json.loads(caplog.records[-1].getMessage()) == {
        "event": "tool_refused",
        "tool": "log_intake",
        "code": "invalid_argument",
    }


def test_kept_on_disk_with_time(
    tmp_path: Path, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="health_planner.request")  # the server sets INFO at start
    path = tmp_path / "logs" / "requests.jsonl"
    handler = keep_on_disk(str(path), 35)
    try:
        client.post("/mcp", headers={"mcp-method": "tools/call", "mcp-name": "get_day"})
    finally:
        logging.getLogger("health_planner.request").removeHandler(handler)
        handler.close()
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert line["tool"] == "get_day"
    assert datetime.fromisoformat(line["ts"]).tzinfo is not None
    assert kept_files(str(path)) == [path]


def _line(ts: str, **fields: object) -> str:
    return json.dumps({"ts": ts, **fields})


def test_summarize_per_tool() -> None:
    lines = [
        _line(
            "2026-01-02T10:00:00+00:00",
            event="request",
            tool="get_day",
            status=200,
            duration_ms=float(ms),
        )
        for ms in range(1, 21)
    ] + [
        _line(
            "2026-01-02T10:00:00+00:00",
            event="request",
            tool="log_intake",
            status=200,
            duration_ms=2500.0,
        ),
        _line(
            "2026-01-02T10:00:00+00:00",
            event="tool_refused",
            tool="log_intake",
            code="unit_not_convertible",
        ),
        _line(
            "2026-01-01T10:00:00+00:00",
            event="request",
            tool="recount",
            status=200,
            duration_ms=1.0,
        ),
        _line("2026-01-02T10:00:00+00:00", event="request", tool=None, status=200, duration_ms=1.0),
        "not json",
    ]
    stats = summarize(lines, since=datetime(2026, 1, 2, tzinfo=UTC))
    assert set(stats) == {"get_day", "log_intake"}
    assert stats["get_day"].p95() == 19.0
    assert stats["log_intake"].refusals == {"unit_not_convertible": 1}
    text = report(stats)
    assert "unit_not_convertible 1" in text
    assert "all tools: 21 calls" in text

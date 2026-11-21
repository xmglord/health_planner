"""The request log names the tool of a tools/call and nothing from other methods' names (R5.18)."""

import json

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from health_planner.request_log import RequestLog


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

"""One structured log line per request, and nothing from the request's content (R5.17).

Logged: time, method, path without its query string (which can carry authorization codes),
status, duration, the MCP method header, the tool name of a `tools/call` (its `Mcp-Name` header,
which the SDK checks against the body) and the OAuth client. Never bodies, arguments, results,
tokens or the email; `Mcp-Name` is logged only for `tools/call`, since other methods put a
resource URI there.

A tool's refusal is answered with HTTP 200, so its error code gets a line of its own, without the
message, which can quote the arguments. With REQUEST_LOG_PATH set, these lines are also kept on the
volume, one file a day, so a real-use period can be measured after the fact (R5.10, R5.21); the
host's log stream keeps only its last lines.
"""

import json
import logging
import math
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("health_planner.request")


class RequestLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            headers = dict(scope.get("headers") or [])
            user: Any = scope.get("user")
            token = getattr(user, "access_token", None)
            mcp_method = headers.get(b"mcp-method", b"").decode() or None
            tool = None
            if mcp_method == "tools/call":
                tool = headers.get(b"mcp-name", b"").decode() or None
            phone = scope.get("phone") or {}  # set by the phone API once the token is checked
            tool = phone.get("tool", tool)
            log.info(
                json.dumps(
                    {
                        "event": "request",
                        "method": scope["method"],
                        "path": scope["path"],
                        "status": status,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        "mcp_method": mcp_method,
                        "tool": tool,
                        "client_id": getattr(token, "client_id", None) or phone.get("client_id"),
                    }
                )
            )


def log_refusal(tool: str, code: str) -> None:
    log.info(json.dumps({"event": "tool_refused", "tool": tool, "code": code}))


class JsonLineFormatter(logging.Formatter):
    """Stamps each line with its time, which the host's stream adds and a file does not."""

    def format(self, record: logging.LogRecord) -> str:
        stamp = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        return json.dumps({"ts": stamp, **json.loads(record.getMessage())})


def keep_on_disk(path: str, days: int) -> TimedRotatingFileHandler:
    """Also write the request log to PATH, rotated at midnight UTC, keeping DAYS old files."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    handler = TimedRotatingFileHandler(
        path, when="midnight", backupCount=days, utc=True, encoding="utf-8"
    )
    handler.setFormatter(JsonLineFormatter())
    log.addHandler(handler)
    return handler


def kept_files(path: str) -> list[Path]:
    """The current file and its rotated copies (PATH.YYYY-MM-DD)."""
    base = Path(path)
    return sorted(base.parent.glob(base.name + ".*")) + ([base] if base.exists() else [])


@dataclass
class ToolStats:
    durations_ms: list[float] = field(default_factory=list)
    statuses: dict[int, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)

    def p95(self) -> float | None:
        """Nearest rank: the smallest duration at or above 95% of the calls."""
        if not self.durations_ms:
            return None
        ordered = sorted(self.durations_ms)
        return ordered[math.ceil(0.95 * len(ordered)) - 1]


def summarize(lines: Iterable[str], since: datetime | None = None) -> dict[str, ToolStats]:
    """Per tool: durations and statuses of its calls, and its refusals by code."""
    stats: dict[str, ToolStats] = {}
    for raw in lines:
        try:
            line = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if since is not None and datetime.fromisoformat(line["ts"]) < since:
            continue
        tool = line.get("tool")
        if not tool:
            continue
        entry = stats.setdefault(tool, ToolStats())
        if line.get("event") == "request":
            entry.durations_ms.append(float(line["duration_ms"]))
            entry.statuses[line["status"]] = entry.statuses.get(line["status"], 0) + 1
        elif line.get("event") == "tool_refused":
            entry.refusals[line["code"]] = entry.refusals.get(line["code"], 0) + 1
    return stats


def report(stats: dict[str, ToolStats]) -> str:
    """The real-use checks of requirements §7.4: p95 and maximum per tool, and the refusals."""
    rows = ["tool                   calls   p95_ms   max_ms  over_2s  non_200  refusals"]
    every: list[float] = []
    for tool in sorted(stats):
        s = stats[tool]
        every += s.durations_ms
        p95 = s.p95()
        refused = ", ".join(f"{code} {n}" for code, n in sorted(s.refusals.items())) or "-"
        rows.append(
            f"{tool:<22} {len(s.durations_ms):>5} "
            f"{p95 if p95 is not None else '-':>8} "
            f"{max(s.durations_ms, default='-'):>8} "
            f"{sum(d > 2000 for d in s.durations_ms):>8} "
            f"{sum(n for code, n in s.statuses.items() if code != 200):>8}  {refused}"
        )
    overall = ToolStats(durations_ms=every).p95()
    rows.append(f"all tools: {len(every)} calls, p95 {overall if overall is not None else '-'} ms")
    return "\n".join(rows)

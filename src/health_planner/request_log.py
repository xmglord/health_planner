"""One structured log line per request, and nothing from the request's content (R5.17).

Logged: time, method, path without its query string (which can carry authorization codes),
status, duration, the MCP method header, the tool name of a `tools/call` (its `Mcp-Name` header,
which the SDK checks against the body) and the OAuth client. Never bodies, arguments, results,
tokens or the email; `Mcp-Name` is logged only for `tools/call`, since other methods put a
resource URI there.
"""

import json
import logging
import time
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
                        "client_id": getattr(token, "client_id", None),
                    }
                )
            )

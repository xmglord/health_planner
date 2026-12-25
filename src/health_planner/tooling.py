"""What every MCP tool shares: its annotations, its idempotency key and how it refuses."""

import functools
import json
from collections.abc import Callable
from typing import Any, cast

from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel

from health_planner.domain.errors import DomainError
from health_planner.request_log import log_refusal

KEY_DESCRIPTION = (
    "Idempotency key, 8-64 characters, new for every distinct write. Repeat it only to retry the "
    "same call: the stored result comes back and nothing is written twice."
)
READ = ToolAnnotations(read_only_hint=True)
WRITE = ToolAnnotations(idempotent_hint=True, destructive_hint=False)


def refusal(error: DomainError, tool: str) -> CallToolResult:
    """An error writes nothing; the model reads the code and the message (requirements §2.1).
    The log gets the code only: the message can quote the arguments (R5.18)."""
    log_refusal(tool, error.code)
    body = {"code": error.code, "message": error.message, "details": {}}
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(body))],
        structured_content=body,
        is_error=True,
    )


def refusals[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except DomainError as error:
            return cast(R, refusal(error, fn.__name__))

    return wrapper


def payload(**arguments: Any) -> dict[str, Any]:
    return {
        k: v.model_dump(mode="json") if isinstance(v, BaseModel) else v
        for k, v in arguments.items()
    }

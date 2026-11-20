"""The MCP server: tools over the domain. Authorization is added in front of it (ADR 0005)."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated

import sqlalchemy as sa
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import Field

from health_planner.api.models import DayView
from health_planner.config import Settings
from health_planner.domain.days import diet_day
from health_planner.service.day_view import day_view

DAY_DESCRIPTION = (
    "Diet day YYYY-MM-DD. Omit for the current one, which before the cutoff is still yesterday."
)
INSTRUCTIONS = (
    "Diet backend. Every figure (totals, remaining, stock) comes from these tools; never add "
    "numbers up yourself. A day ends at the configured cutoff, not at midnight."
)


def build_server(
    settings: Settings,
    engine: sa.Engine,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    **kwargs: object,
) -> MCPServer:
    server = MCPServer(name="health-planner", instructions=INSTRUCTIONS, **kwargs)  # type: ignore[arg-type]

    def current_day() -> date:
        return diet_day(now(), settings.time_zone, settings.day_cutoff)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_day(
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
    ) -> DayView:
        """Everything about one diet day: target, plan, entries, totals with coverage, and what
        remains."""
        with engine.connect() as conn:
            return day_view(conn, day or current_day())

    return server

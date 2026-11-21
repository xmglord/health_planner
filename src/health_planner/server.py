"""The MCP server: tools over the domain. Authorization is added in front of it (ADR 0005)."""

import functools
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal, cast

import sqlalchemy as sa
from mcp.server.mcpserver import MCPServer
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from health_planner.api import models
from health_planner.api.models import DayView
from health_planner.config import Settings
from health_planner.domain.days import diet_day
from health_planner.domain.errors import DomainError
from health_planner.service import catalog, intake
from health_planner.service.day_view import day_view
from health_planner.service.writes import idempotent

DAY_DESCRIPTION = (
    "Diet day YYYY-MM-DD. Omit for the current one, which before the cutoff is still yesterday."
)
KEY_DESCRIPTION = (
    "Idempotency key, 8-64 characters, new for every distinct write. Repeat it only to retry the "
    "same call: the stored result comes back and nothing is written twice."
)
INSTRUCTIONS = (
    "Diet backend. Every figure (totals, remaining, stock) comes from these tools; never add "
    "numbers up yourself. A day ends at the configured cutoff, not at midnight. Prefer a catalog "
    "product with an estimated quantity over a free item. A label the user shows you becomes a "
    "proposed product, which the user confirms before it can be logged."
)
READ = ToolAnnotations(read_only_hint=True)
WRITE = ToolAnnotations(idempotent_hint=True, destructive_hint=False)


def refusal(error: DomainError) -> CallToolResult:
    """An error writes nothing; the model reads the code and the message (requirements §2.1)."""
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
            return cast(R, refusal(error))

    return wrapper


def payload(**arguments: Any) -> dict[str, Any]:
    return {
        k: v.model_dump(mode="json") if isinstance(v, BaseModel) else v
        for k, v in arguments.items()
    }


def build_server(
    settings: Settings,
    engine: sa.Engine,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    **kwargs: object,
) -> MCPServer:
    server = MCPServer(name="health-planner", instructions=INSTRUCTIONS, **kwargs)  # type: ignore[arg-type]
    policy = intake.Policy(confidence_threshold=settings.confidence_threshold)

    def current_day() -> date:
        return diet_day(now(), settings.time_zone, settings.day_cutoff)

    @server.tool(annotations=READ)
    def get_day(
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
    ) -> DayView:
        """Everything about one diet day: target, plan, entries, totals with coverage, and what
        remains."""
        with engine.connect() as conn:
            return day_view(conn, day or current_day())

    @server.tool(annotations=READ)
    @refusals
    def search_products(
        query: Annotated[str, Field(description="Words of the name or brand, any case or accent")],
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
        include_one_off: bool = False,
        include_proposed: bool = False,
    ) -> models.SearchResult:
        """Find catalog products, best match first. One-off and proposed products appear only
        when asked for."""
        with engine.connect() as conn:
            return catalog.search_products(conn, query, limit, include_one_off, include_proposed)

    @server.tool(annotations=WRITE)
    @refusals
    def log_intake(
        meal: models.Meal,
        items: Annotated[list[models.ItemIn], Field(min_length=1)],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        accept_low_confidence: Annotated[
            bool, Field(description="Only when the user says to keep a low-confidence estimate")
        ] = False,
    ) -> models.LogResult:
        """Log what was eaten that is not on the plan. Each dish is its own item. Prefer a
        product item; a free item is an estimate with a confidence from 0 to 1. Returns the
        recomputed day."""
        target_day = day or current_day()
        return idempotent(
            engine,
            "log_intake",
            key,
            payload(meal=meal, items=items, day=day, accept_low=accept_low_confidence),
            models.LogResult,
            lambda conn: intake.log_intake(
                conn, target_day, meal, items, accept_low_confidence, policy, now()
            ),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def correct_entry(
        entry_id: int,
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        replacement: Annotated[
            models.ItemIn | None, Field(description="The full corrected item")
        ] = None,
        remove: Annotated[bool, Field(description="Remove the entry instead")] = False,
        accept_low_confidence: bool = False,
    ) -> models.CorrectResult:
        """Correct or remove a logged entry. The old one is kept for audit and its stock comes
        back. Returns the recomputed day."""
        return idempotent(
            engine,
            "correct_entry",
            key,
            payload(
                entry_id=entry_id,
                replacement=replacement,
                remove=remove,
                accept_low=accept_low_confidence,
            ),
            models.CorrectResult,
            lambda conn: intake.correct_entry(
                conn, entry_id, replacement, remove, accept_low_confidence, policy, now()
            ),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def propose_product(
        fields: models.ProductFields,
        source: Literal["label", "generic", "third_party_db", "estimated"],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        source_detail: str | None = None,
        supersedes: Annotated[
            int | None, Field(description="A confirmed product this proposal corrects")
        ] = None,
        reason: Annotated[
            models.CorrectionReason | None,
            Field(
                description="Required with supersedes: transcription_error or missing_value fix "
                "history; label_changed keeps it (a new recipe or package size)"
            ),
        ] = None,
    ) -> models.ProposeResult:
        """Propose a product from a label, a reference table or a photo. It stays proposed
        until the user confirms it, so show the user the values first. A different flavour is a
        different product."""
        return idempotent(
            engine,
            "propose_product",
            key,
            payload(
                fields=fields,
                source=source,
                source_detail=source_detail,
                supersedes=supersedes,
                reason=reason,
            ),
            models.ProposeResult,
            lambda conn: catalog.propose_product(
                conn, fields, source, source_detail, supersedes, reason
            ),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def confirm_product(
        product_id: int,
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
    ) -> models.ConfirmResult:
        """Confirm a proposed product after the user checked its values. For a correction it
        also supersedes the old product and lists the days whose totals changed."""
        return idempotent(
            engine,
            "confirm_product",
            key,
            payload(product_id=product_id),
            models.ConfirmResult,
            lambda conn: catalog.confirm_product(conn, product_id, current_day(), now()),
        )

    return server

"""The MCP server: tools over the domain. Authorization is added in front of it (ADR 0005)."""

import functools
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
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
from health_planner.request_log import log_refusal
from health_planner.service import body, catalog, intake, inventory, plan, weight_trend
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
    "numbers up yourself. A day ends at the configured cutoff, not at midnight. For food from the "
    "user's pantry, prefer a catalog product, with an estimated quantity if it was not weighed, "
    "over a free item. Food eaten out is a free item, because a product takes stock from the "
    "pantry. A label the user shows you for something they buy becomes a proposed product, which "
    "the user confirms before it can be logged; a one-off eaten out stays a free item with the "
    "label's values. Weights the user reports are of food they are eating: log them, confirming "
    "the plan. Only when the user says they will eat later do the weights update the plan "
    "instead. Close a day only when the user asks. Save a plan only when the user explicitly "
    "accepts one you showed for meals or days still ahead; reporting food, asking a question or "
    "changing what they eat now is not acceptance."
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
        remains. A day before the backend was in use has no entries: its intake is
        legacy_summary, the total the old sheets recorded."""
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
                "history; label_changed keeps it (a new recipe or package size); recategorized "
                "changes only the category, e.g. one_off for a product no longer bought"
            ),
        ] = None,
    ) -> models.ProposeResult:
        """Propose a product from a label, a reference table or a photo. It stays proposed
        until the user confirms it, so show the user the values first. A different flavour is a
        different product. Transcribe the label as printed, on its own basis: the result shows
        the product per 100 g or 100 ml, converted here."""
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

    @server.tool(annotations=WRITE)
    @refusals
    def save_plan_template(
        day_type: models.DayTypeName,
        items: list[models.PlanLineIn],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
    ) -> models.TemplateResult:
        """Store or replace the menu of a day type: product lines per meal and placeholders.
        save_plan with only a planned_type fills a day from it. Returns the menu's totals against
        that type's target."""
        return idempotent(
            engine,
            "save_plan_template",
            key,
            payload(day_type=day_type, items=items),
            models.TemplateResult,
            lambda conn: plan.save_plan_template(conn, day_type, items, current_day(), now()),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def save_plan(
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        items: Annotated[
            list[models.PlanLineIn] | None,
            Field(description="Product lines or placeholders; omit to fill from the template"),
        ] = None,
        meal: Annotated[
            models.Meal | None, Field(description="Replace only this meal's plan")
        ] = None,
        planned_type: models.DayTypeName | None = None,
    ) -> models.PlanResult:
        """Store a day's plan, replacing its pending lines (or one meal's); confirmed lines stay.
        With planned_type and no items, the day is filled from that type's template. One day per
        call. Returns the plan and the day projected as planned."""
        target_day = day or current_day()
        return idempotent(
            engine,
            "save_plan",
            key,
            payload(day=day, items=items, meal=meal, planned_type=planned_type),
            models.PlanResult,
            lambda conn: plan.save_plan(conn, target_day, items, meal, planned_type, now()),
        )

    @server.tool(annotations=READ)
    @refusals
    def propose_plan(
        alternatives: Annotated[list[models.Alternative], Field(min_length=1)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        meal: Annotated[
            models.Meal | None,
            Field(description="The meal the alternatives replace in the projection"),
        ] = None,
        solve: Annotated[
            models.Solve | None,
            Field(description="Compute the quantities of some items instead of guessing them"),
        ] = None,
    ) -> models.ProposePlanResult:
        """Evaluate one or more candidate meals without writing: totals, the projected day,
        stock that would run short, and price when every item has one. With solve, the tool
        computes quantities so the meal meets its planned energy (and protein); never estimate
        them yourself."""
        with engine.connect() as conn:
            return plan.propose_plan(conn, day or current_day(), meal, alternatives, solve)

    @server.tool(annotations=WRITE)
    @refusals
    def confirm_planned(
        meal: models.Meal,
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        adjustments: Annotated[
            list[models.Adjustment] | None,
            Field(
                description="Measured quantities or removed lines. Lines planned in pieces or "
                "packages are confirmed as planned when not mentioned; grams and millilitres "
                "need their measured quantity"
            ),
        ] = None,
    ) -> models.LogResult:
        """Log a planned meal as eaten: the common case. Returns the recomputed day."""
        target_day = day or current_day()
        return idempotent(
            engine,
            "confirm_planned",
            key,
            payload(meal=meal, day=day, adjustments=adjustments or []),
            models.LogResult,
            lambda conn: plan.confirm_planned(
                conn, target_day, meal, adjustments or [], policy, now()
            ),
        )

    @server.tool(annotations=READ)
    @refusals
    def get_inventory(
        product_ids: Annotated[
            list[int] | None, Field(description="Omit for every product that has stock history")
        ] = None,
    ) -> models.InventoryResult:
        """Stock per product, computed from its movements, in its unit and, where defined, in
        pieces and packages. Never ask the user to weigh what is left; read it here."""
        with engine.connect() as conn:
            return inventory.get_inventory(conn, product_ids)

    @server.tool(annotations=READ)
    @refusals
    def get_shopping_list(
        from_day: date,
        to_day: date,
    ) -> models.ShoppingListResult:
        """What to buy for the pending plan of a range of days: planned minus stock, packages
        rounded up. Products with enough stock are left out."""
        with engine.connect() as conn:
            return inventory.get_shopping_list(conn, from_day, to_day)

    @server.tool(annotations=WRITE)
    @refusals
    def record_purchase(
        product_id: int,
        quantity: models.QuantityIn,
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        stated_total: Annotated[
            models.QuantityIn | None,
            Field(description="The total the user says they now have, if they say it"),
        ] = None,
    ) -> models.MovementResult:
        """Record a purchase as a movement and return the new stock. Pass stated_total when the
        user states their total ("with the one left, that's 30"), so a mismatch surfaces."""
        return idempotent(
            engine,
            "record_purchase",
            key,
            payload(product_id=product_id, quantity=quantity, stated_total=stated_total),
            models.MovementResult,
            lambda conn: inventory.record_purchase(conn, product_id, quantity, stated_total, now()),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def recount(
        product_id: int,
        counted: Annotated[
            models.CountIn, Field(description="What the user counted; 0 when none is left")
        ],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
    ) -> models.MovementResult:
        """Set stock to a counted amount by writing the difference as an adjustment; a large
        difference comes back as a warning to ask about."""
        return idempotent(
            engine,
            "recount",
            key,
            payload(product_id=product_id, counted=counted),
            models.MovementResult,
            lambda conn: inventory.recount(conn, product_id, counted, now()),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def record_stock_out(
        product_id: int,
        reason: Literal["waste", "other_use"],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        quantity: Annotated[
            models.QuantityIn | None, Field(description="Omit with all: true")
        ] = None,
        all: Annotated[bool, Field(description="Take out everything on hand")] = False,
    ) -> models.MovementResult:
        """Take stock out without eating it: thrown away, or used for someone else. Writes a
        movement, never an intake; the day's totals do not change."""
        if all == (quantity is not None):
            return cast(
                models.MovementResult,
                refusal(
                    DomainError("invalid_argument", "give a quantity or all: true"),
                    "record_stock_out",
                ),
            )
        return idempotent(
            engine,
            "record_stock_out",
            key,
            payload(product_id=product_id, reason=reason, quantity=quantity, all=all),
            models.MovementResult,
            lambda conn: inventory.record_stock_out(conn, product_id, quantity, reason, now()),
        )

    @server.tool(annotations=READ)
    @refusals
    def get_weight_trend(
        from_day: Annotated[
            date | None, Field(description="First day listed; omit for 27 days before to_day")
        ] = None,
        to_day: Annotated[
            date | None, Field(description="Last day listed; omit for the current diet day")
        ] = None,
        window_days: Annotated[
            int, Field(ge=3, le=28, description="Days in each moving average")
        ] = 7,
    ) -> models.WeightTrendResult:
        """Weigh-ins over a range of diet days with their moving average per measure (weight,
        fat, muscle, visceral fat), and the last window against the one before it, with the
        weight change per week. Days without a weigh-in average what the window has, and each
        mean says how many entered. Also the smoothed trend the target estimator uses. Read the
        figures from here; never average or subtract weigh-ins yourself."""
        last = to_day or current_day()
        first = from_day or last - timedelta(days=27)
        with engine.connect() as conn:
            return weight_trend.get_weight_trend(conn, first, last, window_days)

    @server.tool(annotations=WRITE)
    @refusals
    def log_body_measurement(
        weight_kg: Annotated[float, Field(description="30-300 kg")],
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        measured_at: Annotated[
            datetime | None, Field(description="With its time zone; omit for now")
        ] = None,
        fat_pct: Annotated[float | None, Field(description="2-70 %")] = None,
        muscle_pct: float | None = None,
        visceral_fat: float | None = None,
        condition: Annotated[
            str | None,
            Field(description="Only when it differs from the user's usual weigh-in condition"),
        ] = None,
    ) -> models.BodyResult:
        """Store a weigh-in for the diet day it was taken on. The first of a day counts; a later
        one comes back with a warning naming which counts, so ask the user. Returns only what was
        stored."""
        at = measured_at or now()
        if at.tzinfo is None:
            return cast(
                models.BodyResult,
                refusal(
                    DomainError("invalid_argument", "measured_at needs its time zone"),
                    "log_body_measurement",
                ),
            )
        day = diet_day(at, settings.time_zone, settings.day_cutoff)
        return idempotent(
            engine,
            "log_body_measurement",
            key,
            payload(
                weight_kg=weight_kg,
                measured_at=measured_at,
                fat_pct=fat_pct,
                muscle_pct=muscle_pct,
                visceral_fat=visceral_fat,
                condition=condition,
            ),
            models.BodyResult,
            lambda conn: body.log_body_measurement(
                conn,
                day,
                at,
                weight_kg,
                fat_pct,
                muscle_pct,
                visceral_fat,
                condition or settings.usual_weigh_in_condition,
            ),
        )

    @server.tool(annotations=WRITE)
    @refusals
    def update_day(
        key: Annotated[str, Field(description=KEY_DESCRIPTION)],
        day: Annotated[date | None, Field(description=DAY_DESCRIPTION)] = None,
        planned_type: Annotated[
            models.DayTypeName | None,
            Field(
                description="What the day is planned to be, set when planning it; the target "
                "follows it until there is an actual type"
            ),
        ] = None,
        actual_type: Annotated[
            models.DayTypeName | None,
            Field(
                description="What the day turned out to be, set only when the user says what was "
                "done; the target follows it at once"
            ),
        ] = None,
        flags: Annotated[
            models.Flags | None, Field(description="travel or atypical; nothing clinical")
        ] = None,
        close: Annotated[bool, Field(description="Close the day; later writes still work")] = False,
        counting_weigh_in: Annotated[
            int | None, Field(description="The weigh-in id the user chose to count")
        ] = None,
    ) -> models.DayResult:
        """Set what a day is planned to be or turned out to be, choose its counting weigh-in,
        or close it.
        Closing returns the final state, with anything still pending in unconfirmed_plan."""
        target_day = day or current_day()
        return idempotent(
            engine,
            "update_day",
            key,
            payload(
                day=day,
                planned_type=planned_type,
                actual_type=actual_type,
                flags=flags,
                close=close,
                counting_weigh_in=counting_weigh_in,
            ),
            models.DayResult,
            lambda conn: body.update_day(
                conn, target_day, planned_type, actual_type, flags, close, counting_weigh_in, now()
            ),
        )

    return server

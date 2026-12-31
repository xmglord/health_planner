"""The phone's HTTP API (ADR 0009; requirements section 9).

Not a second backend: every call lands in the services the MCP tools use, with the same
idempotency, errors and arithmetic. It exists apart from the tools because their shape follows
what a model uses well and may change with the agent evaluation, while an installed app needs a
stable contract, one request that brings everything it shows offline, and writes that carry the
time they happened.
"""

import gzip
import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime, timedelta
from functools import partial
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from health_planner.api import models, phone_training, phone_week
from health_planner.auth import android
from health_planner.auth.cimd import SCOPE
from health_planner.auth.provider import OwnerAuthProvider
from health_planner.config import AuthSettings, Settings
from health_planner.db import schema as t
from health_planner.domain.days import diet_day
from health_planner.domain.errors import DomainError
from health_planner.domain.session_builder import Labels
from health_planner.request_log import log_refusal
from health_planner.service import (
    adapt,
    body,
    catalog,
    diet_rules,
    eating_out,
    intake,
    inventory,
    labels,
    plan,
    training_week,
    week,
    week_ideas,
    weight_trend,
)
from health_planner.service import dishes as eaten_out
from health_planner.service.catalog import product_out
from health_planner.service.day_view import day_view
from health_planner.service.garmin import NoWatch, Watch
from health_planner.service.model_calls import Meter
from health_planner.service.watch import clear_removed
from health_planner.service.writes import idempotent

PREFIX = "/api/v1"
API_VERSION = 1
PAST_DAYS, NEXT_DAYS = 14, 7  # two full weeks to compare, and the week that is planned
TREND_DAYS = 365  # and never before the first weigh-in
TREND_WINDOW = 7
MAX_BODY = 64 * 1024
MAX_MEAL = 8 * 1024 * 1024  # up to six photos
MAX_CLOCK_AHEAD = timedelta(minutes=5)
MAX_OFFLINE = timedelta(days=35)
STATUS = {
    "not_found": 404,
    "idempotency_conflict": 409,
    "plan_changed": 409,
    "budget_reached": 409,
    "reader_unavailable": 503,
    "garmin_unavailable": 503,
}


class Snapshot(BaseModel):
    """Everything the app shows without a connection."""

    api_version: int = API_VERSION
    current_day: date
    time_zone: str
    day_cutoff: models.LocalTime
    days: list[models.DayView]
    products: list[models.ProductOut]
    stock: list[models.StockLevel]
    shopping: models.ShoppingListResult
    weight: models.WeightTrendResult
    training: phone_training.TrainingHome | None = Field(
        description="Null while the training tools are off"
    )
    dishes: list[eaten_out.Dish] = Field(description="What can be eaten out, with its figures")
    rules: list[diet_rules.DietRule] = Field(description="The user's own, of the diet plan")


class Written(BaseModel):
    warnings: list[models.Notice]


class WriteResponse(Written):
    day: models.DayView | None = Field(description="The day as it is now; null for the pantry")


class PhoneWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    occurred_at: AwareDatetime = Field(description="When it happened on the phone")


class ConfirmLine(BaseModel):
    """One pending line as the phone showed it. Without a quantity it was eaten as planned."""

    model_config = ConfigDict(extra="forbid")

    plan_item_id: int
    quantity: models.QuantityIn | None = None
    pieces: float | None = Field(default=None, gt=0)
    removed: bool = False


class MealLines(PhoneWrite):
    day: date
    meal: models.Meal
    lines: Annotated[list[ConfirmLine], Field(min_length=1)]


class ConfirmMeal(MealLines):
    """Eaten."""


class PrepareMeal(MealLines):
    """Weighed and left for later; every line kept says how much, in its own unit. A line in
    pieces that went on the scale gives its grams in quantity and its count in pieces."""


class AdjustLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_item_id: int
    quantity: models.QuantityIn


class AdjustPlan(PhoneWrite):
    """New amounts for lines still to be weighed, after eating more than planned."""

    day: date
    lines: Annotated[list[AdjustLine], Field(min_length=1)]


class AddedLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: int
    quantity: models.QuantityIn


class ChangeMeal(PhoneWrite):
    """A planned meal edited by hand, today or later (R9.38)."""

    day: date
    meal: models.Meal
    removed: list[int] = Field(default=[], description="Plan items taken off")
    changed: list[AdjustLine] = Field(default=[], description="New amounts, in the line's unit")
    added: list[AddedLine] = []
    out_text: str | None = Field(
        default=None,
        min_length=1,
        max_length=80,
        description="The meal will be eaten out: this takes the place of its lines (R9.67)",
    )


class TrainingDayPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: date
    sessions: list[str] = Field(max_length=4, description="Codes, in order; none is rest")


class SaveTrainingWeek(PhoneWrite):
    """Which session goes on which day. The type of each day follows, and its targets."""

    days: Annotated[list[TrainingDayPlan], Field(min_length=1, max_length=14)]


class SaveWeek(PhoneWrite):
    """The week the user accepted, in place of what was pending on its days."""

    days: Annotated[list[week.SavedDay], Field(min_length=1, max_length=week.MAX_DAYS)]
    out_text: str = Field(min_length=1, max_length=80, description="What a meal eaten out says")


class SaveRule(PhoneWrite):
    """A rule of the diet plan the user made or accepted (R9.68)."""

    rule: diet_rules.RuleFields


class ChangeRule(PhoneWrite):
    """Switched on or off, or taken away."""

    rule_id: int
    enabled: bool | None = None
    remove: bool = False


class LogIntake(PhoneWrite):
    day: date
    meal: models.Meal
    items: Annotated[list[models.ItemIn], Field(min_length=1)]
    accept_low_confidence: bool = False


class CorrectEntry(PhoneWrite):
    day: date
    entry_id: int
    replacement: models.ItemIn | None = None
    remove: bool = False
    still_planned: bool = Field(
        default=False,
        description="With remove: not eaten yet. The plan line waits again, already weighed",
    )


class WeighIn(PhoneWrite):
    weight_kg: float
    fat_pct: float | None = None
    muscle_pct: float | None = None
    visceral_fat: float | None = None


class BodyFigures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight_kg: float
    fat_pct: float | None = None
    muscle_pct: float | None = None
    visceral_fat: float | None = None


class CorrectWeighIn(PhoneWrite):
    """Without a replacement, the weigh-in is taken back."""

    day: date
    weigh_in_id: int
    replacement: BodyFigures | None = None


class UpdateDay(PhoneWrite):
    day: date
    planned_type: models.DayTypeName | None = None
    actual_type: models.DayTypeName | None = None
    close: bool = False
    counting_weigh_in: int | None = None


class Purchase(PhoneWrite):
    product_id: int
    quantity: models.QuantityIn


class Recount(PhoneWrite):
    """What is really there; zero is "none left"."""

    product_id: int
    counted: models.CountIn


class StockOut(PhoneWrite):
    """Gone without being eaten. Without a quantity, all of it."""

    product_id: int
    reason: Literal["waste", "other_use"]
    quantity: models.QuantityIn | None = None


class RetireProduct(PhoneWrite):
    """Out of the catalog and the pantry; past days keep it."""

    product_id: int


class Eaten(BaseModel):
    """What was eaten of a product as it was added."""

    model_config = ConfigDict(extra="forbid")

    day: date
    meal: models.Meal
    quantity: models.QuantityIn
    provenance: models.Provenance
    confidence: float | None = Field(default=None, ge=0, le=1)


class AddProduct(PhoneWrite):
    """A product the user checked against its label: saving the form is the confirmation of I6.
    Something eaten once also says it was bought, so it leaves no stock behind."""

    product: models.ProductFields
    purchased: models.QuantityIn | None = None
    eaten: Eaten | None = None


class Phone:
    """The handlers, over the same services as the tools."""

    def __init__(self, settings: Settings, engine: sa.Engine, now: Callable[[], datetime]) -> None:
        self.settings = settings
        self.engine = engine
        self.now = now
        self.policy = intake.Policy(confidence_threshold=settings.confidence_threshold)

    def diet_day(self, moment: datetime) -> date:
        return diet_day(moment, self.settings.time_zone, self.settings.day_cutoff)

    def snapshot(self) -> Snapshot:
        today = self.diet_day(self.now())
        with self.engine.connect() as conn:
            earliest = today - timedelta(TREND_DAYS - 1)
            p = t.product
            products = conn.execute(
                sa.select(p)
                .where(
                    p.c.status == "confirmed",
                    p.c.superseded_by.is_(None),
                    p.c.retired_at.is_(None),
                )
                .order_by(p.c.id)
            ).all()
            return Snapshot(
                current_day=today,
                time_zone=self.settings.time_zone.key,
                day_cutoff=self.settings.day_cutoff,
                days=[
                    day_view(conn, today + timedelta(i)) for i in range(-PAST_DAYS, NEXT_DAYS + 1)
                ],
                products=[product_out(row) for row in products],
                stock=inventory.get_inventory(conn, None).products,
                shopping=inventory.get_shopping_list(conn, today, today + timedelta(NEXT_DAYS)),
                weight=weight_trend.get_weight_trend(
                    conn,
                    min(max(body.first_weigh_in(conn) or today, earliest), today),
                    today,
                    TREND_WINDOW,
                ),
                training=phone_training.home(conn, today) if self.settings.training_tools else None,
                dishes=list(eaten_out.dishes().values()),
                rules=diet_rules.rules_now(conn),
            )

    def write(self, kind: str, request: PhoneWrite) -> WriteResponse:
        now = self.now()
        if not now - MAX_OFFLINE <= request.occurred_at <= now + MAX_CLOCK_AHEAD:
            raise DomainError("out_of_range", "occurred_at is in the future or over 35 days old")
        day, apply = self._plan_write(request)
        result = idempotent(
            self.engine,
            f"phone_{kind}",
            request.key,
            request.model_dump(mode="json"),
            Written,
            apply,
        )
        if day is None:
            return WriteResponse(warnings=result.warnings, day=None)
        with self.engine.connect() as conn:
            return WriteResponse(warnings=result.warnings, day=day_view(conn, day))

    def _plan_write(self, r: PhoneWrite) -> tuple[date | None, Callable[[sa.Connection], Written]]:
        at, policy = r.occurred_at, self.policy
        match r:
            case ConfirmMeal():
                return r.day, lambda conn: self._confirm(conn, r)
            case PrepareMeal():
                return r.day, lambda conn: self._prepare(conn, r)
            case AdjustPlan():
                return r.day, lambda conn: self._adjust(conn, r)
            case LogIntake():
                return r.day, lambda conn: _written(
                    intake.log_intake(
                        conn, r.day, r.meal, r.items, r.accept_low_confidence, policy, at
                    )
                )
            case CorrectEntry():
                return r.day, lambda conn: self._correct(conn, r)
            case WeighIn():
                day = self.diet_day(at)
                return day, lambda conn: _written(
                    body.log_body_measurement(
                        conn,
                        day,
                        at,
                        r.weight_kg,
                        r.fat_pct,
                        r.muscle_pct,
                        r.visceral_fat,
                        self.settings.usual_weigh_in_condition,
                    )
                )
            case CorrectWeighIn():
                figures = None if r.replacement is None else r.replacement.model_dump()
                return r.day, lambda conn: self._correct_weigh_in(conn, r, figures)
            case UpdateDay():
                return r.day, lambda conn: _written(
                    body.update_day(
                        conn,
                        r.day,
                        r.planned_type,
                        r.actual_type,
                        None,
                        r.close,
                        r.counting_weigh_in,
                        at,
                    )
                )
            case Purchase():
                return None, lambda conn: _written(
                    inventory.record_purchase(conn, r.product_id, r.quantity, None, at)
                )
            case Recount():
                return None, lambda conn: _written(
                    inventory.recount(conn, r.product_id, r.counted, at)
                )
            case StockOut():
                return None, lambda conn: _written(
                    inventory.record_stock_out(conn, r.product_id, r.quantity, r.reason, at)
                )
            case RetireProduct():
                return None, lambda conn: self._retire(conn, r)
            case ChangeMeal():
                return r.day, lambda conn: self._change_meal(conn, r)
            case SaveTrainingWeek():
                return None, lambda conn: self._save_training_week(conn, r)
            case SaveWeek():
                return None, lambda conn: self._save_week(conn, r)
            case SaveRule():
                return None, lambda conn: self._save_rule(conn, r)
            case ChangeRule():
                return None, lambda conn: self._change_rule(conn, r)
            case AddProduct():
                eaten_on = r.eaten.day if r.eaten else None
                return eaten_on, lambda conn: self._add_product(conn, r)
        raise AssertionError(f"no handler for {type(r).__name__}")

    def _add_product(self, conn: sa.Connection, r: AddProduct) -> Written:
        """One transaction: a product is never left half added."""
        at = r.occurred_at
        proposed = catalog.propose_product(conn, r.product, "label", "phone", None, None)
        product_id = proposed.product.id
        catalog.confirm_product(conn, product_id, self.diet_day(at), at)
        warnings = list(proposed.warnings)
        if r.purchased is not None:
            warnings += inventory.record_purchase(conn, product_id, r.purchased, None, at).warnings
        if r.eaten is not None:
            item = models.ProductItemIn(
                product_id=product_id,
                quantity=r.eaten.quantity,
                provenance=r.eaten.provenance,
                confidence=r.eaten.confidence,
            )
            warnings += intake.log_intake(
                conn, r.eaten.day, r.eaten.meal, [item], False, self.policy, at
            ).warnings
        return Written(warnings=warnings)

    def _confirm(self, conn: sa.Connection, r: ConfirmMeal) -> Written:
        """The tool confirms what is pending now; the phone confirms what it showed. When the plan
        changed in between they differ, and the user has to see the new one (R9.6)."""
        pending = {
            line.id
            for line in plan.pending_lines(conn, r.day, r.meal)
            if line.product_id is not None
        }
        if pending != {line.plan_item_id for line in r.lines}:
            raise DomainError(
                "plan_changed", f"the plan of {r.meal} on {r.day} is not the one shown"
            )
        adjustments = [
            models.Adjustment(
                plan_item_id=line.plan_item_id,
                quantity=line.quantity,
                pieces=line.pieces,
                removed=line.removed,
            )
            for line in r.lines
            if line.removed or line.quantity is not None
        ]
        return _written(
            plan.confirm_planned(conn, r.day, r.meal, adjustments, self.policy, r.occurred_at)
        )

    def _correct(self, conn: sa.Connection, r: CorrectEntry) -> Written:
        if r.still_planned and not r.remove:
            raise DomainError("invalid_argument", "still_planned goes with remove")
        result = _written(
            intake.correct_entry(
                conn, r.entry_id, r.replacement, r.remove, False, self.policy, r.occurred_at
            )
        )
        if r.still_planned:
            plan.wait_again(conn, r.entry_id, r.occurred_at)
        return result

    @staticmethod
    def _correct_weigh_in(
        conn: sa.Connection, r: CorrectWeighIn, figures: dict[str, float | None] | None
    ) -> Written:
        body.correct_weigh_in(conn, r.day, r.weigh_in_id, figures, r.occurred_at)
        return Written(warnings=[])

    def _prepare(self, conn: sa.Connection, r: PrepareMeal) -> Written:
        weighed: dict[int, tuple[float, float | None] | None] = {}
        for line in r.lines:
            q = line.quantity
            if line.removed == (q is not None) or (q is None and line.pieces is not None):
                raise DomainError("invalid_argument", "a line gives a quantity or removed: true")
            if q is None:
                weighed[line.plan_item_id] = None
            elif line.pieces is None:
                weighed[line.plan_item_id] = (q.value, None)
            elif q.unit == "g":
                weighed[line.plan_item_id] = (line.pieces, q.value)
            else:
                raise DomainError("invalid_argument", "pieces go with their weight in g")
        self._own_units(conn, r.day, r.lines)
        plan.prepare_planned(conn, r.day, r.meal, weighed, r.occurred_at)
        return Written(warnings=[])

    def _adjust(self, conn: sa.Connection, r: AdjustPlan) -> Written:
        self._own_units(conn, r.day, r.lines)
        amounts = {line.plan_item_id: line.quantity.value for line in r.lines}
        plan.adjust_planned(conn, r.day, amounts, r.occurred_at)
        return Written(warnings=[])

    def _retire(self, conn: sa.Connection, r: RetireProduct) -> Written:
        today = self.diet_day(r.occurred_at)
        catalog.retire_product(conn, r.product_id, today, r.occurred_at)
        return Written(warnings=[])

    def _save_training_week(self, conn: sa.Connection, r: SaveTrainingWeek) -> Written:
        today = self.diet_day(r.occurred_at)
        for d in r.days:
            training_week.save_day(conn, d.day, d.sessions, today, r.occurred_at)
        return Written(warnings=[])

    def _save_week(self, conn: sa.Connection, r: SaveWeek) -> Written:
        at = r.occurred_at
        week.save_week(conn, r.days, r.out_text, self.diet_day(at), at)
        return Written(warnings=[])

    @staticmethod
    def _save_rule(conn: sa.Connection, r: SaveRule) -> Written:
        diet_rules.save_rule(conn, r.rule, r.occurred_at)
        return Written(warnings=[])

    @staticmethod
    def _change_rule(conn: sa.Connection, r: ChangeRule) -> Written:
        diet_rules.change_rule(conn, r.rule_id, r.enabled, r.remove, r.occurred_at)
        return Written(warnings=[])

    def _change_meal(self, conn: sa.Connection, r: ChangeMeal) -> Written:
        if r.day < self.diet_day(r.occurred_at):
            raise DomainError("invalid_argument", "a past day is logged, not planned")
        if not (r.removed or r.changed or r.added or r.out_text):
            raise DomainError("invalid_argument", "nothing to change")
        self._own_units(conn, r.day, r.changed)
        plan.change_meal(
            conn,
            r.day,
            r.meal,
            r.removed,
            {line.plan_item_id: line.quantity.value for line in r.changed},
            [(line.product_id, line.quantity) for line in r.added],
            r.occurred_at,
            r.out_text,
        )
        return Written(warnings=[])

    @staticmethod
    def _own_units(
        conn: sa.Connection, day: date, lines: Sequence[ConfirmLine | AdjustLine]
    ) -> None:
        """A line that is gone passes: the plan changed, and that is what the user is told."""
        units = {line.id: line.unit for line in plan.pending_lines(conn, day)}
        for line in lines:
            q = line.quantity
            unit = units.get(line.plan_item_id)
            if isinstance(line, ConfirmLine) and line.pieces is not None:
                if unit not in (None, "piece"):
                    raise DomainError("invalid_argument", "that line is not planned in pieces")
            elif q is not None and unit not in (None, q.unit):
                raise DomainError("invalid_argument", "a line keeps its own unit")


def _written(
    result: models.LogResult
    | models.CorrectResult
    | models.BodyResult
    | models.DayResult
    | models.MovementResult,
) -> Written:
    return Written(warnings=result.warnings)


WRITES: dict[str, type[PhoneWrite]] = {
    "confirm_meal": ConfirmMeal,
    "prepare_meal": PrepareMeal,
    "adjust_plan": AdjustPlan,
    "log_intake": LogIntake,
    "correct_entry": CorrectEntry,
    "weigh_in": WeighIn,
    "correct_weigh_in": CorrectWeighIn,
    "update_day": UpdateDay,
    "purchase": Purchase,
    "recount": Recount,
    "stock_out": StockOut,
    "retire_product": RetireProduct,
    "change_meal": ChangeMeal,
    "save_week": SaveWeek,
    "save_rule": SaveRule,
    "change_rule": ChangeRule,
    "save_training_week": SaveTrainingWeek,
    "add_product": AddProduct,
}


async def limited_body(request: Request, limit: int) -> bytes | None:
    """None as soon as it is over the limit, without reading the rest."""
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > limit:
            return None
    return bytes(raw)


def error(status: int, code: str, message: str) -> JSONResponse:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"code": code, "message": message}, status, headers)


def phone_routes(
    settings: Settings,
    auth: AuthSettings,
    engine: sa.Engine,
    provider: OwnerAuthProvider,
    now: Callable[[], datetime],
    reader: labels.Reader | None = None,
    watch: Watch | None = None,
    helper: week_ideas.Helper | None = None,
    dish_reader: eating_out.DishReader | None = None,
    trainer: adapt.Trainer | None = None,
) -> list[Route]:
    phone = Phone(settings, engine, now)
    meter = Meter(engine, settings.label_monthly_usd, settings.time_zone, now)
    training = phone_training.PhoneTraining(
        engine,
        watch or NoWatch(),
        Labels(*settings.watch_words),
        now,
        lambda: phone.diet_day(now()),
        adapt.Adapter(engine, trainer, meter),
    )
    label_reader = labels.Labels(reader, meter)
    outside = eating_out.EatingOut(engine, dish_reader, meter)
    weeks = phone_week.PhoneWeek(
        engine, week_ideas.WeekHelp(engine, helper, meter), lambda: phone.diet_day(now())
    )
    allowed_client = android.client_id(auth)

    def owner_only(
        tool: str, handler: Callable[[Request], Awaitable[Response]]
    ) -> Callable[[Request], Awaitable[Response]]:
        """The same tokens and audience as the connector (R5.4), from the phone's client only."""

        async def guarded(request: Request) -> Response:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            access = await provider.load_access_token(token) if scheme.lower() == "bearer" else None
            if (
                access is None
                or access.client_id != allowed_client
                or access.resource != auth.resource
                or SCOPE not in access.scopes
            ):
                return error(401, "unauthorized", "sign in again")
            # What the request log reads: never the content (R5.18).
            request.scope["phone"] = {"tool": tool, "client_id": access.client_id}
            return await handler(request)

        return guarded

    def tidy_watch() -> None:
        """After the answer, so the phone does not wait for Garmin. What fails is tried again with
        the next snapshot."""
        try:
            clear_removed(engine, watch or NoWatch())
        except DomainError as exc:
            log_refusal("phone_tidy_watch", exc.code)

    async def snapshot(request: Request) -> Response:
        data = await run_in_threadpool(phone.snapshot)
        content = data.model_dump_json().encode()
        etag = f'"{hashlib.sha256(content).hexdigest()[:32]}"'
        tidy = BackgroundTask(tidy_watch)
        headers = {"ETag": etag, "Cache-Control": "private, no-cache", "Vary": "Accept-Encoding"}
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers, background=tidy)
        if "gzip" in request.headers.get("accept-encoding", ""):
            content = await run_in_threadpool(gzip.compress, content, 6)
            headers["Content-Encoding"] = "gzip"
        return Response(content, media_type="application/json", headers=headers, background=tidy)

    def answering(
        name: str,
        model: type[BaseModel],
        handle: Callable[[Any], BaseModel],
        most: int = MAX_BODY,
    ) -> Callable[[Request], Awaitable[Response]]:
        async def answer(request: Request) -> Response:
            raw = await limited_body(request, most)
            if raw is None:
                return error(413, "invalid_argument", "the request is too large")
            try:
                result = await run_in_threadpool(handle, model.model_validate_json(raw))
            except ValidationError as exc:
                # Where, never what: a value would be health data in a message (R5.19).
                where = ".".join(str(x) for x in exc.errors()[0]["loc"])
                log_refusal(name, "invalid_argument")
                return error(422, "invalid_argument", f"invalid field: {where}")
            except DomainError as exc:
                log_refusal(name, exc.code)
                return error(STATUS.get(exc.code, 422), exc.code, exc.message)
            tidy = BackgroundTask(tidy_watch) if model is SaveTrainingWeek else None
            return Response(
                result.model_dump_json(), media_type="application/json", background=tidy
            )

        return owner_only(name, answer)

    def reading(name: str, read: Callable[[bytes, str], BaseModel]) -> Route:
        """A photo in, what a model saw in it out. It writes nothing but what it cost."""

        async def answer(request: Request) -> Response:
            image = await limited_body(request, labels.MAX_IMAGE)
            if image is None:
                return error(413, "invalid_argument", "the photo is too large")
            spanish = request.headers.get("accept-language", "").startswith("es")
            try:
                seen = await run_in_threadpool(read, image, "Spanish" if spanish else "English")
            except DomainError as exc:
                log_refusal(f"phone_{name}", exc.code)
                return error(STATUS.get(exc.code, 422), exc.code, exc.message)
            return Response(seen.model_dump_json(), media_type="application/json")

        return Route(f"{PREFIX}/{name}", owner_only(f"phone_{name}", answer), methods=["POST"])

    return [
        reading("read_label", lambda image, _: label_reader.read(image)),
        reading("read_plate", outside.plate),
        reading("read_menu", outside.menu),
        Route(
            f"{PREFIX}/read_meal",
            answering("phone_read_meal", eating_out.ReadMeal, outside.meal, MAX_MEAL),
            methods=["POST"],
        ),
        Route(f"{PREFIX}/snapshot", owner_only("phone_snapshot", snapshot), methods=["GET"]),
        *(
            Route(
                f"{PREFIX}/{kind}",
                answering(f"phone_{kind}", model, partial(phone.write, kind)),
                methods=["POST"],
            )
            for kind, model in WRITES.items()
        ),
        *(
            Route(
                f"{PREFIX}/training/{kind}",
                answering(f"phone_training_{kind}", model, training.answer),
                methods=["POST"],
            )
            for kind, model in phone_training.CALLS.items()
            if settings.training_tools
        ),
        *(
            Route(
                f"{PREFIX}/week/{kind}",
                answering(f"phone_week_{kind}", model, weeks.answer),
                methods=["POST"],
            )
            for kind, model in phone_week.CALLS.items()
        ),
    ]


def public_routes(auth: AuthSettings, page: Callable[[str], Response]) -> list[Route]:
    """What Android and the sign-in read without a token."""

    async def document(request: Request) -> Response:
        return JSONResponse(android.client_document(auth))

    async def asset_links(request: Request) -> Response:
        return JSONResponse(android.asset_links(auth))

    async def callback(request: Request) -> Response:
        return page(android.callback_body(auth, request.url.query))

    return [
        Route(android.CLIENT_PATH, document, methods=["GET"]),
        Route("/.well-known/assetlinks.json", asset_links, methods=["GET"]),
        Route(android.CALLBACK_PATH, callback, methods=["GET"]),
    ]


def schema() -> dict[str, Any]:
    """The contract as JSON Schema, committed so a change to it shows in review (R9.3)."""
    out: dict[str, Any] = {"snapshot": Snapshot.model_json_schema(mode="serialization")}
    out["write_response"] = WriteResponse.model_json_schema(mode="serialization")
    out["label_reading"] = labels.LabelReading.model_json_schema(mode="serialization")
    out["plate_reading"] = eating_out.PlateReading.model_json_schema(mode="serialization")
    out["read_meal"] = eating_out.ReadMeal.model_json_schema()
    out["meal_reading"] = eating_out.MealReading.model_json_schema(mode="serialization")
    out["menu_reading"] = eating_out.MenuReading.model_json_schema(mode="serialization")
    out |= {kind: model.model_json_schema() for kind, model in WRITES.items()}
    for name, module in (("training", phone_training), ("week", phone_week)):
        for kind, model in module.CALLS.items():
            out[f"{name}/{kind}"] = model.model_json_schema()
        for kind, model in module.RESULTS.items():
            out[f"{name}/{kind}_response"] = model.model_json_schema(mode="serialization")
    return out


def render_schema() -> str:
    return json.dumps(schema(), indent=1, sort_keys=True) + "\n"

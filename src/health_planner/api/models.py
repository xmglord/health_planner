"""Tool outputs (requirements section 2). The MCP SDK publishes them as each tool's outputSchema."""

from datetime import UTC, date, datetime, time
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, PlainSerializer, WithJsonSchema


def _as_utc(moment: datetime) -> datetime:
    # SQLite keeps no offset: every stored moment is UTC, so a naive one read back is UTC.
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


# Clients check outputs against outputSchema, whose date-time format requires an offset.
Moment = Annotated[datetime, AfterValidator(_as_utc)]

# A planned time is a wall-clock time in the user's time zone, not a moment, so it carries no
# offset; JSON Schema's time format requires one, so it is published as a plain pattern.
LocalTime = Annotated[
    time,
    PlainSerializer(lambda t: t.strftime("%H:%M"), return_type=str),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$",
            "description": "Wall-clock time in the user's time zone, HH:MM",
        }
    ),
]


class NutrientTotal(BaseModel):
    value: float | None = Field(description="Total for the day; null when no entry knows it (I4)")
    coverage_pct: float | None = Field(description="Share of logged mass whose value is known")


class DayType(BaseModel):
    planned: str | None
    actual: str | None
    effective: str | None = Field(description="The type the target follows: actual, else planned")


class Target(BaseModel):
    kcal: float | None
    protein_g: float | None
    protein_g_max: float | None
    fat_g_min: float | None


class EnergySplit(BaseModel):
    measured: float = Field(description="kcal from weighed entries and label portions")
    estimated: float = Field(description="kcal from photo and description estimates")


class Remaining(BaseModel):
    kcal: float | None = Field(description="Negative when over the target")
    protein_g: float | None
    protein_g_to_max: float | None = Field(description="Room left under the protein ceiling")


class LegacySummary(BaseModel):
    """A day imported from the sheets: its intake as the old flow recorded it (D9)."""

    kcal: float | None
    protein_g: float | None
    provenance: Literal["legacy_llm_total"] = Field(
        description="Summed by the old flow's model: not auditable, and kept apart from totals"
    )


class Assumption(BaseModel):
    """A default the computation used, and what it applies to: an entry, a pending plan line in
    a projection, or an item of an alternative (its index)."""

    code: Literal["density_defaulted", "yield_defaulted"]
    entry_id: int | None = None
    plan_item_id: int | None = None
    item_index: int | None = None


class PlanItem(BaseModel):
    id: int
    meal: str
    planned_time: LocalTime | None
    product_id: int | None
    product_name: str | None
    quantity: float | None
    unit: str | None
    placeholder_text: str | None
    status: Literal["confirmed", "replaced", "pending"]
    prepared_quantity: float | None = Field(
        default=None,
        description="Already weighed and waiting to be eaten, in the line's unit; confirming the "
        "meal without adjustments logs this amount",
    )
    prepared_g: float | None = Field(
        default=None, description="What those pieces weighed, for a line planned in pieces"
    )
    piece_weight_g: float | None = Field(
        default=None,
        description="For a line in pieces that can also be weighed: what one usually weighs",
    )
    adjusted_from: float | None = Field(
        default=None,
        description="What was first planned, when `quantity` was changed after eating more",
    )
    nutrients: dict[str, float | None] | None = Field(
        default=None,
        description="kcal, protein, fat and carbs of the planned quantity, computed; null for a "
        "placeholder",
    )


class Entry(BaseModel):
    id: int
    meal: str
    logged_at: Moment
    product_id: int | None
    name: str
    quantity: float
    unit: str
    quantity_state: str | None
    pieces: float | None = Field(description="Whole pieces that left the stock, when weighed")
    provenance: str
    confidence: float | None
    price: float | None
    occasion: str | None
    plan_item_id: int | None
    nutrients: dict[str, float | None]


class WeighIn(BaseModel):
    id: int
    measured_at: Moment | None
    weight_kg: float
    fat_pct: float | None
    muscle_pct: float | None
    visceral_fat: float | None
    condition: str | None
    counts_for_day: bool


class PreviousWeighIn(BaseModel):
    """The last weigh-in that counted, on a day before this one."""

    day: date
    weight_kg: float
    fat_pct: float | None
    muscle_pct: float | None
    visceral_fat: float | None


class DayState(BaseModel):
    """What every write to a day returns, so the model never adds anything up (I2, R1.1)."""

    day: date
    closed: bool
    day_type: DayType
    target: Target | None = Field(description="Null until a target set covers the day")
    totals: dict[str, NutrientTotal]
    energy_split: EnergySplit
    remaining: Remaining
    unconfirmed_plan: list[PlanItem] = Field(
        description="Planned items neither confirmed nor replaced"
    )
    assumptions: list[Assumption] = Field(description="Every default the computation used")
    legacy_summary: LegacySummary | None = Field(
        default=None,
        description="Only on a day imported from the sheets: what was eaten that day, as the "
        "old flow recorded it. Totals there count entries only, so they are empty, and "
        "remaining is null",
    )


class DayView(DayState):
    """The result of get_day: the state plus everything behind it."""

    plan: list[PlanItem]
    entries: list[Entry]
    subtotals_by_meal: dict[str, dict[str, float | None]]
    subtotals_by_occasion: dict[str, dict[str, float | None]]
    planned_by_meal: dict[str, dict[str, float | None]] = Field(
        description="Every product line planned for each meal, confirmed or pending, as planned"
    )
    weigh_ins: list[WeighIn]
    previous_weigh_in: PreviousWeighIn | None = Field(
        description="The last counting weigh-in before this day"
    )
    change_since_previous: dict[str, float | None] | None = Field(
        description="This day's counting weigh-in minus the previous one, per measure; null "
        "until the day has one"
    )
    moving_average: "MovingAverage" = Field(
        description="The counting weigh-ins of the 7 days ending on this one, averaged per "
        "measure; a single weigh-in is noisy, compare these instead (R2.20)"
    )


# Inputs of the write tools (requirements §2.1) -------------------------------------------------

Unit = Literal["g", "ml", "piece", "package", "tbsp", "tsp", "cup"]
State = Literal["as_sold", "thawed", "prepared"]
Provenance = Literal["weighed", "label_portion", "estimated_photo", "estimated_description"]
Meal = Literal["breakfast", "lunch", "dinner", "snack"]
WarningCode = Literal[
    "day_closed",
    "negative_stock",
    "over_protein_max",
    "recount_difference",
    "stated_total_mismatch",
    "multiple_weigh_ins",
    "macro_energy_mismatch",
]


PIECES_DESCRIPTION = (
    "Only for a product counted in pieces, with quantity as their measured weight in g: the "
    "whole pieces eaten. The weight gives the values, the pieces leave the stock (R2.18)"
)


class QuantityIn(BaseModel):
    value: float = Field(gt=0)
    unit: Unit
    state: State | None = Field(
        default=None,
        description="Defaults to the product's basis state; name it only if it differs",
    )


class CountIn(QuantityIn):
    """A recount: zero is a real count, "none left" (R1.5, 2026-11-21)."""

    value: float = Field(ge=0)


class CoreNutrients(BaseModel):
    """A free item's estimate: the core four only, null where unknown (I4)."""

    kcal: float | None = Field(default=None, ge=0)
    protein_g: float | None = Field(default=None, ge=0)
    fat_g: float | None = Field(default=None, ge=0)
    carbs_g: float | None = Field(default=None, ge=0)


class ProductItemIn(BaseModel):
    product_id: int
    quantity: QuantityIn
    pieces: float | None = Field(
        default=None,
        gt=0,
        description=PIECES_DESCRIPTION,
    )
    provenance: Provenance
    confidence: float | None = Field(
        default=None, ge=0, le=1, description="Required when the provenance is an estimate"
    )
    occasion: str | None = Field(default=None, description="Groups items for a subtotal")


class FreeItemIn(BaseModel):
    """Last resort when no catalog product fits (R1.7): an estimate with its confidence."""

    name: str = Field(min_length=1)
    quantity: QuantityIn = Field(description="Grams, millilitres or a household measure (R3.6)")
    nutrients: CoreNutrients
    provenance: Literal["estimated_photo", "estimated_description"]
    confidence: float = Field(ge=0, le=1)
    price: float | None = Field(default=None, ge=0)
    occasion: str | None = None


ItemIn = ProductItemIn | FreeItemIn


class Notice(BaseModel):
    """A warning: the write happened, and something deserves the user's attention (§2.1)."""

    code: WarningCode
    message: str
    details: dict[str, object] = Field(default_factory=dict)


class LogResult(BaseModel):
    state: DayState
    entries: list[Entry] = Field(description="The entries this call wrote")
    warnings: list[Notice]


class CorrectResult(BaseModel):
    state: DayState
    new_entry: Entry | None = Field(description="Null when the entry was removed")
    superseded_entry_id: int
    warnings: list[Notice]


# Catalog ------------------------------------------------------------------------------------

Category = Literal["staple", "occasional", "one_off", "candidate"]
Source = Literal["label", "generic", "third_party_db", "estimated"]
CorrectionReason = Literal["transcription_error", "label_changed", "missing_value", "recategorized"]


class ProductFields(BaseModel):
    """The product columns of architecture §3. Nutrients are per basis, null where unknown."""

    name: str = Field(min_length=1)
    brand: str | None = None
    category: Category
    unit: Literal["g", "ml", "piece"] = Field(description="The unit its stock is counted in")
    basis_quantity: float = Field(
        gt=0,
        description="The basis the label prints its values on, as printed (100, or a portion "
        "such as 14). Never rescale a label: the server stores a g or ml basis per 100",
    )
    basis_unit: Literal["g", "ml", "piece"]
    basis_state: State = "as_sold"
    kcal: float | None = Field(default=None, ge=0)
    protein_g: float | None = Field(default=None, ge=0)
    fat_g: float | None = Field(default=None, ge=0)
    carbs_g: float | None = Field(default=None, ge=0)
    saturated_fat_g: float | None = Field(default=None, ge=0)
    trans_fat_g: float | None = Field(default=None, ge=0)
    sugars_g: float | None = Field(default=None, ge=0)
    added_sugars_g: float | None = Field(default=None, ge=0)
    fiber_g: float | None = Field(default=None, ge=0)
    sodium_mg: float | None = Field(default=None, ge=0)
    package_quantity: float | None = Field(default=None, gt=0)
    yield_ratio: float | None = Field(default=None, gt=0)
    density_g_per_ml: float | None = Field(default=None, gt=0)
    piece_weight_g: float | None = Field(default=None, gt=0)


class ProductOut(ProductFields):
    id: int
    source: Source
    source_detail: str | None
    printed_basis_quantity: float | None = Field(
        description="The label's basis when it was not 100; the values are stored per 100"
    )
    printed_basis_unit: Literal["g", "ml"] | None
    status: Literal["proposed", "confirmed"]
    superseded_by: int | None
    supersede_reason: CorrectionReason | None


class ProposeResult(BaseModel):
    product: ProductOut
    supersedes: int | None = Field(description="The confirmed product this proposal corrects")
    reason: CorrectionReason | None
    warnings: list[Notice]


class ConfirmResult(BaseModel):
    product: ProductOut
    superseded_product_id: int | None
    days_changed: list[date] = Field(
        description="Days whose totals changed: a correction that fixes history (R2.13)"
    )


class SearchResult(BaseModel):
    matches: list[ProductOut]


# Plan (requirements §2.3, §2.4) -------------------------------------------------------------

DayTypeName = Literal["strength", "cardio", "rest", "strength_cardio"]


class PlannedProduct(BaseModel):
    meal: Meal
    product_id: int
    quantity: QuantityIn
    planned_time: time | None = None
    note: str | None = None


class Placeholder(BaseModel):
    """'Eating out, log the real thing': a line with no numbers."""

    meal: Meal
    text: str = Field(min_length=1)
    planned_time: time | None = None


PlanLineIn = PlannedProduct | Placeholder


class PlanResult(BaseModel):
    plan: list[PlanItem]
    projected: DayState = Field(description="The day if the pending plan is eaten as planned")
    warnings: list[Notice]


class TemplateItem(BaseModel):
    id: int
    meal: str
    planned_time: LocalTime | None
    product_id: int | None
    product_name: str | None
    quantity: float | None
    unit: str | None
    placeholder_text: str | None
    note: str | None


class TemplateResult(BaseModel):
    day_type: str
    items: list[TemplateItem]
    totals: dict[str, NutrientTotal] = Field(description="The menu's totals")
    target: Target | None = Field(description="That day type's target in force today")
    remaining: Remaining


class AlternativeProduct(BaseModel):
    product_id: int
    quantity: QuantityIn = Field(description="For an item to solve, the starting quantity and unit")


AlternativeItem = AlternativeProduct | FreeItemIn


class Alternative(BaseModel):
    label: str = Field(min_length=1)
    items: list[AlternativeItem] = Field(min_length=1)


class Bound(BaseModel):
    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, gt=0)


class Solve(BaseModel):
    items: list[int] = Field(min_length=1, description="Product ids of the items to solve")
    goal: Literal["energy", "energy_and_protein"] | dict[str, float] = Field(
        description="energy or energy_and_protein of the meal as planned, or explicit meal totals"
    )
    bounds: dict[int, Bound] = Field(default_factory=dict, description="Per product id")


class SolvedItem(BaseModel):
    product_id: int
    unit: str
    exact: float
    rounded: float


class Solution(BaseModel):
    items: list[SolvedItem] | None
    residual: dict[str, float] = Field(description="Goal minus the rounded meal, per nutrient")
    no_solution: str | None


class StockShort(BaseModel):
    product_id: int
    needed: float = Field(description="This day's pending plan plus the alternative, as sold")
    on_hand: float
    short: float


class AlternativeResult(BaseModel):
    label: str
    meal_totals: dict[str, float | None] = Field(
        description="With solved items at their rounded quantity"
    )
    projected: DayState
    stock_short: list[StockShort]
    price: float | None = Field(description="Only when every item carries a price")
    price_vs_cheapest: float | None
    solution: Solution | None


class ProposePlanResult(BaseModel):
    alternatives: list[AlternativeResult]


class Adjustment(BaseModel):
    """Per planned line: a measured quantity, or removed. Name the line by plan_item_id, or by
    product_id when the product appears once in the meal."""

    plan_item_id: int | None = None
    product_id: int | None = None
    quantity: QuantityIn | None = None
    pieces: float | None = Field(
        default=None,
        gt=0,
        description=PIECES_DESCRIPTION,
    )
    removed: bool = False


# Inventory (requirements §2.2, §2.6) ----------------------------------------------------------


class StockLevel(BaseModel):
    product_id: int
    name: str
    unit: str = Field(description="The unit stock is counted in, as sold")
    stock: float = Field(
        description="Negative when a purchase was not logged; a recount settles it"
    )
    pieces: float | None
    packages: float | None
    piece_weight_g: float | None = Field(
        default=None, description="The product's piece weight, which plans in pieces use"
    )
    measured_piece_weight: "MeasuredPieceWeight | None" = Field(
        default=None,
        description="From entries logged with pieces and their weight; null without any. A "
        "change to piece_weight_g is a product correction the user confirms (R2.19)",
    )


class MeasuredPieceWeight(BaseModel):
    grams_per_piece: float = Field(description="Measured grams over the pieces, rounded to 0.1")
    pieces: float = Field(description="Pieces weighed")
    entries: int


class InventoryResult(BaseModel):
    products: list[StockLevel]


class MovementResult(BaseModel):
    """What an inventory write recorded and the stock it left (R1.4)."""

    movement_id: int
    kind: str
    quantity: float = Field(description="Signed, in the product's unit, as sold")
    stock: StockLevel
    warnings: list[Notice]


class ShoppingItem(BaseModel):
    product_id: int
    name: str
    unit: str
    planned: float
    on_hand: float
    short: float
    packages_to_buy: int | None = Field(description="Rounded up; null without a package size")


class ShoppingListResult(BaseModel):
    from_day: date
    to_day: date
    items: list[ShoppingItem] = Field(description="Only products whose stock falls short (R1.3)")


# Body and day (requirements §2.7) -------------------------------------------------------------


class BodyResult(BaseModel):
    """Only what was stored, no trend: the user does not want one after every weigh-in (R2.15)."""

    measurement: WeighIn
    counting_weigh_in_id: int = Field(description="The weigh-in that counts for the day")
    warnings: list[Notice]


class MetricMean(BaseModel):
    mean: float | None = Field(description="Rounded to 0.01; null when no weigh-in has it")
    n: int = Field(description="Weigh-ins that entered the mean")


class MovingAverage(BaseModel):
    from_day: date
    to_day: date
    metrics: dict[str, MetricMean] = Field(
        description="weight_kg, fat_pct, muscle_pct and visceral_fat"
    )


class TrendDay(BaseModel):
    day: date
    weigh_in: dict[str, float | None] | None = Field(
        description="The counting weigh-in's measures; null on a day without one"
    )
    moving_average: dict[str, MetricMean]
    smoothed_weight_kg: float | None = Field(
        description="The exponentially smoothed weight the target estimator uses (10% a day)"
    )


class WindowComparison(BaseModel):
    current: MovingAverage
    previous: MovingAverage
    difference: dict[str, float | None] = Field(
        description="Current mean minus previous, per measure"
    )
    weight_kg_per_week: float | None = Field(
        description="The weight difference per 7 days; null unless each window has 3 weigh-ins"
    )


class SmoothedTrend(BaseModel):
    """The trend the target estimator reads, so the two rates are never confused."""

    weight_kg: float | None = Field(description="Smoothed weight on to_day")
    kg_per_week: float | None = Field(
        description="Least-squares slope of the smoothed weight over the 28 days ending on "
        "to_day, per week; null unless all 28 have a smoothed value"
    )
    window_days: int


class WeightTrendResult(BaseModel):
    from_day: date
    to_day: date
    window_days: int
    days: list[TrendDay]
    summary: WindowComparison = Field(
        description="The window ending on to_day against the window before it"
    )
    smoothed: SmoothedTrend


class Flags(BaseModel):
    travel: bool | None = None
    atypical: bool | None = None


class DayResult(BaseModel):
    state: DayState
    warnings: list[Notice]


# Forward references to models defined after their users.
for _model in (StockLevel, InventoryResult, MovementResult, DayView):
    _model.model_rebuild()

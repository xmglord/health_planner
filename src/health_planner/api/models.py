"""Tool outputs (requirements section 2). The MCP SDK publishes them as each tool's outputSchema."""

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, Field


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


class Assumption(BaseModel):
    code: Literal["density_defaulted", "yield_defaulted"]
    entry_id: int


class PlanItem(BaseModel):
    id: int
    meal: str
    planned_time: time | None
    product_id: int | None
    product_name: str | None
    quantity: float | None
    unit: str | None
    placeholder_text: str | None
    status: Literal["confirmed", "replaced", "pending"]


class Entry(BaseModel):
    id: int
    meal: str
    logged_at: datetime
    product_id: int | None
    name: str
    quantity: float
    unit: str
    quantity_state: str | None
    provenance: str
    confidence: float | None
    price: float | None
    occasion: str | None
    plan_item_id: int | None
    nutrients: dict[str, float | None]


class WeighIn(BaseModel):
    id: int
    measured_at: datetime | None
    weight_kg: float
    fat_pct: float | None
    muscle_pct: float | None
    visceral_fat: float | None
    condition: str | None
    counts_for_day: bool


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


class DayView(DayState):
    """The result of get_day: the state plus everything behind it."""

    plan: list[PlanItem]
    entries: list[Entry]
    subtotals_by_meal: dict[str, dict[str, float | None]]
    subtotals_by_occasion: dict[str, dict[str, float | None]]
    weigh_ins: list[WeighIn]

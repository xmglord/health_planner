"""Dishes eaten out: the figures of a public table, and portions that are ours (R9.51).

data/dishes.txt says what each one is made of; scripts/build_dishes.py works the figures out.
"""

import json
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

DATA = Path(__file__).resolve().parent.parent / "data" / "dishes.json"


class Per100(BaseModel):
    kcal: float
    protein_g: float
    fat_g: float
    carbs_g: float


class Dish(BaseModel):
    key: str
    es: str
    en: str
    unit: Literal["g", "ml"]
    sizes: tuple[float, float, float] = Field(description="Of one: small, normal and large")
    per_100: Per100
    small_per_100: Per100 | None = Field(
        None, description="When a small one is made of something else, as a taco on two tortillas"
    )


@cache
def dishes() -> dict[str, Dish]:
    found = TypeAdapter(list[Dish]).validate_python(json.loads(DATA.read_text(encoding="utf-8")))
    return {d.key: d for d in found}

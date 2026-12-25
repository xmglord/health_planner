"""What a label's figures cannot be (requirement R9.27); suite `label_check`."""

from collections.abc import Mapping
from dataclasses import dataclass

MAX_PER_100 = {"kcal": 900.0, "protein_g": 100.0, "fat_g": 100.0, "carbs_g": 100.0}
KCAL_PER_G = {"protein_g": 4.0, "fat_g": 9.0, "carbs_g": 4.0}
ENERGY_TOLERANCE = 0.15


@dataclass(frozen=True)
class LabelCheck:
    over: list[str]  # figures no food reaches per 100 g
    energy_from_macros: float | None  # None unless all four are known
    mismatch: bool


def label_check(basis_g: float, figures: Mapping[str, float | None]) -> LabelCheck:
    known = {n: v for n in MAX_PER_100 if (v := figures[n]) is not None}
    over = [n for n, v in known.items() if 100 * v / basis_g > MAX_PER_100[n]]
    if len(known) < len(MAX_PER_100):
        return LabelCheck(over, None, False)
    kcal = known["kcal"]
    energy = sum(per_g * known[n] for n, per_g in KCAL_PER_G.items())
    return LabelCheck(over, energy, abs(kcal - energy) > ENERGY_TOLERANCE * max(kcal, energy))

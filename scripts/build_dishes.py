"""Work out src/health_planner/data/dishes.json from dishes.txt and USDA FNDDS.

    python3 -I scripts/build_dishes.py FoodData_Central_survey_food_json_2024-10-31.zip

The table is in the public domain: https://fdc.nal.usda.gov/download-datasets. Only what the dishes
use is kept, so neither the zip nor a connection is needed to run the server.
"""

import difflib
import json
import sys
import zipfile
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "src/health_planner/data"
NUTRIENTS = {"208": "kcal", "203": "protein_g", "204": "fat_g", "205": "carbs_g"}


def table(path: str) -> dict[str, dict[str, float]]:
    with zipfile.ZipFile(path) as z:
        foods = json.loads(z.read(z.namelist()[0]))["SurveyFoods"]
    return {
        " ".join(f["description"].split()): {
            NUTRIENTS[n["nutrient"]["number"]]: n["amount"]
            for n in f["foodNutrients"]
            if n["nutrient"]["number"] in NUTRIENTS
        }
        for f in foods
    }


def parts_of(key: str, made: str, foods: dict[str, dict[str, float]]) -> list[tuple[str, float]]:
    parts = []
    for part in made.removesuffix(" ml").split(" + "):
        name, _, grams = part.rpartition(":")
        if name not in foods:
            near = difflib.get_close_matches(name, foods, 4, 0.4)
            raise SystemExit(f"{key}: no food {name!r}; near: {near}")
        parts.append((name, float(grams)))
    return parts


def mean(parts: list[tuple[str, float]], foods: dict[str, dict[str, float]]) -> dict[str, float]:
    """What 100 of it have."""
    whole = sum(g for _, g in parts)
    return {n: round(sum(foods[f][n] * g for f, g in parts) / whole, 2) for n in NUTRIENTS.values()}


def dish(line: str, foods: dict[str, dict[str, float]]) -> dict[str, object]:
    key, es, en, made, *rest = (x.strip() for x in line.split("|"))
    unit = "ml" if made.endswith(" ml") else "g"
    parts = parts_of(key, made, foods)
    normal = sum(g for _, g in parts)
    smaller = None
    if rest and rest[-1].startswith("small:"):
        smaller = parts_of(key, rest.pop().removeprefix("small:").strip(), foods)
    own = len(parts) > 1 or not rest or rest[0].startswith("~")
    if rest:
        sizes = [float(x) for x in rest[0].lstrip("~ ").split(",")]
    else:
        sizes = [round(normal * k) for k in (0.7, 1, 1.4)]
    if smaller:
        sizes[0] = sum(g for _, g in smaller)
    if len(sizes) != 3 or sizes != sorted(sizes) or abs(sizes[1] - normal) > 1:
        raise SystemExit(f"{key}: sizes {sizes} for a normal one of {normal:g}")
    return {
        "key": key, "es": es, "en": en, "unit": unit, "sizes": sizes, "per_100": mean(parts, foods),
        **({"small_per_100": mean(smaller, foods)} if smaller else {}),
        "made_of": [{"food": f, "amount": g} for f, g in parts], "own_portions": own,
    }  # fmt: skip


def main(path: str) -> None:
    foods = table(path)
    lines = [x for x in (DATA / "dishes.txt").read_text().splitlines() if x and x[0] != "#"]
    dishes = [dish(x, foods) for x in lines]
    text = ",\n".join(json.dumps(d, ensure_ascii=False) for d in dishes)
    (DATA / "dishes.json").write_text(f"[\n{text}\n]\n")
    print(f"{len(dishes)} dishes, {sum(bool(d['own_portions']) for d in dishes)} with our portions")


if __name__ == "__main__":
    main(sys.argv[1])

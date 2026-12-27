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


def dish(line: str, foods: dict[str, dict[str, float]]) -> dict[str, object]:
    key, es, en, made, *rest = (x.strip() for x in line.split("|"))
    unit = "ml" if made.endswith(" ml") else "g"
    parts = []
    for part in made.removesuffix(" ml").split(" + "):
        name, _, grams = part.rpartition(":")
        if name not in foods:
            near = difflib.get_close_matches(name, foods, 4, 0.4)
            raise SystemExit(f"{key}: no food {name!r}; near: {near}")
        parts.append((name, float(grams)))
    normal = sum(g for _, g in parts)
    own = len(parts) > 1 or not rest or rest[0].startswith("~")
    if rest:
        sizes = [float(x) for x in rest[0].lstrip("~ ").split(",")]
    else:
        sizes = [round(normal * k) for k in (0.7, 1, 1.4)]
    if len(sizes) != 3 or sizes != sorted(sizes) or abs(sizes[1] - normal) > 1:
        raise SystemExit(f"{key}: sizes {sizes} for a normal one of {normal:g}")
    per_100 = {
        n: round(sum(foods[f][n] * g for f, g in parts) / normal, 2) for n in NUTRIENTS.values()
    }
    return {
        "key": key, "es": es, "en": en, "unit": unit, "sizes": sizes, "per_100": per_100,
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

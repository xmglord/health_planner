"""Reference numbers for the daily-loop scenarios in docs/03-requirements.md, section 1.

The catalog is synthetic: values are realistic but invented, so the scenarios can live in the
repository and run in CI. The real days they are modelled on stay in the private data repository.

The rules follow docs/02-architecture.md, section 3, "What a day's total is". This script is a
reference for the requirements, not the implementation; Phase 3, task 3 turns its cases into the
shared test vectors. Run it after changing a scenario and copy the printed numbers:

    python3 docs/scenarios/reference_totals.py
"""

from dataclasses import dataclass, field

NUTRIENTS = ("kcal", "protein_g", "fat_g", "carbs_g")
MEASURED = {"weighed", "label_portion"}
FAT_FLOOR_SHARE = 0.20  # architecture section 5, rule 5
KCAL_PER_G_FAT = 9
# Household measures are fixed conversions to millilitres (architecture section 3, I3).
HOUSEHOLD_ML = {"tbsp": 15, "tsp": 5, "cup": 240}

# Targets: rest 2,000 kcal; strength and cardio use the default offsets (section 6, item 4).
TARGETS = {
    "rest": {"kcal": 2000, "protein_g": 170},
    "strength": {"kcal": 2450, "protein_g": 170},
    "cardio": {"kcal": 2350, "protein_g": 170},
}


@dataclass
class Product:
    name: str
    unit: str  # how quantities are logged: g, ml, piece
    basis_quantity: float
    basis_unit: str
    values: dict  # per basis; a missing key is unknown (I4)
    basis_state: str = "as_sold"
    source: str = "label"
    piece_weight_g: float | None = None
    density_g_per_ml: float | None = None
    yield_ratio: float | None = None  # as sold -> basis_state
    package_quantity: float | None = None  # in the product's unit
    category: str = "staple"


def v(kcal, p, f, c):
    return {"kcal": kcal, "protein_g": p, "fat_g": f, "carbs_g": c}


CATALOG = {
    "egg": Product("Egg", "g", 100, "g", v(143, 12.6, 9.5, 0.7), piece_weight_g=60, package_quantity=1800),
    "bacon": Product("Bacon", "g", 100, "g", v(420, 12, 40, 1), package_quantity=250),
    "linseed_bread": Product("Linseed bread", "g", 100, "g", v(260, 11, 6, 40), package_quantity=600),
    "tuna": Product("Tuna in water, drained", "g", 100, "g", v(110, 25, 1, 0), package_quantity=140),
    "monterey": Product("Monterey Jack cheese", "g", 100, "g", v(370, 24, 30, 1), package_quantity=400),
    "milk": Product("Lactose-free milk", "ml", 100, "ml", v(47, 3.2, 1.5, 4.8), density_g_per_ml=1.03,
                    package_quantity=1000),
    "shake": Product("Protein shake", "piece", 1, "piece", v(160, 30, 2, 6), piece_weight_g=330),
    "boneless": Product("Spicy boneless chicken, frozen", "g", 100, "g", v(230, 15, 12, 16), package_quantity=700),
    "nuggets": Product("Chicken nuggets, frozen", "g", 100, "g", v(250, 14, 14, 18), package_quantity=600),
    "burger": Product("Bacon burger patty", "g", 100, "g", v(190, 13, 15, 2), piece_weight_g=113, package_quantity=678),
    "bun": Product("Burger bun", "g", 100, "g", v(280, 9, 5, 50), piece_weight_g=62, package_quantity=496),
    "yogurt": Product("Strawberry yogurt", "g", 100, "g", v(95, 3.5, 2.5, 15), package_quantity=1000),
    "surimi": Product("Imitation crab", "g", 100, "g", v(95, 7, 1, 15), package_quantity=250),
    "shrimp": Product("Shrimp, frozen", "g", 100, "g", v(85, 20, 0.5, 0), basis_state="thawed",
                      yield_ratio=0.85, package_quantity=900),
    "rotisserie": Product("Rotisserie chicken, skin on, boneless", "g", 100, "g", v(200, 27, 10, 0),
                          basis_state="prepared", source="generic", category="occasional"),
    "popcorn": Product("Microwave popcorn", "g", 100, "g", v(520, 8, 30, 55), package_quantity=80,
                       category="occasional"),
    "jerky_snack": Product("Spicy beef jerky", "g", 100, "g", v(300, 40, 8, 15), category="occasional"),
    # Sugar-free gum: the label gives energy and carbohydrate only, so protein and fat are unknown.
    "gum": Product("Sugar-free gum", "g", 100, "g", {"kcal": 150, "carbs_g": 60}, category="occasional"),
    "melon": Product("Cantaloupe", "g", 100, "g", v(34, 0.8, 0.2, 8), source="generic"),
    "lager": Product("Lager beer", "ml", 100, "ml", v(43, 0.5, 0, 3.6), density_g_per_ml=1.01,
                     source="generic", category="occasional"),
    "dark_lager": Product("Dark lager beer", "ml", 100, "ml", v(50, 0.6, 0, 4.5), density_g_per_ml=1.01,
                          source="generic", category="occasional"),
    "salsa_macha": Product("Salsa macha", "g", 100, "g", v(640, 6, 66, 8), source="generic",
                           density_g_per_ml=0.92),
    # Added during the scenarios through propose_product and confirm_product (I6).
    "donut": Product("Filled donut", "piece", 1, "piece", v(390, 5, 20, 48), piece_weight_g=99,
                     source="third_party_db", category="one_off"),
    "ribeye": Product("Rib eye, cooked", "g", 100, "g", v(290, 24, 21, 0), basis_state="prepared",
                      source="generic", category="one_off"),
}


@dataclass
class Entry:
    meal: str
    product: str | None
    quantity: float
    unit: str
    provenance: str
    state: str | None = None  # state the quantity was measured in; None = the product's basis_state
    free: dict = field(default_factory=dict)  # free_* values, only when product is None
    label: str = ""


def to_basis(p: Product, qty: float, unit: str, state: str | None) -> float:
    """Convert a logged quantity to the product's basis unit and state (I3)."""
    if unit in HOUSEHOLD_ML:
        qty, unit = qty * HOUSEHOLD_ML[unit], "ml"
    if unit == "package":
        qty, unit = qty * p.package_quantity, p.unit
    if unit != p.basis_unit:
        if unit == "piece" and p.basis_unit == "g":
            qty *= p.piece_weight_g
        elif unit == "g" and p.basis_unit == "piece":
            qty /= p.piece_weight_g
        elif unit == "ml" and p.basis_unit == "g":
            qty *= p.density_g_per_ml
        elif unit == "g" and p.basis_unit == "ml":
            qty /= p.density_g_per_ml
        else:
            raise ValueError(f"no conversion {unit} -> {p.basis_unit} for {p.name}")
    if state and state != p.basis_state:
        if state == "as_sold" and p.yield_ratio:
            qty *= p.yield_ratio
        else:
            raise ValueError(f"no conversion {state} -> {p.basis_state} for {p.name}")
    return qty


def mass_g(e: Entry) -> float:
    if e.unit in HOUSEHOLD_ML:
        e = Entry(e.meal, e.product, e.quantity * HOUSEHOLD_ML[e.unit], "ml", e.provenance)
    if e.unit == "package":
        p = CATALOG[e.product]
        e = Entry(e.meal, e.product, e.quantity * p.package_quantity, p.unit, e.provenance)
    if e.unit == "g":
        return e.quantity
    if e.unit == "ml":
        p = CATALOG.get(e.product)
        return e.quantity * (p.density_g_per_ml if p and p.density_g_per_ml else 1.0)
    p = CATALOG[e.product]
    return e.quantity * p.piece_weight_g


def entry_values(e: Entry) -> dict:
    if e.product is None:
        return {n: e.free.get(n) for n in NUTRIENTS}
    p = CATALOG[e.product]
    q = to_basis(p, e.quantity, e.unit, e.state)
    return {n: (p.values[n] * q / p.basis_quantity if n in p.values else None) for n in NUTRIENTS}


def day_total(entries: list[Entry], day_type: str) -> dict:
    total = {n: 0.0 for n in NUTRIENTS}
    known_mass = {n: 0.0 for n in NUTRIENTS}
    split = {"measured": 0.0, "estimated": 0.0}
    all_mass = 0.0
    for e in entries:
        vals, m = entry_values(e), mass_g(e)
        all_mass += m
        for n in NUTRIENTS:
            if vals[n] is not None:
                total[n] += vals[n]
                known_mass[n] += m
        split["measured" if e.provenance in MEASURED else "estimated"] += vals["kcal"] or 0
    t = TARGETS[day_type]
    return {
        "total": {n: round(total[n], 1) for n in NUTRIENTS},
        "coverage_pct": {n: round(100 * known_mass[n] / all_mass, 1) for n in NUTRIENTS},
        "kcal_measured_vs_estimated": {k: round(x) for k, x in split.items()},
        "remaining": {"kcal": round(t["kcal"] - total["kcal"]), "protein_g": round(t["protein_g"] - total["protein_g"], 1)},
        "fat_floor_g": round(FAT_FLOOR_SHARE * t["kcal"] / KCAL_PER_G_FAT, 1),
    }


def consumption_g(e: Entry) -> float:
    """Stock leaves in the product's unit and as sold: a thawed weight is converted back (I7)."""
    p = CATALOG[e.product]
    qty = e.quantity
    if e.unit != p.unit:
        qty = to_basis(p, qty, e.unit, None) if p.unit == p.basis_unit else qty
    state = e.state or p.basis_state  # an entry without a state was measured in the basis state
    if state != "as_sold" and p.yield_ratio:
        qty /= p.yield_ratio
    return qty


def show(title: str, entries: list[Entry], day_type: str) -> None:
    print(f"\n## {title} ({day_type})")
    for e in entries:
        vals = entry_values(e)
        name = e.label or (CATALOG[e.product].name if e.product else "free item")
        print(f"  {e.meal:9} {name:38} {e.quantity:>7g} {e.unit:5} {e.provenance:22} "
              + " ".join(f"{n}={vals[n]:.1f}" if vals[n] is not None else f"{n}=NULL" for n in NUTRIENTS))
    for k, x in day_total(entries, day_type).items():
        print(f"  {k}: {x}")


def shopping_list(planned: dict, stock: dict) -> list:
    out = []
    for key, need in planned.items():
        p = CATALOG[key]
        short = max(0.0, need - stock.get(key, 0.0))
        packages = -(-short // p.package_quantity) if short and p.package_quantity else None
        out.append((key, need, stock.get(key, 0.0), short, packages))
    return out


# S1 — rest day at home (modelled on 2026-11-16) -------------------------------------------
S1_PLANNED_BREAKFAST = [Entry("breakfast", "egg", 240, "g", "weighed"), Entry("breakfast", "boneless", 100, "g", "weighed"),
                        Entry("breakfast", "linseed_bread", 70, "g", "weighed")]
S1_CANDIDATE_BREAKFAST = [Entry("breakfast", "egg", 240, "g", "weighed"), Entry("breakfast", "boneless", 110, "g", "weighed")]
S1 = [
    Entry("breakfast", "egg", 242, "g", "weighed"),
    Entry("breakfast", "boneless", 106, "g", "weighed"),
    Entry("lunch", "burger", 238, "g", "weighed"),
    Entry("lunch", "monterey", 31, "g", "weighed"),
    Entry("lunch", "bun", 125, "g", "weighed"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S2 — shopping day (modelled on 2026-11-10) -----------------------------------------------
S2 = [
    Entry("breakfast", "egg", 237, "g", "weighed"),
    Entry("breakfast", "bacon", 97, "g", "weighed"),
    Entry("breakfast", "linseed_bread", 50, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("lunch", "tuna", 201, "g", "weighed"),
    Entry("lunch", "monterey", 32, "g", "weighed"),
    Entry("lunch", "donut", 1, "piece", "label_portion"),
    Entry("snack", "gum", 4.5, "g", "weighed"),
    Entry("snack", "melon", 20, "g", "estimated_description", label="Cantaloupe, 2 cubes"),
    Entry("snack", "melon", 20, "g", "estimated_description", label="Cantaloupe, 2 more cubes"),
    Entry("snack", None, 10, "g", "estimated_description", free={"kcal": 35}, label="Lemon pie, a teaspoon"),
    Entry("dinner", "yogurt", 252, "g", "weighed"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S3 — eating out (modelled on 2026-11-13) -------------------------------------------------
S3_MENU_OPTIONS = {
    "Philly cheesesteak": {"kcal": 900, "protein_g": 45, "fat_g": 45, "carbs_g": 75},
    "Spicy crispy chicken sandwich": {"kcal": 750, "protein_g": 35, "fat_g": 35, "carbs_g": 70},
}
S3_BEFORE_RESTAURANT = [
    Entry("breakfast", "egg", 232, "g", "weighed"),
    Entry("breakfast", "nuggets", 100, "g", "weighed"),
    Entry("breakfast", "monterey", 29, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("snack", "jerky_snack", 5, "g", "estimated_photo"),
    Entry("snack", "jerky_snack", 20, "g", "estimated_photo"),
]
S3 = S3_BEFORE_RESTAURANT + [
    Entry("lunch", None, 300, "g", "estimated_photo", free=S3_MENU_OPTIONS["Spicy crispy chicken sandwich"],
          label="Spicy crispy chicken sandwich"),
    Entry("lunch", "dark_lager", 1000, "ml", "label_portion"),
    Entry("lunch", None, 200, "g", "estimated_photo", free={"kcal": 350, "protein_g": 12, "fat_g": 25, "carbs_g": 18},
          label="Cheese-stuffed battered chile"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S4 — cooking at home (modelled on 2026-10-31) --------------------------------------------
S4 = [
    Entry("breakfast", "egg", 238, "g", "weighed"),
    Entry("breakfast", "bacon", 52, "g", "weighed"),
    Entry("breakfast", "surimi", 40, "g", "weighed"),
    Entry("breakfast", "linseed_bread", 80, "g", "weighed"),
    Entry("lunch", "ribeye", 212, "g", "weighed"),
    Entry("lunch", "shrimp", 225, "g", "weighed"),  # no state given: the product's basis, thawed
    Entry("lunch", "linseed_bread", 76, "g", "weighed"),
    Entry("lunch", "salsa_macha", 1, "tbsp", "estimated_description", label="Salsa macha, 1 tablespoon"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]

# S5 — night out across midnight (modelled on 2026-11-14 and 15) ---------------------------
S5 = [
    Entry("breakfast", "tuna", 200, "g", "weighed"),
    Entry("breakfast", "monterey", 19, "g", "weighed"),
    Entry("breakfast", "milk", 1, "package", "label_portion"),
    Entry("breakfast", "linseed_bread", 71, "g", "weighed"),
    Entry("snack", "monterey", 10, "g", "weighed", label="Monterey, eaten right after buying"),
    Entry("lunch", None, 450, "g", "estimated_photo", free={"kcal": 1100, "protein_g": 40, "fat_g": 45, "carbs_g": 130},
          label="Half a hot honey pizza"),
    Entry("lunch", None, 250, "ml", "estimated_photo", free={"kcal": 180, "protein_g": 0, "fat_g": 0, "carbs_g": 22},
          label="Sangria, one glass"),
    Entry("dinner", "lager", 710, "ml", "label_portion", label="Lager, 2 x 355 ml"),
    Entry("dinner", None, 2000, "ml", "estimated_description", free={"kcal": 640, "protein_g": 0, "fat_g": 0, "carbs_g": 60},
          label="Paloma, first estimate 2 L"),
    Entry("dinner", "shake", 1, "piece", "label_portion"),
]
# The user corrects the paloma: mostly ice, one small bottle of soda (correct_entry supersedes it, I8).
S5_PALOMA_CORRECTED = Entry("dinner", None, 600, "ml", "estimated_description",
                            free={"kcal": 260, "protein_g": 0, "fat_g": 0, "carbs_g": 30}, label="Paloma, corrected")
S5_CORRECTED = [e for e in S5 if not e.label.startswith("Paloma")] + [S5_PALOMA_CORRECTED]


def solve_two(a: str, b: str, kcal: float, protein: float) -> tuple[float, float]:
    """Grams of products a and b whose energy and protein meet the goal (2 x 2 linear system)."""
    pa, pb = CATALOG[a].values, CATALOG[b].values
    det = pa["kcal"] * pb["protein_g"] - pb["kcal"] * pa["protein_g"]
    qa = (kcal * pb["protein_g"] - pb["kcal"] * protein) / det * 100
    qb = (pa["kcal"] * protein - kcal * pa["protein_g"]) / det * 100
    return qa, qb


if __name__ == "__main__":
    show("S1 planned breakfast", S1_PLANNED_BREAKFAST, "rest")
    goal = day_total(S1_PLANNED_BREAKFAST, "rest")["total"]
    egg_g, boneless_g = solve_two("egg", "boneless", goal["kcal"], goal["protein_g"])
    print(f"  solve without bread: egg {egg_g:.1f} g, boneless {boneless_g:.1f} g (exact)")
    pieces = round(egg_g / CATALOG["egg"].piece_weight_g)
    rounded = [Entry("breakfast", "egg", pieces, "piece", "weighed"),
               Entry("breakfast", "boneless", 5 * round(boneless_g / 5), "g", "weighed")]
    show(f"S1 solved breakfast, rounded ({pieces} eggs)", rounded, "rest")
    # The same request with the eggs fixed at 4 and only energy as the goal.
    fixed_egg = entry_values(Entry("breakfast", "egg", 4, "piece", "weighed"))
    only_b = (goal["kcal"] - fixed_egg["kcal"]) / CATALOG["boneless"].values["kcal"] * 100
    show(f"S1 solved breakfast, 4 eggs fixed, energy only (boneless exact {only_b:.1f} g)",
         [Entry("breakfast", "egg", 4, "piece", "weighed"),
          Entry("breakfast", "boneless", 5 * round(only_b / 5), "g", "weighed")], "rest")
    show("S1 candidate breakfast without bread", S1_CANDIDATE_BREAKFAST, "rest")
    show("S1 day", S1, "rest")
    egg_out = consumption_g(S1[0]) + 2 * CATALOG["egg"].piece_weight_g
    print(f"  egg stock change: -{egg_out:g} g = -{egg_out / CATALOG['egg'].piece_weight_g:.2f} pieces")

    show("S2 day", S2, "strength")
    print("  bun recount: opening 4 pcs, purchase 8 pcs, counted 13 pcs -> adjustment",
          f"{(13 - (4 + 8)) * CATALOG['bun'].piece_weight_g:+g} g")
    print("  shopping list (next 3 days):")
    for row in shopping_list({"egg": 720, "linseed_bread": 210, "monterey": 90, "bun": 372},
                             {"egg": 300, "linseed_bread": 400, "monterey": 60, "bun": 13 * 62}):
        print("   ", row)

    before = day_total(S3_BEFORE_RESTAURANT, "strength")
    show("S3 before the restaurant", S3_BEFORE_RESTAURANT, "strength")
    for name, vals in S3_MENU_OPTIONS.items():
        print(f"  option {name}: remaining after = {before['remaining']['kcal'] - vals['kcal']} kcal, "
              f"{round(before['remaining']['protein_g'] - vals['protein_g'], 1)} g protein")
    show("S3 day", S3, "strength")

    show("S4 day", S4, "strength")
    print(f"  shrimp stock change: -{consumption_g(S4[5]):.1f} g as sold for 225 g thawed")

    show("S5 day, before the correction", S5, "rest")
    show("S5 day, after the correction", S5_CORRECTED, "rest")

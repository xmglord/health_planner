"""Reference implementation of the strength rules (docs/03-requirements.md, section 8).

Like reference.py, this is the specification in executable form, not the product: ADR 0007 as
amended, and the watch conventions of ADR 0008 decision 5. Inputs and outputs are plain
dictionaries, the same shapes the JSON vectors hold. The catalog is synthetic: the exercises are
common ones and every load, range and session is invented.
"""

import math
from datetime import date
from itertools import product as cartesian

from reference import RuleError, round_half_up

KG_PER_LB = 0.45359237
WATCH_STEP_KG = 0.5  # the watch takes loads in 0.5 kg steps (ADR 0008 decision 5)
LARGE_STEP = 0.10  # a load step above this share of what is moved is a large step (L4)
DELOAD_LOAD = 0.90  # decision 4: 10% less load
DELOAD_SETS = 0.5  # decision 4: half the sets
DELOAD_DAYS = 7
TRANSITION_S = 5  # the timed step before a timed hold
EPS = 1e-9

DEFAULTS = {
    "p": 0.05,  # load step, 2-10%
    "sessions_to_advance": 2,
    "revert_margin": 2,  # in steps: 2 repetitions, or 2 x 5 s for a hold
    "jump_margin": 2,  # in steps past r_max before a large load step (L1's "one to two over")
    "stall_exposures": 3,
    "working_sets": 3,
    "max_sets": 6,  # sets done beyond the plan can raise it this far
}

# --- Synthetic catalog --------------------------------------------------------------------------

IMPLEMENTS = {
    "vest": {
        "kind": "configurable",
        "unit": "kg",
        "loads": [
            {"label": "shell", "load": 1.0, "base": True},
            {"label": "small pair", "load": 2.0},
            {"label": "large pair", "load": 5.0},
        ],
    },
    "dumbbells": {
        "kind": "fixed_set",
        "unit": "lb",
        "loads": [{"label": f"{x} lb", "load": x} for x in (5, 10, 15, 30, 32, 34)],
    },
    "plates": {
        "kind": "fixed_set",
        "unit": "kg",
        "loads": [{"label": f"{x} kg", "load": x} for x in (36.0, 38.0, 40.0, 41.0, 42.0, 45.0)],
    },
}


def _exercise(measure, r_min, r_max, slots=(), bodyweight=True, big_jump=False):
    return {
        "measure": measure,
        "r_min": r_min,
        "r_max": r_max,
        "slots": [{"implement": i, "count": n} for i, n in slots],
        "bodyweight": bodyweight,
        "big_jump": big_jump,
    }


EXERCISES = {
    "incline_push_up": _exercise("reps", 8, 12),
    "push_up": _exercise("reps", 8, 12),
    "diamond_push_up": _exercise("reps", 6, 10),
    "ring_row": _exercise("reps", 8, 12, [("vest", 1)]),
    "feet_up_row": _exercise("reps", 6, 10, [("vest", 1)]),
    "one_arm_row": _exercise("reps", 3, 6, [("vest", 1)], big_jump=True),
    "tuck_hold": _exercise("seconds", 20, 40),
    "straddle_hold": _exercise("seconds", 10, 30),
    "goblet_squat": _exercise("reps", 8, 12, [("plates", 1)], bodyweight=False),
    "curl": _exercise("reps", 10, 15, [("dumbbells", 1)], bodyweight=False),
    "split_squat": _exercise("reps", 8, 12, [("vest", 1), ("dumbbells", 2)]),
}


# --- Loads --------------------------------------------------------------------------------------


def _slot_options(slot: dict) -> list[tuple[float, list[str]]]:
    """Every load one slot can carry, lightest first, as (kilograms, labels). Nothing is one."""
    implement = IMPLEMENTS[slot["implement"]]
    factor = slot["count"] * (KG_PER_LB if implement["unit"] == "lb" else 1.0)
    rows = implement["loads"]
    if implement["kind"] == "fixed_set":
        picks = [[r] for r in rows]
    else:
        base = [r for r in rows if r.get("base")]
        parts = [r for r in rows if not r.get("base")]
        picks = [
            base + [r for r, used in zip(parts, mask, strict=True) if used]
            for mask in cartesian((0, 1), repeat=len(parts))
        ]
    options = [(0.0, [])] + [
        (sum(r["load"] for r in pick) * factor, [r["label"] for r in pick]) for pick in picks
    ]
    options.sort(key=lambda o: (o[0], len(o[1])))
    distinct = []
    for o in options:
        if not distinct or o[0] - distinct[-1][0] > EPS:
            distinct.append(o)
    return distinct


def slot_kg(slot: dict, labels: list[str]) -> float:
    for kg, option in _slot_options(slot):
        if option == labels:
            return kg
    raise RuleError("invalid_argument", f"{slot['implement']} has no load {labels}")


def load_kg(exercise: str, load: dict) -> float:
    """Kilograms of a load: {implement: [labels]}, each slot times its count."""
    slots = {s["implement"]: s for s in EXERCISES[exercise]["slots"]}
    for implement in load:
        if implement not in slots:
            raise RuleError("invalid_argument", f"{exercise} does not take {implement}")
    return sum(slot_kg(slots[i], labels) for i, labels in load.items())


def watch_kg(kg: float) -> float:
    return round_half_up(kg, WATCH_STEP_KG)


def _combinations(exercise: str) -> list[dict]:
    """Every load the exercise can carry: one option per slot. Fewest parts first among equals."""
    e = EXERCISES[exercise]
    found = []
    for combo in cartesian(*(_slot_options(s) for s in e["slots"])):
        total = sum(kg for kg, _ in combo)
        if total < EPS and not e["bodyweight"]:
            continue  # the implement is the whole load, so there must be one
        load = {s["implement"]: o[1] for s, o in zip(e["slots"], combo, strict=True) if o[1]}
        found.append({"kg": total, "per_slot": [kg for kg, _ in combo], "load": load})
    found.sort(key=lambda c: (c["kg"], sum(len(x) for x in c["load"].values())))
    return found


def _per_slot(exercise: str, load: dict) -> list[float]:
    return [slot_kg(s, load.get(s["implement"], [])) for s in EXERCISES[exercise]["slots"]]


def is_large(exercise: str, before_kg: float, after_kg: float, body_kg: float | None) -> bool:
    """Whether a step is above 10% of what is moved: the load, and on a bodyweight exercise the
    body with it (ADR 0007, amendment of 2026-12-24). Without a known body weight only the load
    counts, which is stricter; with neither there is nothing to compare, so it is not large."""
    moved = before_kg + ((body_kg or 0) if EXERCISES[exercise]["bodyweight"] else 0)
    return moved > EPS and (after_kg - before_kg) / moved > LARGE_STEP + EPS


def next_load(exercise: str, load: dict, p: float, body_kg: float | None = None) -> dict | None:
    """The next load up (decision 1, L1 and L4), or None at the top.

    No slot gets lighter, so the step only adds. The heaviest load within p is taken; when the
    first one available is beyond p it is taken instead. `p` is a share of the load alone, so on a
    bodyweight exercise the load rises one available step at a time.
    """
    now, slots = load_kg(exercise, load), _per_slot(exercise, load)
    up = [
        c
        for c in _combinations(exercise)
        if c["kg"] > now + EPS
        and all(n >= s - EPS for n, s in zip(c["per_slot"], slots, strict=True))
    ]
    if not up:
        return None
    within = [c for c in up if c["kg"] <= now * (1 + p) + EPS]
    kg = max(c["kg"] for c in within) if within else up[0]["kg"]
    pick = next(c for c in up if abs(c["kg"] - kg) <= EPS)
    large = is_large(exercise, now, pick["kg"], body_kg)
    return {"load": pick["load"], "kg": pick["kg"], "large": large}


def lighter_load(exercise: str, load: dict, share: float) -> dict:
    """The heaviest load at or under a share of this one, no slot heavier; the same load if none."""
    now, slots = load_kg(exercise, load), _per_slot(exercise, load)
    down = [
        c
        for c in _combinations(exercise)
        if c["kg"] <= now * share + EPS
        and all(n <= s + EPS for n, s in zip(c["per_slot"], slots, strict=True))
    ]
    if not down:
        return {"load": load, "kg": now}
    kg = max(c["kg"] for c in down)
    pick = next(c for c in down if abs(c["kg"] - kg) <= EPS)
    return {"load": pick["load"], "kg": pick["kg"]}


# --- Progression --------------------------------------------------------------------------------


def step_of(exercise: str) -> int:
    """One step of progress: 1 repetition, or 5 seconds of a hold."""
    return 5 if EXERCISES[exercise]["measure"] == "seconds" else 1


def rounds(exposure: dict, working_sets: int) -> list[float | None]:
    """One value per working set: the weaker side of a unilateral one. None when the set is
    missing or was done lighter than the first set, so it counts as falling short."""
    exercise = exposure["exercise"]
    base = load_kg(exercise, exposure["load"])
    by_round: dict[int, float | None] = {}
    for s in exposure["sets"]:
        value = s["value"]
        if s.get("load") is not None and load_kg(exercise, s["load"]) < base - EPS:
            value = None
        n = s["round"]
        if n in by_round and (value is None or by_round[n] is None):
            by_round[n] = None
        else:
            by_round[n] = min(value, by_round[n]) if n in by_round else value
    return [by_round.get(n) for n in range(1, working_sets + 1)]


def sets_in_force(exposures: list[dict], exercise: str, q: dict) -> tuple[list[int], int]:
    """How many sets each past session was asked for, and how many the next one is.

    Doing more sets than asked in as many regular sessions in a row as it takes to advance adds
    one, up to `max_sets`. Each variation starts from `working_sets`. A session is judged on the
    sets it was asked for, so a weak extra one never holds it back."""
    asked, current = [], {}
    for x in exposures:
        n, streak = current.get(x["exercise"], (q["working_sets"], 0))
        asked.append(n)
        if x["kind"] == "regular":
            done = max([s["round"] for s in x["sets"]], default=0)
            more = sum(r is not None for r in rounds(x, done)) > n
            streak = streak + 1 if more else 0
            if streak == q["sessions_to_advance"]:
                n, streak = max(n, min(n + 1, q["max_sets"])), 0
        current[x["exercise"]] = (n, streak)
    return asked, current.get(exercise, (q["working_sets"], 0))[0]


def _mean(values: list[float | None]) -> float:
    done = [x for x in values if x is not None]
    return sum(done) / len(done) if done else 0.0


def _reached(values: list[float | None], bound: float) -> bool:
    return all(x is not None and x >= bound for x in values)


def _add_a_step(values, exercise, cap) -> list[float]:
    """Each set that fell short gets one step more than it did, inside [r_min, cap]."""
    low, step = EXERCISES[exercise]["r_min"], step_of(exercise)
    targets = [None if x is None else min(cap, max(low, x + step)) for x in values]
    known = [t for t in targets if t is not None]
    fill = min(known) if known else low
    return [fill if t is None else t for t in targets]


def next_prescription(i: dict) -> dict:
    """The next session of one exercise or ladder (ADR 0007 decisions 1, 2 and 4).

    `ladder` lists its variations, easiest first; a rule without a ladder has one. `exposures` are
    in date order, each with a `kind`: `regular`; `hold`, done under an open hold; `override`, a
    one-off the user changed; `deload`. Only regular and hold sessions are a starting point, and
    only regular ones count toward advancing or stalling.
    """
    q = DEFAULTS | i["params"]
    ladder, start_sets = i["ladder"], q["working_sets"]
    if i["rule"] not in ("double_progression", "ladder", "none"):
        raise RuleError("invalid_argument", "unknown rule")
    if not 0.02 <= q["p"] <= 0.10:
        raise RuleError("out_of_range", "p is a load step between 2% and 10%")
    if any(x["exercise"] not in ladder for x in i["exposures"]):
        raise RuleError("invalid_argument", "an exposure of an exercise outside the ladder")

    def result(outcome, exercise, load, targets, flags=()):
        return {
            "outcome": outcome,
            "exercise": exercise,
            "load": load,
            "load_kg": load_kg(exercise, load),
            "targets": targets,
            "flags": list(flags),
        }

    base = [x for x in i["exposures"] if x["kind"] in ("regular", "hold")]
    if not base:
        start = i.get("start") or {"exercise": ladder[0], "load": {}}
        low = EXERCISES[start["exercise"]]["r_min"]
        return result("first_time", start["exercise"], start["load"], [low] * start_sets)

    last = base[-1]
    exercise, load = last["exercise"], last["load"]
    asked, n_sets = sets_in_force(i["exposures"], exercise, q)
    asked_of = {id(x): n for x, n in zip(i["exposures"], asked, strict=True)}

    def judged(x):
        return rounds(x, asked_of[id(x)])

    values = judged(last)
    e, step = EXERCISES[exercise], step_of(exercise)
    done = [x for x in values if x is not None]
    same = last.get("targets") or done or [e["r_min"]] * n_sets

    if i["rule"] == "none":
        return result("none", exercise, load, same)
    if i.get("hold"):
        return result("hold", exercise, load, same)

    # A deload lasts a week from its first session, then training resumes from the last base.
    after = i["exposures"][i["exposures"].index(last) + 1 :]
    deloads = [x for x in after if x["kind"] == "deload"]
    day = date.fromisoformat(i["day"])

    def deload():
        light = lighter_load(exercise, load, DELOAD_LOAD)
        count = math.ceil(n_sets * DELOAD_SETS)
        targets = [t if t is not None else e["r_min"] for t in rounds(last, count)]
        return result("deload", exercise, light["load"], targets)

    if deloads and (day - date.fromisoformat(deloads[0]["day"])).days < DELOAD_DAYS:
        return deload()

    regular = [x for x in base if x["kind"] == "regular"]
    rung = ladder.index(exercise)

    def rank(x):
        return (ladder.index(x["exercise"]), load_kg(x["exercise"], x["load"]))

    # Revert: the first session after a harder variation or a large load step fell far short.
    if len(base) > 1 and last["kind"] == "regular":
        before = base[-2]
        harder = rank(last)[0] > rank(before)[0]
        jumped = rank(last)[0] == rank(before)[0] and is_large(
            exercise, rank(before)[1], rank(last)[1], i.get("body_kg")
        )
        if (harder or jumped) and _mean(values) < e["r_min"] - q["revert_margin"] * step:
            top = EXERCISES[before["exercise"]]["r_max"]
            back = sets_in_force(i["exposures"], before["exercise"], q)[1]
            return result("revert", before["exercise"], before["load"], [top] * back)

    # Step back: two sessions in a row under r_min on the same variation.
    if i["rule"] == "ladder" and rung > 0 and len(regular) > 1 and last["kind"] == "regular":
        pair = regular[-2:]
        if all(x["exercise"] == exercise and _mean(judged(x)) < e["r_min"] for x in pair):
            easier = ladder[rung - 1]
            top = EXERCISES[easier]["r_max"]
            worn = [x for x in base if x["exercise"] == easier]
            back = sets_in_force(i["exposures"], easier, q)[1]
            return result("step_back", easier, worn[-1]["load"] if worn else {}, [top] * back)

    up = next_load(exercise, load, q["p"], i.get("body_kg"))
    cap = e["r_max"] + (q["jump_margin"] * step if up and up["large"] else 0)
    if _reached(values, cap):
        if up:
            flags = ["large_step"] if up["large"] else []
            return result("progress_load", exercise, up["load"], [e["r_min"]] * n_sets, flags)
        if i["rule"] == "ladder" and rung + 1 < len(ladder):
            streak = 0
            for x in reversed(regular):
                if x["exercise"] != exercise or abs(rank(x)[1] - rank(last)[1]) > EPS:
                    break
                if not _reached(judged(x), e["r_max"]):
                    break
                streak += 1
            if streak < q["sessions_to_advance"]:
                return result("hold", exercise, load, [e["r_max"]] * n_sets)
            harder = ladder[rung + 1]
            h = EXERCISES[harder]
            carried = {}
            if not h["big_jump"] and load:
                kept = {s["implement"] for s in h["slots"]}
                same_slots = {k: x for k, x in load.items() if k in kept}
                if same_slots:
                    # Half the load that is carried over, rounded down to an available one.
                    half = lighter_load(harder, same_slots, 0.5)
                    carried = half["load"] if half["load"] != same_slots else {}
            return result("advance", harder, carried, [h["r_min"]] * start_sets)
        return result("hold", exercise, load, [e["r_max"]] * n_sets, ["exhausted"])

    # Stall: none of the last sessions beat the first of them. A finished deload starts afresh.
    since = i["exposures"]
    past = [k for k, x in enumerate(since) if x["kind"] == "deload"]
    fresh = [x for x in since[past[-1] + 1 :] if x["kind"] == "regular"] if past else regular
    window = fresh[-q["stall_exposures"] :]

    def measure(x):
        # Sets done beyond the planned ones count here, and only here: they are progress, and a
        # weak extra set never holds back what the planned ones earned.
        done_sets = max([s["round"] for s in x["sets"]], default=0)
        return (*rank(x), sum(r or 0 for r in rounds(x, done_sets)))

    flat = all(measure(x) <= measure(window[0]) for x in window[1:])
    if last["kind"] == "regular" and len(window) == q["stall_exposures"] and flat:
        return deload()

    return result("progress_reps", exercise, load, _add_a_step(rounds(last, n_sets), exercise, cap))


def drop_set_prescription(segments: list[dict]) -> dict:
    """Each segment by its own repetitions (amendment of 2026-12-16). The segments run without a
    rest between them, so what they share, the load and the number of sets, changes only when
    every segment asks for the same change; meanwhile a segment that asked holds."""
    out = [next_prescription(s) for s in segments]
    outcomes = {o["outcome"] for o in out}
    shared = {"progress_load", "deload", "revert"}
    if len(outcomes) > 1 and outcomes & shared:
        for k, (o, s) in enumerate(zip(out, segments, strict=True)):
            if o["outcome"] not in shared:
                continue
            base = [x for x in s["exposures"] if x["kind"] in ("regular", "hold")][-1]
            n = sets_in_force(s["exposures"], base["exercise"], DEFAULTS | s["params"])[1]
            e = EXERCISES[base["exercise"]]
            values = [e["r_min"] if x is None else max(e["r_min"], x) for x in rounds(base, n)]
            out[k] = {
                "outcome": "hold",
                "exercise": base["exercise"],
                "load": base["load"],
                "load_kg": load_kg(base["exercise"], base["load"]),
                "targets": values,
                "flags": ["waits_for_segments"],
            }
    return {"segments": out}


# --- Session builder ----------------------------------------------------------------------------


def _describe(p: dict, s: dict, labels: dict, first: bool) -> str:
    """What the watch cannot show, in the order it is needed: written to be read in the session."""
    parts = []
    if p.get("garmin_name") is None:
        parts.append(p["name"])
    if s.get("segment") is not None:
        parts.append(f"{labels['segment']} {s['segment']}")
    if s.get("side"):
        parts.append(labels[s["side"]])
    if s.get("load_label"):
        parts.append(s["load_label"])
    for k in ("tempo", "note"):
        if p.get(k):
            parts.append(p[k])
    if first and p.get("setup_note"):
        parts.append(p["setup_note"])
    return "; ".join(parts)


def _set_steps(p: dict, s: dict, labels: dict, first: bool) -> list[dict]:
    kg = watch_kg(s.get("load_kg") or 0)
    name = p.get("garmin_name")
    if kg > 0 and p.get("garmin_weighted_name"):
        name = p["garmin_weighted_name"]
    work = {
        "type": "work",
        "category": p["garmin_category"],
        "name": name,
        "weight_kg": kg if kg > 0 else None,
        "description": _describe(p, s, labels, first),
    }
    if p["set_type"] == "skill":
        return [work | {"end": "lap", "value": None}]  # an attempt lasts what it lasts
    if p["measure"] == "seconds":
        return [
            {"type": "transition", "end": "time", "value": TRANSITION_S},
            work | {"end": "time", "value": s["target"]},
        ]
    return [work | {"end": "reps", "value": s["target"]}]


def build_session(session: dict, labels: dict) -> list[dict]:
    """The planned session as watch steps. Exercises in straight sets, an open rest after every
    set, none between the segments of a drop set; equal rounds in a row become one repeat."""
    steps = []
    for p in session["prescriptions"]:
        if not p["sets"]:
            raise RuleError("invalid_argument", f"{p['name']} has no sets")
        by_round: dict[int, list[dict]] = {}
        for s in p["sets"]:
            by_round.setdefault(s["round"], []).append(s)
        built = []
        for r in sorted(by_round):
            row = []
            sets = by_round[r]
            for k, s in enumerate(sets):
                row += _set_steps(p, s, labels, first=k == 0)
                drops_on = s.get("segment") is not None and k + 1 < len(sets)
                if not drops_on:
                    row.append({"type": "rest", "end": "lap", "value": None})
            built.append(row)
        k = 0
        while k < len(built):
            n = 1
            while k + n < len(built) and built[k + n] == built[k]:
                n += 1
            steps += [{"type": "repeat", "times": n, "steps": built[k]}] if n > 1 else built[k]
            k += n
    return steps


# --- Set matching -------------------------------------------------------------------------------

GAP = 1.5  # cost of leaving a set without a pair
WRONG_NAME, NO_NAME = 3.5, 1.0  # a wrong name costs more than two gaps, so it never pairs


def _pair(planned: dict, read: dict) -> dict:
    """What a read set says against its planned one (T5)."""
    watch_value = read["seconds"] if planned["measure"] == "seconds" else read["reps"]
    value = watch_value
    if planned["measure"] == "seconds" and value is not None:
        value = max(0, value - planned.get("setup_offset_s", 0))
    planned_kg, kg = planned.get("load_kg") or 0, read.get("weight_kg") or 0
    exact = abs(watch_kg(planned_kg) - kg) <= EPS
    changed = []
    if value != planned["target"]:
        changed.append("value")
    if not exact:
        changed.append("load")
    return {
        "planned": planned["id"],
        "read": read["index"],
        "value": value,
        "load_kg": planned_kg if exact else kg,
        "load_precision": "exact" if exact else "watch_rounded",
        "changed": changed,
        "name_conflict": read.get("exercise") not in (None, planned["exercise"]),
    }


def _cost(planned: dict, read: dict) -> float:
    if read.get("exercise") is None:
        name = NO_NAME
    else:
        name = 0.0 if read["exercise"] == planned["exercise"] else WRONG_NAME
    value = read["seconds"] if planned["measure"] == "seconds" else read["reps"]
    if value is None:
        return name + 1.0
    return name + min(1.0, abs(value - planned["target"]) / planned["target"])


def match_sets(planned: list[dict], read: list[dict]) -> dict:
    """Pair the sets read from the watch with the planned ones, by order.

    With equal counts every set pairs with the one in its place. Otherwise the result is only a
    proposal: the cheapest alignment that keeps both orders, for the user to confirm. A read set's
    `exercise` is a name a person or a planned workout gave it, never the watch's own guess.
    """
    if len(planned) == len(read):
        pairs = [_pair(p, r) for p, r in zip(planned, read, strict=True)]
        return {"counts_match": True, "pairs": pairs, "missing": [], "extra": []}
    n, m = len(planned), len(read)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for a in range(n - 1, -1, -1):
        best[a][m] = best[a + 1][m] + GAP
    for b in range(m - 1, -1, -1):
        best[n][b] = best[n][b + 1] + GAP
    for a in range(n - 1, -1, -1):
        for b in range(m - 1, -1, -1):
            best[a][b] = min(
                _cost(planned[a], read[b]) + best[a + 1][b + 1],
                best[a + 1][b] + GAP,
                best[a][b + 1] + GAP,
            )
    pairs, missing, extra = [], [], []
    a = b = 0
    while a < n or b < m:
        # Ties: pair first, then a planned set left undone, then an extra one.
        both = a < n and b < m
        if both and abs(best[a][b] - _cost(planned[a], read[b]) - best[a + 1][b + 1]) <= EPS:
            pairs.append(_pair(planned[a], read[b]))
            a, b = a + 1, b + 1
            continue
        if a < n and abs(best[a][b] - best[a + 1][b] - GAP) <= EPS:
            missing.append(planned[a]["id"])
            a += 1
        else:
            extra.append(read[b]["index"])
            b += 1
    return {"counts_match": False, "pairs": pairs, "missing": missing, "extra": extra}

"""The strength suites of the shared test vectors (docs/03-requirements.md, section 8).

generate.py writes them with the others. Every session here is invented.
"""

import reference_training as ref
from vector_format import case, close, run, suite

LABELS = {"left": "left side", "right": "right side", "segment": "segment"}


def training_catalog() -> dict:
    return {
        "format_version": 1,
        "description": "Synthetic implements and exercises the strength suites refer to by key.",
        "implements": ref.IMPLEMENTS,
        "exercises": ref.EXERCISES,
    }


def agrees(have, want) -> bool:
    if isinstance(want, dict):
        return isinstance(have, dict) and all(agrees(have[k], x) for k, x in want.items())
    if isinstance(want, float):
        return close(have, want)
    return have == want


def checked(cid, description, input_, got, derivation=None, expect=None):
    """A case whose hand-derived fields, when given, must agree with the reference."""
    for k, want in (expect or {}).items():
        assert agrees(got[k], want), f"{cid}: {k} is {got[k]}, derived {want}"
    assert not derivation or expect, f"{cid}: a derivation needs expected values"
    return case(cid, description, input_, got, derivation)


# --- training_loads.json ------------------------------------------------------------------------


def load_op(i: dict) -> dict:
    exercise, load = i["exercise"], i["load"]
    kg = ref.load_kg(exercise, load)
    if i["operation"] == "total":
        return {"kg": kg, "watch_kg": ref.watch_kg(kg)}
    if i["operation"] == "next":
        if not 0.02 <= i["p"] <= 0.10:
            raise ref.RuleError("out_of_range", "p")
        return {"next": ref.next_load(exercise, load, i["p"], i.get("body_kg"))}
    return ref.lighter_load(exercise, load, i["share"])


def load_case(cid, description, input_, derivation=None, expect=None):
    return checked(cid, description, input_, run(load_op, input_), derivation, expect)


def training_loads() -> dict:
    def total(exercise, **load):
        return {"operation": "total", "exercise": exercise, "load": load}

    def nxt(exercise, p=0.05, **load):
        return {"operation": "next", "exercise": exercise, "load": load, "p": p}

    def lighter(exercise, share, **load):
        return {"operation": "lighter", "exercise": exercise, "load": load, "share": share}

    cases = [
        load_case(
            "no_load",
            "A bodyweight exercise with nothing added",
            total("ring_row"),
            "nothing worn: 0 kg",
            {"kg": 0.0, "watch_kg": 0.0},
        ),
        load_case(
            "vest_and_pair",
            "A vest and two dumbbells, in kilograms and pounds",
            total("split_squat", vest=["shell", "small pair"], dumbbells=["10 lb"]),
            "1 + 2 + 2 x 10 x 0.45359237 = 12.0718474 kg, 12.0 on the watch",
            {"kg": 12.0718474, "watch_kg": 12.0},
        ),
        load_case(
            "watch_rounds_up",
            "The watch takes the nearest half kilogram",
            total("curl", dumbbells=["15 lb"]),
            "15 lb = 6.80388555 kg; / 0.5 = 13.6, half up 14, so 7.0",
            {"kg": 6.80388555, "watch_kg": 7.0},
        ),
        load_case(
            "unknown_part",
            "A load the implement does not have",
            total("ring_row", vest=["shell", "anvil"]),
        ),
        load_case(
            "implement_not_taken",
            "An implement the exercise does not use",
            total("ring_row", dumbbells=["5 lb"]),
        ),
        load_case(
            "next_heaviest_within_p",
            "Two loads fit under the step: the heaviest is taken (L1, rounded down)",
            nxt("goblet_squat", plates=["40.0 kg"]),
            "40 x 1.05 = 42: 41 and 42 fit, take 42",
            {"next": {"load": {"plates": ["42.0 kg"]}, "kg": 42.0, "large": False}},
        ),
        load_case(
            "next_implement_step",
            "The implement's step is above p but not above 10%: it is an ordinary step (L4)",
            nxt("goblet_squat", plates=["38.0 kg"]),
            "38 x 1.05 = 39.9: nothing fits; the first up is 40, 2/38 = 5.3%",
            {"next": {"load": {"plates": ["40.0 kg"]}, "kg": 40.0, "large": False}},
        ),
        load_case(
            "next_large",
            "The first load up is above 10%: a large step",
            nxt("goblet_squat", p=0.02, plates=["45.0 kg"]) | {"load": {"plates": ["36.0 kg"]}},
            "36 x 1.02 = 36.72: nothing fits; the first up is 38, 5.6%: not large yet",
            {"next": {"load": {"plates": ["38.0 kg"]}, "kg": 38.0, "large": False}},
        ),
        load_case(
            "next_double",
            "From 5 lb to 10 lb doubles the load",
            nxt("curl", dumbbells=["5 lb"]),
            "10 lb = 4.5359237 kg, a step of 100%",
            {"next": {"load": {"dumbbells": ["10 lb"]}, "kg": 4.5359237, "large": True}},
        ),
        load_case(
            "next_first_load",
            "The first load on a bodyweight exercise is the lightest one, never large",
            nxt("ring_row"),
            "the empty shell, 1 kg",
            {"next": {"load": {"vest": ["shell"]}, "kg": 1.0, "large": False}},
        ),
        load_case(
            "next_with_body",
            "On a bodyweight exercise the step is compared with the body and the load together",
            nxt("ring_row", vest=["shell"]) | {"body_kg": 60.0},
            "from 1 to 3 kg: 2 / (60 + 1) = 3.3%, not large",
            {"next": {"load": {"vest": ["shell", "small pair"]}, "kg": 3.0, "large": False}},
        ),
        load_case(
            "next_with_body_large",
            "A step can be large even with the body counted",
            nxt("split_squat", vest=["shell", "small pair", "large pair"], dumbbells=["15 lb"])
            | {"body_kg": 60.0},
            "8 + 13.6077711 to 8 + 27.2155422: 13.6 / 81.6 = 16.7%",
            {
                "next": {
                    "load": {"vest": ["shell", "small pair", "large pair"], "dumbbells": ["30 lb"]},
                    "kg": 35.2155422,
                    "large": True,
                }
            },
        ),
        load_case(
            "next_body_does_not_count",
            "When the implement is the whole load, the body weight changes nothing",
            nxt("curl", dumbbells=["5 lb"]) | {"body_kg": 60.0},
            "10 lb over 5 lb is still 100%",
            {"next": {"load": {"dumbbells": ["10 lb"]}, "kg": 4.5359237, "large": True}},
        ),
        load_case(
            "next_two_slots",
            "Only additions count: no slot gets lighter to reach a closer total",
            nxt("split_squat", vest=["shell", "large pair"], dumbbells=["10 lb"]),
            "6 + 9.0718474 = 15.0718474; the vest's next is 8, total 17.0718474 (+13.3%); two "
            "15 lb are 13.6077711, total 19.6077711. The lighter one, large. A vest of 3 with two "
            "15 lb is 16.6 kg, closer, but takes weight off the vest",
            {
                "next": {
                    "load": {"vest": ["shell", "small pair", "large pair"], "dumbbells": ["10 lb"]},
                    "kg": 17.0718474,
                    "large": True,
                }
            },
        ),
        load_case(
            "next_none",
            "Nothing heavier is left",
            nxt("goblet_squat", plates=["45.0 kg"]),
            "45 is the last plate",
            {"next": None},
        ),
        load_case(
            "p_out_of_range",
            "A load step above 10% is refused (rule 4)",
            nxt("goblet_squat", p=0.15, plates=["40.0 kg"]),
        ),
        load_case(
            "deload_rounds_down",
            "10% less, rounded down to an available load",
            lighter("goblet_squat", 0.9, plates=["42.0 kg"]),
            "42 x 0.9 = 37.8: 36",
            {"load": {"plates": ["36.0 kg"]}, "kg": 36.0},
        ),
        load_case(
            "deload_to_bodyweight",
            "Under the lightest load, a bodyweight exercise goes without",
            lighter("ring_row", 0.9, vest=["shell"]),
            "0.9 kg is under the shell: nothing",
            {"load": {}, "kg": 0.0},
        ),
        load_case(
            "deload_nothing_lighter",
            "The lightest dumbbell stays: the implement is the whole load",
            lighter("curl", 0.9, dumbbells=["5 lb"]),
            "nothing under 5 lb: 2.26796185 kg stays",
            {"load": {"dumbbells": ["5 lb"]}, "kg": 2.26796185},
        ),
    ]
    return suite(
        "training_loads",
        "Loads made of parts: the total in kilograms, the watch's half kilogram, and the next "
        "load up or down that exists.",
        ["R8.1", "R8.2", "R8.3", "R8.4"],
        cases,
    )


# --- training_progression.json ------------------------------------------------------------------


def expo(day, exercise, values, load=None, kind="regular", targets=None, sets=None):
    x = {
        "day": day,
        "exercise": exercise,
        "kind": kind,
        "load": load or {},
        "sets": sets or [{"round": n + 1, "value": r} for n, r in enumerate(values)],
    }
    if targets:
        x["targets"] = targets
    return x


def sided(pairs):
    return [
        {"round": n + 1, "side": side, "value": r}
        for n, pair in enumerate(pairs)
        for side, r in zip(("left", "right"), pair, strict=True)
    ]


def ask(ladder, exposures, day="2030-01-31", rule=None, **more):
    rule = rule or ("ladder" if len(ladder) > 1 else "double_progression")
    params = more.pop("params", {})
    return {
        "rule": rule,
        "ladder": ladder,
        "params": ref.DEFAULTS | params,
        "day": day,
        "exposures": exposures,
    } | more


def progression_op(i: dict) -> dict:
    if "segments" in i:
        return ref.drop_set_prescription(i["segments"])
    return ref.next_prescription(i)


def step_case(cid, description, input_, derivation=None, expect=None):
    return checked(cid, description, input_, run(progression_op, input_), derivation, expect)


def training_progression() -> dict:
    p40, p42 = {"plates": ["40.0 kg"]}, {"plates": ["42.0 kg"]}
    lb5, lb10 = {"dumbbells": ["5 lb"]}, {"dumbbells": ["10 lb"]}
    full = {"vest": ["shell", "small pair", "large pair"]}
    squat, curl = ["goblet_squat"], ["curl"]
    push = ["incline_push_up", "push_up", "diamond_push_up"]
    row = ["ring_row", "feet_up_row", "one_arm_row"]
    hold = ["tuck_hold", "straddle_hold"]
    cases = [
        step_case(
            "first_time",
            "No history: the bottom of the range at the load the user names",
            ask(squat, [], start={"exercise": "goblet_squat", "load": p40}),
            "three sets of r_min",
            {"outcome": "first_time", "targets": [8, 8, 8], "load_kg": 40.0},
        ),
        step_case(
            "add_a_repetition",
            "Each set that fell short gets one repetition more; one at the top stays",
            ask(squat, [expo("2030-01-24", "goblet_squat", [12, 11, 9], p40)]),
            "12 stays at r_max; 11 + 1; 9 + 1",
            {"outcome": "progress_reps", "targets": [12, 12, 10], "load_kg": 40.0},
        ),
        step_case(
            "never_under_the_range",
            "A set far under the range is asked for r_min, not for one more than it did",
            ask(squat, [expo("2030-01-24", "goblet_squat", [9, 8, 4], p40)]),
            "4 + 1 = 5 is under r_min = 8",
            {"outcome": "progress_reps", "targets": [10, 9, 8]},
        ),
        step_case(
            "set_not_done",
            "A set left undone falls short and takes the lowest of the other targets",
            ask(squat, [expo("2030-01-24", "goblet_squat", [12, 10], p40)]),
            "12 and 11; the third takes 11",
            {"outcome": "progress_reps", "targets": [12, 11, 11]},
        ),
        step_case(
            "set_done_lighter",
            "A set done with less load does not count as reaching the target",
            ask(
                squat,
                [
                    expo(
                        "2030-01-24",
                        "goblet_squat",
                        [],
                        p40,
                        sets=[
                            {"round": 1, "value": 12},
                            {"round": 2, "value": 12},
                            {"round": 3, "value": 12, "load": {"plates": ["36.0 kg"]}},
                        ],
                    )
                ],
            ),
            "the third set is not at 40 kg, so the load does not rise",
            {"outcome": "progress_reps", "targets": [12, 12, 12], "load_kg": 40.0},
        ),
        step_case(
            "raise_the_load",
            "Every set at the top: the next load, back at the bottom of the range",
            ask(squat, [expo("2030-01-24", "goblet_squat", [12, 12, 13], p40)]),
            "40 x 1.05 = 42",
            {"outcome": "progress_load", "targets": [8, 8, 8], "load_kg": 42.0},
        ),
        step_case(
            "weaker_side_counts",
            "A unilateral set is worth its weaker side",
            ask(
                ["split_squat"],
                [
                    expo(
                        "2030-01-24",
                        "split_squat",
                        [],
                        {"dumbbells": ["15 lb"]},
                        sets=sided([(12, 12), (12, 11), (10, 12)]),
                    )
                ],
            ),
            "12, 11 and 10, so 12, 12 and 11 (the shell adds 1 to 13.6 kg, not a large step)",
            {"outcome": "progress_reps", "targets": [12, 12, 11]},
        ),
        step_case(
            "large_step_waits",
            "The next dumbbell doubles the load, so repetitions go past the range first",
            ask(curl, [expo("2030-01-24", "curl", [15, 15, 15], lb5)]),
            "cap = 15 + 2 = 17; 15 + 1 = 16",
            {"outcome": "progress_reps", "targets": [16, 16, 16]},
        ),
        step_case(
            "large_step_taken",
            "Two repetitions over in every set: the large step, flagged",
            ask(curl, [expo("2030-01-24", "curl", [17, 17, 17], lb5)]),
            "17 = 15 + 2 in every set; 10 lb = 4.5359237 kg from r_min",
            {
                "outcome": "progress_load",
                "targets": [10, 10, 10],
                "load_kg": 4.5359237,
                "flags": ["large_step"],
            },
        ),
        step_case(
            "large_step_reverted",
            "The first session after a large step falls far short: back to the load before",
            ask(
                curl,
                [
                    expo("2030-01-20", "curl", [17, 17, 17], lb5),
                    expo("2030-01-24", "curl", [8, 7, 6], lb10),
                ],
            ),
            "mean 7 is under 10 - 2 = 8",
            {"outcome": "revert", "targets": [15, 15, 15], "load_kg": 2.26796185},
        ),
        step_case(
            "large_step_held",
            "Short of the range but inside the margin: the new load stays",
            ask(
                curl,
                [
                    expo("2030-01-20", "curl", [17, 17, 17], lb5),
                    expo("2030-01-24", "curl", [9, 8, 7], lb10),
                ],
            ),
            "mean 8 is not under 8; 10, max(10, 9), max(10, 8)",
            {"outcome": "progress_reps", "targets": [10, 10, 10], "load_kg": 4.5359237},
        ),
        step_case(
            "no_load_left",
            "At the top of the range with the last load and no ladder: flagged, not invented",
            ask(squat, [expo("2030-01-24", "goblet_squat", [12, 12, 12], {"plates": ["45.0 kg"]})]),
            "45 is the last plate",
            {"outcome": "hold", "targets": [12, 12, 12], "flags": ["exhausted"]},
        ),
        step_case(
            "ladder_first_session_at_top",
            "One session at the top of a variation is not enough to advance",
            ask(push, [expo("2030-01-24", "push_up", [12, 12, 12])]),
            "1 session of 2",
            {"outcome": "hold", "exercise": "push_up", "targets": [12, 12, 12]},
        ),
        step_case(
            "ladder_advance",
            "Two in a row: the next variation from the bottom of its own range",
            ask(
                push,
                [
                    expo("2030-01-20", "push_up", [12, 12, 12]),
                    expo("2030-01-24", "push_up", [12, 13, 12]),
                ],
            ),
            "diamond push-ups start at 6",
            {"outcome": "advance", "exercise": "diamond_push_up", "targets": [6, 6, 6]},
        ),
        step_case(
            "ladder_broken_streak",
            "A session under the top between two at the top starts the count again",
            ask(
                push,
                [
                    expo("2030-01-16", "push_up", [12, 12, 12]),
                    expo("2030-01-20", "push_up", [12, 12, 11]),
                    expo("2030-01-24", "push_up", [12, 12, 12]),
                ],
            ),
            "1 session of 2",
            {"outcome": "hold", "targets": [12, 12, 12]},
        ),
        step_case(
            "ladder_revert",
            "The first session of a new variation falls far short",
            ask(
                push,
                [
                    expo("2030-01-20", "push_up", [12, 12, 12]),
                    expo("2030-01-24", "diamond_push_up", [4, 3, 3]),
                ],
            ),
            "mean 3.33 is under 6 - 2 = 4",
            {"outcome": "revert", "exercise": "push_up", "targets": [12, 12, 12]},
        ),
        step_case(
            "ladder_step_back",
            "Two sessions in a row under the range: one variation easier",
            ask(
                push,
                [
                    expo("2030-01-16", "push_up", [12, 12, 12]),
                    expo("2030-01-20", "diamond_push_up", [6, 5, 5]),
                    expo("2030-01-24", "diamond_push_up", [6, 5, 4]),
                ],
            ),
            "means 5.33 and 5 are under 6",
            {"outcome": "step_back", "exercise": "push_up", "targets": [12, 12, 12]},
        ),
        step_case(
            "ladder_adds_load_first",
            "A variation that takes load gets it before the next variation",
            ask(row, [expo("2030-01-24", "ring_row", [12, 12, 12])]),
            "the empty shell, 1 kg",
            {"outcome": "progress_load", "exercise": "ring_row", "load_kg": 1.0},
        ),
        step_case(
            "load_step_with_body",
            "With the body counted, a small part is an ordinary step: no extra repetitions first",
            ask(
                row,
                [expo("2030-01-24", "ring_row", [12, 12, 12], {"vest": ["shell"]})],
                body_kg=60.0,
            ),
            "2 / 61 = 3.3%",
            {"outcome": "progress_load", "load_kg": 3.0, "targets": [8, 8, 8], "flags": []},
        ),
        step_case(
            "load_step_without_body",
            "Without a known body weight the same step is large and waits for two repetitions",
            ask(row, [expo("2030-01-24", "ring_row", [12, 12, 12], {"vest": ["shell"]})]),
            "2 / 1 = 200%: up to 12 + 2",
            {"outcome": "progress_reps", "load_kg": 1.0, "targets": [13, 13, 13]},
        ),
        step_case(
            "no_revert_with_body",
            "An ordinary step that falls short keeps its load: only a large one reverts",
            ask(
                row,
                [
                    expo("2030-01-20", "ring_row", [12, 12, 12], {"vest": ["shell"]}),
                    expo("2030-01-24", "ring_row", [6, 5, 5], {"vest": ["shell", "small pair"]}),
                ],
                body_kg=60.0,
            ),
            "mean 5.33 is under 8 - 2, but 3.3% is not large",
            {"outcome": "progress_reps", "load_kg": 3.0, "targets": [8, 8, 8]},
        ),
        step_case(
            "ladder_advance_half_load",
            "Past the last load, the next variation starts with half of it",
            ask(
                row,
                [
                    expo("2030-01-20", "ring_row", [12, 12, 12], full),
                    expo("2030-01-24", "ring_row", [12, 12, 12], full),
                ],
            ),
            "8 / 2 = 4: the shell and the small pair, 3 kg",
            {"outcome": "advance", "exercise": "feet_up_row", "load_kg": 3.0, "targets": [6, 6, 6]},
        ),
        step_case(
            "ladder_advance_big_jump",
            "A variation flagged as a big jump starts without load",
            ask(
                row,
                [
                    expo("2030-01-20", "feet_up_row", [10, 10, 10], full),
                    expo("2030-01-24", "feet_up_row", [10, 10, 10], full),
                ],
            ),
            "one_arm_row is a big jump: 0 kg",
            {"outcome": "advance", "exercise": "one_arm_row", "load_kg": 0.0, "targets": [3, 3, 3]},
        ),
        step_case(
            "timed_hold",
            "Seconds progress in steps of five",
            ask(hold, [expo("2030-01-24", "tuck_hold", [40, 35, 31])]),
            "40 stays; 35 + 5; 31 + 5",
            {"outcome": "progress_reps", "targets": [40, 40, 36]},
        ),
        step_case(
            "timed_hold_revert",
            "The margin of a hold is two steps of five seconds",
            ask(
                ["tuck_hold", "straddle_hold"],
                [
                    expo("2030-01-20", "tuck_hold", [40, 40, 40]),
                    expo("2030-01-24", "straddle_hold", [6, 5, 4]),
                ],
            ),
            "10 - 2 x 5 = 0: a mean of 5 is not under it, so the variation stays at r_min",
            {"outcome": "progress_reps", "exercise": "straddle_hold", "targets": [11, 10, 10]},
        ),
        step_case(
            "stall_deloads",
            "Three sessions with no better total: half the sets, 10% less load",
            ask(
                squat,
                [
                    expo("2030-01-16", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-20", "goblet_squat", [10, 9, 9], p42),
                    expo("2030-01-24", "goblet_squat", [10, 10, 9], p42),
                ],
            ),
            "29, 28 and 29: none beats 29; ceil(3 / 2) = 2 sets; 42 x 0.9 = 37.8, so 36 kg",
            {"outcome": "deload", "targets": [10, 10], "load_kg": 36.0},
        ),
        step_case(
            "extra_set_is_progress",
            "A set beyond the planned ones counts: the session is not flat",
            ask(
                squat,
                [
                    expo("2030-01-16", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-20", "goblet_squat", [10, 9, 9], p42),
                    expo("2030-01-24", "goblet_squat", [10, 10, 9, 8], p42),
                ],
            ),
            "29, 28 and 37: 37 beats 29",
            {"outcome": "progress_reps", "targets": [11, 11, 10], "load_kg": 42.0},
        ),
        step_case(
            "extra_set_never_holds_back",
            "A weak extra set does not undo what the planned ones earned",
            ask(squat, [expo("2030-01-24", "goblet_squat", [12, 12, 12, 7], p40)]),
            "the three planned sets are at 12: 40 x 1.05 = 42",
            {"outcome": "progress_load", "targets": [8, 8, 8], "load_kg": 42.0},
        ),
        step_case(
            "extra_set_twice_is_asked_for",
            "A set more than asked in two sessions in a row: the next one asks for it",
            ask(
                squat,
                [
                    expo("2030-01-20", "goblet_squat", [10, 10, 9, 8], p42),
                    expo("2030-01-24", "goblet_squat", [11, 10, 10, 8], p42),
                ],
            ),
            "4 sets twice over 3; each one more: 12, 11, 11, 9",
            {"outcome": "progress_reps", "targets": [12, 11, 11, 9]},
        ),
        step_case(
            "extra_set_judged_on_what_was_asked",
            "The set that is added was weak: the load still rises on the three asked for",
            ask(
                squat,
                [
                    expo("2030-01-20", "goblet_squat", [12, 12, 11, 8], p40),
                    expo("2030-01-24", "goblet_squat", [12, 12, 12, 8], p40),
                ],
            ),
            "three asked sets at 12: 42 kg, now with four sets",
            {"outcome": "progress_load", "targets": [8, 8, 8, 8], "load_kg": 42.0},
        ),
        step_case(
            "extra_sets_up_to_the_cap",
            "The number of sets stops at its cap",
            ask(
                squat,
                [
                    expo("2030-01-20", "goblet_squat", [10, 10, 9, 8], p42),
                    expo("2030-01-24", "goblet_squat", [11, 10, 10, 8], p42),
                ],
                params={"max_sets": 3},
            ),
            "asked for 3, cap 3",
            {"outcome": "progress_reps", "targets": [12, 11, 11]},
        ),
        step_case(
            "no_stall_with_progress",
            "One repetition more over the first of the three is progress",
            ask(
                squat,
                [
                    expo("2030-01-16", "goblet_squat", [10, 9, 9], p42),
                    expo("2030-01-20", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-24", "goblet_squat", [10, 9, 9], p42),
                ],
            ),
            "28, 29, 28: 29 beats 28",
            {"outcome": "progress_reps", "targets": [11, 10, 10]},
        ),
        step_case(
            "deload_week_goes_on",
            "Another session inside the week is a deload too",
            ask(
                squat,
                [
                    expo("2030-01-24", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-28", "goblet_squat", [10, 10], {"plates": ["36.0 kg"]}, "deload"),
                ],
                day="2030-02-03",
            ),
            "6 days since the first deload session",
            {"outcome": "deload", "targets": [10, 10], "load_kg": 36.0},
        ),
        step_case(
            "resume_after_deload",
            "A week later training resumes from the values before it, and the stall starts afresh",
            ask(
                squat,
                [
                    expo("2030-01-16", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-20", "goblet_squat", [10, 9, 9], p42),
                    expo("2030-01-24", "goblet_squat", [10, 10, 9], p42),
                    expo("2030-01-28", "goblet_squat", [10, 10], {"plates": ["36.0 kg"]}, "deload"),
                ],
                day="2030-02-04",
            ),
            "7 days: from 10, 10, 9 at 42 kg",
            {"outcome": "progress_reps", "targets": [11, 11, 10], "load_kg": 42.0},
        ),
        step_case(
            "open_hold",
            "While the user holds, the same values, even at the top of the range",
            ask(
                squat,
                [expo("2030-01-24", "goblet_squat", [12, 12, 12], p40, targets=[12, 12, 11])],
                hold=True,
            ),
            "the last prescription again",
            {"outcome": "hold", "targets": [12, 12, 11], "load_kg": 40.0},
        ),
        step_case(
            "open_hold_nothing_valid",
            "A held session with every set done lighter leaves no values: the bottom of the range",
            ask(
                squat,
                [
                    expo(
                        "2030-01-24",
                        "goblet_squat",
                        [],
                        p40,
                        sets=[
                            {"round": 2, "value": 10, "load": {"plates": ["36.0 kg"]}},
                        ],
                    )
                ],
                hold=True,
            ),
            "no set at 40 kg: r_min",
            {"outcome": "hold", "targets": [8, 8, 8]},
        ),
        step_case(
            "held_sessions_do_not_count",
            "Sessions under a hold count neither toward advancing nor toward a stall",
            ask(
                push,
                [
                    expo("2030-01-16", "push_up", [12, 12, 12]),
                    expo("2030-01-20", "push_up", [12, 12, 12], kind="hold"),
                    expo("2030-01-24", "push_up", [12, 12, 12], kind="hold"),
                ],
            ),
            "1 regular session of 2",
            {"outcome": "hold", "exercise": "push_up", "targets": [12, 12, 12], "flags": []},
        ),
        step_case(
            "one_off_is_skipped",
            "A lighter one-off, such as a return from an illness, is not the starting point",
            ask(
                squat,
                [
                    expo("2030-01-16", "goblet_squat", [11, 10, 10], p42),
                    expo("2030-01-24", "goblet_squat", [8, 8], {"plates": ["36.0 kg"]}, "override"),
                ],
            ),
            "from 11, 10, 10 at 42 kg",
            {"outcome": "progress_reps", "targets": [12, 11, 11], "load_kg": 42.0},
        ),
        step_case(
            "rule_none",
            "An exercise without a progression rule repeats its last prescription",
            ask(
                ["tuck_hold"],
                [expo("2030-01-24", "tuck_hold", [30, 30, 30], targets=[25, 25, 25])],
                rule="none",
            ),
            "the last targets",
            {"outcome": "none", "targets": [25, 25, 25]},
        ),
        step_case(
            "drop_set_by_segment",
            "Each segment of a drop set adds its own repetitions",
            {
                "segments": [
                    ask(["diamond_push_up"], [expo("2030-01-24", "diamond_push_up", [8, 7, 7])]),
                    ask(["push_up"], [expo("2030-01-24", "push_up", [9, 9, 8])]),
                ]
            },
        ),
        step_case(
            "drop_set_waits",
            "The segments share the load: one at the top waits for the other",
            {
                "segments": [
                    ask(["ring_row"], [expo("2030-01-24", "ring_row", [12, 12, 12])]),
                    ask(["feet_up_row"], [expo("2030-01-24", "feet_up_row", [8, 8, 7])]),
                ]
            },
        ),
        step_case(
            "drop_set_raises_together",
            "Every segment at the top: the load rises for all of them",
            {
                "segments": [
                    ask(["ring_row"], [expo("2030-01-24", "ring_row", [12, 12, 12])]),
                    ask(["feet_up_row"], [expo("2030-01-24", "feet_up_row", [10, 10, 10])]),
                ]
            },
        ),
        step_case(
            "p_out_of_range",
            "A load step above 10% is refused (rule 4)",
            ask(squat, [], params={"p": 0.2}),
        ),
        step_case(
            "exposure_outside_ladder",
            "A session of an exercise that is not on the ladder",
            ask(push, [expo("2030-01-24", "curl", [10, 10, 10], lb5)]),
        ),
    ]
    waits = next(c for c in cases if c["id"] == "drop_set_waits")["expected"]["segments"]
    assert [s["outcome"] for s in waits] == ["hold", "progress_reps"]
    assert waits[0]["targets"] == [12, 12, 12]
    assert waits[1]["targets"] == [9, 9, 8]
    return suite(
        "training_progression",
        "The next session of an exercise, a ladder or a drop set from its past sessions "
        "(ADR 0007, decisions 1, 2, 4 and the drop-set amendment).",
        ["R8.5", "R8.6", "R8.7", "R8.8", "R8.9", "R8.10", "R8.11", "R8.12", "R8.13"],
        cases,
    )


# --- training_session.json ----------------------------------------------------------------------


def presc(name, category, garmin, sets, measure="reps", set_type="working", **more):
    return {
        "name": name,
        "garmin_category": category,
        "garmin_name": garmin,
        "measure": measure,
        "set_type": set_type,
        "sets": sets,
    } | more


def equal_sets(n, target, **more):
    return [{"round": r + 1, "target": target} | more for r in range(n)]


def session_case(cid, description, prescriptions, expect_shape=None):
    i = {"prescriptions": prescriptions, "labels": LABELS}

    def op():
        return {"steps": ref.build_session({"prescriptions": prescriptions}, LABELS)}

    got = run(op)
    if expect_shape:
        shape = [s["type"] if s["type"] != "repeat" else s["times"] for s in got["steps"]]
        assert shape == expect_shape, f"{cid}: {shape}"
    return case(cid, description, i, got)


def training_session() -> dict:
    cases = [
        session_case(
            "equal_rounds",
            "Equal rounds become one repeat; the load is rounded and the weighted name used",
            [
                presc(
                    "Ring row",
                    "ROW",
                    "INVERTED_ROW",
                    equal_sets(3, 10, load_kg=3.1, load_label="shell + small pair"),
                    garmin_weighted_name="WEIGHTED_INVERTED_ROW",
                    tempo="1 s pause at the top",
                )
            ],
            [3],
        ),
        session_case(
            "unequal_rounds",
            "Rounds that differ stay apart, and equal ones in a row still group",
            [
                presc(
                    "Goblet squat",
                    "SQUAT",
                    "GOBLET_SQUAT",
                    [
                        {"round": 1, "target": 12, "load_kg": 40.0, "load_label": "40 kg"},
                        {"round": 2, "target": 12, "load_kg": 40.0, "load_label": "40 kg"},
                        {"round": 3, "target": 11, "load_kg": 40.0, "load_label": "40 kg"},
                    ],
                )
            ],
            [2, "work", "rest"],
        ),
        session_case(
            "timed_hold",
            "A timed transition, the hold, then an open rest; a generic name puts the exercise in "
            "the note",
            [presc("Tuck hold", "CORE", None, equal_sets(3, 30), measure="seconds")],
            [3],
        ),
        session_case(
            "unilateral",
            "Two sets per round, one per side, each with its rest",
            [
                presc(
                    "Split squat",
                    "LUNGE",
                    "DUMBBELL_SPLIT_SQUAT",
                    [
                        {
                            "round": r,
                            "side": side,
                            "target": 10,
                            "load_kg": 9.07,
                            "load_label": "2 x 10 lb",
                        }
                        for r in (1, 2)
                        for side in ("left", "right")
                    ],
                    setup_note="back foot on the bench",
                )
            ],
            [2],
        ),
        session_case(
            "drop_set",
            "One set per segment and no rest until the last one",
            [
                presc(
                    "Push-up drop set",
                    "PUSH_UP",
                    "DIAMOND_PUSH_UP",
                    [
                        {"round": r, "segment": k, "target": t}
                        for r in (1, 2, 3)
                        for k, t in ((1, 7), (2, 9))
                    ],
                    set_type="drop",
                )
            ],
            [3],
        ),
        session_case(
            "skill_attempts",
            "A practice attempt has no target: it ends on the lap button",
            [
                presc(
                    "Wall handstand",
                    "PLANK",
                    "STRAIGHT_ARM_PLANK",
                    equal_sets(4, None),
                    measure="seconds",
                    set_type="skill",
                    note="come down before the form breaks",
                )
            ],
            [4],
        ),
        session_case(
            "two_exercises",
            "Straight sets: every set of one exercise before the next",
            [
                presc("Push-up", "PUSH_UP", "PUSH_UP", equal_sets(2, 12)),
                presc("Ring row", "ROW", "INVERTED_ROW", equal_sets(2, 9)),
            ],
            [2, 2],
        ),
        session_case(
            "no_sets", "A prescription without sets is refused", [presc("Curl", "CURL", None, [])]
        ),
    ]
    return suite(
        "training_session",
        "A planned strength session as the steps of a watch workout (ADR 0008, decision 5).",
        ["R8.14", "R8.15"],
        cases,
    )


# --- training_matching.json ---------------------------------------------------------------------


def plan_set(sid, exercise, target, kg=0.0, measure="reps", **more):
    return {
        "id": sid,
        "exercise": exercise,
        "measure": measure,
        "target": target,
        "load_kg": kg,
    } | more


def read_set(index, reps=None, kg=0.0, seconds=30, exercise=None):
    return {
        "index": index,
        "exercise": exercise,
        "reps": reps,
        "seconds": seconds,
        "weight_kg": kg,
    }


def match_case(cid, description, planned, read, derivation=None, expect=None):
    i = {"planned": planned, "read": read}
    return checked(cid, description, i, run(ref.match_sets, planned, read), derivation, expect)


def training_matching() -> dict:
    three = [plan_set(f"s{n}", "goblet_squat", 10, 40.2) for n in (1, 2, 3)]
    rows = [plan_set(f"r{n}", "ring_row", 8) for n in (1, 2)]
    cases = [
        match_case(
            "as_planned",
            "The watch's rounded load takes the planned set's exact one (T5)",
            three,
            [read_set(k, 10, 40.0) for k in (0, 2, 4)],
        ),
        match_case(
            "changed_on_the_watch",
            "Another load or count is kept and marked",
            three,
            [read_set(0, 10, 40.0), read_set(2, 9, 40.0), read_set(4, 10, 36.0)],
        ),
        match_case(
            "timed_with_offset",
            "The seconds spent getting into position come off, never under zero",
            [
                plan_set("h1", "tuck_hold", 30, measure="seconds", setup_offset_s=5),
                plan_set("h2", "tuck_hold", 30, measure="seconds", setup_offset_s=5),
            ],
            [read_set(0, 1, seconds=35), read_set(2, 1, seconds=3)],
        ),
        match_case(
            "name_conflict",
            "Equal counts, but a set carries another exercise's name: paired and flagged",
            rows,
            [read_set(0, 8, exercise="ring_row"), read_set(2, 8, exercise="push_up")],
        ),
        match_case(
            "set_left_undone",
            "One set fewer: the alignment proposes which one is missing",
            three + rows,
            [
                read_set(0, 10, 40.0),
                read_set(2, 10, 40.0),
                read_set(4, 8, exercise="ring_row"),
                read_set(6, 8, exercise="ring_row"),
            ],
            "the two rows have names, so the missing one is a squat; ties pair first, so the last",
            {"counts_match": False, "missing": ["s3"], "extra": []},
        ),
        match_case(
            "accidental_set",
            "One set more, with no repetitions, at the end",
            rows,
            [read_set(0, 8), read_set(2, 8), read_set(4, 0, seconds=4)],
            "pairing the empty set costs 1 + 1, leaving it out 1.5",
            {"counts_match": False, "missing": [], "extra": [4]},
        ),
        match_case(
            "another_exercise_done",
            "A set named as another exercise is never paired in a proposal",
            rows,
            [
                read_set(0, 8, exercise="ring_row"),
                read_set(2, 8, exercise="push_up"),
                read_set(4, 8, exercise="push_up"),
            ],
            "a wrong name costs 3.5, more than the 3.0 of two gaps",
            {"counts_match": False, "missing": ["r2"], "extra": [2, 4]},
        ),
        match_case(
            "nothing_read",
            "Nothing on the watch: every planned set is missing",
            rows,
            [],
            "two sets",
            {"counts_match": False, "pairs": [], "missing": ["r1", "r2"], "extra": []},
        ),
    ]
    return suite(
        "training_matching",
        "The sets read from the watch against the planned ones (ADR 0008 decision 4, T5).",
        ["R8.16", "R8.17", "R8.18"],
        cases,
    )


SUITES = {
    "training_catalog": training_catalog,
    "training_loads": training_loads,
    "training_progression": training_progression,
    "training_session": training_session,
    "training_matching": training_matching,
}

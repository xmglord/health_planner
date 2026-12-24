"""The strength rules in Python against their shared vectors (requirements R3.1, section 8)."""

from dataclasses import asdict
from datetime import date
from typing import Any

import pytest

from health_planner.domain import loads, progression, session_builder, set_matching
from health_planner.domain.errors import DomainError
from tests.test_shared_vectors import assert_matches, cases, load

CATALOG = load("training_catalog")
IMPLEMENTS = {
    key: loads.Implement(
        i["kind"],
        i["unit"],
        tuple(loads.Part(x["label"], x["load"], x.get("base", False)) for x in i["loads"]),
    )
    for key, i in CATALOG["implements"].items()
}
EXERCISES = {
    key: progression.Exercise(
        key=key,
        measure=e["measure"],
        r_min=e["r_min"],
        r_max=e["r_max"],
        slots=tuple(
            loads.Slot(s["implement"], IMPLEMENTS[s["implement"]], s["count"]) for s in e["slots"]
        ),
        bodyweight=e["bodyweight"],
        big_jump=e["big_jump"],
    )
    for key, e in CATALOG["exercises"].items()
}


def refusal(e: DomainError) -> dict[str, Any]:
    return {"error": e.code}


def loads_result(i: dict[str, Any]) -> dict[str, Any]:
    e = EXERCISES[i["exercise"]]
    if i["operation"] == "total":
        kg = e.kg(i["load"])
        return {"kg": kg, "watch_kg": loads.watch_kg(kg)}
    if i["operation"] == "next":
        loads.check_step(i["p"])
        up = loads.next_load(e.slots, e.bodyweight, i["load"], i["p"], i.get("body_kg"))
        return {"next": asdict(up) if up else None}
    lighter = loads.lighter_load(e.slots, e.bodyweight, i["load"], i["share"])
    return {"load": lighter, "kg": e.kg(lighter)}


@pytest.mark.parametrize(("case", "tolerance"), cases("training_loads"))
def test_loads(case: dict[str, Any], tolerance: float) -> None:
    try:
        got = loads_result(case["input"])
    except DomainError as e:
        got = refusal(e)
    assert_matches(got, case["expected"], tolerance)


def history(i: dict[str, Any]) -> progression.History:
    start = i.get("start")
    return progression.History(
        rule=i["rule"],
        ladder=tuple(EXERCISES[k] for k in i["ladder"]),
        params=progression.Params(**i["params"]),
        exposures=tuple(
            progression.Exposure(
                day=date.fromisoformat(x["day"]),
                exercise=EXERCISES[x["exercise"]],
                kind=x["kind"],
                load=x["load"],
                sets=tuple(
                    progression.DoneSet(s["round"], s["value"], s.get("load")) for s in x["sets"]
                ),
                targets=tuple(x.get("targets", ())),
            )
            for x in i["exposures"]
        ),
        held=i.get("hold", False),
        start=(EXERCISES[start["exercise"]], start["load"]) if start else None,
        body_kg=i.get("body_kg"),
    )


def shown(p: progression.Prescription) -> dict[str, Any]:
    return {
        "outcome": p.outcome,
        "exercise": p.exercise.key,
        "load": p.load,
        "load_kg": p.load_kg,
        "targets": list(p.targets),
        "flags": list(p.flags),
    }


@pytest.mark.parametrize(("case", "tolerance"), cases("training_progression"))
def test_progression(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    try:
        if "segments" in i:
            day = date.fromisoformat(i["segments"][0]["day"])
            done = progression.drop_set_prescription([history(s) for s in i["segments"]], day)
            got: dict[str, Any] = {"segments": [shown(p) for p in done]}
        else:
            got = shown(progression.next_prescription(history(i), date.fromisoformat(i["day"])))
    except DomainError as e:
        got = refusal(e)
    assert_matches(got, case["expected"], tolerance)


def step_json(step: session_builder.Step) -> dict[str, Any]:
    if isinstance(step, session_builder.Repeat):
        return {
            "type": "repeat",
            "times": step.times,
            "steps": [step_json(s) for s in step.steps],
        }
    if isinstance(step, session_builder.Transition):
        return {"type": "transition", "end": "time", "value": step.seconds}
    if isinstance(step, session_builder.Rest):
        return {"type": "rest", "end": "lap", "value": None}
    return {"type": "work"} | asdict(step)


@pytest.mark.parametrize(("case", "tolerance"), cases("training_session"))
def test_session(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    exercises = [
        session_builder.PlannedExercise(
            **{k: v for k, v in p.items() if k != "sets"},
            sets=tuple(session_builder.PlannedSet(**s) for s in p["sets"]),
        )
        for p in i["prescriptions"]
    ]
    try:
        steps = session_builder.build_session(exercises, session_builder.Labels(**i["labels"]))
        got: dict[str, Any] = {"steps": [step_json(s) for s in steps]}
    except DomainError as e:
        got = refusal(e)
    assert_matches(got, case["expected"], tolerance)


@pytest.mark.parametrize(("case", "tolerance"), cases("training_matching"))
def test_matching(case: dict[str, Any], tolerance: float) -> None:
    i = case["input"]
    result = set_matching.match_sets(
        [set_matching.PlannedSet(**p) for p in i["planned"]],
        [set_matching.ReadSet(**r) for r in i["read"]],
    )
    got = {
        "counts_match": result.counts_match,
        "pairs": [asdict(p) | {"changed": list(p.changed)} for p in result.pairs],
        "missing": list(result.missing),
        "extra": list(result.extra),
    }
    assert_matches(got, case["expected"], tolerance)

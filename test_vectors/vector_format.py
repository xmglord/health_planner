"""The shape of a suite and a case, shared by generate.py and generate_training.py."""

from reference import RuleError

FORMAT_VERSION = 1
TOLERANCE = {"abs": 1e-6}


def close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE["abs"]


def suite(name: str, description: str, requirements: list[str], cases: list[dict]) -> dict:
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), f"duplicate case id in {name}"
    return {
        "format_version": FORMAT_VERSION,
        "suite": name,
        "description": description,
        "spec": "docs/03-requirements.md, section 3",
        "requirements": requirements,
        "tolerance": TOLERANCE,
        "cases": cases,
    }


def run(fn, *args):
    try:
        return fn(*args)
    except RuleError as e:
        return {"error": e.code}


def case(
    cid: str, description: str, input_: dict, expected: dict, derivation: str | None = None
) -> dict:
    c = {"id": cid, "description": description, "input": input_, "expected": expected}
    if derivation:
        c["derivation"] = derivation
    return c

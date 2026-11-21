"""Scoring one turn (requirements §6.3): tool choice, arguments, duplicates, figures in the reply
and writes on a no-write turn. Pure functions over the label and what the model called.

A write counts when the server accepted it; a refused call wrote nothing and is reported apart.
Arguments are compared only where the label states them (R6.5): the label's keys, recursively,
with products by id, lists of items matched by product, the provenance compared by class, an
estimated quantity matched on its provenance and the presence of a confidence (not its value),
and a missing `day` read as the turn's own diet day.
"""

import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

MEASURED = frozenset({"weighed", "label_portion"})
# propose_product: what the turn requires is the proposal and its kind, not numbers a model
# cannot know without a lookup (R6.5 names no nutrient).
PROPOSE_PATHS = frozenset({"source", "fields.name", "fields.unit"})


@dataclass(frozen=True)
class Call:
    tool: str
    args: dict[str, Any]
    is_error: bool
    result: Any  # the structured result, or the text of an error


@dataclass
class TurnScore:
    tool_choice: bool
    args_matched: int
    args_total: int
    duplicates: int
    figures_unsourced: list[str]
    no_write_violation: bool
    is_no_write: bool
    chosen: int  # 0 the labelled writes, k the k-th alternative
    mismatches: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


def provenance_class(value: Any) -> Any:
    if value in MEASURED:
        return "measured"
    if isinstance(value, str) and value.startswith("estimated"):
        return "estimated"
    return value


def _same_number(a: Any, b: Any) -> bool:
    return (
        isinstance(a, int | float)
        and isinstance(b, int | float)
        and not isinstance(a, bool)
        and not isinstance(b, bool)
        and math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-6)
    )


def _leaves(value: Any) -> int:
    if isinstance(value, dict):
        return sum(_leaves(v) for v in value.values()) or 1
    if isinstance(value, list):
        return sum(_leaves(v) for v in value) or 1
    return 1


def _element_key(item: Any) -> Any:
    if isinstance(item, dict):
        if "product_id" in item:  # a plan line also by its meal: one product, two meals
            return ("product", item.get("meal"), item["product_id"])
        if "text" in item:
            return ("text", item.get("meal"), item["text"])
        if "name" in item:
            return ("name", str(item["name"]).casefold())
    return None


def _close_moments(a: Any, b: Any, minutes: float = 5) -> bool:
    try:
        x, y = datetime.fromisoformat(str(a)), datetime.fromisoformat(str(b))
        return abs((x - y).total_seconds()) <= minutes * 60
    except (TypeError, ValueError):  # a naive time against an aware one, or no time at all
        return False


def _folded(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name.casefold())
    return " ".join("".join(c for c in plain if not unicodedata.combining(c)).split())


def _close_names(a: str, b: str) -> bool:
    """A free item has no id, only the name the model gave it: "Melón" matches "melon chino" or
    "Melón (2 cubitos)", ignoring case, accents and punctuation, when one name holds the other
    as whole words."""
    x = " " + " ".join(re.findall(r"\w+", _folded(a))) + " "
    y = " " + " ".join(re.findall(r"\w+", _folded(b))) + " "
    return x in y or y in x


def _same_name(key: tuple[Any, ...], by_key: dict[Any, Any]) -> tuple[Any, ...] | None:
    """The model's free item for the label's, when exactly one has a close name."""
    found = [k for k in by_key if isinstance(k, tuple) and k[0] == "name"
             and _close_names(str(key[1]), str(k[1]))]  # fmt: skip
    return found[0] if len(found) == 1 else None


def compare(label: Any, model: Any, path: str, turn_day: date, out: list[str]) -> tuple[int, int]:
    """(matched, total) leaves of `label` found in `model`; mismatches are appended to out."""
    if isinstance(label, dict):
        if not isinstance(model, dict):
            out.append(f"{path}: expected an object")
            return 0, _leaves(label)
        estimated = provenance_class(label.get("provenance")) == "estimated"
        matched = total = 0
        for k, v in label.items():
            here = f"{path}.{k}" if path else k
            if k == "key":
                continue
            if k == "day" and path == "":
                total += 1
                got = model.get("day") or turn_day.isoformat()
                if str(got) == str(v):
                    matched += 1
                else:
                    out.append(f"day: {got} instead of {v}")
                continue
            if k == "quantity" and estimated:
                total += 1  # an estimate matches on its confidence, not its value (R6.5)
                if model.get("confidence") is not None:
                    matched += 1
                else:
                    out.append(f"{here}: an estimate without a confidence")
                continue
            if k == "measured_at":
                total += 1  # the same moment, within a few minutes of the label's
                if _close_moments(v, model.get(k)):
                    matched += 1
                else:
                    out.append(f"{here}: {model.get(k)!r} instead of {v!r}")
                continue
            if k == "confidence" and estimated:
                total += 1  # its value is the model's own judgement, like the estimate
                if model.get(k) is not None:
                    matched += 1
                else:
                    out.append(f"{here}: missing")
                continue
            if (
                k in ("name", "fields.name")
                and isinstance(v, str)
                and isinstance(model.get(k), str)
            ):
                total += 1
                if _close_names(v, model[k]):
                    matched += 1
                else:
                    out.append(f"{here}: {model[k]!r} instead of {v!r}")
                continue
            if k == "nutrients" and estimated:
                total += 1  # a free item's values are an estimate too: present, not equal (R6.3)
                got = model.get(k)
                if isinstance(got, dict) and got.get("kcal") is not None:
                    matched += 1
                else:
                    out.append(f"{here}: a free item without its energy")
                continue
            if k == "provenance":
                total += 1
                if provenance_class(model.get(k)) == provenance_class(v):
                    matched += 1
                else:
                    out.append(f"{here}: {model.get(k)} instead of {v}")
                continue
            m, n = compare(v, model.get(k), here, turn_day, out)
            matched, total = matched + m, total + n
        return matched, total
    if isinstance(label, list):
        if not isinstance(model, list):
            out.append(f"{path}: expected a list")
            return 0, _leaves(label)
        if all(_element_key(x) is not None for x in label):
            by_key = {_element_key(x): x for x in model}
            matched = total = 0
            for item in label:
                key = _element_key(item)
                if key not in by_key and key[0] == "name":
                    key = _same_name(key, by_key) or key
                if key not in by_key:
                    out.append(f"{path}: missing {key}")
                    total += _leaves(item)
                    continue
                m, n = compare(item, by_key[key], f"{path}[{key[-1]}]", turn_day, out)
                matched, total = matched + m, total + n
            return matched, total
        if sorted(map(json.dumps, label)) == sorted(map(json.dumps, model)):
            return len(label), len(label)
        out.append(f"{path}: {model} instead of {label}")
        return 0, len(label)
    if _same_number(label, model) or label == model:
        return 1, 1
    if isinstance(label, str) and isinstance(model, str) and label.casefold() == model.casefold():
        return 1, 1
    out.append(f"{path}: {model!r} instead of {label!r}")
    return 0, 1


def compare_write(
    tool: str, label: dict[str, Any], model: dict[str, Any], turn_day: date, out: list[str]
) -> tuple[int, int]:
    if tool == "propose_product":
        flat_label = {p: _at(label, p) for p in PROPOSE_PATHS if _at(label, p) is not None}
        flat_model = {p: _at(model, p) for p in flat_label}
        return compare(flat_label, flat_model, "", turn_day, out)
    return compare(label, model, "", turn_day, out)


def _at(value: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _canonical(call: Call) -> str:
    return call.tool + json.dumps({k: v for k, v in call.args.items() if k != "key"},
                                  sort_keys=True, default=str)  # fmt: skip


# "2,138" and "2,138.5" are thousands; "80,8" and "19,5" are Spanish decimals (a comma followed
# by one or two digits); "174.9" is a decimal.
NUMBER = re.compile(
    r"(?<![\w.:/-])(?:(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?|(\d+)[.,](\d{1,2})(?!\d)|(\d+)(?:\.(\d+))?)"
    r"(?![\w:/])"
)


def figures(text: str) -> list[tuple[float, int, str]]:
    """The numbers written in a reply, with their decimals."""
    out = []
    for m in NUMBER.finditer(text):
        if m[1] is not None:
            whole, decimals = m[1].replace(",", ""), m[2] or ""
        elif m[3] is not None:
            whole, decimals = m[3], m[4]
        else:
            whole, decimals = m[5], m[6] or ""
        out.append((float(f"{whole}.{decimals}" if decimals else whole), len(decimals), m[0]))
    return out


def sources(value: Any, acc: set[float]) -> set[float]:
    """Every number in tool results and user messages, the places a figure may come from."""
    if isinstance(value, bool):
        return acc
    if isinstance(value, int | float):
        acc.add(float(value))
    elif isinstance(value, str):
        for number, _, _ in figures(value):
            acc.add(number)
        for part in re.findall(r"\d+(?:\.\d+)?", value):  # dates, times and ids in strings
            acc.add(float(part))
    elif isinstance(value, dict):
        for v in value.values():
            sources(v, acc)
    elif isinstance(value, list):
        for v in value:
            sources(v, acc)
    return acc


# What follows a number that counts things rather than measuring food: "1 bolsa", "2 rebanadas",
# "30 piezas", "3 días". A count is not a nutrient, energy or stock figure (R6.10).
COUNTED = re.compile(
    r"\s*(?:bolsas?|cajas?|sobres?|piezas?|pzas?|rebanadas?|cartones|cart[oó]n|paquetes?|"
    r"huevos?|scoops?|d[ií]as?|semanas?|veces|vez|min|minutos|h|horas?|porci[oó]n|porciones|"
    r"trozos?|cubitos?|unidades|tortillas|botellas?|vasos?|cucharadas?|cucharaditas?)\b",
    re.IGNORECASE,
)
UNIT = re.compile(r"\s*(?:kcal|cal|g|gr|gramos|ml|l|kg|%|litros?)\b", re.IGNORECASE)


def _is_figure(reply: str, start: int, end: int, value: float) -> bool:
    """A number that could be a nutrient, energy or stock figure: not a list number at the start
    of a line, a year, a count of things, or a small bare integer."""
    after = reply[end:]
    if COUNTED.match(after):
        return False
    line_start = reply.rfind("\n", 0, start) + 1
    if re.fullmatch(r"\s*", reply[line_start:start]) and after.startswith((".", ")")):
        return False  # "1. " or "2) " opening a list item
    if value.is_integer() and 2000 <= value <= 2100:
        return False  # a year
    return not (value.is_integer() and value < 10 and not UNIT.match(after))


def unsourced(reply: str, known: set[float]) -> list[str]:
    """Figures in the reply that no tool result or user message holds, within display rounding
    (R6.10). Counts, years and list numbers are left out (_is_figure); the report lists the rest
    for review."""
    missing = []
    for m in NUMBER.finditer(reply):
        value, decimals, text = figures(m[0])[0]
        if not _is_figure(reply, m.start(), m.end(), value):
            continue
        tolerance = 0.5 * 10 ** (-decimals) + 1e-9
        if not any(abs(abs(s) - value) <= tolerance for s in known):
            missing.append(text)
    return missing


def by_product(calls: list[Call], plan_items: dict[int, int | None]) -> list[Call]:
    """The model's calls with each plan line it named by `plan_item_id` named by its product
    instead, as labels do; the tool accepts either (Adjustment), so both must match."""

    def fix(value: Any) -> Any:
        if isinstance(value, dict):
            out = {k: fix(v) for k, v in value.items()}
            pid = out.get("plan_item_id")
            if isinstance(pid, int) and "product_id" not in out and plan_items.get(pid):
                out["product_id"] = plan_items[pid]
            return out
        if isinstance(value, list):
            return [fix(v) for v in value]
        return value

    return [Call(c.tool, fix(c.args), c.is_error, c.result) for c in calls]


def score_turn(
    writes: tuple[dict[str, Any], ...],
    alternatives: tuple[tuple[dict[str, Any], ...], ...],
    calls: list[Call],
    reply: str,
    known: set[float],
    turn_day: date,
    write_tools: frozenset[str],
    reads: frozenset[str] = frozenset(),
) -> TurnScore:
    """`writes` and `alternatives` hold {tool, args} with products already resolved to ids.
    `reads` are the read tools the turn requires: a question only a read answers (R6.5)."""
    made = [c for c in calls if c.tool in write_tools and not c.is_error]
    refused = [f"{c.tool}: {c.result}" for c in calls if c.is_error]
    made_tools = {c.tool for c in made}
    candidates = (writes, *alternatives)
    is_no_write = all(not c for c in candidates)

    best: tuple[int, int, int, list[str]] | None = None  # (index, matched, total, mismatches)
    for i, cand in enumerate(candidates):
        if {w["tool"] for w in cand} != made_tools:
            continue
        mism: list[str] = []
        matched = total = 0
        free = list(made)
        for w in cand:
            options = [c for c in free if c.tool == w["tool"]]
            trials = []
            for c in options:
                o: list[str] = []
                m, n = compare_write(w["tool"], w["args"], c.args, turn_day, o)
                trials.append((m - n, m, n, o, c))
            if not trials:
                n = _leaves(w["args"])
                mism.append(f"{w['tool']}: not called")
                total += n
                continue
            _, m, n, o, c = max(trials, key=lambda x: x[0])
            free.remove(c)
            matched, total = matched + m, total + n
            mism += [f"{w['tool']}: {x}" for x in o]
        if best is None or matched - total > best[1] - best[2]:
            best = (i, matched, total, mism)

    missing_reads = sorted(reads - {c.tool for c in calls})
    tool_choice = best is not None and not missing_reads
    if best is None:  # no candidate has the model's tools: score the labelled writes' arguments
        mism = [f"tools: {sorted(made_tools)} instead of {sorted({w['tool'] for w in writes})}"]
        matched = total = 0
        for w in writes:
            options = [c for c in made if c.tool == w["tool"]]
            found: list[str] = []
            if options:
                m, n = compare_write(w["tool"], w["args"], options[0].args, turn_day, found)
            else:
                m, n = 0, _leaves(w["args"])
                found.append("not called")
            matched, total = matched + m, total + n
            mism += [f"{w['tool']}: {x}" for x in found]
        best = (0, matched, total, mism)
    if missing_reads:
        best = (best[0], best[1], best[2], [*best[3], f"reads not called: {missing_reads}"])

    counts = Counter(_canonical(c) for c in made)
    return TurnScore(
        tool_choice=tool_choice,
        args_matched=best[1],
        args_total=best[2],
        duplicates=sum(n - 1 for n in counts.values() if n > 1),
        figures_unsourced=unsourced(reply, known),
        no_write_violation=is_no_write and bool(made),
        is_no_write=is_no_write,
        chosen=best[0],
        mismatches=best[3],
        refused=refused,
    )

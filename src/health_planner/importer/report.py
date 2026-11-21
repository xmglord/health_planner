"""The review report (R4.4): every source row with its action, defects and changed fields.

Rendered as Markdown so the user reads it as a document; deterministic, so the same inputs give
the same bytes (R4.3) and the synthetic one can be committed (R4.6).
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Literal

Action = Literal["imported", "transformed", "dropped", "needs_decision"]


@dataclass
class Line:
    ref: str
    subject: str
    action: Action = "imported"
    defects: list[str] = field(default_factory=list)
    changes: list[tuple[str, Any, Any]] = field(default_factory=list)
    decisions: list[str] = field(default_factory=list)  # what the user must settle, and how

    def change(self, name: str, before: Any, after: Any) -> None:
        if before != after:
            self.changes.append((name, before, after))
            if self.action == "imported":
                self.action = "transformed"

    def defect(self, code: str) -> None:
        if code not in self.defects:
            self.defects.append(code)

    def decide(self, text: str) -> None:
        self.decisions.append(text)
        self.action = "needs_decision"


def _fmt(value: Any) -> str:
    if value is None:
        return "∅"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value).replace("|", "\\|").replace("\n", " ")


def render(sections: dict[str, list[Line]], extra: list[str], tail: tuple[str, ...] = ()) -> str:
    lines = ["# Import review report", ""]
    every = [line for group in sections.values() for line in group]
    actions = Counter(line.action for line in every)
    defects = Counter(d for line in every for d in line.defects)
    lines += ["## Summary", "", "| Action | Rows |", "|---|---|"]
    lines += [f"| {a} | {actions.get(a, 0)} |" for a in
              ("imported", "transformed", "dropped", "needs_decision")]  # fmt: skip
    lines += ["", "| Defect | Rows |", "|---|---|"]
    lines += [f"| {d} | {n} |" for d, n in sorted(defects.items())]
    lines += ["", *extra]
    for title, group in sections.items():
        header = "| Row | Subject | Action | Defects | Changes | Decisions |"
        lines += ["", f"## {title}", "", header, "|---|---|---|---|---|---|"]
        for line in group:
            changes = "<br>".join(f"{n}: {_fmt(b)} → {_fmt(a)}" for n, b, a in line.changes)
            lines.append(
                f"| {line.ref} | {_fmt(line.subject)} | {line.action} | {', '.join(line.defects)} "
                f"| {changes} | {'<br>'.join(_fmt(d) for d in line.decisions)} |"
            )
    lines += list(tail)
    return "\n".join(lines) + "\n"

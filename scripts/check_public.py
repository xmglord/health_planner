"""Keep personal data out of this public repository (CLAUDE.md, "Repositorio público").

The terms it refuses are private, so they are not here: a denylist of regular expressions, one per
line, kept with the private data. A line starting with `prose:` applies only outside tests/ and
test_vectors/, whose invented values may look real. A match prints the file (or "commit
message") and the rule's line number, never the rule or the text, so a CI log reveals nothing.

    python3 -I scripts/check_public.py files PATH...      # pre-commit and pre-push
    python3 -I scripts/check_public.py message FILE        # commit-msg
    python3 -I scripts/check_public.py range A..B          # CI: tracked files and B's new messages

The denylist is read from HP_DENYLIST_FILE, else from the text in HP_DENYLIST (a CI secret), else
from ../health_planner_data/public_denylist.txt beside the repository. Without one it fails: a
check that passes when it cannot check is worse than none.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = ROOT.parent / "health_planner_data" / "public_denylist.txt"
SYNTHETIC = ("tests/", "test_vectors/")

Rule = tuple[int, re.Pattern[str], bool]


def load_rules() -> list[Rule]:
    if path := os.environ.get("HP_DENYLIST_FILE"):
        if not Path(path).is_file():
            sys.exit(f"check_public: HP_DENYLIST_FILE {path} does not exist")
        text = Path(path).read_text(encoding="utf-8")
    elif inline := os.environ.get("HP_DENYLIST"):
        text = inline
    elif DEFAULT.exists():
        text = DEFAULT.read_text(encoding="utf-8")
    else:
        sys.exit(
            "check_public: no denylist (HP_DENYLIST_FILE, HP_DENYLIST or "
            f"{DEFAULT}); refusing to pass without checking"
        )
    rules = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        prose = line.startswith("prose:")
        rules.append((number, re.compile(line.removeprefix("prose:"), re.IGNORECASE), prose))
    if not rules:
        sys.exit("check_public: the denylist is empty")
    return rules


def hits(text: str, rules: list[Rule], synthetic: bool) -> list[int]:
    return [n for n, rx, prose in rules if not (prose and synthetic) and rx.search(text)]


def check_file(path: str, rules: list[Rule]) -> list[str]:
    try:
        text = (ROOT / path).read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
        return []
    return [f"{path}: denylist line {n}" for n in hits(text, rules, path.startswith(SYNTHETIC))]


def check_message(text: str, where: str, rules: list[Rule]) -> list[str]:
    return [f"{where}: denylist line {n}" for n in hits(text, rules, synthetic=False)]


def git(*args: str) -> str:
    # Fixed git subcommands over this repository; the only argument from outside is a revision
    # range, which git parses itself.
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(ROOT), *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in ("files", "message", "range"):
        print(__doc__)
        return 2
    rules = load_rules()
    found: list[str] = []
    if argv[0] == "files":
        for path in argv[1:]:
            found += check_file(path, rules)
    elif argv[0] == "message":
        found += check_message(Path(argv[1]).read_text(encoding="utf-8"), "commit message", rules)
    else:
        for path in git("ls-files").splitlines():
            found += check_file(path, rules)
        for sha in git("rev-list", argv[1]).split():
            found += check_message(
                git("log", "-1", "--format=%B", sha), f"message {sha[:12]}", rules
            )
    for line in found:
        print(line)
    if found:
        print("Personal data must not enter this public repository (CLAUDE.md).")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

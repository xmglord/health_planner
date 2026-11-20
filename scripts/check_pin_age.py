"""Fail if a pinned requirement was published less than seven days ago (ADR 0006, decision 4).

    python3 scripts/check_pin_age.py requirements.txt requirements-dev.txt

Reads exact pins (`name==version`) and asks PyPI when each version was uploaded. Uses only the
standard library, so it runs before anything is installed.
"""

import json
import re
import sys
import urllib.request
from datetime import UTC, datetime, timedelta

MIN_AGE = timedelta(days=7)
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;\\]+)")


def pins(path: str) -> list[tuple[str, str]]:
    with open(path, encoding="utf-8") as f:
        return [(m[1], m[2]) for line in f if (m := PIN.match(line.strip()))]


def uploaded(name: str, version: str) -> datetime:
    url = f"https://pypi.org/pypi/{name}/{version}/json"
    with urllib.request.urlopen(url, timeout=20) as r:
        files = json.load(r)["urls"]
    return min(datetime.fromisoformat(f["upload_time_iso_8601"]) for f in files)


def main(paths: list[str]) -> int:
    now = datetime.now(UTC)
    young = []
    for path in paths:
        for name, version in pins(path):
            age = now - uploaded(name, version)
            if age < MIN_AGE:
                young.append(f"{path}: {name}=={version} is {age.days} days old")
    for line in young:
        print(line)
    return 1 if young else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Copy the screens the Android tests took into docs/mockups/screens, at the size of a phone.

    python3 scripts/update_screens.py      # needs Pillow

Only those that docs/mockups/index.html shows. A screen it names and no test takes is an error.
"""

import re
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
TAKEN = ROOT / "android/app/build/screens"
SHOWN = ROOT / "docs/mockups"
WIDTH = 411

listed = re.search(r"const S=(.*?);\n", (SHOWN / "index.html").read_text(), re.S)
if listed is None:
    sys.exit("index.html lists no screens")
names = set(re.findall(r"\['(\w+)','", listed.group(1)))
if missing := sorted(n for n in names if not (TAKEN / f"{n}.png").exists()):
    sys.exit(f"no test takes: {', '.join(missing)}")
for old in (SHOWN / "screens").glob("*.png"):
    if old.stem not in names:
        old.unlink()
for name in sorted(names):
    image = Image.open(TAKEN / f"{name}.png").convert("RGB")
    image = image.resize(
        (WIDTH, round(image.height * WIDTH / image.width)), Image.Resampling.LANCZOS
    )
    image.quantize(128).save(SHOWN / "screens" / f"{name}.png", optimize=True)
print(f"{len(names)} screens")

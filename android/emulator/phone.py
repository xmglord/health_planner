#!/usr/bin/env python3
"""Use the emulator the way a person does: read the screen, tap what it says, type.

phone see               what is on the screen, one line per element, with its number
phone tap TEXT|NUMBER   tap an element by its text (or part of it) or by its number in `see`
phone type TEXT         type into the field that has the focus
phone clear             empty the field that has the focus
phone swipe up|down     scroll; up shows what is further down
phone back | home | open
phone shot              a PNG on the standard output
phone offline | online
"""

import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

APP = "com.xmglord.healthplanner"


def adb(*args: str) -> bytes:
    return subprocess.run(["adb", *args], check=True, capture_output=True).stdout


def shell(command: str) -> str:
    return adb("shell", command).decode()


def elements() -> list[dict]:
    for _ in range(5):  # the dump fails while something is still moving
        if "dumped" in shell("uiautomator dump /sdcard/ui.xml 2>&1; true"):
            break
        time.sleep(1)
    else:
        sys.exit("the screen could not be read")
    out = []

    def words(node: ET.Element) -> list[str]:
        own = [node.get("text"), node.get("content-desc")]
        return [x for x in own if x] + [w for c in node for w in words(c)]

    def walk(node: ET.Element, inside: bool) -> None:
        box = [int(n) for n in re.findall(r"-?\d+", node.get("bounds", ""))]
        tappable = node.get("clickable") == "true"
        field = node.get("class", "").endswith("EditText")
        own = " ".join(x for x in (node.get("text"), node.get("content-desc")) if x)
        text = " | ".join(words(node)) if tappable or field else own
        if (tappable or field or (own and not inside)) and len(box) == 4 and box[3] > box[1]:
            state = [k for k in ("checked", "selected", "focused") if node.get(k) == "true"]
            if node.get("enabled") == "false":
                state.append("disabled")
            kind = "field" if field else "button" if tappable else "text"
            out.append(
                {
                    "kind": kind,
                    "text": text,
                    "state": state,
                    "at": ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2),
                }
            )
        for child in node:
            walk(child, inside or tappable or field)

    root = ET.fromstring(adb("exec-out", "cat", "/sdcard/ui.xml"))
    for node in root:
        walk(node, False)
    return out


def see() -> None:
    for n, e in enumerate(elements()):
        state = f" ({', '.join(e['state'])})" if e["state"] else ""
        print(f"{n:3} {e['kind']:6} {e['text']}{state}")


def tap(what: str) -> None:
    found = elements()
    if what.isdigit() and int(what) < len(found):
        target = found[int(what)]
    else:
        wanted = what.casefold()
        exact = [e for e in found if e["text"].casefold() == wanted]
        near = exact or [e for e in found if wanted in e["text"].casefold()]
        near.sort(key=lambda e: e["kind"] == "text")  # a button before a label
        if not near:
            sys.exit(f"nothing says {what!r}; look with: phone see")
        target = near[0]
    shell(f"input tap {target['at'][0]} {target['at'][1]}")
    time.sleep(1)


def main(args: list[str]) -> None:
    match args:
        case ["see"]:
            see()
        case ["tap", *words] if words:
            tap(" ".join(words))
        case ["type", *words] if words:
            text = re.sub(r"([^A-Za-z0-9.,_-])", r"\\\1", " ".join(words)).replace("\\ ", "%s")
            shell(f"input text {text}")
        case ["clear"]:
            shell(
                "input keyevent KEYCODE_MOVE_END; for i in $(seq 30); do echo KEYCODE_DEL; done "
                "| xargs input keyevent"
            )
        case ["swipe", "up" | "down" as way]:
            a, b = (1300, 400) if way == "up" else (400, 1300)  # above the keyboard
            shell(f"input swipe 540 {a} 540 {b} 300")
            time.sleep(1)
        case ["back"]:
            shell("input keyevent KEYCODE_BACK")
        case ["home"]:
            shell("input keyevent KEYCODE_HOME")
        case ["open"]:
            shell(f"monkey -p {APP} -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1")
            time.sleep(4)
        case ["shot"]:
            sys.stdout.buffer.write(adb("exec-out", "screencap", "-p"))
        case ["offline"]:
            adb("reverse", "--remove-all")  # it does not go through the phone's network
            shell("cmd connectivity airplane-mode enable")
        case ["online"]:
            shell("cmd connectivity airplane-mode disable")
            adb("reverse", "tcp:8000", "tcp:8000")
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])

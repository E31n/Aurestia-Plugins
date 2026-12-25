"""Puts the shared parts of `js/` into the plugins, so that each plugin is one file: `python bundle.py [--check]`."""

import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
PART = re.compile(r"(// <(\w+)>\n).*?(// </\2>\n)", re.DOTALL)


def bundled(text: str) -> str:
    def fill(found: re.Match[str]) -> str:
        part = (HERE / "js" / f"{found[2]}.js").read_text(encoding="utf-8")
        return found[1] + part.replace("\nexport const ", "\nconst ") + found[3]

    return PART.sub(fill, text)


def main() -> int:
    old = []
    for file in sorted((HERE / "plugins").glob("*/main.js")):
        text = file.read_text(encoding="utf-8")
        fresh = bundled(text)
        if fresh != text:
            old.append(file.parent.name)
            if "--check" not in sys.argv:
                file.write_text(fresh, encoding="utf-8", newline="\n")
    print("changed: " + ", ".join(old) if old else "nothing to do")
    return int(bool(old) and "--check" in sys.argv)


if __name__ == "__main__":
    sys.exit(main())

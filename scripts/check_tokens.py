#!/usr/bin/env python3
"""Check style.css tokens resolve and braces balance.

Phase 1 of the UI rework replaced every colour family with named tokens and
aliased the old names onto them. A var() pointing at a name nobody defines does
not error: the declaration is simply dropped and the element inherits, so the
symptom is a subtly wrong colour somewhere far from the edit. This catches it.

Usage: python3 scripts/check_tokens.py [frontend/static/style.css]
"""
import re
import sys
from pathlib import Path

DEF = re.compile(r"^\s*(--[a-z0-9-]+)\s*:", re.MULTILINE)
# A trailing comma is a fallback (`var(--cap-sweep, 0%)`): the token is set at
# runtime by JS, and CSS itself accepts the declaration, so it is not missing.
USE = re.compile(r"var\(\s*(--[a-z0-9-]+)\s*(,)?")
DECL = re.compile(r"^\s*(--[a-z0-9-]+)\s*:", re.MULTILINE)


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "frontend/static/style.css")
    raw = path.read_text()
    css = strip_comments(raw)

    if raw.count("{") != raw.count("}"):
        print(f"FAIL unbalanced braces: {raw.count('{')} open, {raw.count('}')} close")
        return 1

    defined = set(DEF.findall(css))
    uses = [(m.group(1), bool(m.group(2))) for m in USE.finditer(css)]
    used = {name for name, _ in uses}
    missing = sorted({name for name, has_fallback in uses
                      if name not in defined and not has_fallback})

    # An alias that points at another alias must itself resolve.
    aliases = [m for m in DECL.finditer(css)]
    dangling = []
    for m in aliases:
        name = m.group(1)
        rest = css[m.end():m.end() + 200]
        target = [u.group(1) for u in USE.finditer(rest.split(";")[0])
                  if not u.group(2)]
        for t in target:
            if t not in defined:
                dangling.append(f"{name} -> {t}")

    print(f"defined {len(defined)} custom properties, used {len(used)}")
    if missing:
        print("FAIL undefined var() references:")
        for m in missing:
            print(f"  {m}")
    if dangling:
        print("FAIL aliases pointing at undefined tokens:")
        for d in dangling:
            print(f"  {d}")
    if not missing and not dangling:
        print("OK every var() resolves")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

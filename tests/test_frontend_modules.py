"""Frontend module graph checks: the split's two failure shapes.

Since v2.8.0 the app is native ES modules under frontend/static/js/ and
index.html loads one entry (main.js). Two things a module split breaks
silently: an inline on* handler naming a function that is not on window (the
click dead-ends, no error), and an import pointing at a file that does not
exist (the module never loads). Both are static facts, so both are checked
here rather than only in the browser suite.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "frontend" / "static" / "js"


def test_every_inline_handler_is_on_the_window_surface():
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    handlers = set(re.findall(r'on[a-z]+="([A-Za-z_$][\w$]*)\(', html))
    main = (JS / "main.js").read_text(encoding="utf-8")
    match = re.search(r"Object\.assign\(window, \{(.*?)\}\)", main, re.S)
    assert match, "main.js no longer has the Object.assign(window, {...}) surface"
    exposed = set(re.findall(r"[A-Za-z_$][\w$]*", match.group(1)))
    assert handlers, "no inline handlers found: the regex or the HTML changed"
    assert handlers <= exposed, f"inline handlers not on window: {sorted(handlers - exposed)}"
    assert exposed <= handlers, f"window lists handlers the HTML never calls: {sorted(exposed - handlers)}"


def test_every_relative_import_resolves():
    files = sorted(JS.glob("*.js"))
    assert len(files) >= 10, "the module directory looks wrong"
    for path in files:
        for target in re.findall(r'from "\./([\w.]+)"', path.read_text(encoding="utf-8")):
            assert (JS / target).is_file(), f"{path.name} imports missing ./{target}"

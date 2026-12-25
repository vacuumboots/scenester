"""Frontend module graph checks: the split's two failure shapes.

Since v2.8.0 the app is native ES modules under frontend/static/js/ and
index.html loads one entry (main.js). Two things a module split breaks
silently: an inline on* handler naming a function that is not on window (the
tap dead-ends, no error - this is how card taps broke once, because cards are
generated inside library.js, not index.html), and an import pointing at a file
that does not exist (the module never loads). Both are static facts, so both
are checked here rather than only in the browser suite.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "frontend" / "static" / "js"


def _window_surface():
    main = (JS / "main.js").read_text(encoding="utf-8")
    match = re.search(r"Object\.assign\(window, \{(.*?)\}\)", main, re.S)
    assert match, "main.js no longer has the Object.assign(window, {...}) surface"
    return set(re.findall(r"[A-Za-z_$][\w$]*", match.group(1)))


def test_every_inline_handler_is_on_the_window_surface():
    # index.html: onclick="fn(  or  oninput="fn(
    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    handlers = set(re.findall(r'on[a-z]+="([A-Za-z_$][\w$]*)\(', html))
    # Modules build HTML too: onclick="fn(  onclick='fn(  onclick=\"fn( in a string
    for path in sorted(JS.glob("*.js")):
        src = path.read_text(encoding="utf-8")
        handlers |= set(re.findall(r"""on[a-z]+=\\?["']?([A-Za-z_$][\w$]*)\(["'A-Za-z_$)]""", src))
        # chip descriptors: action: "setSort('title')"
        handlers |= set(re.findall(r"""action:\s*"([A-Za-z_$][\w$]*)\([-A-Za-z0-9_$'. ]*\)""" , src))
    assert len(handlers) >= 40, f"handler scan looks wrong: {len(handlers)}"
    exposed = _window_surface()
    assert handlers <= exposed, f"inline handlers not on window: {sorted(handlers - exposed)}"
    assert exposed <= handlers, f"window lists handlers the HTML never calls: {sorted(exposed - handlers)}"


def test_asset_cache_busters_match_the_app_version():
    """Both ?v= counters are APP_VERSION: one release, one number.

    A build shipped under an unchanged ?v= once (two deploys of 2.8.0), and a
    browser that had cached main.js kept the stale modules. The server's
    no-cache header now covers that case too; this keeps the URL honest.
    """
    import config

    html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    versions = re.findall(r"\?v=([0-9A-Za-z._-]+)", html)
    assert len(versions) == 2, versions
    assert set(versions) == {config.APP_VERSION}, (versions, config.APP_VERSION)


def test_static_assets_revalidate():
    """index.html and the static files answer Cache-Control: no-cache."""
    import main
    from fastapi.testclient import TestClient

    client = TestClient(main.app)
    for path in ("/", "/static/style.css", "/static/js/main.js"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert resp.headers.get("cache-control") == "no-cache", path


def test_every_relative_import_resolves():
    files = sorted(JS.glob("*.js"))
    assert len(files) >= 10, "the module directory looks wrong"
    for path in files:
        for target in re.findall(r'from "\./([\w.]+)"', path.read_text(encoding="utf-8")):
            assert (JS / target).is_file(), f"{path.name} imports missing ./{target}"

"""The HTTP surface is frozen: an OpenAPI snapshot.

P2.7 moves main.py into modules. The proof a move changed nothing observable is
the generated schema: same paths, same parameters, same models, same response
codes. Regenerate the snapshot deliberately in the commit that means to change
the API (`UPDATE_OPENAPI=1 pytest tests/test_openapi_snapshot.py -q`), never as
a side effect of a refactor.
"""

import json
import os
from pathlib import Path

import main

SNAPSHOT = Path(__file__).parent / "openapi_snapshot.json"


def _spec_text() -> str:
    return json.dumps(main.app.openapi(), sort_keys=True, indent=1) + "\n"


def test_the_openapi_snapshot_is_current():
    if os.environ.get("UPDATE_OPENAPI") == "1":
        SNAPSHOT.write_text(_spec_text(), encoding="utf-8")
    assert SNAPSHOT.exists(), (
        "snapshot missing: run UPDATE_OPENAPI=1 pytest tests/test_openapi_snapshot.py"
    )
    assert _spec_text() == SNAPSHOT.read_text(encoding="utf-8"), (
        "the HTTP surface changed; if intended, regenerate the snapshot in a "
        "commit that says so"
    )

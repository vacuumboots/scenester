"""Compare captions.parse_srt with the Blood parser on the same fixtures.

Both sides emit JSON. The script loads that JSON and compares cue lists.
Mismatches are printed; the exit status is 1 if any fixture disagrees.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
FIXTURES = ROOT / "fixtures"
BINARY = ROOT / "blood_srt"

sys.path.insert(0, str(REPO / "backend"))
import captions  # noqa: E402


def blood_parse(path: Path) -> list[dict]:
    proc = subprocess.run(
        [str(BINARY), str(path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"blood_srt failed on {path.name}: exit {proc.returncode}: {proc.stderr}"
        )
    return json.loads(proc.stdout)


def same(a: list[dict], b: list[dict]) -> bool:
    if len(a) != len(b):
        return False
    for left, right in zip(a, b, strict=True):
        if left.get("text") != right.get("text"):
            return False
        if float(left.get("start")) != float(right.get("start")):
            return False
        if float(left.get("end")) != float(right.get("end")):
            return False
    return True


def main() -> int:
    if not BINARY.is_file():
        print(f"missing binary {BINARY}; run ./build.sh first", file=sys.stderr)
        return 2
    paths = sorted(FIXTURES.glob("*.srt"))
    missing = Path("/nonexistent/definitely-not-here.srt")
    mismatches = 0
    checked = 0

    py_missing = captions.parse_srt_python(str(missing))
    blood_missing = blood_parse(missing)
    checked += 1
    if not same(py_missing, blood_missing):
        mismatches += 1
        print("MISMATCH missing-file")
        print("  python", py_missing)
        print("  blood ", blood_missing)
    else:
        print("ok missing-file")

    for path in paths:
        py = captions.parse_srt_python(str(path))
        blood = blood_parse(path)
        checked += 1
        if same(py, blood):
            print(f"ok {path.name} ({len(py)} cues)")
        else:
            mismatches += 1
            print(f"MISMATCH {path.name}")
            print("  python", json.dumps(py, ensure_ascii=False))
            print("  blood ", json.dumps(blood, ensure_ascii=False))

    print(f"checked {checked} cases, mismatches {mismatches}")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

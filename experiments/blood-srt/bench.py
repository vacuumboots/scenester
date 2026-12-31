"""Time Python parse_srt against the Blood binary on synthetic SRT files.

The large files are generated here and are not committed. Times are wall
clock on this machine; they are not a general speed claim.
"""

from __future__ import annotations

import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[1]
BINARY = ROOT / "blood_srt"
WORKDIR = Path("/tmp/blood-srt-bench")

sys.path.insert(0, str(REPO / "backend"))
import captions  # noqa: E402


def write_srt(path: Path, cues: int) -> None:
    lines: list[str] = []
    for i in range(cues):
        start = i * 2
        end = start + 1
        sh, sm = divmod(start, 3600)
        sm, ss = divmod(sm, 60)
        eh, em = divmod(end, 3600)
        em, es = divmod(em, 60)
        lines.append(str(i + 1))
        lines.append(
            f"{sh:02d}:{sm:02d}:{ss:02d},000 --> {eh:02d}:{em:02d}:{es:02d},500"
        )
        lines.append(f"Synthetic cue {i + 1} for the parser bench.")
        lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def time_python(path: Path, repeats: int) -> float:
    t0 = time.perf_counter()
    for _ in range(repeats):
        captions.parse_srt_python(str(path))
    return time.perf_counter() - t0


def time_blood(path: Path, repeats: int) -> float:
    proc = subprocess.run(
        [str(BINARY), "--bench", str(path), str(repeats)],
        check=True,
        capture_output=True,
        text=True,
    )
    # repeats=N cues=C elapsed_ns=T
    parts = dict(item.split("=", 1) for item in proc.stdout.split())
    return int(parts["elapsed_ns"]) / 1_000_000_000


def summarize(samples: list[float]) -> str:
    return (
        f"median {statistics.median(samples):.4f}s  "
        f"min {min(samples):.4f}s  max {max(samples):.4f}s"
    )


def main() -> int:
    if not BINARY.is_file():
        print(f"missing binary {BINARY}; run ./build.sh first", file=sys.stderr)
        return 2
    WORKDIR.mkdir(parents=True, exist_ok=True)
    runs = 7
    print(f"runs per size: {runs}")
    for cues, repeats in ((1500, 20), (20000, 5)):
        path = WORKDIR / f"cues-{cues}.srt"
        write_srt(path, cues)
        size = path.stat().st_size
        # Warm caches and the Blood parse path once before timed runs.
        captions.parse_srt_python(str(path))
        time_blood(path, 1)
        py_samples = [time_python(path, repeats) / repeats for _ in range(runs)]
        blood_samples = [time_blood(path, repeats) / repeats for _ in range(runs)]
        py_cues = captions.parse_srt_python(str(path))
        print(
            f"{cues} cues, {size} bytes, {repeats} parses per timed sample, "
            f"python cues {len(py_cues)}"
        )
        print(f"  python  {summarize(py_samples)}")
        print(f"  blood   {summarize(blood_samples)}")
        print(
            "  samples python "
            + ", ".join(f"{x:.4f}" for x in py_samples)
        )
        print(
            "  samples blood  "
            + ", ".join(f"{x:.4f}" for x in blood_samples)
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

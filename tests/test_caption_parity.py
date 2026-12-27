"""The browser preview's caption timing and the burn's must not drift apart.

backend/captions.py decides where and when a burned-in caption appears;
frontend/static/js/captions.js duplicates those rules so the editor preview can
answer without a request. Two implementations of one rule drift silently, and
the drift shows up as a preview that lies about the burn. This runs both over
the same entries and requires identical output: clipped entries, word groups,
sequenced chunks and karaoke centisecond splits.

Needs `node`; the test skips where it is not installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import captions
import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "frontend" / "static" / "js" / "captions.js"

ENTRIES = [
    {"start": 0.0, "end": 3.0, "text": "hello there world"},
    {"start": 0.5, "end": 1.2, "text": "overlap with the first"},
    {"start": 4.0, "end": 4.3, "text": "short fast line"},
    {"start": 4.3, "end": 6.0, "text": "one two three four five six seven"},
    {"start": 6.0, "end": 6.05, "text": "blink"},
    {"start": 7.0, "end": 7.0, "text": "zero length"},
    {"start": 8.0, "end": 9.0, "text": "   "},
    {"start": 10.0, "end": 12.5, "text": "a bb ccc dddd"},
]

WORD_SETS = [
    ["A", "BB", "CCC", "DDDD", "E"],
    ["HI", "BROTHER"],
    ["ONE", "TWO", "THREE"],
]

_NODE = r"""
const mod = await import(process.argv[1]);
const entries = JSON.parse(process.argv[2]);
const wordSets = JSON.parse(process.argv[3]);
const out = { clipped: {}, chunks: {}, durations: [], progress: {} };
// clipCaptionEntries: the same slice caption_burn applies before chunking.
for (const [start, end] of [[0, 99], [4.0, 8.0], [6.0, 6.5]]) {
  out.clipped[start + "-" + end] = mod.clipCaptionEntries(entries, start, end);
}
for (const wpc of [1, 2, 3, 4]) {
  const chunks = mod.chunkEntries(entries, wpc);
  out.chunks[String(wpc)] = chunks.map((c) => ({ start: c.start, end: c.end, words: c.words }));
}
for (const words of wordSets) {
  for (const d of [1.0, 2.5, 0.37, 0.125, 0.3]) {
    out.durations.push(mod.karaokeDurations(words, d));
  }
}
for (const d of [1.0, 2.5]) {
  // the sweep progress of each word at every centisecond the chunk can show
  const words = ["A", "BB", "CCC"];
  const rows = [];
  for (let cs = 0; cs < Math.floor(d * 100); cs++) {
    rows.push(mod.karaokeProgress(words, d, cs / 100).map((v) => Math.round(v * 1e6) / 1e6));
  }
  out.progress[d.toFixed(1)] = rows;
}
out.revealStarts = [];
for (const words of wordSets) {
  const row = [];
  for (const d of [1.0, 2.5, 0.37, 0.125, 0.3]) row.push(mod.wordStartTimes(words, d));
  out.revealStarts.push(row);
}
console.log(JSON.stringify(out));
"""


def _node_output():
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE, JS.as_uri(),
         json.dumps(ENTRIES), json.dumps(WORD_SETS)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_clipped_entries_match_the_backend():
    out = _node_output()
    for key, start, end in [("0-99", 0, 99), ("4-8", 4.0, 8.0), ("6-6.5", 6.0, 6.5)]:
        assert out["clipped"][key] == captions.clip_entries(
            ENTRIES, float(start), float(end) - float(start))


def test_chunks_match_the_backend_for_every_words_per_chunk():
    out = _node_output()
    for wpc in (1, 2, 3, 4):
        py = captions.chunk_entries(ENTRIES, wpc)
        js = out["chunks"][str(wpc)]
        assert len(py) == len(js), f"wpc={wpc}: {len(py)} vs {len(js)} chunks"
        for a, b in zip(py, js, strict=True):
            assert a["start"] == pytest.approx(b["start"], abs=1e-9), (wpc, a, b)
            assert a["end"] == pytest.approx(b["end"], abs=1e-9), (wpc, a, b)
            assert a["words"] == b["words"], (wpc, a, b)


def test_karaoke_durations_round_the_same_way():
    out = _node_output()
    expected = [
        captions.karaoke_durations(words, d)
        for words in WORD_SETS for d in (1.0, 2.5, 0.37, 0.125, 0.3)
    ]
    assert out["durations"] == expected


def test_karaoke_sweep_progress_matches_the_kf_windows():
    """libass \kf sweeps each word over its own window, so the preview's
    progress is 0 before it, 1 after it and linear inside it."""
    out = _node_output()
    words = ["A", "BB", "CCC"]
    for d in (1.0, 2.5):
        ds = captions.karaoke_durations(words, d)
        windows = []
        acc = 0
        for k in ds:
            windows.append((acc / 100, (acc + k) / 100))
            acc += k
        expect = []
        for cs in range(int(round(d * 100))):
            t = cs / 100
            row = []
            for w0, w1 in windows:
                if t <= w0:
                    row.append(0.0)
                elif t >= w1:
                    row.append(1.0)
                else:
                    row.append((t - w0) / max(w1 - w0, 1e-6))
            expect.append(row)
        got = out["progress"][f"{d:.1f}"]
        assert len(got) == len(expect)
        for a, b in zip(got, expect, strict=True):
            assert len(a) == len(b)
            assert all(abs(x - y) < 1e-5 for x, y in zip(a, b, strict=True)), (a, b)


def test_reveal_word_starts_match_the_backend():
    """The Type preset's word times: karaoke split compressed into the first
    REVEAL_SPAN of the chunk, rounded half-up to the millisecond."""
    out = _node_output()
    expected = [
        [captions._reveal_start_times(words, d) for d in (1.0, 2.5, 0.37, 0.125, 0.3)]
        for words in WORD_SETS
    ]
    assert len(out["revealStarts"]) == len(expected)
    for got_set, py_set in zip(out["revealStarts"], expected, strict=True):
        for got, py in zip(got_set, py_set, strict=True):
            assert [round(v * 1000) for v in got] == py


def test_motion_constants_match_the_frontend_table():
    """Ease exponents and the pop width budget live in export.js too; the same
    number on both sides or the preview lies about the burn."""
    src = (ROOT / "frontend" / "static" / "js" / "export.js").read_text(encoding="utf-8")
    assert f"ease: [{captions._EASE_POP_IN}, {captions._EASE_POP_SETTLE}]" in src
    assert f"ease: [{captions._EASE_POP_SETTLE}]" in src          # popCont
    assert f"ease: [{captions._EASE_FADE_IN}]" in src
    assert f"outEase: {captions._EASE_FADE_OUT}" in src
    budgets = ", ".join(f"{k}: {v}" for k, v in captions._POP_WIDE_MAX_UNITS.items())
    assert "POP_WIDE_MAX_UNITS = { " + budgets + " }" in src
    assert f'POP_WIDE_CHARS = "{captions._POP_WIDE_CHARS}"' in src
    assert f'POP_NARROW_CHARS = "{captions._POP_NARROW_CHARS}"' in src
    assert f"word: {captions._REVEAL_FADE_MS}" in src
    assert f"CAP_RISE_PX = {captions._RISE_PX}" in src

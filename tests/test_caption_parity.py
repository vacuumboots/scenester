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
const out = { clipped: {}, chunks: {}, durations: [], wordAt: {} };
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
  // karaokeWordAt at every centisecond the chunk can show
  const words = ["A", "BB", "CCC"];
  out.wordAt[d.toFixed(1)] = Array.from({ length: Math.floor(d * 100) },
    (_, cs) => mod.karaokeWordAt(words, d, cs / 100));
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


def test_karaoke_word_highlight_window_matches_the_k_tags():
    """libass lights a \\k word for its own window (measured), so the preview's
    word index at a centisecond must be the word whose cumulative window covers
    it."""
    out = _node_output()
    words = ["A", "BB", "CCC"]
    for d in (1.0, 2.5):
        ds = captions.karaoke_durations(words, d)
        expect = []
        for cs in range(int(round(d * 100))):
            acc = 0
            idx = len(ds) - 1
            for i, k in enumerate(ds):
                acc += k
                if cs < acc:
                    idx = i
                    break
            expect.append(idx)
        assert out["wordAt"][f"{d:.1f}"] == expect

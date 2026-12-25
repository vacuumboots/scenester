"""The SQLite + FTS5 quote store (F5): the same answers as the JSON index.

The contract is parity, not similarity: the endpoint, the response shape, the
word-boundary rule, the 2-character minimum, three lines per film and the 1000
match cap all stay exactly as they were with the JSON index. FTS5 narrows the
candidates and `_quote_pattern` still decides every row, so the recorded
queries below must return the identical lists from both stores.
"""

import sqlite3

import captions
import main
import plex
import pytest
import quotes
from fastapi.testclient import TestClient

SRT_A = """1
00:00:01,000 --> 00:00:02,000
the cat sat on the mat

2
00:00:03,000 --> 00:00:04,000
the cat left early

3
00:00:05,000 --> 00:00:06,000
a cat came back

4
00:00:07,000 --> 00:00:08,000
nobody trusts a cat after that

5
00:00:09,000 --> 00:00:10,000
indications of cats

6
00:00:11,000 --> 00:00:12,000
don't stop, 3.14 approx, foo_bar

7
00:00:13,000 --> 00:00:14,000
café noir at midnight

8
00:00:15,000 --> 00:00:16,000
and then... nothing
"""

SRT_B = """1
00:00:01,000 --> 00:00:02,000
the wagon came through at first light

2
00:00:03,000 --> 00:00:04,000
cat's paw on the windowsill

3
00:00:05,000 --> 00:00:06,000
the cat and the wagon

4
00:00:07,000 --> 00:00:08,000
foo-bar in a sentence
"""

# Recorded queries: whole words, case, phrases, punctuation, apostrophes,
# underscores, decimals, accents, a no-token query, and a prefix that must NOT
# match ("cat" must not find "cats" or "indications").
QUERIES = [
    "cat", "CAT", "Cat", "the cat", "cat sat", "cat's", "cat's paw", "cats",
    "the", "don't", "don t", "3.14", "foo_bar", "foo-bar", "café", "cafe",
    "...", "and then", "wagon", "a", "in",
]


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def lib(tmp_path, monkeypatch):
    films = []
    for mid, name, srt_text in ((11, "Alpha", SRT_A), (12, "Beta", SRT_B)):
        media = tmp_path / f"{name}.mkv"
        media.write_bytes(b"pretend video")
        srt = tmp_path / f"{name}.srt"
        srt.write_text(srt_text, encoding="utf-8")
        films.append({"media_id": mid, "title": name, "year": 2000 + mid,
                      "file_path": str(media), "_srt": str(srt)})
    by_path = {f["file_path"]: f["_srt"] for f in films}
    items = [{k: v for k, v in f.items() if k != "_srt"} for f in films]

    monkeypatch.setattr(quotes, "QUOTE_DB", tmp_path / "quotes.sqlite")
    monkeypatch.setattr(plex, "_find_subtitle_path", lambda fp: by_path.get(fp))
    calls = {"n": 0}
    real_parse = captions.parse_srt

    def counting(path):
        calls["n"] += 1
        return real_parse(path)

    monkeypatch.setattr(captions, "parse_srt", counting)

    def build_sqlite():
        sig, parsed, n = quotes.sqlite_quote_build(items)
        return sig, parsed, n

    def build_json():
        index, _entries, parsed = quotes.parse_subtitles(items, {})
        return index, parsed

    return {"items": items, "films": films, "calls": calls,
            "build_sqlite": build_sqlite, "build_json": build_json}


def test_recorded_queries_return_identical_lists(lib):
    index, _ = lib["build_json"]()
    lib["build_sqlite"]()
    for q in QUERIES:
        want = quotes.search_quote_index(index, q)
        got = quotes.sqlite_quote_search(q)
        assert got == want, q


def test_the_caps_and_order_match_too(lib):
    index, _ = lib["build_json"]()
    lib["build_sqlite"]()
    # One line per film: both stores must agree row for row.
    for q in ("cat", "the", "wagon"):
        assert (quotes.sqlite_quote_search(q, per_movie=1)
                == quotes.search_quote_index(index, q, per_movie=1)), q
    # A tiny global cap: same prefix, in the same order.
    assert (quotes.sqlite_quote_search("cat", cap=2)
            == quotes.search_quote_index(index, "cat", cap=2))


def test_per_movie_cap_is_three_lines_not_three_words(lib):
    lib["build_sqlite"]()
    hits = quotes.sqlite_quote_search("cat")
    alpha = [m for m in hits if m["media_id"] == 11]
    assert len(alpha) == quotes.QUOTE_LINES_PER_MOVIE == 3
    assert [m["start"] for m in alpha] == [1.0, 3.0, 5.0]
    # "indications of cats" is not a hit for "cat": word boundaries hold.
    assert all("indications" not in m["text"] and "cats" not in m["text"] for m in hits)


def test_second_build_reuses_rows_and_an_edit_reparses(lib):
    _sig, parsed, n = lib["build_sqlite"]()
    assert parsed == 2 and n == 2 and lib["calls"]["n"] == 2
    _sig, parsed, n = lib["build_sqlite"]()
    assert parsed == 0 and lib["calls"]["n"] == 2          # nothing re-read

    srt = lib["films"][0]["_srt"]
    with open(srt, "a", encoding="utf-8") as fh:
        fh.write("\n9\n00:00:17,000 --> 00:00:18,000\nthe cat returns\n")
    _sig, parsed, n = lib["build_sqlite"]()
    assert parsed == 1 and lib["calls"]["n"] == 3          # only the edited film
    hits = [m for m in quotes.sqlite_quote_search("cat") if m["media_id"] == 11]
    assert [h["start"] for h in hits] == [1.0, 3.0, 5.0]   # still the first three
    assert any(m["text"] == "the cat sat on the mat" for m in
               quotes.sqlite_quote_search("mat"))


def test_a_renamed_film_a_dropped_film_and_a_new_one(lib, monkeypatch):
    lib["build_sqlite"]()
    # Rename: the title is rewritten on the next build, lines untouched.
    lib["items"][0]["title"] = "Alpha (renamed)"
    # Drop Beta entirely: its lines must go, not linger as ghost hits.
    dropped = lib["items"].pop()
    _sig, parsed, n = lib["build_sqlite"]()
    assert parsed == 0 and n == 1
    assert {m["title"] for m in quotes.sqlite_quote_search("cat")} == {"Alpha (renamed)"}
    assert quotes.sqlite_quote_search("wagon") == []
    conn = quotes.quote_db_connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM films").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM lines WHERE media_id=12").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM lines_fts WHERE lines_fts MATCH '\"wagon\"'"
                            ).fetchone()[0] == 0
    finally:
        conn.close()
    assert dropped["media_id"] == 12


def test_a_new_film_is_added_on_the_next_build(lib, monkeypatch):
    lib["build_sqlite"]()
    extra_media = lib["films"][0]["file_path"]
    # A third item pointing at Alpha's file: new subtitle fingerprint, new rows.
    lib["items"].append({"media_id": 13, "title": "Gamma", "year": 1999,
                         "file_path": extra_media})
    _sig, parsed, n = lib["build_sqlite"]()
    assert parsed == 1 and n == 3
    # Gamma points at Alpha's subtitle, so both now answer "mat"; Beta keeps "wagon".
    assert {m["title"] for m in quotes.sqlite_quote_search("mat")} == {"Alpha", "Gamma"}
    assert {m["title"] for m in quotes.sqlite_quote_search("wagon")} == {"Beta"}


def test_route_answers_like_the_json_index(client, lib, monkeypatch):
    index, _ = lib["build_json"]()
    lib["build_sqlite"]()
    monkeypatch.setattr(quotes, "QUOTE_STORE_SQLITE", False)
    monkeypatch.setattr(quotes, "get_quote_index", _value(index))
    json_body = client.get("/api/quotes?q=cat").json()

    monkeypatch.setattr(quotes, "QUOTE_STORE_SQLITE", True)
    monkeypatch.setattr(quotes, "get_quote_store", _value(True))
    sql_body = client.get("/api/quotes?q=cat").json()
    assert sql_body == json_body
    assert sql_body["matches"] and sql_body["truncated"] is False
    assert client.get("/api/quotes?q=c").json()["note"] == "type at least 2 characters"


def test_sqlite_route_502s_when_the_store_cannot_build(client, lib, monkeypatch):
    monkeypatch.setattr(quotes, "QUOTE_STORE_SQLITE", True)
    monkeypatch.setattr(quotes, "get_quote_store", _value(False))
    assert client.get("/api/quotes?q=cat").status_code == 502


def test_the_store_signature_matches_the_json_signature(lib):
    index, _ = lib["build_json"]()
    sig_sql, _, _ = lib["build_sqlite"]()
    sig_json = tuple(sorted(
        (i["media_id"], i["file_path"],
         (plex._find_subtitle_path(i["file_path"]),
          quotes.quote_source(plex._find_subtitle_path(i["file_path"]))["size"],
          quotes.quote_source(plex._find_subtitle_path(i["file_path"]))["mtime"]))
        for i in lib["items"]))
    assert sig_sql == sig_json


def test_fts5_absence_is_detected_and_not_fatal(monkeypatch):
    assert quotes.fts5_available() is True      # the CI image has FTS5

    def no_fts(*_a, **_k):
        raise sqlite3.OperationalError("no such module: fts5")

    monkeypatch.setattr(sqlite3, "connect", no_fts)
    assert quotes.fts5_available() is False


def _value(v):
    async def inner():
        return v

    return inner

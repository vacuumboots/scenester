"""
Subtitle-line search across the library: the JSON index and the SQLite+FTS5 store.

Same matches, same order, same caps on both paths: FTS5 only narrows candidates
and `quote_pattern` still decides every row, so parity is exact. The persisted
form carries each subtitle's (path, size, mtime) fingerprint, so a rewritten
SRT is re-parsed and an untouched one costs a stat. `SCENESTER_QUOTE_STORE`
picks the store; the JSON index stays the default.
"""

import asyncio
import json
import os
import re
import sqlite3
import time
from pathlib import Path

import captions
import config
import eventlog
import plex

quote_index: list[dict] | None = None
quote_index_ts: float = 0.0
quote_index_sig: tuple | None = None
quote_index_lock = asyncio.Lock()
# Safety ceiling only: the real result set is unbounded (per-movie cap
# keeps it diverse), but a pathological query ("the", "a") must not ship
# a multi-MB response. The frontend shows a refine note when hit.
QUOTE_MAX_MATCHES = 1000
QUOTE_LINES_PER_MOVIE = 3
# Persisted form of the index. A restart used to mean re-parsing every subtitle
# in the library (many files scattered across spinners: thousands of seeks, tens
# of seconds) before the first Lines search could answer. One JSON file loads in
# a second or two, and each film's entry carries the fingerprint (path, size,
# mtime) of the subtitle it was parsed from, so only new or edited subtitles are
# re-parsed. Same rule as the beat index: a changed source invalidates, and
# nothing is ever served blind.
QUOTE_INDEX_VERSION = 1
QUOTE_CACHE = config.CACHE_ROOT / "quotes.json"


def quote_source(sub_path: str) -> dict | None:
    """Fingerprint of one subtitle file: path, size, mtime.

    Size and mtime are what Bazarr touches when it rewrites an SRT, so an edited
    subtitle re-parses while an untouched one costs a single stat.
    """
    try:
        st = os.stat(sub_path)
    except OSError:
        return None
    return {"path": sub_path, "size": st.st_size, "mtime": int(st.st_mtime)}


def load_quote_cache(path: Path) -> dict[int, dict]:
    """Previously parsed films, keyed by media id.

    Any problem (missing, unreadable, wrong version, bad JSON) returns {} and the
    caller rebuilds: a corrupt cache must never be a startup failure.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict) or raw.get("version") != QUOTE_INDEX_VERSION:
        return {}
    out: dict[int, dict] = {}
    for key, entry in (raw.get("entries") or {}).items():
        try:
            out[int(key)] = entry
        except (TypeError, ValueError):
            continue
    return out


def save_quote_cache(path: Path, entries: dict[int, dict]) -> None:
    """Write the cache atomically: a killed boot must not truncate it."""
    tmp = path.with_suffix(".part")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": QUOTE_INDEX_VERSION, "entries": entries}, fh,
                      ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def parse_subtitles(items: list[dict], cached: dict[int, dict] | None = None):
    """Build the quote index, reusing cached lines for unchanged subtitles.

    Synchronous and CPU/disk heavy by nature: callers MUST run it off the event
    loop via asyncio.to_thread, or every other request — and the whole UI —
    stalls for the duration.

    Returns (index, entries, parsed) where index is the list the search reads,
    entries is what gets persisted (media_id -> {source, lines}) and parsed is
    how many subtitles had to be read from disk.

    Each entry: {media_id, title, year, lines} where lines is a list of
    (start, end, text) tuples (cheaper than dicts at a large line count).
    """
    cached = cached or {}
    index: list[dict] = []
    entries: dict[int, dict] = {}
    parsed = 0
    for item in items:
        mid = item["media_id"]
        fp = item.get("file_path") or ""
        if not fp:
            continue
        sub_path = plex._find_subtitle_path(fp)
        if not sub_path:
            continue
        source = quote_source(sub_path)
        if source is None:
            continue
        entry = cached.get(mid)
        if not entry or entry.get("source") != source:
            lines = captions.parse_srt(sub_path)
            if not lines:
                continue
            entry = {"source": source,
                     "lines": [[ln["start"], ln["end"], ln["text"]] for ln in lines]}
            parsed += 1
        entries[mid] = entry
        index.append({
            # Title and year come from the library listing, never from the
            # cache, so a renamed film does not show its old name.
            "media_id": mid,
            "title": item["title"],
            "year": item.get("year") or "",
            "lines": entry["lines"],
        })
    return index, entries, parsed


async def build_quote_index() -> tuple[list[dict], tuple]:
    """Fetch the library, then parse whatever subtitles are not cached.

    Returns (index, fingerprint). The fingerprint is the set of (media_id,
    file_path, subtitle source) triples the index was built from: the subtitle
    part (path, size, mtime) is what makes a newly added or edited SRT count as
    a change, so the fresh index is installed rather than discarded as
    "library unchanged" (``parsed > 0`` with the old signature did exactly
    that). An unchanged library can still renew the TTL instead of re-checking
    thousands of files.
    """
    items = await plex.get_library_sections()
    started = time.monotonic()
    cached = await asyncio.to_thread(load_quote_cache, QUOTE_CACHE)
    index, entries, parsed = await asyncio.to_thread(parse_subtitles, items, cached)
    sub_sig = {mid: (e["source"]["path"], e["source"]["size"], e["source"]["mtime"])
               for mid, e in entries.items()}
    sig = tuple(sorted(
        (i.get("media_id", 0), i.get("file_path") or "", sub_sig.get(i.get("media_id", 0)))
        for i in items
    ))
    # Save when anything was parsed or when the library shrank (entries dropped);
    # an unchanged library must not rewrite a 100 MB file on every boot.
    if parsed or len(entries) != len(cached):
        await asyncio.to_thread(save_quote_cache, QUOTE_CACHE, entries)
    eventlog.log("quotes.index_built", parsed=parsed, reused=len(entries) - parsed,
        seconds=round(time.monotonic() - started, 1))
    return index, sig



async def refresh_quote_index(force: bool = False) -> None:
    """Rebuild the index if it is stale. Lock-guarded; on failure the
    previous index (or None) is kept so a transient Plex error never
    wipes a working index."""
    global quote_index, quote_index_ts, quote_index_sig
    async with quote_index_lock:
        if (not force and quote_index is not None
                and time.time() - quote_index_ts < config.QUOTE_INDEX_TTL):
            return
        try:
            idx, sig = await build_quote_index()
        except Exception:
            return
        if quote_index is not None and sig == quote_index_sig:
            # Library unchanged since the last parse — renew, don't re-read.
            quote_index_ts = time.time()
            return
        quote_index, quote_index_ts, quote_index_sig = idx, time.time(), sig


async def warm_quote_index() -> None:
    """Build the quote index once at boot, off the event loop."""
    try:
        await refresh_quote_index()
    except Exception:
        pass


async def get_quote_index() -> list[dict] | None:
    """Return the cached index; never block a search on a rebuild.

    A stale-but-present index is served immediately while the rebuild runs
    in the background. Only the very first search of a process (index is
    None) waits for the ~15s build. Returns None only if a cold build fails.
    """
    global quote_index
    if quote_index is not None and time.time() - quote_index_ts < config.QUOTE_INDEX_TTL:
        return quote_index
    if quote_index is not None:
        asyncio.create_task(refresh_quote_index())
        return quote_index
    await refresh_quote_index()
    return quote_index


def quote_pattern(query: str) -> re.Pattern | None:
    """Compile a word-boundary-aware pattern for a quote query.
    The whole query is matched with word boundaries on either end (when it
    starts/ends with a word character): "cat" finds "the cat" but not
    "indications", and phrases keep their adjacency.
    """
    q = (query or "").strip()
    if not q:
        return None
    pat = re.escape(q)
    if q[0].isalnum() or q[0] == "_":
        pat = r"\b" + pat
    if q[-1].isalnum() or q[-1] == "_":
        pat = pat + r"\b"
    try:
        return re.compile(pat, re.IGNORECASE)
    except re.error:
        return None


def search_quote_index(
    index: list[dict],
    query: str,
    cap: int = QUOTE_MAX_MATCHES,
    per_movie: int = QUOTE_LINES_PER_MOVIE,
) -> list[dict]:
    """Search a prebuilt quote index for a phrase.
    Word-boundary matching (see _quote_pattern), with at most `per_movie`
    hits per movie so the result set spans the library instead of one
    alphabetically-early title eating the whole cap.
    """
    rx = quote_pattern(query)
    if rx is None:
        return []
    matches: list[dict] = []
    for movie in index:
        per = 0
        for start, end, text in movie["lines"]:
            if per >= per_movie:
                break
            if rx.search(text):
                matches.append({
                    "media_id": movie["media_id"],
                    "title": movie["title"],
                    "year": movie["year"],
                    "start": start,
                    "end": end,
                    "text": text,
                })
                per += 1
                if len(matches) >= cap:
                    return matches
    return matches


# ── F5: the same quote index on SQLite + FTS5 (SCENESTER_QUOTE_STORE) ────
# The JSON index lives in the process: a large library of lines as lists of tuples is about
# 300 MB of RSS out of 681 MB, and a cold load reads 76 MB of JSON in 4.4 s.
# The SQLite store keeps the same rows on disk with an FTS5 phrase index over
# the text, so the process holds a file path instead of the corpus. JSON stays
# the default and the answer shape does not change: same matches, same order,
# same caps. Parity is the whole contract, so FTS5 only NARROWS candidates —
# every candidate is still checked with _quote_pattern, which is the exact rule.
QUOTE_DB = config.CACHE_ROOT / "quotes.sqlite"

QUOTE_SQL = """
CREATE TABLE IF NOT EXISTS films (
    media_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    year,
    ord INTEGER NOT NULL,
    src_path TEXT, src_size INTEGER, src_mtime INTEGER
);
CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY,
    media_id INTEGER NOT NULL,
    ord INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS lines_by_film ON lines(media_id, ord);
CREATE VIRTUAL TABLE IF NOT EXISTS lines_fts USING fts5(
    text, content='lines', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS lines_ai AFTER INSERT ON lines BEGIN
    INSERT INTO lines_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS lines_ad AFTER DELETE ON lines BEGIN
    INSERT INTO lines_fts(lines_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS lines_au AFTER UPDATE ON lines BEGIN
    INSERT INTO lines_fts(lines_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO lines_fts(rowid, text) VALUES (new.id, new.text);
END;
"""


def fts5_available() -> bool:
    """FTS5 compiled in? SQLite in python:3.12-slim and the Mac both have it,
    but a store that cannot be queried must fall back rather than fail boot."""
    try:
        with sqlite3.connect(":memory:") as conn:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        return True
    except sqlite3.Error:
        return False


QUOTE_STORE = (config.env("QUOTE_STORE", "json") or "json").strip().lower()
QUOTE_STORE_SQLITE = QUOTE_STORE == "sqlite" and fts5_available()
if QUOTE_STORE == "sqlite" and not QUOTE_STORE_SQLITE:
    eventlog.log("quotes.sqlite_unavailable", reason="no FTS5 in this sqlite", fallback="json")

quote_db_ready = False
quote_db_ts = 0.0
quote_db_sig: tuple | None = None
quote_db_lock = asyncio.Lock()


def quote_db_connect(path: Path | str | None = None) -> sqlite3.Connection:
    """One connection per call: a search is a single read and the file is
    local, so this costs microseconds and keeps no state in the process."""
    conn = sqlite3.connect(str(path or QUOTE_DB), timeout=10)
    conn.executescript(QUOTE_SQL)
    return conn


def quote_fts_query(query: str) -> str | None:
    """FTS5 phrase for a query, or None when FTS cannot help.

    Tokens are split the way unicode61 does (runs of word characters), so
    "don't" becomes the phrase "don t" and "3.14" becomes "3 14". A query with
    no tokens at all ("...") returns None and the caller scans `lines` with the
    regex alone. Either way the candidate set is a superset of the regex hits,
    which is what keeps sqlite and json answers identical.
    """
    toks = re.findall(r"[^\W_]+", query or "", re.UNICODE)
    if not toks:
        return None
    return '"' + " ".join(t.replace('"', '""') for t in toks) + '"'


def sqlite_quote_build(items: list[dict], path: Path | str | None = None):
    """Bring quotes.sqlite in line with the library.

    Per film: the same fingerprint rule as the JSON cache (path, size, mtime).
    Matching rows are kept; changed or new subtitles are parsed and their lines
    replaced. Titles and years are rewritten every time, so a renamed film
    never shows its old name. Returns (sig, parsed, films) with the same
    signature the JSON path computes.
    """
    conn = quote_db_connect(path)
    parsed = 0
    try:
        have = {mid: (title, year, ord_, p, sz, mt) for mid, title, year, ord_, p, sz, mt in
                conn.execute("SELECT media_id, title, year, ord, src_path, src_size, "
                             "src_mtime FROM films")}
        keep: set[int] = set()
        sig_rows = []
        with conn:
            for ord_i, item in enumerate(items):
                mid = item["media_id"]
                fp = item.get("file_path") or ""
                sub_path = plex._find_subtitle_path(fp) if fp else None
                source = quote_source(sub_path) if sub_path else None
                if source is None:
                    continue
                sig_rows.append((mid, fp, (source["path"], source["size"], source["mtime"])))
                key = (source["path"], source["size"], source["mtime"])
                prev = have.get(mid)
                if prev and prev[3:] == key:
                    if prev[0] != item["title"] or prev[1] != (item.get("year") or "") \
                            or prev[2] != ord_i:
                        conn.execute("UPDATE films SET title=?, year=?, ord=? WHERE media_id=?",
                                     (item["title"], item.get("year") or "", ord_i, mid))
                    keep.add(mid)
                    continue
                lines = captions.parse_srt(sub_path)
                conn.execute("DELETE FROM lines WHERE media_id=?", (mid,))
                conn.execute(
                    "INSERT OR REPLACE INTO films(media_id, title, year, ord, src_path, "
                    "src_size, src_mtime) VALUES (?,?,?,?,?,?,?)",
                    (mid, item["title"], item.get("year") or "", ord_i,
                     source["path"], source["size"], source["mtime"]))
                if lines:
                    conn.executemany(
                        "INSERT INTO lines(media_id, ord, start, end, text) VALUES (?,?,?,?,?)",
                        [(mid, j, ln["start"], ln["end"], ln["text"]) for j, ln in enumerate(lines)])
                    parsed += 1
                keep.add(mid)
            drop = [mid for mid in have if mid not in keep]
            for mid in drop:
                conn.execute("DELETE FROM lines WHERE media_id=?", (mid,))
                conn.execute("DELETE FROM films WHERE media_id=?", (mid,))
        films = len(keep)
        return tuple(sorted(sig_rows)), parsed, films
    finally:
        conn.close()


def sqlite_quote_search(query: str, path: Path | str | None = None,
                         cap: int = QUOTE_MAX_MATCHES,
                         per_movie: int = QUOTE_LINES_PER_MOVIE) -> list[dict]:
    """Search the SQLite store with the JSON path's rules.

    Order matches the JSON path exactly: films in library order (films.ord),
    lines in file order (lines.ord), three per film, cap overall.
    """
    rx = quote_pattern(query)
    if rx is None:
        return []
    fts = quote_fts_query(query)
    if fts is None:
        sql = ("SELECT f.media_id, f.title, f.year, l.start, l.end, l.text "
               "FROM lines l JOIN films f ON f.media_id = l.media_id "
               "ORDER BY f.ord, l.ord")
        params: tuple = ()
    else:
        sql = ("SELECT f.media_id, f.title, f.year, l.start, l.end, l.text "
               "FROM lines_fts JOIN lines l ON l.id = lines_fts.rowid "
               "JOIN films f ON f.media_id = l.media_id "
               "WHERE lines_fts MATCH ? ORDER BY f.ord, l.ord")
        params = (fts,)
    conn = quote_db_connect(path)
    try:
        matches: list[dict] = []
        per: dict[int, int] = {}
        for mid, title, year, start, end, text in conn.execute(sql, params):
            if per.get(mid, 0) >= per_movie:
                continue
            if not rx.search(text):
                continue
            matches.append({"media_id": mid, "title": title, "year": year,
                            "start": start, "end": end, "text": text})
            per[mid] = per.get(mid, 0) + 1
            if len(matches) >= cap:
                break
        return matches
    finally:
        conn.close()


async def refresh_quote_store(force: bool = False) -> None:
    """SQLite twin of _refresh_quote_index: same TTL, same signature rule."""
    global quote_db_ready, quote_db_ts, quote_db_sig
    async with quote_db_lock:
        if (not force and quote_db_ready
                and time.time() - quote_db_ts < config.QUOTE_INDEX_TTL):
            return
        try:
            items = await plex.get_library_sections()
            sig, parsed, films = await asyncio.to_thread(sqlite_quote_build, items)
        except Exception:
            return
        if quote_db_ready and sig == quote_db_sig:
            quote_db_ts = time.time()
            return
        quote_db_ready, quote_db_ts, quote_db_sig = True, time.time(), sig
        eventlog.log("quotes.sqlite_built", parsed=parsed, films=films)


async def warm_quote_store() -> None:
    """Build or verify the SQLite store once at boot, off the event loop."""
    try:
        await refresh_quote_store()
    except Exception:
        pass


async def get_quote_store() -> bool:
    """True when the SQLite store can answer; stale is served while it
    refreshes, exactly as the JSON index does."""
    if quote_db_ready and time.time() - quote_db_ts < config.QUOTE_INDEX_TTL:
        return True
    if quote_db_ready:
        asyncio.create_task(refresh_quote_store())
        return True
    await refresh_quote_store()
    return quote_db_ready

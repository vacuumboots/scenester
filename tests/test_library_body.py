"""The library body is encoded and gzipped once per refresh, not per request.

/api/library is ~532 KB of JSON and the client fetches it on every page load.
Re-serialising and re-gzipping it per request cost 46.6 ms of CPU for the gzip
alone on the measured host. The bytes are derived in `_refresh_library` and
served as-is; these tests pin the contract: same JSON either way, gzip only
when the client offers it, Vary always set, and the encode happens once.
"""

import gzip
import hashlib
import json

import main
import routes_library
from fastapi.testclient import TestClient

ITEMS = [{"media_id": 1, "title": "Film", "year": "2001"},
         {"media_id": 2, "title": "Trois couleurs", "year": "1993"}]


def _client(monkeypatch, items=ITEMS):
    monkeypatch.setattr(routes_library, "library_cache",
                        {"items": None, "ts": 0.0, "raw": b"", "gzip": b""})

    async def fake_sections():
        return items

    monkeypatch.setattr(main.plex, "get_library_sections", fake_sections)
    return TestClient(main.app)


def test_library_serves_the_same_json_gzipped_or_not(monkeypatch):
    client = _client(monkeypatch)
    raw = client.get("/api/library", headers={"accept-encoding": "identity"})
    gz = client.get("/api/library", headers={"accept-encoding": "gzip"})
    assert raw.status_code == gz.status_code == 200
    assert "content-encoding" not in raw.headers
    assert gz.headers["content-encoding"] == "gzip"
    assert gz.headers["vary"] == "Accept-Encoding"
    assert raw.headers["vary"] == "Accept-Encoding"
    # httpx decodes the gzip body on the way in, so both read as the same JSON;
    # the headers and length are what prove the bytes were the cached gzip.
    assert json.loads(raw.content) == {"items": ITEMS}
    assert json.loads(gz.content) == {"items": ITEMS}
    assert raw.content == routes_library.library_cache["raw"]
    assert int(gz.headers["content-length"]) == len(routes_library.library_cache["gzip"])


def test_encoded_body_round_trips():
    raw, gz = routes_library.encode_library_body(ITEMS)
    assert json.loads(raw) == {"items": ITEMS}
    assert gzip.decompress(gz) == raw
    assert gz[:2] == b"\x1f\x8b"


def test_the_body_is_encoded_once_and_reused(monkeypatch):
    calls = []
    real = routes_library.encode_library_body

    def counting(items):
        calls.append(1)
        return real(items)

    client = _client(monkeypatch)
    monkeypatch.setattr(routes_library, "encode_library_body", counting)
    for _ in range(3):
        assert client.get("/api/library", headers={"accept-encoding": "gzip"}).status_code == 200
    assert len(calls) == 1


def test_accept_encoding_with_gzip_in_a_list_still_gzips(monkeypatch):
    client = _client(monkeypatch)
    out = client.get("/api/library", headers={"accept-encoding": "br, gzip;q=0.8"})
    assert out.headers["content-encoding"] == "gzip"
    assert json.loads(out.content) == {"items": ITEMS}


# The JSON bytes themselves, pinned. A mutation probe replaced `separators=(",", ":")`
# with the default and only the parsed value was asserted; the wire bytes had
# no test that would have noticed. The gzip form is deliberately NOT pinned:
# its bytes differ by zlib version (1.2.12 on the dev Mac, 1.3.1 in
# python:3.12-slim), so it is asserted by round-trip instead.
RAW_SHA256 = "7c11f7b8a508e3293c13dace6da2e5a35879531630781cacaf999b69449bbffb"


def test_the_raw_body_is_pinned_byte_for_byte():
    raw, _gz = routes_library.encode_library_body(ITEMS)
    assert hashlib.sha256(raw).hexdigest() == RAW_SHA256

"""Structured log tests.

The point of the change is that `docker logs` stops being prose. These assert the
shape of a line, that the level filter works, and that a request id survives into
the encode a request started, which is the only reason the format earns its keep.
"""

import json

import clips
import config
import eventlog
import main
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    return TestClient(main.app)


def _lines(capsys) -> list[dict]:
    out = capsys.readouterr().out
    records = []
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:  # pragma: no cover - would be the bug
            pytest.fail(f"log line is not JSON: {line!r}")
    return records


def test_a_line_is_one_json_object(capsys):
    eventlog.log("test.event", job="Film.mp4", seconds=1.5)
    records = _lines(capsys)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "test.event"
    assert record["level"] == "info"
    assert record["version"] == config.APP_VERSION
    assert record["job"] == "Film.mp4"
    assert record["seconds"] == 1.5
    assert isinstance(record["ts"], (int, float))


def test_none_fields_are_dropped_not_serialised(capsys):
    eventlog.log("test.event", error=None, job="x")
    record = _lines(capsys)[0]
    assert "error" not in record


def test_level_filter_suppresses_below_threshold(capsys, monkeypatch):
    monkeypatch.setattr(eventlog, "LOG_THRESHOLD", 30)
    eventlog.log("test.debug", level="debug")
    eventlog.log("test.info", level="info")
    eventlog.log("test.warning", level="warning")
    events = [r["event"] for r in _lines(capsys)]
    assert events == ["test.warning"]


def test_the_request_id_is_echoed_and_logged(capsys, client):
    r = client.get("/healthz", headers={"x-request-id": "abc123def456"})
    assert r.headers["x-request-id"] == "abc123def456"
    record = next(r_ for r_ in _lines(capsys) if r_["event"] == "request")
    assert record["request_id"] == "abc123def456"
    assert record["route"] == "/healthz"
    # Not asserted as 200: /healthz is honest about a test machine with no
    # /data mount, which is the point of the endpoint.
    assert record["status"] == r.status_code


def test_a_generated_request_id_is_echoed(client):
    r = client.get("/healthz")
    assert len(r.headers["x-request-id"]) == 12


def test_static_requests_are_not_logged(capsys, client):
    client.get("/static/style.css?v=1")
    assert not [r for r in _lines(capsys) if r.get("route") == "/static"]


def test_the_context_is_reset_between_requests(capsys):
    eventlog.log("test.outside", job="x")
    assert "request_id" not in _lines(capsys)[0]


def test_create_task_copies_the_log_context(capsys):
    """The design rests on this: an encode task keeps the id of its request."""
    import asyncio

    async def scenario():
        token = eventlog.bind_log_context(request_id="rid42", route="/api/clip")
        try:
            async def child():
                eventlog.log("test.from_task")

            await asyncio.create_task(child())
        finally:
            eventlog.reset_log_context(token)

    asyncio.run(scenario())
    record = _lines(capsys)[0]
    assert record["request_id"] == "rid42"
    assert record["route"] == "/api/clip"


def test_encode_started_and_finished_carry_the_job(capsys):
    import asyncio

    async def fake_impl(filename, *args, **kwargs):
        clips.clip_jobs[filename]["tier"] = "libx264"

    original = clips.clip_impl
    clips.clip_impl = fake_impl
    try:
        asyncio.run(clips.run_ffmpeg_clip("logme.mp4", "/tmp/x.mkv", 0.0, 2.0))
    finally:
        clips.clip_impl = original
        clips.clip_jobs.pop("logme.mp4", None)
    records = [r for r in _lines(capsys) if r.get("job") == "logme.mp4"]
    events = {r["event"] for r in records}
    assert {"encode.started", "encode.finished"} <= events
    finished = next(r for r in records if r["event"] == "encode.finished")
    assert finished["tier"] == "libx264"
    assert finished["result"] == "ok"

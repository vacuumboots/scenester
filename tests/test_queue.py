"""Queue, cancel, deadline and body-limit tests.

The queue work exists because `CLIP_CONCURRENCY` bounded execution and nobody
bounded admission: a third export was accepted, waited behind two others with
`progress: 0` and `eta: null`, and looked exactly like a hung encode. These tests
assert the three things that fix it: a job says which state it is in and where it
is waiting, a job can be cancelled in either state, and an oversized body is
refused before it is parsed.
"""

import asyncio

import clips
import config
import main
import metrics
import pytest
import routes_clips
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture(autouse=True)
def _clean_queue():
    """Leave no queue state behind: the semaphore is module-level and shared.

    It is also rebound per test because a contended `asyncio.Semaphore` latches
    onto the first event loop that makes it wait, and each test runs its own
    `asyncio.run`. The app only ever has one loop; the tests do not.
    """
    clips.CLIP_SEM = asyncio.Semaphore(config.CLIP_CONCURRENCY)
    yield
    for name in list(clips.CLIP_QUEUE):
        clips.CLIP_QUEUE.pop(name, None)
    for name in ("q-test.mp4", "q-cancel.mp4", "q-run.mp4"):
        clips.clip_jobs.pop(name, None)
        clips.clip_tasks.pop(name, None)
        clips.REQUESTED_CLIPS.pop(name, None)
    metrics.CLIP_WAITING = 0
    metrics.CLIP_RUNNING = 0


async def _occupy_slots() -> None:
    for _ in range(config.CLIP_CONCURRENCY):
        await clips.CLIP_SEM.acquire()


async def _release_slots() -> None:
    for _ in range(config.CLIP_CONCURRENCY):
        clips.CLIP_SEM.release()


# ── Position and state ─────────────────────────────────────────────────────

def test_queue_position_is_submission_order():
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        clips.CLIP_QUEUE[name] = 0.0
    assert clips.queue_position("a.mp4") == 1
    assert clips.queue_position("c.mp4") == 3
    assert clips.queue_position("nope.mp4") is None


def test_a_queued_job_is_not_reported_as_running():
    async def scenario():
        await _occupy_slots()
        try:
            task = asyncio.create_task(
                clips.run_ffmpeg_clip("q-test.mp4", "/tmp/x.mkv", 0.0, 1.0))
            await asyncio.sleep(0)
            body = await routes_clips.clip_status("q-test.mp4")
            assert body["done"] is False
            assert body["state"] == "queued"
            assert body["queue_position"] == 1
            assert body["queue_depth"] == 1
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            await _release_slots()

    asyncio.run(scenario())


def test_a_cancelled_queued_job_is_marked_not_left_at_zero():
    async def scenario():
        await _occupy_slots()
        try:
            task = asyncio.create_task(
                clips.run_ffmpeg_clip("q-test.mp4", "/tmp/x.mkv", 0.0, 1.0))
            await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            job = clips.clip_jobs["q-test.mp4"]
            assert job["done"] is True
            assert job["state"] == "cancelled"
            assert job["error"] == "cancelled"
            assert clips.queue_position("q-test.mp4") is None
        finally:
            await _release_slots()

    asyncio.run(scenario())


# ── Cancel ─────────────────────────────────────────────────────────────────

class _FakeProc:
    def __init__(self):
        self.returncode = None
        self.killed = 0

    def kill(self):
        self.killed += 1
        self.returncode = -9


def test_cancel_kills_only_the_named_encode():
    mine, theirs = _FakeProc(), _FakeProc()
    clips.ACTIVE_ENCODES[mine] = "q-cancel.mp4"
    clips.ACTIVE_ENCODES[theirs] = "someone-else.mp4"
    clips.REQUESTED_CLIPS["q-cancel.mp4"] = 0.0
    clips.clip_jobs["q-cancel.mp4"] = {"progress": 0.4, "done": False,
                                      "error": None, "state": "running",
                                      "started_at": 0.0}
    try:
        body = asyncio.run(routes_clips.cancel_clip("q-cancel.mp4"))
        assert body["status"] == "cancelled"
        assert mine.killed == 1
        assert theirs.killed == 0, "a cancel must not kill another job's ffmpeg"
        assert clips.clip_jobs["q-cancel.mp4"]["state"] == "cancelled"
    finally:
        clips.ACTIVE_ENCODES.pop(mine, None)
        clips.ACTIVE_ENCODES.pop(theirs, None)


def test_cancel_unknown_job_is_404():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        asyncio.run(routes_clips.cancel_clip("never-heard-of-it.mp4"))
    assert err.value.status_code == 404


def test_cancel_a_finished_job_is_a_no_op():
    clips.clip_jobs["q-run.mp4"] = {"progress": 1.0, "done": True, "error": None,
                                   "state": "done", "started_at": 0.0}
    body = asyncio.run(routes_clips.cancel_clip("q-run.mp4"))
    assert body["status"] == "already-done"


# ── Deadline ───────────────────────────────────────────────────────────────

def test_encode_deadline_scales_and_is_capped():
    assert clips.encode_deadline(0) == 120.0
    assert clips.encode_deadline(1) == 120.0, "a 1s clip still gets a floor"
    assert clips.encode_deadline(10) == 300.0
    assert clips.encode_deadline(10_000) == config.CLIP_ENCODE_TIMEOUT_MAX


# ── Admission ──────────────────────────────────────────────────────────────

def test_admission_cap_answers_429(client, monkeypatch):
    monkeypatch.setattr(config, "CLIP_QUEUE_MAX", 0)
    r = client.post("/api/clip", json={"media_id": 1, "start_sec": 0,
                                       "end_sec": 1})
    assert r.status_code == 429
    assert "queue is full" in r.json()["detail"]
    assert r.headers.get("retry-after") == "30"


def test_healthz_reports_the_queue(client):
    body = client.get("/healthz").json()
    queue = body["clip_queue"]
    assert set(queue) == {"waiting", "running", "capacity", "oldest_wait_seconds"}
    assert queue["capacity"] == config.CLIP_QUEUE_MAX
    assert queue["waiting"] == len(clips.CLIP_QUEUE)


# ── Body limit ─────────────────────────────────────────────────────────────

def test_an_oversized_body_is_refused_before_parsing(client):
    r = client.post("/api/clip", content=b"x" * (config.MAX_REQUEST_BYTES + 1024),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert "too large" in r.json()["detail"]


def test_an_oversized_chunked_body_is_refused(client):
    """No Content-Length, so the streaming counter is what catches this."""
    def chunks():
        for _ in range(40):
            yield b"y" * 8192

    r = client.post("/api/clip", content=chunks(),
                    headers={"content-type": "application/json"})
    assert r.status_code == 413


def test_a_normal_body_still_reaches_the_endpoint(client):
    r = client.post("/api/clip", json={"media_id": 1, "start_sec": 0,
                                       "end_sec": 1})
    # Not a 413: whatever the film lookup answers, the body passed through.
    assert r.status_code != 413

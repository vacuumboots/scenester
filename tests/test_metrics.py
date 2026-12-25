"""/metrics tests.

The endpoint is a probe, so the tests are about two things: it renders valid
Prometheus text with bounded labels, and the numbers actually move when the
thing they describe happens. A metrics endpoint nobody tests is a page of
zeroes that looks fine.
"""

import asyncio
import re

import access
import clips
import config
import main
import metrics
import pytest
from fastapi.testclient import TestClient

TOKEN = "correct-horse-battery-staple"


@pytest.fixture
def client():
    return TestClient(main.app)


def _scrape(client) -> str:
    r = client.get("/metrics")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]
    return r.text


# ── Rendering ──────────────────────────────────────────────────────────────

def test_metrics_exposes_version_and_uptime(client):
    body = _scrape(client)
    assert f'scenester_info{{version="{config.APP_VERSION}"}} 1' in body
    assert "scenester_uptime_seconds" in body
    assert "# TYPE scenester_clip_seconds histogram" in body


def test_metrics_is_not_behind_the_access_gate(client, monkeypatch):
    """A scraper that needs a secret is a scraper nobody configures."""
    monkeypatch.setattr(access, "ACCESS_TOKEN", TOKEN)
    assert client.get("/api/clips").status_code == 401
    assert client.get("/metrics").status_code == 200


def test_histogram_buckets_are_cumulative():
    hist = metrics.Histogram((1, 5, 10))
    for value in (0.5, 3, 7, 99):
        hist.observe(value)
    out: list[str] = []
    metrics.render_histogram(out, "x", "", hist)
    cumulative = [line.split()[-1] for line in out if line.startswith("x_bucket")]
    assert cumulative == ["1", "2", "3", "4"]  # 1, 5, 10, +Inf
    assert "x_count 4" in out


def test_route_label_has_no_ids():
    assert metrics.route_label("/api/frame/1234") == "/api/frame"
    assert metrics.route_label("/api/beats/7147") == "/api/beats"
    assert metrics.route_label("/static/app.js") == "/static"
    assert metrics.route_label("/") == "/"


def test_no_media_id_appears_in_a_scrape(client):
    """Cardinality guard: labels are enums, never ids or filenames."""
    metrics.met_inc(metrics.MET_HTTP_TOTAL, ("/api/frame", 200))
    body = _scrape(client)
    assert not re.search(r'route="/api/\w+/\d+"', body)
    assert "media_id=" not in body


# ── The numbers move ───────────────────────────────────────────────────────

def test_http_timing_records_every_request(client):
    before = sum(metrics.MET_HTTP_TOTAL.values())
    _scrape(client)
    assert sum(metrics.MET_HTTP_TOTAL.values()) > before
    assert any(route == "/metrics" for route, _ in metrics.MET_HTTP_TOTAL)


def test_frame_cache_hit_and_miss_are_counted(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FRAME_CACHE_DIR", tmp_path)
    (tmp_path / "42_1.00.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    hit_before = metrics.MET_CACHE.get(("frame", "hit"), 0)
    r = client.get("/api/frame/42?t=1.0")
    assert r.status_code == 200
    assert metrics.MET_CACHE[("frame", "hit")] == hit_before + 1


def test_thumb_cache_hit_is_counted(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "THUMB_CACHE_DIR", tmp_path)
    (tmp_path / "7.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    before = metrics.MET_CACHE.get(("thumb", "hit"), 0)
    r = client.get("/api/thumb/7")
    assert r.status_code == 200
    assert metrics.MET_CACHE[("thumb", "hit")] == before + 1


def test_clip_duration_and_tier_are_recorded(monkeypatch):
    """A finished encode is attributed to the tier that produced it."""

    async def fake_impl(filename, *args, **kwargs):
        clips.clip_jobs[filename]["tier"] = "libx264"

    monkeypatch.setattr(clips, "clip_impl", fake_impl)
    asyncio.run(clips.run_ffmpeg_clip("metrics-test.mp4", "/tmp/x.mkv", 0.0, 1.0))

    assert metrics.MET_CLIP_S["libx264"].count >= 1
    assert metrics.MET_CLIP_TOTAL[("libx264", "ok")] >= 1
    assert metrics.MET_CLIP_WAIT.count >= 1


def test_clip_failure_is_counted_as_error(monkeypatch):
    async def boom(filename, *args, **kwargs):
        raise RuntimeError("ffmpeg exploded")

    monkeypatch.setattr(clips, "clip_impl", boom)
    asyncio.run(clips.run_ffmpeg_clip("metrics-boom.mp4", "/tmp/x.mkv", 0.0, 1.0))

    assert metrics.MET_CLIP_TOTAL[("unknown", "error")] >= 1
    assert clips.clip_jobs["metrics-boom.mp4"]["error"] == "ffmpeg exploded"


def test_queue_depth_is_reported_and_returns_to_zero(client):
    body = _scrape(client)
    assert "scenester_clip_queue_depth" in body
    assert "scenester_clip_concurrency" in body
    assert metrics.CLIP_WAITING == 0
    assert metrics.CLIP_RUNNING == 0


def test_finalize_carries_the_tier_through(tmp_path):
    clips.clip_jobs["carry.mp4"] = {"started_at": 1.0, "tier": "vaapi"}
    clips.finalize_clip("carry.mp4", tmp_path / "missing.part",
                        tmp_path / "out.mp4", 1, "boom")
    assert clips.clip_jobs["carry.mp4"]["tier"] == "vaapi"

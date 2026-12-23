"""The two coverage gaps the roadmap named, plus the naming rules that guard the
clip cache.

1. `_env` precedence is a documented compatibility promise (SCENESTER_* beats the
   pre-rename CLIPARR_*) with no test behind it.
2. Clip-range validation was example-tested at best. It is the one place a bad
   number turns into a broken file, so it gets a sweep: every boundary in one
   table, asserted as a table, plus the endpoint rules that reject or clamp.
3. `_slugify` / `_clip_variant` are the clip cache key. A slug collision serves
   the wrong film's clip; a variant that forgets an option re-serves an old
   render. Both are pure, so both are pinned here.
"""

import asyncio

import main
import naming
import pytest
from fastapi.testclient import TestClient


# ── env precedence ─────────────────────────────────────────────────────────

def test_scenester_name_wins_over_the_legacy_cliparr_name(monkeypatch):
    monkeypatch.setenv("SCENESTER_FOO", "new")
    monkeypatch.setenv("CLIPARR_FOO", "old")
    assert main._env("FOO") == "new"


def test_the_legacy_name_is_still_read_when_the_new_one_is_absent(monkeypatch):
    monkeypatch.delenv("SCENESTER_FOO", raising=False)
    monkeypatch.setenv("CLIPARR_FOO", "old")
    assert main._env("FOO") == "old", "a container from before the rename must work"


def test_neither_name_returns_the_default(monkeypatch):
    monkeypatch.delenv("SCENESTER_FOO", raising=False)
    monkeypatch.delenv("CLIPARR_FOO", raising=False)
    assert main._env("FOO", "fallback") == "fallback"
    assert main._env("FOO") is None


def test_an_empty_new_value_still_wins(monkeypatch):
    """Pinned deliberately: `is not None` is the rule, so "" is a value."""
    monkeypatch.setenv("SCENESTER_FOO", "")
    monkeypatch.setenv("CLIPARR_FOO", "old")
    assert main._env("FOO") == ""


def test_the_suffix_is_used_verbatim(monkeypatch):
    monkeypatch.setenv("SCENESTER_CLIP_QUEUE_MAX", "3")
    assert main._env("CLIP_QUEUE_MAX") == "3"
    assert main._env("clip_queue_max") is None, "names are case-sensitive"


# ── range validation, as a table ───────────────────────────────────────────

@pytest.mark.parametrize("start,end,ok", [
    (0.0, 10.0, True),
    (5.0, 15.5, True),
    (0.0, main.MIN_CLIP_SECONDS, True),          # exactly the floor
    (10.0, 10.0, False),                          # zero length
    (10.0, 9.999, False),                         # inverted
    (-5.0, 5.0, True),                            # negative start is clamped
    (0.0, main.MIN_CLIP_SECONDS - 0.001, False),  # just under the floor
    (0.0, 1e6, True),                             # the endpoint clamps to EOF
])
def test_check_clip_range_table(start, end, ok):
    if ok:
        assert main._check_clip_range(start, end) == pytest.approx(end - start)
    else:
        with pytest.raises(main.HTTPException) as err:
            main._check_clip_range(start, end)
        assert err.value.status_code == 400


def test_a_sweep_of_short_ranges_never_gets_through():
    """A 0.04s range used to be accepted and produced an unplayable clip."""
    for i in range(1, 50):
        with pytest.raises(main.HTTPException):
            main._check_clip_range(0.0, i / 1000.0)


def test_a_sweep_of_valid_ranges_all_get_through():
    for i in range(1, 50):
        start = i * 3.7
        duration = main.MIN_CLIP_SECONDS + i * 0.5
        assert main._check_clip_range(start, start + duration) == \
            pytest.approx(duration)


# ── the endpoint rules ─────────────────────────────────────────────────────

@pytest.fixture
def clip_env(tmp_path, monkeypatch):
    """A film that exists on disk, with no ffmpeg behind it."""
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x" * 1024)

    async def fake_metadata(media_id):
        return {"title": "Film", "year": 2014, "type": "movie",
                "duration": 100_000, "file_path": str(media),
                "subtitle_path": None}

    async def no_encode(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "_metadata", fake_metadata)
    monkeypatch.setattr(main, "_run_ffmpeg_clip", no_encode)
    monkeypatch.setattr(main, "_run_ffmpeg_multi", no_encode)
    monkeypatch.setattr(main, "_SHUTTING_DOWN", False)
    monkeypatch.setattr(main, "CLIP_QUEUE_MAX", 100)
    yield media
    for name in list(main.clip_jobs):
        main.clip_jobs.pop(name, None)
    main._CLIP_QUEUE.clear()
    main._REQUESTED_CLIPS.clear()
    main._clip_tasks.clear()


@pytest.fixture
def client():
    return TestClient(main.app)


def test_a_range_past_the_end_is_refused(client, clip_env):
    r = client.post("/api/clip", json={"media_id": 1, "start_sec": 500.0,
                                       "end_sec": 510.0})
    assert r.status_code == 400
    assert "past the end" in r.json()["detail"]


def test_an_end_past_the_end_is_clamped_not_refused(client, clip_env):
    """The response reports the length that will actually be encoded."""
    r = client.post("/api/clip", json={"media_id": 1, "start_sec": 90.0,
                                       "end_sec": 999.0})
    assert r.status_code == 200, r.text
    assert r.json()["duration"] == pytest.approx(10.0)


def test_neither_range_form_is_a_400(client, clip_env):
    r = client.post("/api/clip", json={"media_id": 1})
    assert r.status_code == 400
    assert "ranges" in r.json()["detail"]


def test_too_many_ranges_is_refused(client, clip_env):
    ranges = [{"start_sec": i, "end_sec": i + 1}
              for i in range(main.MAX_CUT_RANGES + 1)]
    r = client.post("/api/clip", json={"media_id": 1, "ranges": ranges})
    assert r.status_code == 400
    assert "limited to" in r.json()["detail"]


def test_a_gif_cut_is_refused(client, clip_env):
    ranges = [{"start_sec": 0, "end_sec": 2}, {"start_sec": 5, "end_sec": 7}]
    r = client.post("/api/clip", json={"media_id": 1, "ranges": ranges,
                                       "format": "gif"})
    assert r.status_code == 400
    assert "single-range" in r.json()["detail"]


def test_a_cut_over_the_length_ceiling_is_refused(client, clip_env, monkeypatch):
    """Six 60s ranges pass the per-range check and fail the total."""
    async def long_metadata(media_id):
        return {"title": "Long", "duration": 900_000,
                "file_path": str(clip_env)}

    monkeypatch.setattr(main, "_metadata", long_metadata)
    ranges = [{"start_sec": i * 60.0, "end_sec": i * 60.0 + 60.0}
              for i in range(6)]
    r = client.post("/api/clip", json={"media_id": 1, "ranges": ranges})
    assert r.status_code == 400
    assert "the limit is" in r.json()["detail"]


def test_a_media_file_missing_from_disk_is_a_404(client, clip_env, monkeypatch):
    async def gone(media_id):
        return {"title": "Gone", "duration": 100_000,
                "file_path": "/media/does-not-exist.mkv"}

    monkeypatch.setattr(main, "_metadata", gone)
    r = client.post("/api/clip", json={"media_id": 1, "start_sec": 0,
                                       "end_sec": 5})
    assert r.status_code == 404
    assert "not found on disk" in r.json()["detail"]


# ── naming, which is the clip cache key ───────────────────────────────────

def test_slugs_of_different_scripts_never_collide():
    assert naming.slugify("東京物語") != naming.slugify("砂の女")
    assert naming.slugify("東京物語") == "東京物語"


def test_slugify_strips_punctuation_and_keeps_words():
    assert naming.slugify("Little Forest: Summer/Autumn") == \
        "Little_Forest_SummerAutumn"
    assert naming.slugify("  spaced   out  ") == "spaced_out"


def test_an_unspeakable_title_falls_back_to_unknown():
    assert naming.slugify("!!!") == "unknown"
    assert naming.slugify("") == "unknown"


def test_the_plain_clip_keeps_the_historical_name():
    assert naming.clip_variant(False, False, 3, "white", "bottom") == ""


def test_each_pixel_option_changes_the_name():
    base = naming.clip_variant(False, False, 3, "white", "bottom")
    assert naming.clip_variant(True, False, 3, "white", "bottom") == "-cap3"
    assert naming.clip_variant(False, True, 3, "white", "bottom") == "-v"
    assert naming.clip_variant(True, True, 2, "white", "bottom") == "-v-cap2"


def test_caption_style_defaults_are_omitted_but_differences_are_not():
    assert naming.clip_variant(True, False, 3, "white", "bottom",
                              caption_size="medium",
                              caption_style="outline") == "-cap3"
    varied = naming.clip_variant(True, False, 3, "yellow", "top",
                                caption_size="large", caption_style="box")
    assert varied == "-cap3-top-yellow-szlarge-box"


def test_the_first_audio_track_is_left_out_of_the_name():
    assert naming.clip_variant(False, False, 3, "white", "bottom",
                              audio_track=0) == ""
    assert naming.clip_variant(False, False, 3, "white", "bottom",
                              audio_track=1) == "-a1"
    assert naming.clip_variant(False, False, 3, "white", "bottom",
                              audio_track=None) == ""

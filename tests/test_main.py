"""Characterization tests for Scenester's pure backend helpers in ``main.py``.

These functions are synchronous and side-effect-free (``parse_srt`` only reads
a path passed to it). The tests lock in *current* behavior so future refactors
don't silently change clip naming, subtitle parsing, or the video MIME map.
"""

import captions
import clips
import config
import main
import naming
import quotes
import routes_media

# ── _video_mime ────────────────────────────────────────────────────────────


def test_video_mime_known_extensions():
    assert routes_media.video_mime("/media/movies/Film.mkv") == "video/x-matroska"
    assert routes_media.video_mime("/media/Film.m4v") == "video/mp4"
    assert routes_media.video_mime("/media/Film.ts") == "video/mp2t"


def test_video_mime_unknown_falls_back_to_mp4():
    assert routes_media.video_mime("/media/Film.xyz") == "video/mp4"


def test_video_mime_case_insensitive():
    assert routes_media.video_mime("/media/Film.MKV") == "video/x-matroska"


# ── _slugify ───────────────────────────────────────────────────────────────


def test_slugify_basic():
    assert naming.slugify("The Matrix") == "The_Matrix"


def test_slugify_collapses_separators():
    assert naming.slugify("  Star   Wars---Ep. IV  ") == "Star_Wars_Ep_IV"


def test_slugify_strips_punctuation():
    assert naming.slugify("Star Wars: Episode IV") == "Star_Wars_Episode_IV"


def test_slugify_empty_or_symbols_returns_unknown():
    assert naming.slugify("") == "unknown"
    assert naming.slugify("!!!@@@") == "unknown"


# ── _clip_basename ─────────────────────────────────────────────────────────


def test_clip_basename_movie():
    meta = {"title": "Inception"}
    assert naming.clip_basename(meta, 5307.2, 5337.4) == "Inception_5307.2-5337.4"


def test_clip_basename_episode_with_show():
    meta = {
        "type": "episode",
        "title": "Pilot",
        "show_title": "Breaking Bad",
        "season": 1,
        "episode": 2,
    }
    assert (
        naming.clip_basename(meta, 120.0, 150.0)
        == "Breaking_Bad_Pilot_S01E02_120.0-150.0"
    )


def test_clip_basename_episode_without_show_title():
    # Current behavior: an episode with no show_title gets the "unknown" slug
    # (because _slugify("") returns "unknown"). Characterized, not idealized.
    meta = {"type": "episode", "title": "Pilot", "season": 3, "episode": 7}
    assert naming.clip_basename(meta, 1.5, 2.5) == "unknown_Pilot_S03E07_1.5-2.5"


def test_clip_basename_no_collision_on_subsecond_difference():
    # Same integer-second range, different sub-second → distinct filenames
    # (the Task 1.2 fix).
    a = naming.clip_basename({"title": "Inception"}, 30.2, 40.4)
    b = naming.clip_basename({"title": "Inception"}, 30.8, 40.4)
    assert a != b
    assert a == "Inception_30.2-40.4"
    assert b == "Inception_30.8-40.4"


def test_clip_basename_slugifies_title():
    meta = {"title": "The Matrix: Reloaded"}
    assert naming.clip_basename(meta, 10.0, 20.0) == "The_Matrix_Reloaded_10.0-20.0"


# ── _clip_variant: the filename is the clip cache key ──────────────────────


def test_clip_variant_plain_clip_keeps_legacy_name():
    assert naming.clip_variant(False, False, 3, "white", "bottom") == ""


def test_clip_variant_captions_get_a_distinct_filename():
    meta = {"title": "Possible Love"}
    plain = naming.clip_basename(meta, 8807.9, 8886.3)
    variant = naming.clip_variant(True, False, 3, "white", "bottom")
    assert variant == "-cap3"
    assert naming.clip_basename(meta, 8807.9, 8886.3, variant) == "Possible_Love_8807.9-8886.3-cap3"
    # A captioned export must never reuse the captionless file already on disk
    assert plain != naming.clip_basename(meta, 8807.9, 8886.3, variant)


def test_clip_variant_encodes_style_and_crop():
    assert naming.clip_variant(True, False, 1, "yellow", "middle") == "-cap1-middle-yellow"
    assert naming.clip_variant(False, True, 3, "white", "bottom") == "-v"
    assert naming.clip_variant(True, True, 3, "white", "bottom") == "-v-cap3"


def test_clip_variant_names_the_audio_track_only_when_it_is_not_the_first():
    """The filename is the clip cache key, and a dual-language film produces a
    different clip per track, so the track has to be in the name. Track 0 is
    omitted so every filename written before this existed stays valid."""
    assert naming.clip_variant(False, False, 3, "white", "bottom", 0) == ""
    assert naming.clip_variant(False, False, 3, "white", "bottom", 1) == "-a1"
    assert naming.clip_variant(True, True, 3, "white", "bottom", 2) == "-v-cap3-a2"
    # A source with no audio at all keeps the plain name.
    assert naming.clip_variant(False, False, 3, "white", "bottom", None) == ""


# ── _build_clip_cmd ────────────────────────────────────────────────────────


def test_build_clip_cmd_drops_source_chapters():
    """Chapters carry absolute source timestamps — copied into a clip they
    stretch the output to the chapter's end time (a 78s clip of a 2h40m film
    read as 19:42 in players)."""
    cmd = clips.build_clip_cmd(
        "/media/Film.mp4", 8807.9, 78.4, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
    )
    assert "-map_chapters" in cmd
    assert cmd[cmd.index("-map_chapters") + 1] == "-1"


def test_build_clip_cmd_maps_the_requested_audio_track():
    """`-map 0:a:0` exported the wrong language on files that carry a dub at
    index 0 with the original at index 1."""
    cmd = clips.build_clip_cmd(
        "/media/Film.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
        audio_track=1,
    )
    assert "0:a:1" in cmd
    assert "0:a:0" not in cmd
    assert cmd[cmd.index("0:a:1") - 1] == "-map"
    # Audio is always re-encoded: the source is often AC-3 or DTS.
    assert cmd[cmd.index("-c:a") + 1] == "aac"


def test_build_clip_cmd_leaves_silent_sources_without_an_audio_map():
    """Mapping 0:a:0 on a film with no audio stream makes ffmpeg exit with
    "Stream map '0:a:0' matches no streams", so no clip ever rendered."""
    cmd = clips.build_clip_cmd(
        "/media/Silent.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
        audio_track=None,
    )
    assert "-an" in cmd
    assert not any(str(a).startswith("0:a:") for a in cmd)


def test_build_clip_cmd_keeps_seek_semantics():
    cmd = clips.build_clip_cmd(
        "/media/Film.mp4", 8807.9, 78.4, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
    )
    assert cmd[cmd.index("-ss") + 1] == "8807.9"
    assert cmd[cmd.index("-t") + 1] == "78.4"
    assert cmd[-1] == "/clips/out.mp4"


def test_build_clip_cmd_forces_8bit_output_on_the_x264_tier():
    """libx264 inherits the source bit depth: a 10-bit film used to produce a
    High 10 / yuv420p10le MP4 that QuickTime, Safari and X refuse to play."""
    cmd = clips.build_clip_cmd(
        "/media/Film.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
    )
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"


def test_build_clip_cmd_caps_the_crf_encode_at_the_source_bitrate():
    """CRF 19 alone can spend 3x a grainy source; the ceiling is the source's
    own video bitrate x ENCODE_MAXRATE_FACTOR (see the Quality note in
    clips.py). No bitrate -> no ceiling, the encode stays pure CRF."""
    capped = clips.build_clip_cmd(
        "/media/Film.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False, maxrate_kbps=3870,
    )
    assert capped[capped.index("-maxrate") + 1] == "3870k"
    assert capped[capped.index("-bufsize") + 1] == "7740k"       # 2x maxrate
    assert capped[capped.index("-crf") + 1] == clips.ENCODE_CRF == "19"
    assert capped[capped.index("-preset") + 1] == clips.ENCODE_PRESET == "veryfast"

    uncapped = clips.build_clip_cmd(
        "/media/Film.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
    )
    assert "-maxrate" not in uncapped and "-crf" in uncapped


def test_probe_video_bitrate_reads_the_stream_then_the_container():
    """ffprobe reports no stream bit_rate for some mkv files; the container
    bit_rate (audio included) is the fallback, and 0 means 'unknown, no cap'."""
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        class R:
            stdout = "2148796\n" if "stream=bit_rate" in cmd else "0\n"
        return R()

    real = clips.subprocess.run
    clips.subprocess.run = fake_run
    try:
        assert clips.probe_video_bitrate_sync("/media/x.mkv") == 2148
        assert len(calls) == 1

        clips.subprocess.run = lambda cmd, **kw: type("R", (), {"stdout": "\n"})()
        assert clips.probe_video_bitrate_sync("/media/y.mkv") == 0
    finally:
        clips.subprocess.run = real


def test_build_clip_cmd_faststarts_the_moov():
    cmd = clips.build_clip_cmd(
        "/media/Film.mkv", 10.0, 20.0, "/clips/out.mp4",
        "scale=1920:-2", [], use_vaapi=False, hw_decode=False,
    )
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"


# ── ffmpeg error reporting ─────────────────────────────────────────────────


def test_ffmpeg_error_surfaces_the_last_real_line(capsys):
    tail = "frame=12\nprogress=continue\n[mov,mp4 @ 0x1] moov atom not found"
    msg = clips.ffmpeg_error(1, tail)
    assert msg == "ffmpeg exited with code 1: [mov,mp4 @ 0x1] moov atom not found"
    # the full tail is logged for diagnosis
    assert "moov atom not found" in capsys.readouterr().out


def test_ffmpeg_error_plain_exit_code_when_no_stderr():
    assert clips.ffmpeg_error(1, "") == "ffmpeg exited with code 1"


def test_progress_lines_are_not_treated_as_errors():
    for line in ("frame=1", "fps=0.00", "out_time_us=1000", "speed=1.2x", "progress=end"):
        assert clips.PROGRESS_LINE.match(line)
    assert not clips.PROGRESS_LINE.match("[libx264 @ 0x1] width or height too large")


# ── _check_clip_range ──────────────────────────────────────────────────────


def test_check_clip_range_accepts_a_real_clip():
    assert clips.check_clip_range(10.0, 15.5) == 5.5


def test_check_clip_range_rejects_the_one_edge_seed_range():
    """Marking only Start leaves a 0.04s seed range; that used to encode."""
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        clips.check_clip_range(100.0, 100.04)
    assert err.value.status_code == 400
    assert "at least" in err.value.detail


def test_check_clip_range_rejects_backwards_ranges():
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as err:
        clips.check_clip_range(100.0, 100.0)
    assert err.value.detail == "End must be after start"


# ── _srt_timestamp / _fmt_srt_timestamp ────────────────────────────────────


def test_srt_timestamp_converts_to_seconds():
    assert captions._srt_timestamp("1", "2", "3", "456") == 3723.456


def test_fmt_srt_timestamp_formats():
    assert captions._fmt_srt_timestamp(3723.456) == "01:02:03,456"
    assert captions._fmt_srt_timestamp(0.0) == "00:00:00,000"


# ── parse_srt ──────────────────────────────────────────────────────────────


def test_parse_srt_comma_milliseconds(tmp_path):
    p = tmp_path / "comma.srt"
    p.write_text(
        "1\n00:00:01,000 --> 00:00:02,500\nHello world\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n<i>Second</i> line\n\n",
        encoding="utf-8",
    )
    entries = captions.parse_srt(str(p))
    assert entries == [
        {"start": 1.0, "end": 2.5, "text": "Hello world"},
        {"start": 3.0, "end": 4.0, "text": "Second line"},  # HTML stripped
    ]


def test_parse_srt_period_milliseconds(tmp_path):
    p = tmp_path / "period.srt"
    p.write_text("1\n00:00:01.000 --> 00:00:02.500\nHello\n\n", encoding="utf-8")
    assert captions.parse_srt(str(p)) == [
        {"start": 1.0, "end": 2.5, "text": "Hello"}
    ]


def test_parse_srt_multiline_text_collapsed(tmp_path):
    p = tmp_path / "multi.srt"
    p.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nLine one\nLine two\n\n", encoding="utf-8"
    )
    entries = captions.parse_srt(str(p))
    assert entries[0]["text"] == "Line one Line two"


def test_parse_srt_latin1_fallback(tmp_path):
    p = tmp_path / "latin1.srt"
    p.write_bytes("1\n00:00:01,000 --> 00:00:02,000\ncaf\xe9\n\n".encode("latin-1"))
    entries = captions.parse_srt(str(p))
    assert entries == [{"start": 1.0, "end": 2.0, "text": "café"}]


def test_parse_srt_missing_file_returns_empty():
    assert captions.parse_srt("/nonexistent/definitely-not-here.srt") == []


def test_parse_srt_matches_python_parser(tmp_path):
    p = tmp_path / "parity.srt"
    p.write_text(
        "1\n00:00:01,000 --> 00:00:02,500\nHello world\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n<i>Second</i> line\n\n",
        encoding="utf-8",
    )
    assert captions.parse_srt(str(p)) == captions.parse_srt_python(str(p))


# ── chunk_srt_for_social ───────────────────────────────────────────────────


def test_chunk_word_grouping_and_uppercase():
    out = captions.chunk_srt_for_social(
        [{"start": 0.0, "end": 2.0, "text": "one two three four"}],
        words_per_chunk=2,
    )
    # 4 words / 2-per-chunk → 2 chunks, uppercased, evenly split over 2s.
    assert out == (
        "1\n00:00:00,000 --> 00:00:01,000\nONE TWO\n\n"
        "2\n00:00:01,000 --> 00:00:02,000\nTHREE FOUR\n"
    )


def test_short_entry_merges_chunks_instead_of_flashing_them():
    # Three single-word chunks over 1s would each be 0.333s — under the
    # readable floor. The entry re-balances into two chunks that fit its own
    # airtime (2 words + 1 word) instead of flashing three, and it never
    # borrows time from the next line.
    out = captions.chunk_srt_for_social(
        [{"start": 0.0, "end": 1.0, "text": "a b c"}], words_per_chunk=1
    )
    assert out == (
        "1\n00:00:00,000 --> 00:00:00,666\nA B\n\n"
        "2\n00:00:00,666 --> 00:00:01,000\nC\n"
    )


def _parse_chunk_windows(srt: str) -> list[tuple[float, float]]:
    windows = []
    for block in srt.strip().split("\n\n"):
        lines = block.split("\n")
        start, end = lines[1].split(" --> ")
        def secs(ts):
            h, m, rest = ts.split(":")
            s, ms = rest.split(",")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000
        windows.append((secs(start), secs(end)))
    return windows


def test_chunks_never_overlap():
    """libass stacks simultaneous events: an overlap renders as two lines on
    screen at once, the later one ABOVE the earlier. Every chunk must end
    before the next begins, whatever the source SRT does."""
    cases = [
        # short entry crammed with words: two chunks in half a second
        [{"start": 0.0, "end": 0.5, "text": "one two three four five six"}],
        # a quick line followed immediately by another (the reported bug)
        [
            {"start": 0.0, "end": 0.5, "text": "one two three four five six"},
            {"start": 0.55, "end": 1.2, "text": "quick follow line here"},
        ],
        # genuinely overlapping source entries (two-speaker dialogue)
        [
            {"start": 0.0, "end": 2.0, "text": "first speaker talks a while"},
            {"start": 0.6, "end": 1.4, "text": "second speaker overlaps"},
            {"start": 2.05, "end": 3.0, "text": "third line after"},
        ],
        # single word per chunk, fast bursts
        [
            {"start": 0.0, "end": 1.0, "text": "a b c d e f g"},
            {"start": 1.01, "end": 1.5, "text": "h i j"},
        ],
    ]
    for entries in cases:
        windows = _parse_chunk_windows(captions.chunk_srt_for_social(entries, words_per_chunk=2))
        assert windows, entries
        for (_, prev_end), (next_start, _) in zip(windows, windows[1:], strict=False):
            # Touching is fine (no shared moment); overlapping is the bug.
            assert next_start >= prev_end, (entries, windows)


def test_chunk_sorts_by_start_time():
    # Entries given out of order come back sorted by start time.
    out = captions.chunk_srt_for_social(
        [
            {"start": 2.0, "end": 3.0, "text": "later words"},
            {"start": 0.0, "end": 1.0, "text": "first words"},
        ]
    )
    assert out == (
        "1\n00:00:00,000 --> 00:00:01,000\nFIRST WORDS\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\nLATER WORDS\n"
    )


def test_chunk_skips_empty_entries():
    assert captions.chunk_srt_for_social([{"start": 0.0, "end": 1.0, "text": "   "}]) == ""


# ── robustness (Phase 5): clip_jobs pruning + exception cage ───────────────


def test_prune_clip_jobs_removes_only_done_stale_entries():
    import time

    clips.clip_jobs.clear()
    now = time.time()
    clips.clip_jobs["old_done"] = {"progress": 1.0, "done": True, "started_at": now - 7200}
    clips.clip_jobs["recent_done"] = {"progress": 1.0, "done": True, "started_at": now}
    clips.clip_jobs["in_flight"] = {"progress": 0.5, "done": False, "started_at": now - 7200}
    clips.prune_clip_jobs()
    assert "old_done" not in clips.clip_jobs
    assert "recent_done" in clips.clip_jobs
    assert "in_flight" in clips.clip_jobs


def test_run_ffmpeg_clip_cages_unexpected_exception(monkeypatch):
    import asyncio

    async def boom(*args, **kwargs):
        raise RuntimeError("ffmpeg binary missing")

    monkeypatch.setattr(clips, "clip_impl", boom)
    clips.clip_jobs.clear()
    asyncio.run(clips.run_ffmpeg_clip("test_cage.mp4", "/nonexistent/input.mkv", 0.0, 1.0))
    job = clips.clip_jobs["test_cage.mp4"]
    assert job["done"] is True
    assert job["error"] == "ffmpeg binary missing"
    assert job["progress"] == 0.0


# ── quote search: _search_quote_index ───────────────────────────────────────


def _sample_quote_index():
    return [
        {"media_id": 1, "title": "Inception", "year": 2010,
         "lines": [
             (10.0, 12.0, "You mustn't be afraid to dream a little bigger."),
             (20.0, 22.0, "What is the most resilient parasite?"),
         ]},
        {"media_id": 2, "title": "The Matrix", "year": 1999,
         "lines": [
             (5.0, 8.0, "Wake up, Neo."),
             (9.0, 12.0, "There is no spoon."),
         ]},
    ]


def test_quote_search_finds_word():
    matches = quotes.search_quote_index(_sample_quote_index(), "resilient")
    assert len(matches) == 1
    assert matches[0]["media_id"] == 1
    assert matches[0]["title"] == "Inception"
    assert matches[0]["year"] == 2010
    assert matches[0]["start"] == 20.0
    assert matches[0]["end"] == 22.0
    assert matches[0]["text"] == "What is the most resilient parasite?"


def test_quote_search_case_insensitive():
    matches = quotes.search_quote_index(_sample_quote_index(), "WAKE UP")
    assert len(matches) == 1
    assert matches[0]["media_id"] == 2


def test_quote_search_spans_movies():
    matches = quotes.search_quote_index(_sample_quote_index(), "is")
    assert len(matches) == 2
    assert {m["media_id"] for m in matches} == {1, 2}


def test_quote_search_word_boundaries():
    idx = [{"media_id": 1, "title": "T", "year": 0, "lines": [
        (0.0, 1.0, "Any indications of abuse?"),
        (1.0, 2.0, "The cat sat."),
        (2.0, 3.0, "Scared of the dark."),
    ]}]
    # "cat" as a word matches "The cat sat." — and never "indications"
    cat = quotes.search_quote_index(idx, "cat")
    assert len(cat) == 1
    assert cat[0]["text"] == "The cat sat."
    # "red" must not match inside "Scared"
    assert quotes.search_quote_index(idx, "red") == []


def test_quote_search_phrase_keeps_adjacency():
    idx = [{"media_id": 1, "title": "T", "year": 0, "lines": [
        (0.0, 2.0, "Let's do it again."),
        (2.0, 4.0, "Do you think it will happen again?"),
    ]}]
    hits = quotes.search_quote_index(idx, "do it again")
    assert len(hits) == 1
    assert hits[0]["text"] == "Let's do it again."


def test_quote_search_limits_per_movie():
    idx = [
        {"media_id": 1, "title": "A", "year": 0,
         "lines": [(float(i), float(i + 1), "the word") for i in range(5)]},
        {"media_id": 2, "title": "B", "year": 0,
         "lines": [(float(i), float(i + 1), "the word") for i in range(5)]},
    ]
    matches = quotes.search_quote_index(idx, "word", cap=50, per_movie=3)
    assert len(matches) == 6          # 3 from each movie, not 10
    assert [m["media_id"] for m in matches] == [1, 1, 1, 2, 2, 2]


def test_quote_search_empty_query_returns_nothing():
    assert quotes.search_quote_index(_sample_quote_index(), "") == []
    assert quotes.search_quote_index(_sample_quote_index(), "   ") == []


def test_quote_search_no_match():
    assert quotes.search_quote_index(_sample_quote_index(), "zzzz") == []


def test_quote_search_caps_at_limit():
    index = [
        {"media_id": i, "title": "T", "year": 0,
         "lines": [(0.0, 1.0, "the quick brown fox")]}
        for i in range(10)
    ]
    matches = quotes.search_quote_index(index, "the", cap=3)
    assert len(matches) == 3


def test_quote_search_returns_all_when_under_cap():
    index = [
        {"media_id": i, "title": "T", "year": 0,
         "lines": [(0.0, 1.0, "the word")]}
        for i in range(10)
    ]
    matches = quotes.search_quote_index(index, "word")
    assert len(matches) == 10


def test_quote_search_escapes_regex_specials():
    idx = [{"media_id": 1, "title": "T", "year": 0, "lines": [
        (0.0, 1.0, "a+b is the answer"),
        (1.0, 2.0, "8 1/2 is a film"),
    ]}]
    assert len(quotes.search_quote_index(idx, "a+b")) == 1
    assert len(quotes.search_quote_index(idx, "8 1/2")) == 1


# ── graceful shutdown (P2) ────────────────────────────────────────────────
# The roadmap item said "drain in-flight encodes, remove .part leftovers, exit
# clean". Draining and the boot-time sweep already existed; what was missing is
# that cancelling the asyncio task left ffmpeg RUNNING (it only unwinds Python),
# and that a client polling a job which died with the process got 0% forever.


def _restore_shutdown_state():
    clips.SHUTTING_DOWN = False
    clips.ACTIVE_ENCODES.clear()
    clips.REQUESTED_CLIPS.clear()
    clips.clip_jobs.clear()


def test_shutdown_sweeps_working_files_and_marks_jobs_interrupted(tmp_path, monkeypatch):
    import asyncio

    _restore_shutdown_state()
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path)
    for name in ("Film.mp4.part", ".seg0_Film.mp4", ".concat_Film.mp4.txt"):
        (tmp_path / name).write_bytes(b"x")
    clips.clip_jobs["Film.mp4"] = {"progress": 0.4, "done": False, "started_at": 0.0}

    asyncio.run(main.shutdown_work([]))

    assert not list(tmp_path.glob("*.part"))
    assert not list(tmp_path.glob(".seg*"))
    assert not list(tmp_path.glob(".concat*"))
    job = clips.clip_jobs["Film.mp4"]
    assert job["done"] is True
    assert "interrupted" in job["error"]
    assert clips.SHUTTING_DOWN is True
    _restore_shutdown_state()


def test_shutdown_kills_a_running_ffmpeg(monkeypatch):
    """Cancelling the task unwinds Python; the child must actually die."""
    import asyncio

    _restore_shutdown_state()

    async def scenario():
        proc = await asyncio.create_subprocess_exec(
            "sleep", "30",
            stderr=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
        )
        clips.ACTIVE_ENCODES[proc] = "test.mp4"
        await main.shutdown_work([])
        return proc

    proc = asyncio.run(scenario())
    assert proc.returncode is not None, "ffmpeg-equivalent process outlived shutdown"
    _restore_shutdown_state()


def test_clip_request_is_refused_during_shutdown(monkeypatch):
    from fastapi.testclient import TestClient

    _restore_shutdown_state()
    monkeypatch.setattr(clips, "SHUTTING_DOWN", True)
    client = TestClient(main.app)
    resp = client.post("/api/clip", json={"media_id": 1, "start_sec": 0, "end_sec": 5})
    assert resp.status_code == 503
    assert "restarting" in resp.json()["detail"]
    _restore_shutdown_state()


def test_status_answers_for_a_job_this_process_never_accepted(tmp_path, monkeypatch):
    """A poll for a job that died with a deploy must end, not run at 0% forever."""
    from fastapi.testclient import TestClient

    _restore_shutdown_state()
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path)
    client = TestClient(main.app)

    body = client.get("/api/clip/status/Some_Film_2020_1_10.0-20.0.mp4").json()
    assert body["done"] is True
    assert "interrupted" in body["error"]

    # But a filename this process DID accept is still "starting", not an error:
    # the task may not have run yet when the first poll lands.
    clips.REQUESTED_CLIPS["Starting.mp4"] = 0.0
    body = client.get("/api/clip/status/Starting.mp4").json()
    assert body["done"] is False
    assert body["error"] is None
    _restore_shutdown_state()

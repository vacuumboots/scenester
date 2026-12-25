"""Pure-function tests for the beat index.

`beats.py` is the only part of this app that turns numbers into a judgement, and
it had the worst coverage in the repo (66%) because the scan itself needs ffmpeg.
Everything decisive in it is a pure function: the three command builders, the
stderr parser, the descriptor, the shot builder and the grouping. Those are what
these tests cover, so a refactor of the scan cannot quietly change what a beat
means.
"""

import json

import beats

# ── Commands ───────────────────────────────────────────────────────────────

def test_cuts_cmd_asks_for_cuts_and_fades_in_one_decode():
    cmd = beats.cuts_cmd("/media/Film.mkv")
    chain = cmd[cmd.index("-vf") + 1]
    assert "blackdetect=" in chain, "fades must ride the same pass"
    assert "select='gt(scene," in chain
    assert "metadata=print" in chain
    assert "-an" in cmd
    assert cmd[-3:] == ["-f", "null", "-"], "one decode, nothing written"


def test_sample_cmd_produces_raw_rgb_on_stdout():
    cmd = beats.sample_cmd("/media/Film.mkv")
    vf = cmd[cmd.index("-vf") + 1]
    assert f"fps={beats.SAMPLE_FPS:g}" in vf
    assert f"scale={beats.SAMPLE_W}:{beats.SAMPLE_H}" in vf
    assert vf.endswith("format=rgb24")
    assert cmd[cmd.index("-pix_fmt") + 1] == "rgb24"
    assert "rawvideo" in cmd


def test_audio_cmd_tolerates_a_missing_audio_stream():
    cmd = beats.audio_cmd("/media/Silent.mkv")
    # `0:a:0?` is why a silent film yields no pauses instead of a failed scan.
    assert cmd[cmd.index("-map") + 1] == "0:a:0?"


# ── stderr parsing ─────────────────────────────────────────────────────────

def test_parse_stderr_pulls_all_three_signals():
    log = """
[Parsed_metadata_1 @ 0x1] frame:0    pts:0       pts_time:12.5
[Parsed_metadata_1 @ 0x1] frame:1    pts:750   pts_time:30.0
[silencedetect @ 0x2] silence_start: 41.2
[silencedetect @ 0x2] silence_end: 44.9 | silence_duration: 3.7
[blackdetect @ 0x3] black_start:60.1 black_end:61.4 black_duration:1.3
"""
    cuts, pauses, fades = beats.parse_stderr(log)
    assert cuts == [12.5, 30.0]
    assert pauses == [(41.2, 44.9)]
    assert fades == [(60.1, 61.4)]


def test_an_unterminated_interval_runs_to_the_end():
    cut_log = "[blackdetect @ 0x3] black_start:120.0"
    _, _, fades = beats.parse_stderr(cut_log)
    assert fades == [(120.0, 1e9)], "a fade with no end must not be dropped"


def test_parse_stderr_on_an_empty_log_is_three_empty_lists():
    assert beats.parse_stderr("") == ([], [], [])


def test_pairs_never_reports_a_negative_interval():
    assert beats._pairs([5.0, 9.0], [8.0]) == [(5.0, 8.0), (9.0, 1e9)]


# ── descriptors ────────────────────────────────────────────────────────────

def test_a_uniform_frame_describes_as_one_flat_grid():
    frame = bytes([255, 0, 0] * (beats.SAMPLE_W * beats.SAMPLE_H))
    grid = beats.frame_grid(frame)
    assert len(grid) == beats.GRID * beats.GRID * 3
    assert set(grid[0::3]) == {255}, "red channel"
    assert set(grid[1::3]) == {0}
    assert set(grid[2::3]) == {0}


def test_a_split_frame_produces_two_different_halves():
    red = bytes([255, 0, 0]) * (beats.SAMPLE_W * beats.SAMPLE_H // 2)
    blue = bytes([0, 0, 255]) * (beats.SAMPLE_W * beats.SAMPLE_H // 2)
    grid = beats.frame_grid(red + blue)
    top_left = grid[0:3]
    bottom_left = grid[-3:]
    assert top_left == bytes([255, 0, 0])
    assert bottom_left == bytes([0, 0, 255])


def test_a_stream_split_mid_frame_still_yields_whole_frames():
    """The pipe hands back arbitrary chunk boundaries; frames must not drift."""
    frame = bytes([7, 8, 9] * (beats.SAMPLE_W * beats.SAMPLE_H))

    class Choppy:
        def __init__(self, payload, cuts):
            self.payload = payload
            self.cuts = cuts
            self.at = 0

        def read(self, n):
            if not self.payload:
                return b""
            take = min(self.cuts[self.at % len(self.cuts)], len(self.payload))
            chunk = self.payload[:take]
            self.payload = self.payload[take:]
            self.at += 1
            return chunk

    stream = Choppy(frame * 3 + b"\x00" * 11, [5, 17, 1000])
    grids = beats.grids_from_stream(stream)
    assert len(grids) == 3, "a trailing partial frame must not become a grid"
    assert grids[0] == grids[1] == grids[2]
    assert len(grids[0]) == beats.GRID * beats.GRID * 3


def test_sample_index_rounds_up_so_a_cut_does_not_describe_the_previous_shot():
    assert beats.sample_index(0.0, 100) == 0
    assert beats.sample_index(1.0 / beats.SAMPLE_FPS, 100) == 1
    assert beats.sample_index(1e9, 100) == 99, "clamped to the last frame"
    assert beats.sample_index(-5.0, 100) == 0
    assert beats.sample_index(5.0, 0) == 0, "no frames, no crash"


# ── shots ──────────────────────────────────────────────────────────────────

def test_shots_come_from_the_cuts_inside_the_film():
    grids = [bytes([i] * 192) for i in range(4)]
    shots = beats.shots_from([0.0, 10.0, 20.0, 999.0], 60.0, grids)
    assert [s["s"] for s in shots] == [0.0, 10.0, 20.0]
    assert [s["e"] for s in shots] == [10.0, 20.0, 60.0]
    assert shots[0]["grid"] == list(grids[0])


def test_a_sub_frame_shot_is_dropped():
    shots = beats.shots_from([10.0, 10.02], 60.0, [])
    assert all(s["e"] - s["s"] >= 0.05 for s in shots)
    assert shots[0]["grid"] == []


# ── grouping ───────────────────────────────────────────────────────────────

def _shot(t, grid=None, e=None):
    return {"s": t, "e": e if e is not None else t + 5,
            "grid": grid if grid is not None else [0] * 192}


def test_a_visual_change_closes_a_beat_once_it_is_old_enough():
    shots = [_shot(0), _shot(40, [255] * 192), _shot(80, [0] * 192)]
    out = beats.merge_beats(shots, [], [], threshold=0.15)
    assert out[0]["why"] == "vis"
    assert out[0]["start"] == 0 and out[0]["end"] == 40
    assert out[-1]["why"] == "end"


def test_a_change_before_the_floor_is_ignored():
    """A beat shorter than MIN_BEAT is not worth a button, however it looks."""
    shots = [_shot(0), _shot(5, [255] * 192), _shot(60, [0] * 192)]
    out = beats.merge_beats(shots, [], [], threshold=0.15)
    assert out[0]["start"] == 0
    assert out[0]["end"] >= 60 or out[0]["why"] == "max"


def test_a_pause_closes_a_beat_and_says_so():
    shots = [_shot(0), _shot(45, [2] * 192)]
    out = beats.merge_beats(shots, [(44.0, 47.0)], [], threshold=0.99)
    assert out[0]["why"] == "pause"
    assert out[0]["end"] == 45


def test_max_beat_closes_a_beat_no_signal_ever_closed():
    long_take = [_shot(t, [1] * 192) for t in range(0, 200, 5)]
    out = beats.merge_beats(long_take, [], [], threshold=0.99)
    assert any(b["why"] == "max" for b in out)
    assert all(b["end"] - b["start"] <= beats.MAX_BEAT + 0.001 for b in out)


def test_grouping_an_empty_scan_returns_nothing():
    assert beats.merge_beats([], [], [], threshold=0.15) == []


def test_one_shot_becomes_one_beat():
    out = beats.merge_beats([_shot(0)], [], [], threshold=0.15)
    assert len(out) == 1 and out[0]["why"] == "end"


def test_centroid_distance_scales_to_one():
    assert beats._centroid_distance([], 1, [0]) == 0.0
    assert beats._centroid_distance([0, 0], 1, [0, 0]) == 0.0
    assert beats._centroid_distance([255, 255], 1, [0, 0]) == 1.0
    assert beats._centroid_distance([0, 0], 1, [0, 0, 0]) == 0.0, "shape mismatch"


def test_a_beat_carries_a_cover_timestamp_and_shot_count():
    shots = [_shot(0, e=10), _shot(10, e=20), _shot(20, e=30)]
    out = beats.merge_beats(shots, [], [], threshold=0.15)
    assert out[0]["shots"] == 3
    assert out[0]["thumb"] == 10.0
    assert out[0]["line"] == ""


# ── lines and rendering ────────────────────────────────────────────────────

def test_attach_lines_takes_the_first_line_inside_the_beat():
    beats_list = [{"start": 0.0, "end": 30.0, "line": ""},
                  {"start": 30.0, "end": 60.0, "line": ""}]
    beats.attach_lines(beats_list, [(5.0, "first"), (31.0, "second"),
                                    (59.0, "third")])
    assert beats_list[0]["line"] == "first"
    assert beats_list[1]["line"] == "second"


def test_attach_lines_truncates_a_very_long_line():
    beats_list = [{"start": 0.0, "end": 30.0, "line": ""}]
    beats.attach_lines(beats_list, [(1.0, "x" * 400)])
    assert len(beats_list[0]["line"]) == 120


def test_a_stricter_preset_gives_fewer_beats():
    index = {
        "shots": [_shot(t, [t % 255] * 192) for t in range(0, 300, 10)],
        "pauses": [],
        "fades": [],
        "duration": 300.0,
        "source": {},
    }
    fewer = beats.render(index, "fewer")      # threshold 0.20, hardest to trip
    more = beats.render(index, "more")        # threshold 0.12, easiest
    assert len(fewer["beats"]) <= len(more["beats"])
    assert fewer["threshold"] > more["threshold"]
    assert fewer["shots"] == len(index["shots"])


def test_an_unknown_preset_falls_back_to_default():
    index = {"shots": [_shot(0)], "pauses": [], "fades": [],
             "duration": 10.0, "source": {}}
    assert beats.render(index, "nonsense") == beats.render(index, "default")


# ── staleness and storage ──────────────────────────────────────────────────

def test_an_index_without_the_current_version_is_stale():
    assert beats.is_stale({}, "/media/Film.mkv") is True
    assert beats.is_stale({"version": beats.INDEX_VERSION - 1}, "/x") is True


def test_a_changed_file_makes_its_index_stale(tmp_path):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x" * 10)
    index = {"version": beats.INDEX_VERSION, "source": beats._fingerprint(str(media))}
    assert beats.is_stale(index, str(media)) is False
    media.write_bytes(b"x" * 20)
    assert beats.is_stale(index, str(media)) is True


def test_a_missing_file_fingerprints_to_zero_instead_of_raising(tmp_path):
    assert beats._fingerprint(str(tmp_path / "nope.mkv")) == {"size": 0, "mtime": 0}


def test_dump_is_atomic_and_load_round_trips(tmp_path):
    dest = tmp_path / "12.json"
    index = {"version": beats.INDEX_VERSION, "shots": [{"s": 0.0}]}
    beats.dump(index, str(dest))
    assert json.loads(dest.read_text()) == index
    assert not list(tmp_path.glob("*.part")), "no working file left behind"
    assert beats.load(str(dest)) == index


def test_a_corrupt_index_reads_as_missing(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert beats.load(str(bad)) is None
    assert beats.load(str(tmp_path / "absent.json")) is None


# ── Beat boundaries at the exact threshold ─────────────────────────────────
# A mutation probe showed `held >= min_beat` could become `>` and nothing
# failed: no test sat exactly on the edge, which is where a boundary lives.

def test_a_signal_at_exactly_min_beat_is_a_boundary():
    shots = [_shot(0, e=30.0), _shot(30.0, [255] * 192)]
    out = beats.merge_beats(shots, [], [], threshold=0.15,
                            min_beat=30.0, max_beat=999)
    assert [b["why"] for b in out] == ["vis", "end"]


def test_a_signal_just_under_min_beat_waits():
    shots = [_shot(0, e=29.9), _shot(29.9, [255] * 192)]
    out = beats.merge_beats(shots, [], [], threshold=0.15,
                            min_beat=30.0, max_beat=999)
    assert [b["why"] for b in out] == ["end"]


def test_a_beat_at_exactly_max_beat_is_closed():
    shots = [_shot(0), _shot(150.0)]
    out = beats.merge_beats(shots, [], [], threshold=0.99)
    assert out[0]["why"] == "max"


# ── VAAPI decode (F2) ──────────────────────────────────────────────────────

def test_hwdec_args_ride_before_input_on_both_video_passes(monkeypatch):
    monkeypatch.delenv("SCENESTER_DISABLE_VAAPI", raising=False)
    monkeypatch.delenv("CLIPARR_DISABLE_VAAPI", raising=False)
    monkeypatch.setattr(beats.os.path, "exists", lambda p: p == beats.VAAPI_DEVICE)
    for build in (beats.cuts_cmd, beats.sample_cmd):
        cmd = build("/media/Film.mkv")
        i = cmd.index("-i")
        assert cmd[i - 4:i] == ["-hwaccel", "vaapi", "-hwaccel_device", beats.VAAPI_DEVICE]
        # Still one -i, and the thread cap lands right before it.
        assert cmd.count("-i") == 1
        limited = beats.with_limits(cmd, threads=2)
        assert limited[limited.index("-threads") + 2:limited.index("-threads") + 4] == ["-i", "/media/Film.mkv"]


def test_no_hwdec_without_a_device_or_when_disabled(monkeypatch):
    monkeypatch.delenv("SCENESTER_DISABLE_VAAPI", raising=False)
    monkeypatch.setattr(beats.os.path, "exists", lambda p: False)
    assert "-hwaccel" not in beats.cuts_cmd("/media/Film.mkv")
    assert "-hwaccel" not in beats.sample_cmd("/media/Film.mkv")

    monkeypatch.setattr(beats.os.path, "exists", lambda p: True)
    monkeypatch.setenv("SCENESTER_DISABLE_VAAPI", "1")
    assert "-hwaccel" not in beats.cuts_cmd("/media/Film.mkv")

    monkeypatch.delenv("SCENESTER_DISABLE_VAAPI")
    monkeypatch.setenv("CLIPARR_DISABLE_VAAPI", "1")     # pre-rename name still honoured
    assert "-hwaccel" not in beats.sample_cmd("/media/Film.mkv")


def test_the_audio_pass_does_not_ask_for_hwaccel(monkeypatch):
    monkeypatch.delenv("SCENESTER_DISABLE_VAAPI", raising=False)
    monkeypatch.setattr(beats.os.path, "exists", lambda p: True)
    assert "-hwaccel" not in beats.audio_cmd("/media/Film.mkv")


# ── Progress lines (one parser for both pumps) ─────────────────────────────

def test_progress_seconds_reads_us_and_ms_and_refuses_the_na_block():
    assert beats.progress_seconds("out_time_us=2500000\n") == 2.5
    assert beats.progress_seconds("out_time_ms=2500000\n") == 2.5
    assert beats.progress_seconds("out_time_us=0\n") == 0.0
    assert beats.progress_seconds("out_time_us=N/A\n") is None
    assert beats.progress_seconds("frame=  90 fps=0.0 q=0.0\n") is None
    assert beats.progress_seconds("out_time_us=100 out_time_ms=100\n") == 0.0001

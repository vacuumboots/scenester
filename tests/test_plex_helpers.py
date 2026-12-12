"""Pure-helper tests for the Plex layer.

`plex.py` was the worst-covered file at 57%. The HTTP calls need a server; the
helpers that decide *which* file, *which* subtitle and *which* audio track are
pure dict-and-path logic and are exactly where the wrong-film and wrong-language
bugs came from. Those are what these cover.
"""

import plex
import pytest


# ── path translation ───────────────────────────────────────────────────────

def _mc(*parts, height=None):
    media = {"Part": [{"file": f} for f in parts]}
    if height is not None:
        media["height"] = height
    return {"Media": [media]}


def test_a_plex_path_is_rewritten_to_the_mount():
    assert plex._translate_path(_mc("/data/media/movies/Film.mkv")) == \
        "/media/movies/Film.mkv"


def test_1080p_wins_over_a_4k_version():
    mc = {"Media": [
        {"height": 2160, "Part": [{"file": "/data/media/movies/Film.mkv"}]},
        {"height": 1080, "Part": [{"file": "/data/media/movies/Film.1080.mkv"}]},
    ]}
    assert plex._translate_path(mc).endswith("Film.1080.mkv")


def test_4k_only_content_still_resolves():
    mc = {"Media": [{"height": 2160,
                     "Part": [{"file": "/data/media/movies/Film.mkv"}]}]}
    assert plex._translate_path(mc) == "/media/movies/Film.mkv"


def test_no_media_means_an_empty_path_not_an_exception():
    assert plex._translate_path({}) == ""
    assert plex._translate_path({"Media": [{"Part": [{}]}]}) == ""


# ── subtitles ──────────────────────────────────────────────────────────────

def test_the_subtitle_for_this_file_wins_over_a_neighbour(tmp_path):
    """The wrong-film bug: Film.mkv + Film.srt + Other.en.srt."""
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x")
    (tmp_path / "Film.srt").write_text("this film")
    (tmp_path / "Other_Movie.en.srt").write_text("wrong film")
    assert plex._find_subtitle_path(str(media)).endswith("Film.srt")


def test_english_wins_among_this_file_s_own_subtitles(tmp_path):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x")
    (tmp_path / "Film.fr.srt").write_text("bonjour")
    (tmp_path / "Film.en.srt").write_text("hello")
    assert plex._find_subtitle_path(str(media)).endswith("Film.en.srt")


def test_a_suffixed_subtitle_counts_as_this_file_s(tmp_path):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x")
    (tmp_path / "Film.1080p.en.srt").write_text("hello")
    assert plex._find_subtitle_path(str(media)).endswith("Film.1080p.en.srt")


def test_no_srt_at_all_returns_none(tmp_path):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x")
    assert plex._find_subtitle_path(str(media)) is None


def test_a_missing_media_file_returns_none(tmp_path):
    assert plex._find_subtitle_path(str(tmp_path / "nope.mkv")) is None
    assert plex._find_subtitle_path("") is None


def test_an_unrelated_srt_is_used_only_as_a_last_resort(tmp_path):
    media = tmp_path / "Film.mkv"
    media.write_bytes(b"x")
    (tmp_path / "Different.srt").write_text("only option")
    # Better than nothing when nothing belongs to the film, and the caller sees
    # which file it got.
    assert plex._find_subtitle_path(str(media)).endswith("Different.srt")


# ── audio tracks ───────────────────────────────────────────────────────────

def _streams(*specs):
    out = []
    for codec, channels, extra in specs:
        stream = {"streamType": 2, "codec": codec, "channels": channels}
        stream.update(extra)
        out.append(stream)
    return {"Media": [{"Part": [{"Stream": [
        {"streamType": 1, "codec": "hevc"},
        *out,
        {"streamType": 3, "codec": "subrip"},
    ]}]}]}


def test_only_audio_streams_are_listed_and_ordinals_are_ffmpeg_order():
    mc = _streams(("ac3", 2, {"language": "rus"}),
                  ("dts", 6, {"language": "per"}))
    tracks = plex._audio_tracks(mc)
    assert [t["index"] for t in tracks] == [0, 1]
    assert [t["codec"] for t in tracks] == ["ac3", "dts"]


def test_the_selected_track_beats_stream_order():
    """The dub is often first; Plex's `selected` marker is the intent."""
    mc = _streams(("ac3", 2, {"language": "rus", "default": True}),
                  ("dts", 6, {"language": "per", "selected": True}))
    tracks = plex._audio_tracks(mc)
    assert plex._default_audio_track(tracks) == 1


def test_default_is_the_fallback_when_nothing_is_selected():
    mc = _streams(("ac3", 2, {}), ("dts", 6, {"default": True}))
    assert plex._default_audio_track(plex._audio_tracks(mc)) == 1


def test_track_zero_is_the_last_resort():
    mc = _streams(("ac3", 2, {}), ("dts", 6, {}))
    assert plex._default_audio_track(plex._audio_tracks(mc)) == 0


def test_a_silent_film_reports_no_track_at_all():
    """None, not 0: `-map 0:a:0` on a silent film fails the whole encode."""
    assert plex._default_audio_track([]) is None
    assert plex._audio_tracks({"Media": [{"Part": [{"Stream": []}]}]}) == []


def test_missing_media_keys_do_not_raise():
    assert plex._audio_tracks({}) == []
    assert plex._audio_tracks({"Media": []}) == []


# ── directors ──────────────────────────────────────────────────────────────

def test_directors_come_from_plex_tag_dicts():
    mc = {"Director": [{"id": 1, "tag": "Masaharu Take"},
                       {"id": 2, "tag": "Someone Else"}]}
    assert plex._directors(mc) == ["Masaharu Take", "Someone Else"]


def test_a_film_with_no_director_key_reports_nothing():
    assert plex._directors({}) == []
    assert plex._directors({"Director": []}) == []


def test_a_director_sent_as_a_plain_string_still_reads():
    assert plex._directors({"Director": ["Kiyoshi Kurosawa"]}) == \
        ["Kiyoshi Kurosawa"]

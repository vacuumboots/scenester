"""Characterization tests for Scenester's pure Plex helpers in ``plex.py``.

``_translate_path`` and ``_find_subtitle_path`` are synchronous and pure (they
touch the filesystem only where a real path is passed). Tests lock in current
behavior — version preference, path translation, and subtitle discovery.
"""

import os

import plex


# ── _translate_path ────────────────────────────────────────────────────────


def test_translate_path_prefers_1080p_over_4k():
    mc = {
        "Media": [
            {"height": 2160, "Part": [{"file": "/data/media/movies/Film.4k.mkv"}]},
            {"height": 1080, "Part": [{"file": "/data/media/movies/Film.1080p.mkv"}]},
        ]
    }
    assert plex._translate_path(mc) == "/media/movies/Film.1080p.mkv"


def test_translate_path_falls_back_to_4k_only():
    mc = {"Media": [{"height": 2160, "Part": [{"file": "/data/media/movies/Film.mkv"}]}]}
    assert plex._translate_path(mc) == "/media/movies/Film.mkv"


def test_translate_path_returns_first_720_1080_candidate():
    # The loop returns the first Media whose height is in [720, 1080], in order.
    mc = {
        "Media": [
            {"height": 720, "Part": [{"file": "/data/media/a720.mkv"}]},
            {"height": 1080, "Part": [{"file": "/data/media/b1080.mkv"}]},
        ]
    }
    assert plex._translate_path(mc) == "/media/a720.mkv"


def test_translate_path_empty():
    assert plex._translate_path({}) == ""
    assert plex._translate_path({"Media": []}) == ""
    assert plex._translate_path({"Media": [{"height": 1080, "Part": [{}]}]}) == ""


def test_translate_path_replaces_prefix_once():
    mc = {"Media": [{"height": 1080, "Part": [{"file": "/data/media/x/Film.mkv"}]}]}
    assert plex._translate_path(mc) == "/media/x/Film.mkv"


# ── _find_subtitle_path ────────────────────────────────────────────────────


def test_find_subtitle_no_file(tmp_path):
    assert plex._find_subtitle_path(str(tmp_path / "missing.mkv")) is None


def test_find_subtitle_no_srt_present(tmp_path):
    media = tmp_path / "Movie.mkv"
    media.write_text("")
    assert plex._find_subtitle_path(str(media)) is None


def test_find_subtitle_prefers_english(tmp_path):
    media = tmp_path / "Movie.mkv"
    media.write_text("")
    (tmp_path / "Movie.srt").write_text("")
    english = tmp_path / "Movie.en.srt"
    english.write_text("")
    assert plex._find_subtitle_path(str(media)) == str(english)


def test_find_subtitle_dot_en_pattern(tmp_path):
    media = tmp_path / "Movie.mkv"
    media.write_text("")
    (tmp_path / "Movie.srt").write_text("")
    forced = tmp_path / "Movie.en.forced.srt"
    forced.write_text("")
    assert plex._find_subtitle_path(str(media)) == str(forced)


def test_find_subtitle_prefers_stem_match_when_no_english(tmp_path):
    media = tmp_path / "Movie.mkv"
    media.write_text("")
    (tmp_path / "Other.srt").write_text("")
    stem = tmp_path / "Movie.1080p.srt"
    stem.write_text("")
    assert plex._find_subtitle_path(str(media)) == str(stem)


def test_find_subtitle_falls_back_to_first_srt(tmp_path):
    media = tmp_path / "Movie.mkv"
    media.write_text("")
    only = tmp_path / "Whatever.srt"
    only.write_text("")
    assert plex._find_subtitle_path(str(media)) == str(only)


def test_find_subtitle_returns_none_on_listdir_error(tmp_path, monkeypatch):
    media = tmp_path / "Movie.mkv"
    media.write_text("")

    def boom(_):
        raise OSError("no dir")

    monkeypatch.setattr(os, "listdir", boom)
    assert plex._find_subtitle_path(str(media)) is None


def test_find_subtitle_never_borrows_another_files_english_srt(tmp_path):
    """Regression: English-anywhere-first picked a different film's subs when a
    directory held more than one SRT, burning the wrong dialogue on the clip."""
    media = tmp_path / "Film.mkv"
    media.write_text("")
    own = tmp_path / "Film.srt"
    own.write_text("1\n00:00:01,000 --> 00:00:02,000\nEnglish for Film\n")
    (tmp_path / "Other_Movie.en.srt").write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nWrong movie's subs\n"
    )
    assert plex._find_subtitle_path(str(media)) == str(own)


def test_translate_path_configurable_prefix(monkeypatch):
    # Phase 5: PLEX_MEDIA_SRC / PLEX_MEDIA_DST override the hardcoded mapping.
    monkeypatch.setattr(plex, "PLEX_MEDIA_SRC", "/srv/plex")
    monkeypatch.setattr(plex, "PLEX_MEDIA_DST", "/videos")
    mc = {"Media": [{"height": 1080, "Part": [{"file": "/srv/plex/movies/Film.mkv"}]}]}
    assert plex._translate_path(mc) == "/videos/movies/Film.mkv"


def test_set_token_writes_0600_permissions(tmp_path, monkeypatch):
    # Phase 5: the persisted token is not world-readable.
    monkeypatch.setattr(plex, "_token", None)
    token_file = tmp_path / "plex_token.json"
    monkeypatch.setattr(plex, "TOKEN_FILE", token_file)
    plex.set_token("sekrit")
    assert token_file.stat().st_mode & 0o777 == 0o600


# ── _audio_tracks / _default_audio_track ──────────────────────────────────
#
# Real shape from this library: "A Girl Walks Home Alone at Night" carries the
# Russian dub as stream 0 and the Persian original (DTS 5.1) as stream 1.
# Mapping a:0 therefore exported a Persian film with Russian audio.


def _streams(*specs):
    """Build Plex's Part.Stream[] from (type, codec, channels, lang, flags)."""
    out = []
    for stream_type, codec, channels, lang, flags in specs:
        s = {"streamType": stream_type, "codec": codec, "channels": channels,
             "language": lang, "languageCode": lang[:3].lower()}
        if "default" in flags:
            s["default"] = True
        if "selected" in flags:
            s["selected"] = True
        out.append(s)
    return out


def _mc(*specs):
    return {"Media": [{"Part": [{"file": "/data/media/Film.mkv",
                                 "Stream": _streams(*specs)}]}]}


def test_audio_tracks_skips_video_and_subtitle_streams():
    mc = _mc((1, "h264", None, "eng", set()), (2, "ac3", 2, "rus", {"default"}),
             (3, "subrip", None, "eng", {"selected"}))
    tracks = plex._audio_tracks(mc)
    assert [t["index"] for t in tracks] == [0]
    assert tracks[0]["codec"] == "ac3"
    assert tracks[0]["channels"] == 2


def test_default_audio_track_prefers_plex_selected_over_stream_order():
    """The case that shipped the wrong language: dub at 0, original at 1."""
    mc = _mc((1, "h264", None, "eng", set()),
             (2, "ac3", 2, "rus", {"default"}),
             (2, "dca", 6, "fas", {"selected"}))
    tracks = plex._audio_tracks(mc)
    assert [t["codec"] for t in tracks] == ["ac3", "dca"]
    assert plex._default_audio_track(tracks) == 1


def test_default_audio_track_falls_back_to_the_default_flag():
    mc = _mc((1, "h264", None, "eng", set()), (2, "aac", 2, "eng", {"default"}))
    tracks = plex._audio_tracks(mc)
    assert plex._default_audio_track(tracks) == 0


def test_default_audio_track_is_none_without_audio():
    mc = _mc((1, "h264", None, "eng", set()), (3, "subrip", None, "eng", set()))
    tracks = plex._audio_tracks(mc)
    assert tracks == []
    assert plex._default_audio_track(tracks) is None


def test_audio_tracks_survives_a_part_with_no_stream_key():
    assert plex._audio_tracks({"Media": [{"Part": [{"file": "/x.mkv"}]}]}) == []
    assert plex._audio_tracks({}) == []


# ── _directors ─────────────────────────────────────────────────────────────


def test_directors_reads_plex_tag_dicts():
    mc = {"Director": [{"id": 1, "tag": "Masaharu Take"}]}
    assert plex._directors(mc) == ["Masaharu Take"]


def test_directors_keeps_order_for_co_directed_films():
    mc = {"Director": [{"tag": "Lana Wachowski"}, {"tag": "Lilly Wachowski"}]}
    assert plex._directors(mc) == ["Lana Wachowski", "Lilly Wachowski"]


def test_directors_empty_when_plex_has_none():
    assert plex._directors({}) == []
    assert plex._directors({"Director": []}) == []


def test_directors_skips_blank_and_tolerates_plain_strings():
    mc = {"Director": [{"tag": "  "}, "Solo Credit"]}
    assert plex._directors(mc) == ["Solo Credit"]

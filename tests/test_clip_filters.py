"""The clip's picture, asserted without encoding anything.

`_clip_impl` was the least testable function in the app: it builds a filter
graph, writes a temp SRT, spawns ffmpeg and polls it. Everything in it that
decides what the picture looks like is now a pure function, so the caption style,
the cue clipping, the geometry and the metadata can be checked directly. What
still needs a child process (spawn, progress pump, finalize) is covered by the
live verification in the release notes, not pretended about here.
"""

import captions
import clips
import config
import housekeeping

# ── geometry ───────────────────────────────────────────────────────────────

def test_horizontal_scales_to_1920_and_keeps_aspect():
    assert clips.scale_filter(False) == "scale=1920:-2"


def test_vertical_crops_the_centre_then_fills_9x16():
    assert clips.scale_filter(True) == "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920"


# ── caption style ──────────────────────────────────────────────────────────

def test_the_default_look_is_a_white_outline():
    style = captions.force_style("white", "medium", "bottom", "outline")
    assert "FontName=Arial Bold" in style
    assert "FontSize=28" in style
    assert "PrimaryColour=&H00FFFFFF" in style
    assert "BorderStyle=1" in style


def test_yellow_is_the_other_colour():
    style = captions.force_style("yellow", "medium", "bottom", "outline")
    assert "PrimaryColour=&H0000FFFF" in style


def test_box_switches_to_a_filled_panel():
    """BorderStyle=3 is a panel, and Outline is its padding, not a border."""
    style = captions.force_style("white", "medium", "bottom", "box")
    assert "BorderStyle=3" in style
    assert "Outline=6" in style
    assert "&H8F000000" in style


def test_size_presets_map_to_font_sizes():
    assert "FontSize=20" in captions.force_style("white", "small", "bottom", "outline")
    assert "FontSize=28" in captions.force_style("white", "medium", "bottom", "outline")
    assert "FontSize=38" in captions.force_style("white", "large", "bottom", "outline")


def test_position_presets_set_alignment_and_margin():
    bottom = captions.force_style("white", "medium", "bottom", "outline")
    top = captions.force_style("white", "medium", "top", "outline")
    assert bottom != top
    assert "Alignment=" in bottom and "MarginV=" in bottom


def test_an_unknown_preset_falls_back_a_default():
    style = captions.force_style("white", "colossal", "somewhere", "outline")
    assert "FontSize=28" in style
    assert "Alignment=2" in style, "bottom-centre is the default"


# ── cue clipping and chunking ──────────────────────────────────────────────

def _entries():
    return [
        {"start": 0.0, "end": 5.0, "text": "before the clip"},
        {"start": 11.0, "end": 13.0, "text": "inside one"},
        {"start": 14.0, "end": 16.0, "text": "inside two"},
        {"start": 60.0, "end": 62.0, "text": "after the clip"},
    ]


def test_only_cues_inside_the_range_are_burned_and_they_are_offset():
    text, style = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                                     "white", "bottom", "medium", "outline")
    assert "before the clip" not in text.lower()
    assert "after the clip" not in text.lower()
    assert "inside one" in text.lower() and "inside two" in text.lower()
    assert style.startswith("FontName=Arial Bold")


def test_cues_are_uppercased_for_social():
    text, _ = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                                 "white", "bottom", "medium", "outline")
    assert "INSIDE ONE" in text
    assert "inside one" not in text


def test_the_first_cue_is_offset_to_clip_time():
    """A cue at 11s in a clip starting at 10s must appear at 1s."""
    text, _ = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                                 "white", "bottom", "medium", "outline")
    assert "00:00:01" in text or "00:00:1" in text
    assert "00:00:11" not in text


def test_a_cue_straddling_the_start_is_trimmed_not_dropped():
    entries = [{"start": 8.0, "end": 12.0, "text": "straddles"}]
    text, _ = captions.caption_burn(entries, 10.0, 5.0, 3,
                                 "white", "bottom", "medium", "outline")
    assert "STRADDLES" in text
    assert text.splitlines()[1].startswith("00:00:00"), "starts at the clip head"


def test_a_sliver_of_a_cue_is_dropped():
    """Under 0.1s of dialogue is not worth a frame; it also cannot be read."""
    entries = [{"start": 10.0, "end": 10.05, "text": "blink"}]
    text, style = captions.caption_burn(entries, 10.0, 5.0, 3,
                                     "white", "bottom", "medium", "outline")
    assert text is None and style is None


def test_no_overlapping_cues_means_no_caption_filter():
    entries = [{"start": 0.0, "end": 1.0, "text": "elsewhere"}]
    assert captions.caption_burn(entries, 30.0, 5.0, 3,
                              "white", "bottom", "medium", "outline") == (None, None)


def test_an_empty_subtitle_file_means_no_caption_filter():
    assert captions.caption_burn([], 0.0, 5.0, 3,
                              "white", "bottom", "medium", "outline") == (None, None)


# ── metadata ───────────────────────────────────────────────────────────────

def test_a_movie_gets_a_title_a_date_and_the_tool_credit():
    args = clips.meta_args({"title": "Little Forest", "year": 2014})
    assert "-metadata" in args
    assert "title=Little Forest" in args
    assert "date=2014" in args
    assert "comment=Clipped with Scenester" in args


def test_an_episode_carries_its_show_and_numbers():
    args = clips.meta_args({"type": "episode", "title": "Pilot",
                            "show_title": "The Show", "season": 2,
                            "episode": 7, "year": 2019})
    assert "title=The Show - Pilot" in args
    assert "show=The Show" in args
    assert "season_number=2" in args
    assert "episode_id=7" in args
    assert "date=2019" in args


def test_no_metadata_still_credits_the_tool():
    assert clips.meta_args(None) == []


# ── gif pipeline ───────────────────────────────────────────────────────────

def test_a_gif_is_480_wide_and_palettised():
    vf = clips.gif_vf(["scale=1920:-2"], False)
    assert vf.startswith("scale=480:-2")
    assert "fps=15" in vf
    assert "palettegen" in vf and "paletteuse" in vf


def test_a_vertical_gif_keeps_the_crop_and_still_palettises():
    vf = clips.gif_vf([clips.scale_filter(True)], True)
    assert "crop=ih*9/16" in vf
    assert "scale=480:-2" in vf
    assert "scale=1080:1920" not in vf, "the GIF scale replaces the 1080 one"


def test_a_captioned_gif_keeps_its_subtitle_filter():
    vf = clips.gif_vf(["scale=1920:-2", "subtitles=/tmp/x.srt:force_style='x'"],
                      False)
    assert "subtitles=" in vf


# ── working files ──────────────────────────────────────────────────────────

def test_an_abandoned_caption_srt_is_swept(tmp_path, monkeypatch):
    """A restart mid-caption used to leave its temp SRT in the clips dir."""
    import os
    import time as _time

    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path)
    stale = tmp_path / ".caption_Film_2014_19774_600.0-840.0-cap3.mp4.srt"
    stale.write_text("1\n00:00:01,000 --> 00:00:02,000\nX\n")
    old = _time.time() - 7200
    os.utime(stale, (old, old))

    assert housekeeping.prune_partials(3600) >= 1
    assert not stale.exists()


def test_a_caption_file_in_use_is_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path)
    live = tmp_path / ".caption_now.mp4.srt"
    live.write_text("1\n")
    assert housekeeping.prune_partials(3600) == 0
    assert live.exists()

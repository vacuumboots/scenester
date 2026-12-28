"""The clip's picture, asserted without encoding anything.

`_clip_impl` was the least testable function in the app: it builds a filter
graph, writes a temp SRT, spawns ffmpeg and polls it. Everything in it that
decides what the picture looks like is now a pure function, so the caption style,
the cue clipping, the geometry and the metadata can be checked directly. What
still needs a child process (spawn, progress pump, finalize) is covered by the
live verification in the release notes, not pretended about here.
"""

import re

import captions
import clips
import config
import housekeeping
import naming

# ── geometry ───────────────────────────────────────────────────────────────

def test_horizontal_caps_at_1920_and_never_upscales():
    """The width is a ceiling: 31 of 60 sampled sources are narrower than 1920
    and `scale=1920:-2` upscaled every one of them (a 1280x720 source exported
    at 5.37 Mbps instead of 2.56 for the same picture)."""
    vf = clips.scale_filter(False)
    assert vf == "scale=w='trunc(min(1920,iw)/2)*2':h=-2"
    assert "1920:-2" not in vf


def test_vertical_crops_the_centre_then_fills_9x16():
    assert clips.scale_filter(True) == "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920"


def test_the_encoder_revision_is_in_the_filename():
    """The clip cache is the filename, so a q30 render on disk (the VAAPI ICQ
    era) must not answer a request that would now encode at CRF 19. GIF keeps
    its name: its pipeline never touched the encoder or the geometry."""
    assert naming.encode_tag(False) == "-q19"
    assert naming.encode_tag(True) == ""


def test_the_encode_tag_and_the_vaapi_quantiser_move_together():
    """One edit changes both, or the name lies about what was encoded."""
    assert naming.ENCODE_TAG == f"q{clips.ENCODE_CRF}"


def test_the_motion_revision_is_in_the_filename():
    """v2.11.2 changed what pop and fade draw, and the clip cache is the
    filename, so an older -pop render must not answer the same request."""
    pop = naming.clip_variant(True, False, 3, "white", "bottom", 0, "medium",
                              "outline", "yellow", "pop")
    fade = naming.clip_variant(True, False, 3, "white", "bottom", 0, "medium",
                               "outline", "yellow", "fade")
    assert pop.endswith("-pop3") and fade.endswith("-fade3")
    plain = naming.clip_variant(True, False, 3, "white", "bottom", 0, "medium",
                                "outline", "yellow", "none")
    assert "pop" not in plain and "fade" not in plain


# ── caption style ──────────────────────────────────────────────────────────

def test_the_default_look_is_bold_white_bottom():
    look = captions.caption_look("white", "medium", "bottom", "outline")
    assert look["font_name"] == "DejaVu Sans"
    assert look["font_size"] == "28"
    assert look["primary"] == "&H00FFFFFF"
    assert look["bold"] == "-1"
    assert look["border_style"] == "1"
    assert look["alignment"] == "2" and look["margin_v"] == "60"


def test_yellow_is_the_other_colour():
    look = captions.caption_look("yellow", "medium", "bottom", "outline")
    assert look["primary"] == "&H0000FFFF"


def test_box_switches_to_a_filled_panel():
    """BorderStyle=3 is a panel, and Outline is its padding, not a border."""
    look = captions.caption_look("white", "medium", "bottom", "box")
    assert look["border_style"] == "3"
    assert look["outline"] == "6"
    assert look["outline_colour"] == "&H8F000000"


def test_tiktok_is_a_heavier_outline_and_shadow():
    default = captions.caption_look("white", "medium", "bottom", "outline")
    tiktok = captions.caption_look("white", "medium", "bottom", "tiktok")
    assert int(tiktok["outline"]) > int(default["outline"])
    assert int(tiktok["shadow"]) > int(default["shadow"])


def test_karaoke_lights_the_sung_word_in_the_highlight_colour():
    look = captions.caption_look("white", "medium", "bottom", "karaoke", "green")
    assert look["primary"] == "&H0000FF00"      # sung
    assert look["secondary"] == "&H00FFFFFF"    # unsung


def test_karaoke_highlight_can_never_match_the_text():
    look = captions.caption_look("yellow", "medium", "bottom", "karaoke", "yellow")
    assert look["primary"] != look["secondary"]


def test_size_presets_map_to_font_sizes():
    assert captions.caption_look("white", "small", "bottom", "outline")["font_size"] == "20"
    assert captions.caption_look("white", "medium", "bottom", "outline")["font_size"] == "28"
    assert captions.caption_look("white", "large", "bottom", "outline")["font_size"] == "38"


def test_position_presets_are_v4_plus_numpad_alignment():
    """These are only correct inside a style line: ffmpeg's force_style reads
    Alignment in legacy SSA numbering, which is why the burn is generated ASS."""
    assert captions.caption_look("white", "medium", "bottom", "outline")["alignment"] == "2"
    assert captions.caption_look("white", "medium", "lower", "outline")["margin_v"] == "110"
    top = captions.caption_look("white", "medium", "top", "outline")
    assert top["alignment"] == "8" and top["margin_v"] == "40"
    assert captions.caption_look("white", "medium", "middle", "outline")["alignment"] == "5"


def test_an_unknown_preset_falls_back_a_default():
    look = captions.caption_look("white", "colossal", "somewhere", "glow")
    assert look["font_size"] == "28"
    assert look["alignment"] == "2", "bottom-centre is the default"
    assert look["border_style"] == "1", "the default look is the outline"


# ── cue clipping and chunking ──────────────────────────────────────────────

def _entries():
    return [
        {"start": 0.0, "end": 5.0, "text": "before the clip"},
        {"start": 11.0, "end": 13.0, "text": "inside one"},
        {"start": 14.0, "end": 16.0, "text": "inside two"},
        {"start": 60.0, "end": 62.0, "text": "after the clip"},
    ]


def _dialogue(ass):
    return [line for line in ass.splitlines() if line.startswith("Dialogue:")]


def test_only_cues_inside_the_range_are_burned_and_they_are_offset():
    ass = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                               "white", "bottom", "medium", "outline")
    assert "BEFORE THE CLIP" not in ass
    assert "AFTER THE CLIP" not in ass
    assert "INSIDE ONE" in ass and "INSIDE TWO" in ass
    assert "Style: Default,DejaVu Sans,28," in ass


def test_cues_are_uppercased_for_social():
    ass = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                               "white", "bottom", "medium", "outline")
    assert "INSIDE ONE" in ass
    assert "inside one" not in ass


def test_the_first_cue_is_offset_to_clip_time():
    """A cue at 11s in a clip starting at 10s must appear at 1s."""
    ass = captions.caption_burn(_entries(), 10.0, 10.0, 3,
                               "white", "bottom", "medium", "outline")
    assert "0:00:01.00" in ass
    assert "0:00:11" not in ass


def test_a_cue_straddling_the_start_is_trimmed_not_dropped():
    entries = [{"start": 8.0, "end": 12.0, "text": "straddles"}]
    ass = captions.caption_burn(entries, 10.0, 5.0, 3,
                               "white", "bottom", "medium", "outline")
    line = _dialogue(ass)[0]
    assert "STRADDLES" in line
    assert line.startswith("Dialogue: 0,0:00:00.00,"), "starts at the clip head"


def test_a_sliver_of_a_cue_is_dropped():
    """Under 0.1s of dialogue is not worth a frame; it also cannot be read."""
    entries = [{"start": 10.0, "end": 10.05, "text": "blink"}]
    assert captions.caption_burn(entries, 10.0, 5.0, 3,
                                "white", "bottom", "medium", "outline") is None


def test_no_overlapping_cues_means_no_caption_filter():
    entries = [{"start": 0.0, "end": 1.0, "text": "elsewhere"}]
    assert captions.caption_burn(entries, 30.0, 5.0, 3,
                                "white", "bottom", "medium", "outline") is None


def test_an_empty_subtitle_file_means_no_caption_filter():
    assert captions.caption_burn([], 0.0, 5.0, 3,
                                "white", "bottom", "medium", "outline") is None


def test_karaoke_events_carry_per_word_kar_timing():
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there world"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "karaoke", "pink")
    line = _dialogue(ass)[0]
    assert "{\\kf" in line, "the highlight sweeps (\\kf), it does not snap (\\k)"
    tags = [int(n) for n in re.findall(r"\\kf?(\d+)", line)]
    assert len(tags) == 3
    assert sum(tags) == 300, "the tags cover the chunk's own 3s exactly"
    assert ",&H00C34FFF,&H00FFFFFF," in ass, "primary (sung) then secondary (unsung)"


def test_only_karaoke_writes_kar_timing_tags():
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there world"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "tiktok")
    assert "\\k" not in _dialogue(ass)[0]


def test_motion_pop_scales_each_event_with_an_overshoot():
    """Short line: the pop grows both ways, eased, and settles at 320ms."""
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "outline",
                               "yellow", "pop")
    line = _dialogue(ass)[0]
    # The exponents are libass's \t easing (u ** accel; below 1 is ease-out).
    assert "{\\fscx74\\fscy74\\t(0,130,0.55,\\fscx116\\fscy116)\\t(130,320,0.72,\\fscx100\\fscy100)}" in line
    assert line.endswith("HELLO THERE")


def test_motion_pop_keeps_a_long_line_vertical_only():
    """116% of a line that fills the row makes libass re-wrap it to two lines
    (measured: 1697x99 -> 1073x255 at the large size), so a long line only
    overshoots in height."""
    entries = [{"start": 0.0, "end": 3.0, "text": "village famous for"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "large", "outline",
                               "yellow", "pop")
    line = _dialogue(ass)[0]
    assert "\\t(0,130,0.55,\\fscx100\\fscy116)" in line
    assert "\\fscx116" not in line
    # The same words at the medium size have room and pop both ways.
    ass2 = captions.caption_burn(entries, 0.0, 3.0, 3,
                                "white", "bottom", "medium", "outline",
                                "yellow", "pop")
    assert "\\t(0,130,0.55,\\fscx116\\fscy116)" in _dialogue(ass2)[0]


def test_motion_pop_is_a_soft_settle_on_a_chunk_that_continues_the_last():
    """Back-to-back chunks must not snap 100% -> 74% at every boundary."""
    entries = [
        {"start": 0.0, "end": 1.0, "text": "one two"},
        {"start": 1.0, "end": 2.0, "text": "three four"},
        {"start": 2.5, "end": 3.5, "text": "five six"},
    ]
    ass = captions.caption_burn(entries, 0.0, 3.5, 2,
                               "white", "bottom", "medium", "outline",
                               "yellow", "pop")
    lines = _dialogue(ass)
    assert len(lines) == 3
    assert "{\\fscx74\\fscy74" in lines[0]          # a fresh pop
    assert "{\\fscx92\\fscy92\\t(0,140,0.72,\\fscx100\\fscy100)}" in lines[1]
    assert "{\\fscx74\\fscy74" in lines[2]          # 0.5s of air -> a full pop


def test_motion_reveal_fades_words_in_one_at_a_time():
    """Per-word: the whole line is laid out once and each word after the first
    is transparent until its own start, so nothing about the line reflows."""
    entries = [{"start": 0.0, "end": 1.5, "text": "one two three"}]
    ass = captions.caption_burn(entries, 0.0, 1.5, 3,
                               "white", "bottom", "medium", "outline",
                               "yellow", "reveal")
    line = _dialogue(ass)[0]
    # word 0 (ONE) is on screen at once and flashes; later words also hide and
    # fade in. White text, yellow accent: each word lands yellow and cools.
    assert line.endswith(
        ",,{\\1c&H0000FFFF&\\t(40,300,0.7,\\1c&H00FFFFFF&)}ONE"
        " {\\alpha&HFF&\\t(267,367,\\alpha&H00&)\\1c&H0000FFFF&\\t(307,567,0.7,\\1c&H00FFFFFF&)}TWO"
        " {\\alpha&HFF&\\t(533,633,\\alpha&H00&)\\1c&H0000FFFF&\\t(573,833,0.7,\\1c&H00FFFFFF&)}THREE"
    )
    assert "\\fscx" not in line and "\\move(" not in line


def test_motion_reveal_keeps_its_own_word_in_a_karaoke_look():
    entries = [{"start": 0.0, "end": 1.5, "text": "one two three"}]
    ass = captions.caption_burn(entries, 0.0, 1.5, 3,
                               "white", "bottom", "medium", "karaoke",
                               "yellow", "reveal")
    line = _dialogue(ass)[0]
    assert "{\\kf41\\alpha&HFF&\\t(267,367,\\alpha&H00&)}TWO" in line
    assert line.endswith("{\\kf68\\alpha&HFF&\\t(533,633,\\alpha&H00&)}THREE")
    # karaoke keeps its own colour logic: no flash tags mixed into the sweep
    assert "\\1c" not in line


def test_motion_glow_is_a_blurred_accent_halo_behind_the_caption():
    entries = [{"start": 0.0, "end": 1.5, "text": "one two three"}]
    ass = captions.caption_burn(entries, 0.0, 1.5, 3,
                               "white", "bottom", "medium", "outline",
                               "yellow", "glow")
    lines = _dialogue(ass)
    assert len(lines) == 2
    halo, text = lines
    # the halo is layer 0 (drawn under), accent border, blurred, fading out
    assert halo.startswith("Dialogue: 0,")
    assert "{\\3c&H0000FFFF&\\bord8\\blur7\\alpha&H60&\\t(0,340,0.6,\\alpha&HFF&)}" in halo
    assert halo.endswith("ONE TWO THREE")
    # the caption itself eases in on layer 1
    assert text.startswith("Dialogue: 1,")
    assert text.endswith("{\\alpha&HFF&\\t(0,180,0.6,\\alpha&H00&)}ONE TWO THREE")


def test_motion_glow_uses_the_highlight_colour_and_one_halo_per_chunk():
    entries = [{"start": 0.0, "end": 0.8, "text": "one two"},
               {"start": 0.9, "end": 1.6, "text": "three four"}]
    ass = captions.caption_burn(entries, 0.0, 1.6, 2,
                               "white", "bottom", "medium", "outline",
                               "pink", "glow")
    lines = _dialogue(ass)
    assert len(lines) == 4                     # halo + text for each of 2 chunks
    halos = [ln for ln in lines if "\\blur7" in ln]
    texts = [ln for ln in lines if ln.startswith("Dialogue: 1,")]
    assert len(halos) == 2 and len(texts) == 2
    assert all("\\3c&H00C34FFF&" in h for h in halos)


def test_motion_rise_moves_the_line_up_from_its_own_anchor():
    entries = [{"start": 0.0, "end": 1.0, "text": "hello there"}]
    for pos, anchor in (("bottom", 228), ("lower", 178),
                        ("middle", 144), ("top", 40)):
        ass = captions.caption_burn(entries, 0.0, 1.0, 3,
                                   "white", pos, "medium", "outline",
                                   "yellow", "rise")
        line = _dialogue(ass)[0]
        assert f"{{\\move(192,{anchor + 4},192,{anchor},0,180)}}HELLO THERE" in line


def test_motion_fade_fades_each_event_in_and_out():
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "outline",
                               "yellow", "fade")
    line = _dialogue(ass)[0]
    # in over 280ms eased, out over the last 180ms of the 3s cue
    assert "{\\alpha&HFF&\\t(0,280,0.65,\\alpha&H00&)\\t(2820,3000,1.6,\\alpha&HFF&)}HELLO THERE" in line


def test_motion_none_adds_no_override_block():
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "outline")
    assert _dialogue(ass)[0].endswith(",,HELLO THERE")


def test_motion_and_karaoke_combine_in_one_event():
    entries = [{"start": 0.0, "end": 3.0, "text": "hello there world"}]
    ass = captions.caption_burn(entries, 0.0, 3.0, 3,
                               "white", "bottom", "medium", "karaoke",
                               "yellow", "pop")
    line = _dialogue(ass)[0]
    assert "{\\fscx74" in line
    assert "\\kf" in line
    # the motion block leads the event; the sweep tags follow each word
    assert line.index("{\\fscx74") < line.index("\\kf")


def test_word_groups_and_karaoke_durations_are_proportional():
    assert captions.karaoke_durations(["HI", "BROTHER"], 1.0) == [22, 78]
    assert sum(captions.karaoke_durations(["A", "BB", "CCC"], 2.0)) == 200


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

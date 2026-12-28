"""
The clip engine: ffmpeg command assembly, VAAPI tiers, encode jobs, admission.

`CLIP_QUEUE` is the FIFO (insertion order is the queue), `CLIP_SEM` bounds how
many encodes run, and `clip_jobs` carries each job's state for the status poll.
A clip is finished only once ffprobe says the `.part` plays; existence is not
completion.
"""

import asyncio
import os
import re
import subprocess
import time
from pathlib import Path

import beats
import captions
import config
import eventlog
import metrics
from fastapi import HTTPException

CLIP_SEM = asyncio.Semaphore(config.CLIP_CONCURRENCY)


def kill_active_encodes() -> list:
    """SIGKILL every live ffmpeg, returning the processes that were signalled.

    Cancelling the asyncio task only unwinds Python; the child process would
    keep encoding into its .part until the container namespace is torn down.
    Called before the tasks are cancelled so nothing is left writing while the
    loop shuts down.
    """
    killed: list = []
    for proc in list(ACTIVE_ENCODES):
        if proc.returncode is not None:
            continue
        try:
            proc.kill()
            killed.append(proc)
        except (ProcessLookupError, OSError):
            continue
    return killed
clip_jobs: dict[str, dict] = {}  # filename -> {progress, done, error, state, tier}
# Keyed by filename rather than a bare set: a cancel has to address one task, and
# a set of anonymous tasks cannot be.
clip_tasks: dict[str, asyncio.Task] = {}
# Admission, in submission order. Insertion order IS the FIFO, which is what lets
# a queued request report its position instead of a motionless 0%.
CLIP_QUEUE: dict[str, float] = {}


def encode_deadline(output_seconds: float) -> float:
    """Wall-clock ceiling for one encode, from the length it produces."""
    return min(config.CLIP_ENCODE_TIMEOUT_MAX,
               max(120.0, float(output_seconds or 0) * config.CLIP_ENCODE_TIMEOUT_FACTOR))


def queue_position(filename: str) -> int | None:
    """1-based place in the FIFO, or None when this job is not waiting."""
    for i, name in enumerate(CLIP_QUEUE):
        if name == filename:
            return i + 1
    return None
# Shutdown state. `_SHUTTING_DOWN` refuses new encodes during the grace window
# (a request accepted then killed is worse than a clear 503); `_ACTIVE_ENCODES`
# holds the live ffmpeg processes so they are terminated rather than left to
# burn CPU while the loop unwinds; `_REQUESTED_CLIPS` is what lets the status
# endpoint tell "this process never heard of that job" (it died with a deploy)
# apart from "accepted a moment ago, task has not started yet".
SHUTTING_DOWN = False
# proc -> filename, so a cancel can kill the ffmpeg that belongs to one job
# instead of every encode on the box.
ACTIVE_ENCODES: dict = {}
REQUESTED_CLIPS: dict[str, float] = {}
# Shortest clip the API will encode. The UI seeds a 0.04s range when only one
# edge is marked, so a bare "end > start" test accepted a 40ms clip. Keep in
# step with MIN_CLIP_SECONDS in frontend/static/js/store.js.
MIN_CLIP_SECONDS = 0.5

# Multi-range cut limits. A cut is N ranges concatenated into one file; the
# ceilings exist to protect the box (each segment is a full re-encode) and to
# keep a single export inside social-platform lengths.
MAX_CUT_RANGES = 12
MAX_CUT_SECONDS = 300.0


def check_clip_range(start_sec: float, end_sec: float) -> float:
    """Validate a requested clip range and return its duration in seconds."""
    duration = end_sec - start_sec
    if duration <= 0:
        raise HTTPException(status_code=400, detail="End must be after start")
    if duration < MIN_CLIP_SECONDS:
        raise HTTPException(
            status_code=400,
            detail=f"Clip must be at least {MIN_CLIP_SECONDS:g}s",
        )
    return duration

CLIP_JOB_RETENTION_SECONDS = 3600
# ffmpeg -progress emits `key=value` on stderr; everything else on stderr with
# `-v error` is a real message.
PROGRESS_LINE = re.compile(
    r"^(frame|fps|stream_\d+_\d+_q|bitrate|total_size|out_time_us|out_time_ms|"
    r"out_time|dup_frames|drop_frames|speed|progress)="
)


def ffmpeg_error(rc: int, tail: str) -> str:
    """One-line, actionable ffmpeg failure string (and log the full tail).

    The frontend prints this in the clip status line, so it must stay short;
    ffmpeg's last non-progress stderr line is almost always the actual cause
    ("No such file", "Invalid data found", "Cannot load libcuda", ...).
    """
    if tail:
        # No job field here: this helper only sees the tail, and inventing the
        # filename would mean threading it through for a log line.
        eventlog.log("encode.ffmpeg_failed", level="error", rc=rc, tail=tail[-1500:])
    last = ""
    for line in reversed(tail.splitlines()):
        if line.strip():
            last = line.strip()
            break
    msg = f"ffmpeg exited with code {rc}"
    return f"{msg}: {last}" if last else msg


def prune_clip_jobs() -> None:
    """Drop completed clip_jobs entries older than the retention window.

    Keeps the in-memory dict bounded over a long-running server. Only removes
    jobs that are done; in-flight jobs are never touched. The status endpoint
    already tolerates missing keys, so a pruned entry simply reads as "not
    found" until the clip file is re-requested.
    """
    cutoff = time.time() - CLIP_JOB_RETENTION_SECONDS
    stale = [
        name
        for name, job in clip_jobs.items()
        if job.get("done") and job.get("started_at", 0) < cutoff
    ]
    for name in stale:
        clip_jobs.pop(name, None)
        REQUESTED_CLIPS.pop(name, None)
        CLIP_QUEUE.pop(name, None)
        clip_tasks.pop(name, None)
# ── Hardware-accelerated clipping (VAAPI) ──────────────────────────────
# The host is a Haswell iGPU (i965 driver): H264/MPEG2/VC1 HW decode,
# H264 Main-profile HW encode. No HEVC/VP9/AV1 HW decode — those fall
# back to CPU decode + HW encode. Set SCENESTER_DISABLE_VAAPI=1 to force
# the legacy libx264 path (debugging / no /dev/dri in container).

VAAPI_DEVICE = "/dev/dri/renderD128"
VAAPI_DECODE_OK = {"h264", "mpeg2video", "vc1", "vc1image"}

# ── Quality ────────────────────────────────────────────────────────────────
# libx264 at a fixed CRF, with a VBV ceiling tied to the source's own video
# bitrate so a grainy film cannot spend 3x the source while a clean one stays
# close to 1x.
#
# History, measured on a 30s 1080p segment of Shoplifters (source 2149 kbps):
#   v2.11.0 set h264_vaapi ICQ 30 to stop exports ballooning; it spent 812 kbps
#   (0.35x the source) and SSIM 0.980 against the source: posted clips looked
#   degraded.  x264 CRF 19 at the same 30s costs 20s (vs 4s on VAAPI) and lands
#   at 2315 kbps (1.08x) with SSIM 0.9923; a grainy B&W film (A Face in the
#   Crowd, 2150 kbps) lands at 2979 kbps (1.39x) with 0.9895. VAAPI stays for
#   hardware DECODE (it saved 13% of the wall time) but no longer encodes: at
#   equal size Haswell's encoder is ~0.002 SSIM behind x264 and needs 20% more
#   bits for the same score. Full ladders: docs/audits/2026-12-28-clip-quality.md
# `naming.ENCODE_TAG` names the CRF in the filename (the clip cache is keyed on
# it); a test asserts they agree, so bump both together.
ENCODE_CRF = "19"
ENCODE_PRESET = "veryfast"
ENCODE_MAXRATE_FACTOR = 1.8    # ceiling, x the source's own video bitrate
ENCODE_BUFSIZE_FACTOR = 3.6


def vaapi_available() -> bool:
    """True if a VAAPI render node is present in the container."""
    if config.env("DISABLE_VAAPI") == "1":
        return False
    return os.path.exists(VAAPI_DEVICE)


def clip_is_playable(path: Path) -> bool:
    """True only if ffprobe reports a positive duration.

    Existence and non-zero size are not enough: with -movflags +faststart the
    moov atom is written last, so an interrupted encode leaves a file that
    exists, has bytes, and no player can open.
    """
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        return float((out.stdout or "").strip() or 0) > 0
    except Exception:
        return False


def finalize_clip(filename: str, part_path: Path, output_path: Path,
                   rc: int, err_tail: str) -> None:
    """Promote a verified .part to the served name, or record a failure."""
    existing = clip_jobs.get(filename, {})
    started = existing.get("started_at", time.time())
    # Carried through the rewrite: the encoder tier is what makes an encode
    # duration explicable (9s on VAAPI, 130s on libx264), and the job dict is
    # replaced here.
    tier = existing.get("tier")
    ok = (rc == 0 and part_path.exists() and part_path.stat().st_size > 0
          and clip_is_playable(part_path))
    if ok:
        try:
            os.replace(part_path, output_path)
        except OSError as e:
            ok = False
            err_tail = f"{err_tail}\ncould not move into place: {e}"
    if ok:
        clip_jobs[filename] = {"progress": 1.0, "done": True, "error": None,
                               "state": "done",
                               "started_at": started, "tier": tier}
        return
    try:
        part_path.unlink()
    except OSError:
        pass
    clip_jobs[filename] = {"progress": 0.0, "done": True,
                           "state": "error",
                           "error": ffmpeg_error(rc, err_tail),
                           "started_at": started, "tier": tier}


codec_cache: dict[tuple, str] = {}


def probe_video_codec_sync(path: str) -> str:
    """Return the source's primary video codec name via ffprobe (blocking)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=30,
        )
        return (out.stdout or "").strip().lower()
    except Exception:
        return ""


async def probe_video_codec(path: str) -> str:
    """Codec probe that never blocks the event loop, memoised per file version.

    A synchronous ffprobe here stalled every other request for the probe's
    duration (measured 0.34s warm on a 3.3GB file, worse cold or while Plex
    reads the same spindle).
    """
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
    except OSError:
        return ""
    if key in codec_cache:
        return codec_cache[key]
    name = await asyncio.to_thread(probe_video_codec_sync, path)
    codec_cache[key] = name
    return name


bitrate_cache: dict = {}


def probe_video_bitrate_sync(path: str) -> int:
    """The source's video bitrate in kbps (0 when the container omits it)."""
    for args in (["-show_entries", "stream=bit_rate"],
                 ["-show_entries", "format=bit_rate"]):
        try:
            out = subprocess.run(
                ["ffprobe", "-v", "error"] +
                (["-select_streams", "v:0"] if "stream=" in args[1] else []) +
                args + ["-of", "csv=p=0", path],
                capture_output=True, text=True, timeout=30,
            )
            raw = (out.stdout or "").strip().splitlines()
            if raw and raw[0].strip().isdigit() and int(raw[0]) > 0:
                return int(raw[0]) // 1000
        except Exception:
            continue
    return 0


async def probe_video_bitrate(path: str) -> int:
    """Bitrate probe, memoised per file version like probe_video_codec."""
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
    except OSError:
        return 0
    if key in bitrate_cache:
        return bitrate_cache[key]
    kbps = await asyncio.to_thread(probe_video_bitrate_sync, path)
    bitrate_cache[key] = kbps
    return kbps


def build_clip_cmd(
    file_path: str, start_sec: float, duration: float,
    output_path: str, vf: str, meta_args: list,
    use_vaapi: bool, hw_decode: bool,
    audio_track: int | None = 0,
    maxrate_kbps: int | None = None,
) -> list[str]:
    """Assemble the ffmpeg command for one clip.

    The video always encodes with libx264 (see the Quality note above).
    use_vaapi: a VAAPI render node exists, so the source can be DECODED on the
    iGPU when hw_decode is true (the frames are downloaded to system memory
    before the filter chain and the CPU encoder).
    hw_decode: the source codec is one the Haswell iGPU can decode.
    audio_track: which audio stream to encode, or None for a source that has
    no audio at all (`-an`).
    maxrate_kbps: VBV ceiling for the CRF encode, normally
    ENCODE_MAXRATE_FACTOR x the source's video bitrate; None leaves CRF
    uncapped.
    """
    cmd: list[str] = ["ffmpeg"]
    vf_full = vf

    if use_vaapi and hw_decode:
        cmd += ["-init_hw_device", f"vaapi=va:{VAAPI_DEVICE}", "-filter_hw_device", "va",
                "-hwaccel", "vaapi", "-hwaccel_output_format", "vaapi"]
        # Frames come back to system memory before the filter chain: the
        # encoder is the CPU's libx264, so there is nothing to upload to.
        vf_full = f"hwdownload,format=yuv420p,{vf}"

    cmd += ["-y", "-v", "error", "-ss", str(start_sec), "-t", str(duration),
            "-i", file_path, "-vf", vf_full]

    # -pix_fmt is not optional: libx264 inherits the source bit depth, so a
    # 10-bit source produced a High 10 / yuv420p10le MP4 that QuickTime, Safari
    # and X/Twitter all refuse to play.
    cmd += ["-c:v", "libx264", "-preset", ENCODE_PRESET, "-crf", ENCODE_CRF,
            "-pix_fmt", "yuv420p"]
    if maxrate_kbps:
        cmd += ["-maxrate", f"{maxrate_kbps}k",
                "-bufsize", f"{int(maxrate_kbps * ENCODE_BUFSIZE_FACTOR / ENCODE_MAXRATE_FACTOR)}k"]

    if audio_track is None:
        # The source has no audio stream. `-map 0:a:0` would make ffmpeg exit
        # with "Stream map '0:a:0' matches no streams" and no clip would ever
        # render, which is how silent films failed before this branch existed.
        cmd += ["-an"]
    else:
        # Audio is always re-encoded: AC-3/DTS/TrueHD sources are common here
        # and every mobile player (and X) wants AAC.
        cmd += ["-c:a", "aac", "-b:a", "128k",
                "-map", "0:v:0", "-map", f"0:a:{audio_track}"]
    # Do NOT copy the source's chapters: ffmpeg keeps their absolute
    # timestamps, so a 78s clip of a 2h40m film gets a chapter track ending
    # at ~1182s and players report the clip as ~19:42 long.
    cmd += ["-map_chapters", "-1"]
    # Moov atom up front: the clip starts playing without a full download
    # (matters for the preview player and for social uploads).
    cmd += ["-movflags", "+faststart"]
    cmd += ["-progress", "pipe:2"]
    # Explicit muxer: ffmpeg infers it from the extension, and the temp
    # name ends in ".part", which it cannot map (exits 234 Invalid argument).
    cmd += ["-f", "mp4"]
    cmd += meta_args
    cmd.append(str(output_path))
    return cmd


def scale_filter(vertical: bool) -> str:
    """The geometry filter: a 9:16 centre crop for social, else up to 1920 wide.

    The width is a *ceiling*, not a target: 31 of 60 sampled sources are
    narrower than 1920 (9 below 720p), and `scale=1920:-2` upscaled all of
    them. A 1280x720 source exported at 5.37 Mbps instead of 2.56 for the same
    picture. `trunc(min(1920,iw)/2)*2` keeps the result even (h264 needs even
    dimensions) and leaves anything at or above 1920 untouched.

    The vertical branch still fills 1080x1920 on purpose: that canvas is the
    delivery format for 9:16, and the crop is ~607x1080 out of a 1080p source
    before it is scaled up, so capping it there would ship 607-wide verticals.
    Vertical exports from sub-1080p sources are rare here (3 of 136 clips); if
    that changes, cap that upscale against the source height as well.
    """
    if vertical:
        return "crop=ih*9/16:ih:(iw-ow)/2:0,scale=1080:1920"
    return "scale=w='trunc(min(1920,iw)/2)*2':h=-2"


def meta_args(meta: dict | None) -> list[str]:
    """`-metadata` pairs for the clip, from Plex's film or episode dict."""
    args: list[str] = []
    if not meta:
        return args
    title = meta.get("title", "")
    if meta.get("type") == "episode" and meta.get("show_title"):
        args.extend(["-metadata", f"title={meta['show_title']} - {title}"])
        args.extend(["-metadata", f"show={meta['show_title']}"])
        args.extend(["-metadata", f"season_number={meta.get('season', '')}"])
        args.extend(["-metadata", f"episode_id={meta.get('episode', '')}"])
    elif title:
        args.extend(["-metadata", f"title={title}"])
    if meta.get("year"):
        args.extend(["-metadata", f"date={meta['year']}"])
    args.extend(["-metadata", "comment=Clipped with Scenester"])
    return args


def gif_vf(vf_chain: list[str], vertical: bool) -> str:
    """The GIF pipeline: a 480-wide scale, then the clip's own filters, then the
    palette pair. GIF output never touches VAAPI."""
    scale = "scale=480:-2"
    if vertical:
        scale = "crop=ih*9/16:ih:(iw-ow)/2:0,scale=480:-2"
    return (",".join([scale] + vf_chain[1:])
            + ",fps=15,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")


async def clip_impl(
    filename: str,
    file_path: str,
    start_sec: float,
    duration: float,
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    fmt: str = "mp4",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
    caption_highlight: str = "yellow",
    caption_motion: str = "none",
):
    """Build and run the ffmpeg command for one clip, writing clip_jobs.

    Optionally embeds metadata, burns in word-chunked captions from the
    media's subtitle file, and crops to vertical 9:16 for social media.
    Exceptions are NOT caged here — _run_ffmpeg_clip wraps this call.
    """
    output_path = config.CLIPS_DIR / filename
    # Encode to <name>.part and rename only after verification.
    part_path = config.CLIPS_DIR / (filename + ".part")

    tmp_sub: Path | None = None
    vf_chain: list[str] = [scale_filter(vertical)]

    # ── Caption burning from the sidecar subtitle file ──────────────
    # The cue clipping, timing and the whole ASS document (style line included)
    # live in captions.caption_burn() so they can be asserted without an
    # encode; this keeps only the file and the ordering. The burn file is ASS
    # because ffmpeg's force_style reads Alignment in legacy SSA numbering.
    if subtitle_path and os.path.isfile(subtitle_path):
        entries = captions.parse_srt(subtitle_path)
        if entries:
            ass = captions.caption_burn(
                entries, start_sec, duration, words_per_chunk,
                caption_color, caption_position, caption_size, caption_style,
                caption_highlight, caption_motion,
            )
            if ass:
                tmp_sub = config.CLIPS_DIR / f".caption_{filename}.ass"
                tmp_sub.write_text(ass, encoding="utf-8")
                vf_chain.append(f"subtitles={tmp_sub}")

    vf = ",".join(vf_chain) if vf_chain else "scale=1920:-2"

    # Build metadata for MP4 embedding
    metadata_args = meta_args(meta)

    # ── Decode and encode tiers ───────────────────────────────────────
    # libx264 encodes every clip (see the Quality note at the top of the file).
    # VAAPI is used for DECODE when the source codec is one the iGPU can decode
    # (measured: 13% less wall time); anything else decodes on the CPU. A
    # hardware-decode run that fails is retried on the CPU path.
    use_vaapi = fmt != "gif" and vaapi_available()
    hw_decode = False
    if use_vaapi:
        codec = await probe_video_codec(file_path)
        hw_decode = codec in VAAPI_DECODE_OK
    src_kbps = await probe_video_bitrate(file_path) if fmt != "gif" else 0
    maxrate_kbps = (int(src_kbps * ENCODE_MAXRATE_FACTOR)
                    if src_kbps > 0 else None)
    # Recorded on the job so the duration metric can be labelled by tier without
    # the encoder path having to know about metrics.
    tier = "gif" if fmt == "gif" else ("hwdec" if hw_decode else "cpu")
    if filename in clip_jobs:
        clip_jobs[filename]["tier"] = tier

    async def _run_async(cmd: list[str]) -> tuple[int, str]:
        """Execute ffmpeg, stream progress into clip_jobs, return (rc, errors).

        ffmpeg runs with `-v error`, so stderr carries progress key=value lines
        plus any real error text. Keep the non-progress lines: without them a
        failed encode reached the user as "ffmpeg exited with code 1" with no
        hint of what broke.
        """
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stderr=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
        )
        # Registered so a shutdown or a cancel can terminate it: cancelling the
        # asyncio task raises CancelledError inside the await and would otherwise
        # leave ffmpeg running (and appending to its .part) until the container
        # dies. Keyed by filename so a cancel kills only the job it names.
        ACTIVE_ENCODES[proc] = filename
        try:
            return await asyncio.wait_for(_pump(proc), encode_deadline(duration))
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except (ProcessLookupError, OSError):
                pass
            return 124, (f"encode exceeded {int(encode_deadline(duration))}s "
                         f"and was killed")
        finally:
            ACTIVE_ENCODES.pop(proc, None)

    async def _pump(proc) -> tuple[int, str]:
        tail: list[str] = []
        last_progress = 0.0
        current = 0.0

        async def _drain() -> None:
            nonlocal current, last_progress
            async for line in proc.stderr:
                decoded = line.decode("utf-8", errors="ignore")
                # One parser for both pumps (beats._run_pass has the other):
                # it reads out_time_us= (and out_time_ms= as a fallback) and
                # refuses the final N/A block.
                secs = beats.progress_seconds(decoded)
                if secs is not None:
                    current = secs
                if secs is not None and duration > 0:
                    pct = min(current / duration, 0.99)
                    if pct > last_progress:
                        last_progress = pct
                        job = clip_jobs.get(filename)
                        if job is not None:
                            job["progress"] = pct
                elif decoded.strip() and not PROGRESS_LINE.match(decoded):
                    tail.append(decoded.rstrip())
                    del tail[:-20]

        # Generous but finite: a hung encode must not hold a semaphore slot
        # (and a polling client) forever.
        timeout = max(180.0, duration * 20)
        try:
            await asyncio.wait_for(_drain(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, f"encode timed out after {timeout:.0f}s"
        await proc.wait()
        rc = proc.returncode if proc.returncode is not None else 1
        return rc, "\n".join(tail)

    if fmt == "gif":
        # ── GIF output: standalone palette pipeline, no VAAPI ─────────
        gif_filter = gif_vf(vf_chain, vertical)
        gif_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", str(start_sec), "-t", str(duration),
            "-i", file_path,
            "-vf", gif_filter,
            "-loop", "0",
            "-map", "0:v:0",
            "-progress", "pipe:2",
            "-f", "gif",
            str(part_path),
        ]
        rc, err_tail = await _run_async(gif_cmd)

        # Clean up the temp subtitle file
        if tmp_sub and tmp_sub.exists():
            try:
                tmp_sub.unlink()
            except OSError:
                pass

        finalize_clip(filename, part_path, output_path, rc, err_tail)
        return

    cmd = build_clip_cmd(
        file_path, start_sec, duration, str(part_path), vf, metadata_args,
        use_vaapi=use_vaapi, hw_decode=hw_decode,
        audio_track=audio_track, maxrate_kbps=maxrate_kbps,
    )
    rc, err_tail = await _run_async(cmd)

    # Hardware decode failed (driver hiccup, odd stream)? Retry on the CPU.
    if rc != 0 and hw_decode:
        cmd_fallback = build_clip_cmd(
            file_path, start_sec, duration, str(part_path), vf, metadata_args,
            use_vaapi=False, hw_decode=False,
            audio_track=audio_track, maxrate_kbps=maxrate_kbps,
        )
        rc, err_tail = await _run_async(cmd_fallback)
        # The duration metric must attribute a fallback encode to the tier that
        # actually produced the file, not the one that was attempted.
        tier = "cpu"
        if filename in clip_jobs:
            clip_jobs[filename]["tier"] = tier

    # Clean up the temp subtitle file
    if tmp_sub and tmp_sub.exists():
        try:
            tmp_sub.unlink()
        except OSError:
            pass

    finalize_clip(filename, part_path, output_path, rc, err_tail)


def finish_encode_metrics(filename: str, elapsed: float) -> None:
    """Record one encode against its tier.

    Called from a finally, so an exception or a cancellation cannot make an
    encode invisible in the numbers.
    """
    job = clip_jobs.get(filename) or {}
    tier = job.get("tier") or "unknown"
    result = "error" if job.get("error") else "ok"
    metrics.met_hist(metrics.MET_CLIP_S, tier, metrics.S_BUCKETS).observe(elapsed)
    metrics.met_inc(metrics.MET_CLIP_TOTAL, (tier, result))
    eventlog.log("encode.finished", job=filename, tier=tier, result=result,
        state=job.get("state"), seconds=round(elapsed, 2), error=job.get("error"))


async def run_ffmpeg_clip(
    filename: str,
    file_path: str,
    start_sec: float,
    duration: float,
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    fmt: str = "mp4",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
    caption_highlight: str = "yellow",
    caption_motion: str = "none",
):
    """Run a clip and mark clip_jobs done on completion OR unexpected error.

    The try/except ensures a failed run (e.g. ffmpeg missing) marks the job
    done-with-error so the client's poll terminates instead of timing out.
    The semaphore keeps a burst of export taps from starting N concurrent
    x264/VAAPI encodes on a 4-core box; extra jobs queue (progress stays at 0
    until they reach the encoder).

    The queue is counted, not just the running encodes: `scenester_clip_queue_
    depth` and `scenester_clip_wait_seconds` are the two numbers that explain a
    client sitting at 0% with no ETA, which is what a semaphore looks like from
    outside until something measures the wait.
    """
    accepted = time.time()
    clip_jobs[filename] = {"progress": 0.0, "done": False, "error": None,
                           "state": "queued", "started_at": accepted}
    CLIP_QUEUE[filename] = accepted
    metrics.CLIP_WAITING += 1
    try:
        await CLIP_SEM.acquire()
    except asyncio.CancelledError:
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted}
        raise
    finally:
        metrics.CLIP_WAITING -= 1
        CLIP_QUEUE.pop(filename, None)
    metrics.MET_CLIP_WAIT.observe(time.time() - accepted)
    metrics.CLIP_RUNNING += 1
    if filename in clip_jobs:
        clip_jobs[filename]["state"] = "running"
    eventlog.log("encode.started", job=filename, seconds=duration,
        waited=round(time.time() - accepted, 2),
        queue_depth=len(CLIP_QUEUE), running=metrics.CLIP_RUNNING, mode="single")
    _encode_started = time.perf_counter()
    try:
        await clip_impl(
            filename, file_path, start_sec, duration, meta, subtitle_path,
            vertical, words_per_chunk, caption_color, caption_position, fmt,
            audio_track, caption_size, caption_style, caption_highlight,
            caption_motion,
        )
    except asyncio.CancelledError:
        # A cancel is a decision, not a fault: record the reason for the client
        # that asked for it, then let the cancellation finish unwinding.
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted}
        raise
    except Exception as e:
        clip_jobs[filename] = {"progress": 0.0, "done": True, "state": "error",
                               "error": str(e), "started_at": accepted}
    finally:
        metrics.CLIP_RUNNING -= 1
        CLIP_SEM.release()
        finish_encode_metrics(filename, time.perf_counter() - _encode_started)


def probe_duration_sec(path: Path) -> float:
    """Duration in seconds via ffprobe, or 0.0 when it cannot be read."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return float((out.stdout or "").strip() or 0)
    except Exception:
        return 0.0


async def concat_segments(
    filename: str, segments: list[Path], part_path: Path,
) -> tuple[int, str]:
    """Stitch encoded segments into one file with the concat demuxer.

    Stream copy first: every segment came from the same encoder with the same
    parameters and the same source, so a copy is exact and instant. If the
    total duration does not match the sum of the parts (one segment falling
    back to libx264 changes the SPS mid-list), it re-encodes instead of serving
    a file that is truncated or unplayable.

    Returns (rc, error tail) in the same shape _finalize_clip expects.
    """
    list_path = config.CLIPS_DIR / f".concat_{filename}.txt"
    try:
        list_path.write_text(
            "".join(f"file '{p.name}'\n" for p in segments), encoding="utf-8",
        )
    except OSError as e:
        return 1, f"could not write concat list: {e}"

    expected = sum(probe_duration_sec(p) for p in segments)
    attempts = [
        # -c copy (fast path)
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_path), "-c", "copy", "-map_chapters", "-1",
         "-movflags", "+faststart", "-f", "mp4", str(part_path)],
        # full re-encode fallback
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(list_path), "-c:v", "libx264", "-preset", "fast",
         "-crf", ENCODE_CRF, "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
         "-map_chapters", "-1", "-movflags", "+faststart", "-f", "mp4",
         str(part_path)],
    ]
    rc, tail = 1, ""
    for cmd in attempts:
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stderr=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
            )
            _, err = await asyncio.wait_for(
                proc.communicate(), timeout=max(120.0, expected * 10),
            )
            rc = proc.returncode if proc.returncode is not None else 1
            tail = (err or b"").decode("utf-8", errors="ignore").strip()
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            rc, tail = 124, "concat timed out"
        if rc == 0 and expected > 0:
            got = probe_duration_sec(part_path)
            if got <= 0 or abs(got - expected) > max(1.0, expected * 0.02):
                rc = 1
                tail = f"concat produced {got:.1f}s, expected {expected:.1f}s"
        if rc == 0:
            break
        try:
            part_path.unlink()
        except OSError:
            pass
    try:
        list_path.unlink()
    except OSError:
        pass
    return rc, tail


async def run_ffmpeg_multi(
    filename: str,
    file_path: str,
    ranges: list[tuple[float, float]],
    meta: dict | None = None,
    subtitle_path: str | None = None,
    vertical: bool = False,
    words_per_chunk: int = 3,
    caption_color: str = "white",
    caption_position: str = "bottom",
    audio_track: int | None = 0,
    caption_size: str = "medium",
    caption_style: str = "outline",
    caption_highlight: str = "yellow",
    caption_motion: str = "none",
):
    """Render an ordered list of ranges into one stitched clip.

    Each range goes through the single-clip path unchanged (so captions are
    sliced and re-timed per segment, and the VAAPI tiers and their libx264
    fallback apply per segment), then the pieces are concatenated in the order
    given. Segment files are dot-prefixed so they never surface in the clips
    gallery, and they are removed whether the cut succeeds or not.
    """
    accepted = time.time()
    clip_jobs[filename] = {"progress": 0.0, "done": False, "error": None,
                           "state": "queued", "started_at": accepted,
                           "tier": "multi"}
    segments: list[Path] = []
    CLIP_QUEUE[filename] = accepted
    metrics.CLIP_WAITING += 1
    try:
        await CLIP_SEM.acquire()
    except asyncio.CancelledError:
        if not (clip_jobs.get(filename) or {}).get("done"):
            clip_jobs[filename] = {"progress": 0.0, "done": True,
                                   "state": "cancelled", "error": "cancelled",
                                   "started_at": accepted, "tier": "multi"}
        raise
    finally:
        metrics.CLIP_WAITING -= 1
        CLIP_QUEUE.pop(filename, None)
    metrics.MET_CLIP_WAIT.observe(time.time() - accepted)
    metrics.CLIP_RUNNING += 1
    if filename in clip_jobs:
        clip_jobs[filename]["state"] = "running"
    eventlog.log("encode.started", job=filename, ranges=len(ranges),
        waited=round(time.time() - accepted, 2),
        queue_depth=len(CLIP_QUEUE), running=metrics.CLIP_RUNNING, mode="multi")
    _encode_started = time.perf_counter()
    try:
        n = len(ranges)
        for i, (s, e) in enumerate(ranges):
            seg_name = f".seg{i}_{filename}"
            await clip_impl(
                seg_name, file_path, s, e - s, meta, subtitle_path,
                vertical, words_per_chunk, caption_color, caption_position,
                "mp4", audio_track, caption_size, caption_style,
                caption_highlight, caption_motion,
            )
            job = clip_jobs.pop(seg_name, None)
            if job and job.get("error"):
                raise RuntimeError(f"range {i + 1}: {job['error']}")
            seg = config.CLIPS_DIR / seg_name
            if not seg.exists() or seg.stat().st_size == 0:
                raise RuntimeError(f"range {i + 1} did not encode")
            segments.append(seg)
            # Segment boundary progress only: each piece is a few seconds of
            # encode, so per-frame progress inside a cut buys nothing.
            clip_jobs[filename]["progress"] = round(0.9 * (i + 1) / n, 3)

        part_path = config.CLIPS_DIR / (filename + ".part")
        rc, tail = await concat_segments(filename, segments, part_path)
        finalize_clip(filename, part_path, config.CLIPS_DIR / filename, rc, tail)
    except Exception as e:
        clip_jobs[filename] = {"progress": 0.0, "done": True,
                               "error": str(e), "started_at": time.time(),
                               "tier": "multi"}
    finally:
        metrics.CLIP_RUNNING -= 1
        CLIP_SEM.release()
        finish_encode_metrics(filename, time.perf_counter() - _encode_started)
        for p in segments:
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass


def queue_summary() -> dict:
    """Admission load for /healthz: waiting, running, capacity, oldest wait."""
    return {
        "waiting": len(CLIP_QUEUE),
        "running": metrics.CLIP_RUNNING,
        "capacity": config.CLIP_QUEUE_MAX,
        "oldest_wait_seconds": (round(time.time() - min(CLIP_QUEUE.values()), 1)
                                if CLIP_QUEUE else None),
    }


def pending_tasks() -> list:
    """Encode tasks a shutdown must cancel."""
    return [t for t in clip_tasks.values() if not t.done()]


def interrupt_jobs(reason: str) -> int:
    """Mark unfinished jobs done-with-error so a poller gets a reason, not 0%."""
    interrupted = 0
    for job in clip_jobs.values():
        if not job.get("done"):
            job["done"] = True
            job["error"] = reason
            interrupted += 1
    return interrupted

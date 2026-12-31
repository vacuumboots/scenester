# Review: the beat index (v1.3.0)

Written to be read by someone deciding whether this change is any good. It covers
what shipped, the decisions behind it, the evidence, and what I would attack
first if I were reviewing it. Everything below was measured on the machines
named, not estimated.

Scope: `0db2254..d05e7e1` (five commits), `backend/beats.py` (new, 467 lines),
`backend/main.py` (+119, -3), `frontend/index.html` / `app.js` / `style.css`
(+434), `tests/test_beats.py` (new, 33 tests), and the docs.

## The problem it solves

A film has about 240 camera cuts in ten minutes and the player offers one way to
find one: drag the playhead and guess. That drag is the only precision gesture
in the app, and the owner clips from a phone with limited fine motor control, so
it is the one gesture the product should not depend on. The beat index replaces
it with a grid of pictures: the film's shots, grouped into places, each a tap
target that seeks there and marks both edges of the clip.

## What ships

- `backend/beats.py`: three ffmpeg passes over the source file, then grouping in
  plain Python. No numpy, no OpenCV, no PySceneDetect, no model weights.
- `GET /api/beats/{media_id}?preset=` and `POST /api/beats/{media_id}` with a
  `none` / `building` / `ready` contract and a progress percentage.
- `{CACHE_DIR}/beats/{media_id}.json`, written atomically, keyed by source size
  and mtime, expired by the existing daily cache prune.
- A `Beats` panel after Lines in the editor: 72 px rows, thumbnail, timecode,
  length, first subtitle line, `+` to append the beat to the cut tray.
- Three granularity presets that re-merge from the cached index in memory.

## Decisions worth arguing with

**Three passes, not one.** The first implementation decoded the video once and
split it three ways with `filter_complex`. On the first 1080p film the kernel
killed it: 2.7 GB RSS against a 3 GB cgroup limit, `[out_#0:0] 100 buffers
queued`. A null output does not drain as fast as the decoder fills it, and three
of them plus a stdout pipe compound each other. The fix costs one extra decode
(37 s instead of 19 s on the Mac for an 11.5-minute episode) and holds one frame
in memory at a time. The alternatives I rejected: capping the frame pipe with a
bounded reader (still three outputs queued, just slower to notice), and scaling
the whole graph down to 480p (changes the descriptors that the contact-sheet
review validated).

**ffmpeg's scene score instead of PySceneDetect.** The prototype measured 16.7x
realtime with an adaptive detector. ffmpeg's own score runs at 7x per decode on
the host and needs nothing added to a 642 MB image. It finds 182 cuts on the
reference episode against the prototype's 155, and the merge absorbs the
difference because a beat is 30 seconds at minimum. What is lost: adaptive
detection is better on gradual transitions, and I have not measured that gap on
content with fades into and out of shots.

**The index stores measurements, not conclusions.** Shots, descriptors, pauses,
fades and subtitle lines are stored; beats are re-merged per request. That is
what makes the presets free and what lets the grouping be re-tuned without
another decode of every film. The cost is an index that carries 192 integers per
shot: 21 KB for a 31-shot film, 115 KB for a 182-shot episode.

**Minimum beat of 30 s, not 20.** The contact sheet showed 20 s splitting one
living room at every conversational pause. 30 s trades that for fewer, longer
beats, which is what the review of the sheet actually preferred, and it
reproduces the reviewed count exactly on the prototype's descriptors.

## Evidence

| What | Result | Where measured |
| --- | --- | --- |
| Test suite | 143 passing (33 new), 0.3 s | local venv; re-run in `python:3.12-slim` |
| 11.5-min 1080p episode, whole index | 37 s, 182 shots, 14 pauses, 5 fades | M1 Max |
| Same episode, presets | fewer 12 / default 17 / more 20, medians 47.5 / 34.5 / 33.1 s | M1 Max |
| 10.7-min 1080p film, whole index | 196 s, 31 shots, 11 beats, 21 KB index | plexy-1, 4 cores, spinners |
| Cached index, any preset | instant, no decode | live instance |
| Progress poll during a build | 1, 4, 10, 21, 36, 58, 72, 87, then `ready` | live instance |
| Panel, live DOM | 11 rows with thumbnails, `1:54` durations; tapping row 2 marked `0:39 → 2:33 · 113.9s` | headless Chrome against a same-origin harness |
| Reviewed grouping reproduced | 17 beats, median 40.0 s on the prototype's stored descriptors | local, `merge_beats` only |

Two negative results are part of the evidence. The film above has 31 cuts at
threshold 0.30 and 59 at 0.10, measured inside the container, so its 11 beats are
the content and not a broken scan. And the films used for this check had no
sidecar `.srt`, so beat captions have never been
exercised against real subtitle files (the unit tests cover `attach_lines`, the
UI covers an empty line, the combination is untested).

## What was not verified

- **Subtitle captions on a real film.** The titles used for this check had no sidecar
  `.srt`. Untested end to end, not just rare.
- **A two-hour film.** The largest sample is 11.5 minutes. Peak memory should be
  unchanged (the consumer holds one frame, descriptors are 192 bytes per sampled
  frame and the index keeps only shot starts), but I have not run one.
- **Cut detection quality on fades.** The grouping uses fades as a boundary, but
  whether ffmpeg's scene score fires on a slow dissolve is not measured.
- **A second film queued behind a build.** `BEAT_CONCURRENCY` is 1, so a POST for
  film B while A is building creates a task that waits on the semaphore and
  reports `building` at 0%. Correct, and invisible to the user.

## Risks and costs a reviewer should price in

- **Scan time on this host is the headline cost.** 196 s for ten minutes of film
  is roughly 30 minutes for a feature. It is a one-time background build with a
  percentage on screen, but on a 4-core box that also transcodes for Plex it is
  real load. Mitigations I would measure before shipping: decode at 360p for
  detection and sampling, or build overnight.
- **Nothing cancels a build.** A mis-tap on a two-hour film commits the host for
  half an hour. The task is tracked and the semaphore is bounded, so it cannot
  stack, but there is no way to stop one.
- **Cache growth is bounded by the prune, not by policy.** A large library at
  21-115 KB per film is on the order of tens to a few hundred MB, expired after 14 days untouched. Fine on a 10 TB host,
  worth a number here rather than a shrug.
- **Staleness is size + mtime.** A file replaced with identical size and mtime
  would serve stale beats. The realistic path (re-import, re-encode) changes
  mtime.
- **The panel is not lazy for the whole library.** Opening a film fires one GET;
  nothing is prebuilt, so the first view of every film is a build prompt.

## What I would attack first, in order

1. **Cancel a build.** `DELETE /api/beats/{id}` that cancels the tracked task and
   kills the running ffmpeg. Cheap, and the absence is a real trap for an owner
   who taps by accident.
2. **Make faster scan a measured option, not a guess.** Re-run the index on the
   same film with detection and sampling at 360p and compare shot counts and beat
   boundaries to the 1080p run. If boundaries hold, the cost of the feature drops
   with the resolution.
3. **Subtitle coverage.** Many titles in this library have no sidecar `.srt`. Reading
   embedded subtitle streams through ffmpeg (one pass, or a cached sidecar) makes
   beat captions real and closes the same gap as the `.ass` item in P2. Two
   roadmap items, one piece of work.
4. **Queue visibility.** If a second film is waiting on the semaphore, say so in
   the panel instead of showing 0% indefinitely.
5. **Prebuild on first open, behind a decision.** Auto-starting the build for a
   film you merely opened costs 2-30 minutes of host CPU per film. Not worth it
   without a way to make the first one invisible.

## Questions a hostile review would ask

- *Why is a 240-cut drama reduced to 17 buttons rather than 240?* Because 240
  ticks are unreadable and untappable, and the contact sheet showed that at
  13-17 per ten minutes every boundary was either a location change or a pause
  in a conversation. The presets exist because that number is content-dependent.
- *Why not the beat boundaries as ticks on the scrubber?* Same answer, and the
  owner clips with limited fine motor control: a tick every 2.5 seconds is
  neither readable nor tappable.
- *Why not a VLM to find the scenes?* Slower, invents boundaries, and needs
  weights in an image that currently ships nothing but ffmpeg.
- *Why is the build not in the request path?* It is not: POST returns 202, the
  work runs in a worker thread behind a semaphore, and the client polls a
  percentage.
- *What happens if two people open two films at once?* First build runs, second
  waits on the semaphore and reports `building`. One encode slot for beats, two
  for clips, because a beat scan is the heavier decode.

## Reproducing any of this

```
# unit tests
python -m pytest -q                       # 143 passing

# a real build (server side, no token when the gate is off)
curl -X POST  https://plexy-1.tail0c766.ts.net/scenester/api/beats/<media_id>
curl         "https://plexy-1.tail0c766.ts.net/scenester/api/beats/<media_id>?preset=more"

# what the build actually did
docker logs scenester | grep 'beat index'

# the reviewed grouping, unchanged from the prototype
python - <<'PY'
import json, sys; sys.path.insert(0, "backend"); import beats
d = json.load(open("episode-beats.json"))          # scripts/beat_preview.py --json
shots = [{"s": s["s"], "e": s["e"], "grid": [round(v*255) for v in s["grid"]]} for s in d["shots"]]
print(len(beats.merge_beats(shots, [tuple(p) for p in d["pauses"]],
                           [tuple(f) for f in d["fades"]], 0.15)))   # 17
PY
```

`scripts/beat_preview.py` remains the measurement prototype (contact sheet, one
card per beat). It is not imported by the server and not in the image.

## Open items carried forward

- `.env.bak` holds `PLEX_TOKEN` and the access secret and is committed in the
  local-only history (not on GitHub). It needs `git filter-repo
  --path .env.bak --invert-paths` before this branch is pushed anywhere, and the
  token is worth rotating regardless.
- `ROADMAP.md` P2.5 is marked shipped. The P2 defect list (multi-part films,
  `.ass` subtitles, cancellable Quick Clip, queue, metrics, frontend tests,
  accessibility) is untouched by this change, and the subtitle item is now the
  cheapest way to improve beats.

# Architecture notes

The README carries the shape of the system (a FastAPI app, ffmpeg, a bind-mounted
cache, no database). This file is for the parts where the interesting decision
is not visible from a diagram.

## Module map

```
backend/
  main.py              the FastAPI app: middleware registration, lifespan,
                       static mount, /healthz, /metrics (228 lines)
  config.py            every SCENESTER_* knob, env() and the CLIPARR_* fallback,
                       paths and cache directories
  eventlog.py          the JSON event log and its request context
  metrics.py           the Prometheus counters, histograms and the scrape text
  state.py             the shared Plex metadata TTL cache
  access.py            the shared-secret API gate
  middleware.py        access gate, request body limit, per-request timing
  housekeeping.py      cache/clip pruners and the daily prune loop
  routes_auth.py       /api/auth/* (PIN flow, unlock, logout)
  routes_library.py    /api/sessions, /api/library, /api/thumb
  routes_frames.py     /api/frame
  routes_beats.py      /api/beats/*
  routes_quotes.py     /api/quotes
  routes_media.py      /api/media/stream, /api/subtitle*
  routes_clips.py      /api/clip*, /api/download, /api/clips
  clips.py             the clip engine: ffmpeg command, VAAPI tiers, job queue
  frames.py            frame extraction cache, single-flight, beat-cover prewarm
  quotes.py            subtitle-line index (JSON) and SQLite+FTS5 store
  naming.py            clip filenames, variant suffixes, cut digests
  captions.py          SRT parsing (Blood binary), caption chunking and timing, the caption look
  beats.py             the beat index: scan passes, grouping, the cached artifact
  plex.py              Plex metadata, subtitles, audio tracks, the PIN flow
```

One home per rule. `naming.py` is the only place a filename is decided, and a
filename is the clip cache key; `captions.py` is the only place caption text and
look are decided, and both are pure functions so they can be tested without an
encode; `clips.py` owns the ffmpeg command and its encoder tiers. `main.py`
wires the app together: each route cluster is an `APIRouter` over its engine,
and every cross-module reference is qualified (`config.CLIPS_DIR`,
`metrics.met_inc`) so a rule lives and is patched in one module. The generated
schema in `tests/openapi_snapshot.json` is what proves a move changed nothing:
the same 27 paths, operation ids and route docstrings.

### Frontend modules (v2.8.0)

`frontend/static/js/` is native ES modules, loaded by one `<script
type="module">` with no bundler; `js/package.json` carries only
`{"type": "module"}` so `node --check` parses them as modules in CI.

```
  main.js      entry: init(), boot, the window surface for inline on* handlers
  store.js     shared state (S), sel and applySelection(), the selection rules
  dom.js       dom refs (setDom), qs, escHtml/escAttr, fmtTime/fmtDuration
  api.js       apiJson: fetch + ok check + json, the one shared call
  library.js   grid, title/dialogue search, sort sheet, recents, filter chips
  editor.js    open a film, in-app history, tabs, pinned-head height
  player.js    video preview, seek, play/loop, audio-track picker
  ribbon.js    film strip, overview bands, line copy
  beats.js     Moments panel: cached beat index, beat cards, cut ticks
  lines.js     Lines panel, subtitle basket, commit-to-cut
  tray.js      cut tray: ranges, preview, ordering
  export.js    export options, download, clips gallery
  sessions.js  now-playing banner, quick clip
  mobile.js    playhead marks, nudges, presets, loop, snap previews, options mirror
  auth.js      Plex PIN flow and the access-token gate
```

Two rules hold the split together. A value that more than one module assigns
lives on the `S` object exported by `store.js` (ES module bindings cannot be
reassigned from outside their module); values one module owns are exported
bindings. And the only globals are the handlers `index.html` calls inline,
listed once in `main.js`; `tests/test_frontend_modules.py` asserts the list
matches the HTML and that every relative import resolves.

---

## The beat index

**The problem.** A film is one long file and the player is a timeline. To clip
the scene you just watched you have to drag the playhead to it, and the playhead
is the only precision gesture in the app. A beat index replaces that drag with a
grid of pictures: the film's camera cuts, grouped into places, each a tap
target.

### Signals

Everything comes from ffmpeg. No model, no weights, no Python imaging library.

| Signal | How | Pass |
| --- | --- | --- |
| Shot boundaries | `select='gt(scene,0.30)'`, each selected frame printed with `pts_time` in the filter log | 1 |
| Fades | `blackdetect=d=0.4:pix_th=0.12` in the same filter chain (`blackdetect` is pass-through, so it sees every frame) | 1 |
| Colour descriptors | `fps=3,scale=160:88,format=rgb24` to raw frames on stdout; each frame collapses to an 8x8 grid of mean RGB (192 integers), which is all the merge ever needs | 2 |
| Pauses | `silencedetect=noise=-32dB:d=1.5` on the audio stream only | 3 |

The 3 fps sampling is deliberate: descriptors are only read at shot starts, and
a shot start is located to the nearest camera cut anyway. Sampling faster would
cost bytes and buy nothing; the frame *before* a cut belongs to the shot that
just ended, so the lookup rounds forward.

### Grouping

Shots are merged greedily against the running centroid of the current beat:

```
distance = mean(|centroid - shot_descriptor|) / 255      # 192 values, 0-1
boundary if (distance > threshold or pause or fade) and held >= MIN_BEAT
     or if held >= MAX_BEAT
```

Comparing each shot to the *previous* shot asks "did the view change?", which is
true at every cut. Comparing to the centroid asks "has the place changed?", which
is what a scene boundary is. `MIN_BEAT = 30s` stops the merge splitting one room
at every conversational pause; `MAX_BEAT = 150s` closes a beat nothing else
closed.

Three presets are the same arithmetic at three thresholds:

| Preset | Threshold | 11.5-min comedy episode | 10.7-min slow film |
| --- | --- | --- | --- |
| fewer | 0.20 | 12 beats, median 47.5s | n/a |
| default | 0.15 | 17 beats, median 34.5s | 11 beats, median 44.5s |
| more | 0.12 | 20 beats, median 33.1s | n/a |

Beat counts are a property of the content, not only of the threshold: the comedy
has 182 cuts in 11.5 minutes and the slow film has 31 in 10.7, so the same
setting gives a fine grid on one and a coarse grid on the other. That is the
right behaviour: a film with thirty shots does not need two hundred buttons. It
is also the reason granularity is a preset the user picks rather than a
constant chosen here.

### The index on disk

`{CACHE_DIR}/beats/{media_id}.json`, written to `.part` and `os.replace`d into
place, so a killed build never leaves a half-written index:

```jsonc
{
  "version": 1, "media_id": 53030, "generated_at": 1796800000,
  "source": {"size": 4401234567, "mtime": 1796700000},   // staleness key
  "duration": 641.4, "scan_seconds": 196.1, "scene_threshold": 0.3,
  "shots": [{"s": 0.0, "e": 21.4, "grid": [/* 192 ints */]}, ...],
  "pauses": [[12.5, 14.1], ...],
  "fades": [[152.0, 153.2], ...],
  "lines": [[63.7, "the first subtitle line inside the beat"], ...]
}
```

It stores **measurements, not conclusions**. Beats are re-merged from the
descriptors on every request, which is why switching preset is
free and why the grouping can be re-tuned later without decoding a single film
again. The index is ~115 KB for an episode; the daily cache prune expires ones
nobody opened in 14 days.

### The failure that shaped it

The first version did all four signals inside one ffmpeg, splitting the video
into three branches with `filter_complex`. On the first 1080p film it was killed
after 62 seconds of media:

```
ffmpeg: [out_#0:0] 100 buffers queued in out_#0:0, something may be wrong.
kernel: Memory cgroup out of memory: Killed process (ffmpeg),
        total-vm:4442336kB, anon-rss:2764260kB
```

The container is capped at 3 GB and ffmpeg held 2.7 GB of queued raw frames: a
downstream `-f null` branch does not drain as fast as the decoder fills it, and
three of them plus a stdout pipe compounded it. Splitting into three passes
(cuts+fades, descriptors, audio) costs one extra decode and brings the peak down
to the frame the consumer is holding. The measured cost of that safety is
visible in the README table: 19x realtime on an M1 Max, 3.3x on the 4-core host,
which for a background build with a percentage on screen is an acceptable trade
for not dying on the first feature film.

### Observability

Each pass is started with `-nostats -progress pipe:2`, so ffmpeg emits
`out_time_us=` blocks that the log pump turns into a fraction of the pass. The
passes are weighted (0.45 / 0.45 / 0.10) into a single 0-99 number, and the
percentage is monotonic by construction, so a poll during a build always moves
forward, never oscillates.

### Running politely

Every scan pass is wrapped in `nice -n 10` and `ionice -c 3`
(`beats.polite_prefix()`), because a scan reads the same spinners every frame
seek reads and ran at full priority until v2.6.3. Measured on this host during
a 135-minute film: four cold `/api/frame` requests averaged 2554 ms while an
un-niced scan ran and 1540 ms across twelve after (median 1340), with the scan
child verified at niceness 10 and I/O class `idle`. The prefix touches no
filter, threshold or option: a 20 s cut-detection slice returns the identical
cut and fades with and without it. The trade shows up as a scan about 25 %
slower while Plex is transcoding, and in the load average not moving at all,
because load counts demand and not priority. `SCENESTER_BEAT_FFMPEG_THREADS`
adds `-threads` before `-i` when set; unset leaves ffmpeg's own choice.

### Reproducing the numbers

`scripts/beat_preview.py` is the measurement prototype: it writes a contact
sheet of one card per beat so a human can answer "is each of these a scene?".
It uses PySceneDetect + OpenCV because it was written to check whether the
grouping was worth building at all; the app does not import it and the image
does not ship it.

## Logs and metrics

`docker logs` is the only trace this app has, so a line has to be machine-readable.
Every record is one JSON object on stdout with `ts`, `level`, `event` and
`version`, plus whatever fields the event carries:

    {"ts":1765...,"level":"info","event":"encode.finished","version":"2.4.0",
     "request_id":"ab12cd34ef56","route":"/api/clip","job":"Film_2014_19774_600.0-603.0.mp4",
     "tier":"vaapi","result":"ok","state":"done","seconds":1.8}

- **The request id is the spine.** The request middleware accepts `X-Request-ID`,
  generates one when it is absent, echoes it back on the response and binds it
  into a `ContextVar`. `asyncio.create_task` copies that context, so an encode
  started by a request carries the same id for its whole life:

      docker logs scenester | grep '"request_id":"ab12cd34ef56"'

  returns the request and the encode together, in one stream.
- **Events** are `request`, `request.failed`, `encode.started`,
  `encode.finished`, `encode.cancelled`, `encode.ffmpeg_failed`, `clip.rejected`,
  `beats.built`, `beats.failed`, `quotes.index_built`, `cache.pruned`,
  `clips.pruned`, `clips.swept_parts`, `clips.dir_unusable`, `shutdown`.
- **Static assets are not logged** per request: they are most of the traffic and
  none of the information.
- **`LOG_LEVEL`** (`SCENESTER_LOG_LEVEL`, default `info`) filters by level.
- Uvicorn's own access log is **off** (`--no-access-log` in the image's CMD), so
  there are not two shapes of request line; its startup and error lines remain.
- **`GET /metrics`** carries the same facts as numbers for a scraper: durations,
  queue depth, and per-route timings. It is deliberately outside the access gate,
  with bounded labels only. The two exist for different readers, and neither is
  the log.


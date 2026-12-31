# Scenester optimization audit (read-only)

Date: 2026-12-22
Build audited: v2.6.2 (`cd415bb`), live container `scenester`, 22.9 h uptime
Status: **read-only**. No code, config or container was changed. Every number
below was taken from the running system or the repo at `cd415bb`.

## TL;DR

| # | Finding | Measured cost | Fix | Effort | Gain |
|---|---|---|---|---|---|
| F1 | Beat scans run at full priority on a 4-core host | host load 11.8, `/proc/pressure/io` some 17.7 %, `/api/frame` p99 4.3 s during a scan | nice + idle I/O class for scan subprocesses | 30 min | smoother taps during scans, no throughput loss |
| F2 | Beat scan does three full decodes per film | 3.3x realtime measured; ~30 min projected for a 135 min film | hardware decode / downscale-before-scene-detect / pass merge, each measured against saved beats | 1 evening | 1.5-2x if decode-bound |
| F3 | Cold frame extraction tail | `/api/frame` p50 11 ms, p90 2.05 s, p99 4.26 s, max 4.97 s; 111 misses avg 1.36 s | single-flight dedupe; prewarm beat-start frames after a build | 1 evening | removes duplicate spawns, warms the beat panel |
| F4 | `/api/library` re-encodes and re-gzips 532 KB per load | p50 80 ms, max 1.14 s; gzip alone 46.6 ms CPU | cache the encoded, gzipped body beside the cached list | 1 h | load p50 to ~5 ms, ~60-120 ms CPU back per load |
| F5 | Quote index is a 76 MB JSON, fully materialised in RAM | 4.38 s cold load, a large library of lines as Python tuples (~300 MB of a 681 MB RSS) | SQLite + FTS5 (stdlib), or a compact blob; the same store is where embeddings belong | 1-2 evenings | boot time, ~300 MB RAM, AI-ready substrate |
| F6 | Polls and retries | `/api/sessions` 495 calls/22.9 h, no cache; 2 x 502 on `/api/thumb` from Plex | 10-15 s TTL; one retry on `fetch_image` | 1 h total | fewer Plex calls, fewer visible 502s |

## Method

- Repo read at `cd415bb` (branch `main`, matches the live container's `/healthz`
  `version: 2.6.2`).
- `GET /metrics` read from inside the container, once per container.
- `docker logs scenester` (4,695 request records over 22.9 h) parsed into
  p50/p90/p99/max per route. The logs are the evidence: the Prometheus
  histograms cover only 1 encode and 111 frame extractions in this uptime.
- Two in-container probes: `/api/library` payload size and gzip cost, and a
  timed `json.load` of `/data/cache/quotes.json` in a 1.5 GB-capped throwaway
  container.
- Host pressure and load sampled while a beat scan was running.

## Baseline (measured)

Request latency, live container, 22.9 h:

| route | n | p50 | p90 | p99 | max | total |
|---|---|---|---|---|---|---|
| `/api/frame` | 261 | 11 ms | 2050 ms | 4262 ms | 4974 ms | 155.0 s |
| `/api/thumb` | 376 | 32 ms | 412 ms | 651 ms | 2403 ms | 60.4 s |
| `/api/sessions` | 495 | 10 ms | 18 ms | 69 ms | 287 ms | 6.2 s |
| `/api/library` | 28 | 80 ms | 712 ms | 1135 ms | 1135 ms | 5.1 s |
| `/healthz` | 2733 | 1 ms | 2 ms | 3 ms | 16 ms | 3.3 s |
| `/` | 309 | 9 ms | 14 ms | 24 ms | 56 ms | 3.0 s |
| `/api/beats` | 190 | 2 ms | 20 ms | 182 ms | 340 ms | 2.6 s |
| `/api/subtitle` | 28 | 78 ms | 177 ms | 178 ms | 178 ms | 2.3 s |
| `/api/media` | 213 | 5 ms | 13 ms | 40 ms | 57 ms | 1.5 s |

Caches and counters (22.9 h):

- frame cache: 150 hits / 111 misses, miss total 151.0 s (mean 1.36 s)
- thumb cache: 371 hits / 5 misses
- clip encodes: 1 (VAAPI tier), 35.7 s; queue depth 0 throughout
- beat scans: 1 completed at 437.1 s; 1 in flight at audit time (media 2162,
  Melancholia, 135 min: 7 % at 4:41, so ~30 min projected)
- container: 681.7 MiB of 3 GiB (22 %), capped at 3 CPUs; during a scan the
  container reads 183 % CPU and the host load average is 11.83 on 4 cores
  (`/proc/pressure/cpu` some avg10 74 %, `/proc/pressure/io` some avg10 17.7 %)
- disk: `beats/` 16 MB, `frames/` 30 MB, `thumbs/` 67 MB, `quotes.json` 76 MB,
  `clips/` 4.6 GB in 136 files (clip expiry is off by default: those are the
  user's exports)
- quote cache: a large library of films and subtitle lines; cold `json.load` 4.38 s; the
  serialised entries would be 84.7 MB (4.78 s to dump)

## Findings

### F1. Beat scans run at the same priority as the requests they compete with

Evidence: the running scan's ffmpeg is a child of the container, so it shares
the cgroup (3 CPUs) with `uvicorn` and every `/api/frame` call. While it ran,
the host load was 11.83, CPU pressure `some` was 74 % and I/O pressure `some`
was 17.7 %. `/api/frame` p99 for the day is 4.26 s against a p50 of 11 ms; the
slow half of the distribution is a disk seek on the same spinners the scan is
reading sequentially.

Proposal (backend only): launch scan subprocesses through `preexec_fn` with
`os.nice(10)` and `os.sched_setscheduler`/`ionice -c 3` if available, and allow
an optional `-threads` cap via a new `SCENESTER_BEAT_FFMPEG_THREADS` knob next
to the other `_env()` settings.

Why it is first: it is the only change here that makes the app feel better
during a scan without touching throughput or output. A scan is a background job
by construction (server-side, survives tab close, one at a time); nothing about
it needs to win the disk against a tap.

Verify: start a scan, sample `/api/frame` p95 and `iostat -x` for two minutes,
compare with a scan at default priority. Pass: frame p95 during a scan under 1 s
and load average under 6. Fail: no measurable difference (then the pressure is
elsewhere and this reverts).

### F2. The beat scan decodes the film three times

`backend/beats.py`: pass 1 (`cuts`: blackdetect + scene select), pass 2
(`sample`: 3 fps raw RGB at 160x88), pass 3 (`audio`: silencedetect). Measured
3.3x realtime (196 s for a 10.7 min film) on this host, 19x on an M1 Max. The
three-pass split exists for a reason: the single-pass `filter_complex` version
was OOM-killed at 2.7 GB RSS inside the 3 GB cap, so merging passes is a memory
question first and a speed question second.

Experiments, in value order, each a standalone measurement before any commit:

1. **Hardware decode for passes 1 and 2.** `-hwaccel vaapi -hwaccel_output_format vaapi`
   offloads H.264 decode to the Haswell iGPU the encode path already uses; the
   filters stay in software. Decode is the bulk of a 3x-realtime pass. The
   green-frame defect belonged to `hwdownload` + VAAPI *encode*; a decode-only
   probe either works or fails loudly. Pass: >= 1.3x, and the beat boundaries
   identical to the saved index for the same film.
2. **Downscale before scene detection.** `select='gt(scene,0.30)'` computes its
   score on full-resolution frames. `scale=320:-1` in front of it would cut the
   per-frame work, but it moves the score distribution, so the 0.30 threshold
   and the three presets (0.20 / 0.15 / 0.12) have to be re-validated against
   the ground truth that produced them: 17 beats, median 34.5 s on the reviewed
   episode, 11 beats, median 44.5 s on the slow film. A faster scan that returns
   different beats is a regression, not a win.
3. **Merge pass 1 and pass 2** into one decode that splits into a full-res
   `select` branch and a `fps=3,scale=160:88` branch. The OOM came from three
   full-res consumers; a scaled second branch may stay inside the budget.
   Pass: peak RSS under 1.5 GB (read from `docker stats` during the run) and
   <= 0.67x wall time.
4. **SAMPLE_FPS 3 -> 2.** Descriptors are only read at shot starts, rounded
   forward, so 2 fps costs at most 0.5 s of frame-choice error. Cheap, small.

A 135 min film projects to ~30 min at today's rate and ~125 nights for the
whole library; the scan is the largest compute unit in the system, so even 1.5x
is worth an evening. `scripts/bench_encode.sh` is the pattern for proving it:
one script, both paths, one source, printed numbers.

### F3. The cold frame tail is the phone's worst wait

p50 11 ms is the cache hit. The tail (p90 2.05 s, p99 4.26 s) is the miss: an
ffmpeg spawn plus a real seek on a spinner, mean 1.36 s, and it roughly doubles
while Plex transcodes from the same drive. That is disk physics and should not
be "fixed" with a different filter graph. What can be fixed is how many times
it is paid:

- **Single-flight per `(media_id, t)`.** The strip asks for 8-16 frames, the
  beat list asks for its rows' thumbnails, and two of those can be the same
  `(id, t)` in flight at once. Today each spawns its own ffmpeg and both write
  the cache. An in-flight dict keyed on the cache filename, with a Future the
  second caller awaits, is ~20 lines and removes the duplicate work.
- **Prewarm beat-start frames after a build.** Beats are re-merged from the
  cached index on every request, so once a film is indexed the beat starts are
  known. Extracting those frames at the end of `_beat_build` (or lazily on the
  first `GET /api/beats` when the frame is missing, one at a time in the
  background) turns the beat panel's first open from N cold seeks into cache
  hits. Budget: ~17 seeks per film, a rounding error next to a 30 min scan.
- Not proposed: changing `FRAME_WIDTH` or the seek strategy. One is a visual
  change, the other is already the fast-seek form (`-ss` before `-i`).

Verify: replay a cold open through `scripts/cdp_probe.py`, count `/api/frame`
lines in `docker logs` before and after, and assert the cache-hit counter in
`/metrics` moves for the second open.

### F4. `/api/library` re-encodes the whole listing and re-gzips 532 KB on every load

Measured in-container: raw response 532 KB, gzip 98 KB, and the gzip alone cost
46.6 ms of CPU per response with `GZipMiddleware` at default level. Plus JSON
encoding on the same payload. p50 80 ms, max 1.14 s, 28 loads in 22.9 h (one
per page load, so it is paid on every fresh open).

Proposal: in `_library_cache`, keep the encoded, gzipped `bytes` beside the
list and rebuild it in `_refresh_library` (once per `LIBRARY_TTL`, already a
background refresh). The route returns `Response(body, media_type="application/json",
headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})`. Everything
that reads the cache today keeps reading the list; the new field is an
additional derived value, not a second source of truth.

Verify: `curl -s -H 'Accept-Encoding: gzip' -w '%{time_total}' .../api/library`
before and after, the gzip body byte-identical to what the middleware produced,
and the existing library tests green on the route.

### F5. The quote index is a 76 MB JSON that is fully materialised in RAM

Load 4.38 s and a large library of subtitle lines as Python tuples. It is roughly 300 MB of the
681 MiB RSS, and the 6 h TTL rebuild `stat`s the library's subtitle files on spinners
to decide they are unchanged. In exchange the warm search is fast (30 ms for a
regex scan over the in-memory index, run in a thread).

Two directions, pick after a quick prototype:

- **SQLite + FTS5 (stdlib, no new dependency).** A phrase table gives tokenised
  phrase queries, incremental updates and per-query memory, and drops the boot
  load to nothing. The cost is semantic parity: word-boundary matching, the
  2-character minimum, the per-movie cap of 3 and the global cap of 1000 are
  contract, and `tests/test_quote_cache.py` plus a parity harness over a few
  hundred recorded queries are how to prove them.
- **Keep JSON, shrink the objects.** Or only if AI is not planned (below): if
  it is, the SQLite file is the natural place to put an embeddings table
  beside the FTS5 one, which is the whole reason to do this migration at all.

### F6. Small ones

- `/api/sessions` is polled ~every 2.8 min (495 calls) and hits Plex each time;
  a 10-15 s TTL mirroring `META_TTL` removes nearly all of it (p50 10 ms, so
  the win is Plex load and variance, not user latency).
- `/api/thumb` answered 502 twice on Plex blips; `plex.fetch_image` has no
  retry. One retry after 0.2 s would have covered both.
- `/api/subtitle/{id}` re-reads and re-parses an .srt that the quote index has
  already parsed into memory (p50 78 ms). Serving the subtitle from the index,
  or disk-caching the rendered .vtt, removes a spinner read per open.

## The AI-facing view (why this is a portfolio asset)

What the system already demonstrates, and what an AI-focused interviewer can
pull on:

- **A perception pipeline with no model.** Camera cuts, fades, pauses and
  colour descriptors come from ffmpeg's own scene score, `blackdetect`,
  `silencedetect` and a 3 fps raw stream collapsed to 192 bytes per frame. 240
  cuts become ~17 tap targets per ten minutes, deterministically, no weights,
  no GPU, 3.3x realtime on 4 cores. Reaching for PySceneDetect/OpenCV was
  tried and dropped: the reference episode went from 61 s to 19 s.
- **A written boundary for a learned component.** `ROADMAP.md` (Not doing:
  semantic beats, parked): the model
  ranks candidate beat ids, it never looks at the film; beat ids back, never
  timestamps; every id validated against the index; retry once, then give up
  rather than ship a guess; off unless `SCENESTER_LLM_*` is configured;
  subtitle text only leaves the host; results cached per film keyed on subtitle
  hash, index version and prompt version, with token cost logged.
- **An evaluation protocol that can fail.** Pre-registered pass mark, blind and
  shuffled scoring, 40 taps across 5 films (including one dialogue-light film
  where the subtitles are blind), a novelty measure against the existing
  archive, and three outcomes reported (kept, skipped, never suggested). It is
  the "cheap disproof first" habit: a weekend of scoring before five UI phases.
- **Measured economics.** ~$0.002 per film at cheap-model pricing, ~4 KB cached
  per film, 5-20 s per film against 30 min+ of ffmpeg scan per film. The table
  is in `docs/HISTORY.md`.

Where an optimisation budget would buy AI capability, in order:

1. **The eval harness, before any model.** A JSONL of blind judgements plus a
   scorer. "Does the model beat no model" is the only question that decides the
   roadmap. Zero inference cost.
2. **Hybrid semantic quote search.** Paraphrase queries ("the line about the
   light going out") return nothing today because the search is a literal
   regex. Small encoder (bge-small class) on the Mac, offline, int8 384-d
   vectors beside the FTS5 table from F5; query embeds, FTS gives the exact
   matches, embeddings fill the rest. Honest budget: a large subtitle corpus at ~1k
   lines/s is ~25 min of offline encode; 384 bytes a vector is ~570 MB on disk;
   query latency on 4 CPU cores needs measuring. Start with 5 films and 50
   queries, hand-label relevance, report recall@20 against the regex baseline
   (which is 0 by construction, so report the absolute number, not the ratio).
3. **P4 LLM beat ranking**, with the thin-index failure mode visible: a
   31-shot film gives the model very little and it will still answer, so the UI
   (and the eval) must show what it was given.

What not to do, and why it reads badly: swapping the deterministic index for a
scene-detection model. It would add weights, latency and unexplainable cuts to
a component that already works at 3.3x realtime with no GPU, and the repo
already documents the measurement that settled it.

## Not worth optimising

- Cold frame seeks: 1.36 s mean on spinning disks, roughly double while Plex
  transcodes. Physics, documented, and the cache already covers the repeats.
- Library payload size: 532 KB -> 98 KB gzip is already the fix; only the
  re-encoding is waste (F4).
- Merging beat-scan passes without measuring memory: the 3 GB cap has already
  killed a 2.7 GB single-pass build once.
- `/healthz` at 2,733 calls a day and 1 ms each: that is monitoring working.

## Suggested order

| Order | Item | Done when |
|---|---|---|
| 1 | F1 scan politeness | frame p95 during a scan under 1 s, load avg under 6 |
| 2 | F4 library body cache | p50 under 20 ms, bytes identical, tests green |
| 3 | F3 single-flight + beat prewarm | no duplicate ffmpeg spawn per (id,t) in logs; beat panel cold open in cache hits |
| 4 | F6 polls and retry | session calls down >90 %, zero 502s in a week |
| 5 | F2 scan throughput experiment | >= 1.5x realtime, beat output byte-identical |
| 6 | F5 quote store + AI eval harness | cold load < 0.5 s, RSS down ~300 MB, parity harness green; eval JSONL exists before any model call |

Housekeeping noticed during the audit (not part of the findings): the review
lane `scenester-beta` is up 20 h and healthy, a beat scan for media 2162 is in
flight, and `clips/` holds 4.6 GB of the owner's exports (by design, expiry
off).

## Paste-ready resume bullets

- Audited a production FastAPI/ffmpeg pipeline end to end (structured JSON logs
  aggregated to p50/p90/p99 per route, dependency-free Prometheus metrics, host
  pressure sampling) and turned the nine routes' measurements into six ranked,
  costed optimisations, each with a pass/fail experiment rather than an opinion.
- Found a background ffmpeg scan competing with interactive requests on the
  same spinners (host load 11.8 on 4 cores, frame-extraction p99 4.26 s against
  a p50 of 11 ms) and a per-request re-encode of a 532 KB JSON payload (46.6 ms
  CPU per load), and specified the fixes and their verification.
- Designed the learned-component boundary before building one: an LLM that
  ranks candidate beat ids from a deterministic index rather than watching the
  film, validated output schema, text-only egress, per-film cached and priced
  at ~$0.002, with a pre-registered blind evaluation protocol (40 taps, three
  outcomes, a novelty measure) that can fail.

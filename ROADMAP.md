# Roadmap

Scenester is a tool I actually use to clip films out of my Plex library, not a
demo built to look like one. This roadmap is ordered by what a stranger hits
first: the repo, the README, the code, then the details.

Last updated 2026-12-30 (TV mode shipped as v2.18.0, its back navigation as
v2.18.1; P2.9 export size shipped as v2.11.0: quantiser 30, no
upscaling, encoder token in the filename; P2.7 router split shipped as v2.7.0;
P2 frontend ES modules shipped as v2.8.0, closing P2). Current state: P0 and P1
are shipped (unprivileged
container, no published port, shared-secret API gate, pinned build inputs, a
shipped compose file, a generated demo loop, a rebuilt README and tagged
releases through v2.1.0), and P3 is most of the way: the write-up is live, the
social card is committed, and what is left is a social-preview upload and one
`awesome-selfhosted` PR. The remaining work is the P2 depth items and the last
of P3; the moment-first proposal was costed on 2026-12-10 and declined on
2026-12-11, and the reasoning is kept below so it is not proposed again.

v1.2.0 shipped multi-range cuts: `POST /api/clip` takes an ordered `ranges`
list and stitches the pieces into one file, with a cut tray in the editor. That
was the one thing the tool could not do that every other clip tool could, so it
went ahead of the remaining P2 defects. 311 backend tests, CI green on every
push.

v1.2.1 to v1.2.3 finished the job for actual use: a Lines search basket, per-line
ticks in the editor with automatic merging of touching ranges, and a cut preview
that plays the tray back to back in the source player before anything is
encoded.

v1.3.0 added the beat index: one cached pass set per film turns its camera cuts
into a grid of tappable beats, so an edit can start from a picture instead of a
dragged playhead. See `docs/ARCHITECTURE.md` for the signals, the grouping and
the memory failure that shaped the design.

v2.18.0 added TV mode on the owner's request, kept deliberately quiet: a
`Movies | TV` switch on the library row opens a second tree (shows -> seasons
-> episodes) from `GET /api/tv`, never mixed into the movie listing, its count
or the quote index; 127 shows and 3,246 episodes in this library. v2.18.1 gave
the show view its own history entry so the phone's back button walks editor ->
show -> all shows -> Movies. 468 backend tests, 60 Playwright runs.

## How this is prioritised

- **P0 — liability.** Something a careful reader can find that undercuts
  everything else in the repo. Cheap to fix, expensive to be caught by.
- **P1 — first 90 seconds.** What a reviewer sees before deciding whether to
  read further. Highest signal per hour.
- **P2 — depth.** The parts an interviewer will actually probe. Real defects
  and real engineering, in the areas that show judgement.
- **P2.5 — the daily driver.** The work that changes how the tool is used, ranked
  by how much friction it removes from a real clipping session rather than by how
  it reads.
- **P3 — distribution.** Pointless before P0 and P1 are done, because it sends
  traffic at a repo that is not ready for it.

---

## Not doing: moment-first (costed 2026-12-10, declined 2026-12-11)

A proposal to turn this from "open a film, mark a range, export one clip" into
"suggest moments, review a feed, batch export" was written up, costed against
this host, and declined after a day of living with it. The reasoning, so it is
not re-proposed every few months:

- **One user, one household.** The proposal's value came from volume of output.
  The tool's job is one good clip when I want one, and that path already works.
- **It is a large change.** A suggestion layer, a review feed, a batch export
  queue and a scan scheduler, each cutting into the editor that just got
  rebuilt and reviewed on a phone.
- **I would not use it.** That is the test this roadmap applies to every item,
  and the honest answer was no.

The costs are kept because they are measured and would apply to any future
attempt at the same idea:

| Thing | Time | Storage |
|---|---|---|
| Suggesting moments for one film (subtitle text only, ~9,200 tokens) | 5-20s | ~4 KB cached |
| The same for all 2,107 films | 3-5 hours batched | ~8 MB |
| Cost per film at $0.15/$0.60 per million | - | $0.002 (mid $0.045, frontier $0.23) |
| Batch exporting 20 clips of 45s (measured 38 MB/min) | ~4 min encode, 6-8 with seeks | 0.57 GB |
| Beat-scanning the whole library (17s per film-minute on 4 cores) | ~125 nights | 0.5-1 GB |

Two items from that plan were never really about it and are still worth doing
when they come up: `compare_digest` should take encoded bytes at all four call
sites (a non-ASCII token 500s today), and an OpenAPI snapshot test would guard
any future refactor of `main.py`.

---

## P0 — Hardening (shipped 2026-11-10)

These were small, mechanical, and they removed the only things in the repo that
could read as carelessness. Done in one window, and verified on the host rather
than in a plan.

- [x] **Stop publishing the container port on every interface.** Caddy dials
      `scenester:8096` over the shared Docker network instead of
      `host.docker.internal:8096`, `-p 8096:8096` comes out of `deploy.sh`, and
      the health probe moves to `docker exec`. Both containers are already on
      the same network, so this is three edits and a Caddy reload.
- [x] **Add the API access-token layer.** `SCENESTER_ACCESS_TOKEN` compared with
      `hmac.compare_digest` on `/api/*`, exempting `/api/auth/*`. The PIN flow
      also needs binding to the client that opened it, so a stranger cannot
      create a PIN and approve it with their own Plex account.
- [x] **Non-root.** `scenester` user in the image, `chown` of `CLIPS_DIR` and
      `/data`, `--user`, `--cap-drop=ALL`,
      `--security-opt=no-new-privileges`, keeping only
      `--device /dev/dri/renderD128`. Also fixes the root-owned cache files
      that make host-side cleanup need a privileged chroot.
- [x] **Resource limits.** Already present as `--memory=3g --memory-swap=3g
      --cpus=3 --pids-limit=512`; verified rather than re-added. The compose
      file shipped with the matching `deploy.resources.limits`. Three of four cores, deliberately leaving one for Plex. A clip
      should not be able to starve the transcoder, and a leak should hit a wall
      instead of the host.
- [x] **Delete `gitignore_human_handoff/` and rotate the token inside it.**
      Deleted. **The token itself never needs rotating now: on 2026-12-08 the
      access gate was turned off by owner decision** (the app is tailnet-only
      behind Caddy, and typing a 43-character secret on a phone was the
      friction). The `.env` line is kept but commented, so re-enabling is
      uncommenting it. What replaced the rotation chore is a documented answer
      to "what would turn it back on": anything that exposes Scenester past the
      tailnet.
- [x] **Pin what the build depends on.** Base images by digest, the apt layer,
      and a hashed lockfile for Python. Not hygiene for its own sake: the
      VAAPI green-frame fix depends on filter-graph negotiation in a specific
      ffmpeg build, so an unpinned `apt-get install ffmpeg` can silently
      reintroduce a visual corruption bug that took a session to find.

## P1 — The first 90 seconds (shipped 2026-11-11)

- [x] **A demo loop above the fold.** 60–90 seconds, under 8MB, committed:
      browse, quote-search a line, mark a range, clip, download. Screenshots
      prove the UI exists; a loop proves the thing works. This is the single
      highest-value item on the list for a reader who will not run Docker.
- [x] **Ship a `docker-compose.yml`.** Today the README says "add it to your
      compose file" and hands over a `docker run` block. A compose file is what
      reviewers expect, it makes self-hosting one command, and it gives the
      resource limits somewhere to live.
- [x] **Restructure the README** into: one-line pitch, demo loop, what it does,
      architecture diagram, design decisions, measured numbers, limitations,
      setup, configuration table, roadmap. Mermaid diagram, not an image, so it
      stays readable and diffable.
- [x] **A complete `.env.example`.** All eighteen settings, with defaults and the
      two load levers called out. The README configuration table landed in the
      same pass. Was: about twelve settings, three documented. `SCENESTER_FRAME_CONCURRENCY`
      is the single lever that controls the documented load spike and it is
      currently undiscoverable.
- [x] **Badges that mean something**: CI status, image publish, GHCR pull
      count, licence, Python version, test count. Screen-reader-friendly alt
      text on each.
- [x] **Move the working docs into `docs/`.** `docs/ARCHITECTURE.md`,
      `docs/SECURITY.md`, `docs/audits/2026-11-08-review.md`. The audit is a
      real asset — it shows the discipline of reviewing my own work and finding
      four defects that mattered — but only once its open items are closed.
      It gets a resolution-status header at that point, not before.
- [x] **Track `CHANGELOG.md` and cut releases.** Tag `v1.0.0`, publish a GitHub
      Release whose notes point at the GHCR digest. Release notes are the
      cheapest maturity signal a repo can carry, and right now the changelog is
      gitignored as a working file.
- [x] **Surface the version at runtime** in `/healthz` and the UI footer so a
      bug report can name a build.
- [x] **Decide what to do with the "Proudly vibecoded with Deepseek" banner.**
      Done: kept the honesty, moved it. It now sits under "How this was built"
      with what the model did and what I had to debug myself. Same disclosure,
      better sequencing — the tool first, the tooling second.

## P2.5 · Beat index (shipped v1.3.0)

The first item on this list that changes how the tool is *used* rather than how it
reads, so it goes ahead of the remaining P2 defects.

The problem it solves: a cop or hospital drama has about 240 camera cuts in ten
minutes, and the only way to find the start of a shot today is to drag a playhead
and guess. That drag is the single precision gesture in the app, and it is the
gesture this owner is worst equipped to make. Tapping a scene is zero-precision.

Measured 2026-12-08. The prototype (`scripts/beat_preview.py`) established the
grouping with PySceneDetect 0.7.4: adaptive detection ran at 16.7x realtime on
1080p with no GPU and no model weights, and grouping shots with a colour
descriptor plus silence and fade markers gave 13-22 beats per ten minutes on a
single monotonic threshold. The shipped version keeps the arithmetic and drops
the dependency list: ffmpeg's own scene score for the cuts, a 3 fps raw frame
stream for the descriptors, `silencedetect` and `blackdetect` for pauses and
fades, merged in plain Python. Three passes over the source -- 37s for an
11.5-minute 1080p episode on an M1 Max (19x realtime), 196s for a 10.7-minute
film on the 4-core host (3.3x realtime) -- one build per film, cached, with a
percentage on screen while it runs. The first attempt did all of it inside a
single ffmpeg with three video outputs and was killed by the container's 3 GB
memory limit; that failure is written up in `docs/ARCHITECTURE.md` because it is
the interesting part.

- [x] **Beat quality check (2026-12-08).** A contact sheet of the Angie Tribeca
      pilot, reviewed cover by cover. Result: the groups are **beats, not
      scenes** -- inside one living room the merge still splits at every pause --
      but at 13-17 covers per ten minutes they are an honest navigation grid, and
      every boundary was either a location change or a pause in a long
      conversation. The feature is therefore named for what it actually does. The
      test content had no subtitles; re-running the check on a subtitled episode
      is the first move if beats underperform in real use.
- [x] **Index builder and cache.** `backend/beats.py`: shots, descriptors,
      pauses, fades and subtitle lines into `beats/{media_id}.json`, written
      atomically, keyed by source size and mtime, swept by the existing cache
      prune. Beats are re-merged from the index per request, which is what makes
      the presets free.
- [x] **`GET`/`POST /api/beats/{media_id}`** reporting `none`/`building`/`ready`
      plus a progress percentage, one build per film, 409 on a duplicate request,
      and a stale index reported as `none` rather than served.
- [x] **Beats panel.** Collapsed `<details>` after Lines: 72 px rows, thumbnail
      from the existing frame cache, timecode, first subtitle line, and one "+"
      that appends the whole beat to the cut tray. A tap seeks and marks both
      edges. Three presets for granularity.
- [x] **Scans are visible from the grid** (v1.3.1). `GET /api/beats/jobs` lists
      cached ids and live scans in one call, so cards badge as indexed, show a
      live percentage, or say `queued` when they are behind the one running
      scan. This is what makes "start a scan, go browse, come back" honest:
      the work was always server-side, but nothing on screen said so.
- [x] **Grid filter by beat index** (v1.5.0). All / With beats / No beats in the
      library header, so the fifteen films you can edit by beat are a tap away
      instead of a scroll through 2,106 posters. The set is the same
      `/api/beats/jobs` payload that paints the card badges, so it costs no extra
      request and cannot disagree with them; a scan finishing regroups the grid
      live, but only when membership changed.
- [x] **The numbers in `docs/ARCHITECTURE.md` and one README paragraph.** The
      story worth telling is "deterministic signal processing, no model, measured
      on two content types", which is a stronger claim than "I called an API".

Resume framing once shipped: *Built a beat index over a 2,000-title library using
adaptive shot detection plus silence and fade markers at 16.7x realtime on 1080p
with no GPU, grouping ~240 raw cuts into 13-22 tappable beats per ten minutes
through a single monotonic threshold, and exposing them as tap targets that
replace playhead scrubbing. Validated the grouping against a contact sheet before
building the UI, and renamed the feature from "scenes" to "beats" when the
evidence said the groups were smaller than scenes.*

## P2 — Depth

The honest engineering. These are the items an interviewer will pull on,
because each one is a defect class rather than a feature.

- [x] **Audio track selection (v1.4.0).** Found by asking a question about one
      film, not by reading the code: *A Girl Walks Home Alone at Night* has the
      Russian dub at stream 0 and the Persian original at stream 1, and a fixed
      `-map 0:a:0` exported it in Russian with no complaint. The default now
      follows Plex's `selected` marker, the editor offers a picker when there is
      more than one track, and the track joins the clip filename. Same pass:
      sources with no audio stream map `-an` instead of failing on a stream that
      does not exist, and the editor explains a silent preview (AC-3/DTS/TrueHD
      cannot be decoded by a browser, and 42 of a 300-film sample here are in
      that state).
- [x] **Selection coherence (v1.7.0 + v1.8.0).** Part 1 made loop visible and
      owned, stopped `Set Start` manufacturing a pinned 1-second clip, and made
      the summary say when the cut has taken over. Part 2 was the refactor:
      `applySelection()` is now the only writer of the selected range, owning
      values, pins, locked duration and loop arm, and re-deriving every reader on
      the way out — summary tags, button label, which caption line is selected,
      which beat row is active, whether captions are armed. The legacy globals
      are mirrors maintained in one place, so no caller can desync the truth.
      Analysis and the design rationale: `docs/SELECTION-STATE.md`; verified in a
      real browser, not by reading (see the skill's probe recipe).
- [x] **A real queue instead of semaphores (v2.3.0).** Admission is capped
      (`CLIP_QUEUE_MAX`, then `429`), a waiting job reports `state` and
      `queue_position` instead of 0% with no ETA, `DELETE /api/clip/{filename}`
      cancels a queued or running encode (killing that job's ffmpeg and nothing
      else), every encode has a deadline, and `/healthz` carries queue depth and
      oldest wait. Measured the defect it fixes first: three exports at once put
      one 2.5s behind the semaphore, invisible. The per-client quota from the
      original bullet is **dropped**, not deferred: one user on a tailnet has no
      contention to police.
- [x] **`/metrics` (v2.2.0) and structured logs (v2.4.0).** `GET /metrics` in
      Prometheus text format with no exporter and no dependency: encode wall time
      by tier, the wait between accepting a request and a free slot, clip queue
      depth and running count, frame and thumbnail cache hits, frame extraction
      time, beat scan seconds, per-route request timing, clips-directory bytes.
      Bounded labels only (`tier`, `cache`, `route`, `status`), because 2,107
      films is a cardinality bomb. Structured logs are one JSON object per line
      with a `request_id` that survives into the encode a request started
      (`ContextVar`, copied by `create_task`), which is what makes "why did that
      clip fail" a grep instead of a timestamp guess. Measured on the first day:
      three exports at once put one request 2.5s behind `CLIP_CONCURRENCY=2`, a
      state that used to be indistinguishable from a hung encode.
- [x] **Graceful shutdown (v1.6.1).** Draining and the boot sweep already
      existed; auditing the item first is what turned up the two real gaps.
      Cancelling the asyncio task only unwinds Python, so ffmpeg kept encoding
      into its `.part` through the whole grace window — live ffmpeg processes
      are now registered and SIGKILLed, then reaped, before the loop goes away.
      And a client polling a job that died with a process got 0% forever, because
      the status endpoint read every missing key as "still starting"; it now
      answers `done` with a reason when this process never accepted the filename.
      New requests are refused with a 503 during the window instead of being
      accepted and killed. `deploy.sh` also stops before removing now — `rm -f`
      is SIGKILL, which skipped the hook entirely and made this code dead on the
      one path that matters most.
- [x] **Coverage in CI, target 80% — met 2026-12-22: 81.7%, gate at 79%, 398 tests.**
      `pytest.ini` carries `--cov=backend --cov-fail-under=79` (two points
      under measured) so a local run and CI agree, `_env` precedence has a
      test per rule, and clip-range validation is a table plus two 49-case
      sweeps. The path was: an `httpx.MockTransport` for `plex.py` (57% to
      96%), a fake child process for `beats.scan` (82% to 95%), housekeeping
      tests (pruners, daily loop, `_lifespan`), then the small routes and
      helpers (`tests/test_routes_small.py`: healthz branches, sessions,
      library item, metadata cache, clips list/download/delete, body-limit
      middleware, request timer, media/subtitle routes) and the quote-index
      state machine (`tests/test_quote_state.py`) with the VAAPI tiers of
      `_build_clip_cmd`. main.py 62% to 76%.
      **What is still untested, honestly:** the clip engine's child-process
      paths (`_clip_impl`, `_run_ffmpeg_multi`, `_concat_segments`, ~160
      statements), the cache-miss branches of `get_frame` and `thumb`, and the
      PIN/login routes. The target was met on breadth, not by closing those;
      they stay open as the follow-up below.
- [x] **Withdrawn 2026-12-24: "sticky edge row covers the Lines search field" was
      a misread of ordinary sticky scrolling.** Both passes tapped a pixel that
      the pinned block was covering, and the field under it is hidden, not live.
      `.mark-block` is `position: sticky` with `background: var(--panel)` and
      `z-index: 19`, so anything scrolled into its band is behind an opaque
      surface. Measured at v2.6.6 on *Little Forest* (Lines tab, an edge pinned,
      film strip and fine tune open, `main` at its 332px max): the block spans
      y 310-946 and `#mob-lines-search` sits at y 417-461, where every sample
      point returns `mob-btn-loop` or `btn-fine-toggle` and the screenshot shows
      no field at all; at `scrollTop` 40 the field is clear of the block and
      takes the tap and focus. The first pass's "tap at y=495 left
      `activeElement` on BODY, y=520 focused it" is the same thing: 495 was a
      covered pixel, 520 was the uncovered sliver, and the sliver worked.
      What remains is only the layout cost already tracked in P2.8 as "Layout
      below the fold" (the search row is unreachable without scrolling the
      panel to its top, like every other row in the panel). If that is worth
      changing it is a UX improvement, not a defect: make the search row sticky
      under the block, or scroll it into view when Lines is chosen.
- [x] **Frontend tests (v2.6.15).** Playwright in `tests/frontend` (dev-only
      dependency, recorded API fixtures, no Plex or ffmpeg needed), two viewport
      projects, 390x844 and 360x800, run in CI after the syntax check. Five
      tests per viewport: touch floor and hit test (home and editor), the
      keyboard-openable card, the clip-flow smoke (I and O mark 12.5 to 27.5,
      the POST body, the status poll, the saved name and the download link) and
      the keyboard path (focus open/return, tab arrows, time fields). The smoke
      found the export button stuck on "Clipping..." after an export; fixed in
      the same release. Locally `npx playwright test` is 20 runs, ~9 s.
- [x] **Accessibility pass (v2.6.14, v2.6.15).**
      A 44x44 floor declared once for every control (`button, a, input, select,
      textarea, [role=button], [role=tab]`), `:focus-visible` rings, and library
      cards made `role="button" tabindex="0"` with Enter/Space handled by one
      delegated keydown. Fixed the measured defects: `#search` 159x40,
      `#search-mode-btn` 70x32, `#detail-back` 4x19, `#mob-input-start/end`
      98x32, sheet Done 63x38. Keyboard traversal: focus parks on Back when a
      film opens and returns to the card on Escape; the tab row takes
      Left/Right/Home/End without nudging the selection; `docs/KEYBOARD.md` is
      the documented map; `tests/frontend/specs/keyboard.spec.js` presses every
      key and `geometry.spec.js` is the CI geometry check, at 390x844 and
      360x800, with rows under a sticky bar skipped per the withdrawn item.

## P2.6 · Performance (audit 2026-12-22; F1 shipped v2.6.3, F4 v2.6.4)

Every number below was measured on the live v2.6.2 container on 2026-12-22 and
the full evidence is in `docs/audits/2026-12-22-optimization-audit.md` (route
p50/p90/p99 from 4,695 structured-log records over 22.9 h, `/metrics`, two
in-container probes, host pressure). Nothing here changes the UI, the clip
engine or the no-AI beat index. One item per sitting, tests green in the same
commit, and any new setting goes through `_env()` and lands in the README
config table in the same phase. No frontend files are touched, so no
cache-busters move.

- [x] **Run beat scans politely (F1).** Shipped v2.6.3. During a scan the host
      sat at load 11.83 on 4 cores, `/proc/pressure/io` some avg10 17.7 %, and
      `/api/frame` p99 4.26 s against a p50 of 11 ms, because scan ffmpeg is a
      child of the same cgroup and reads the same spinners. Every pass now runs
      behind `os.nice(10)` and `ionice -c 3` (`beats.with_limits`), and
      `SCENESTER_BEAT_FFMPEG_THREADS` caps the decoder beside the other
      `_env()` settings. **Measured 2026-12-22**: cold `/api/frame` during a
      scan averaged 2554 ms before (4 requests) and 1540 ms after (12 requests,
      median 1340); the child runs at nice 10 and I/O class idle; a 20 s cut
      slice returns the identical cut and fades. The original "host load under
      6" done-when was the wrong metric and was dropped: load counts demand,
      not priority, and stayed at 14 to 16 both ways. The trade is a scan about
      25 % slower while Plex transcodes (1.7 % to 1.3 % of the film per minute),
      which is the point.
- [x] **Cache the encoded library body (F4).** Shipped v2.6.4.
      `/api/library` re-encoded and re-gzipped 532 KB per load (gzip alone
      46.6 ms of CPU; p50 80 ms, max 1.14 s). The raw and gzipped bytes are now
      built once in `_refresh_library` (`_encode_library_body`: same separators,
      same level 9, same zlib framing), and `_library_response` serves gzip only
      when the client offers it, with `Vary: Accept-Encoding` either way.
      **Measured on the live container, warm cache, six requests each way**:
      gzip median 115.4 ms before and 3.3 ms after, identity 64.4 ms and 3.6 ms;
      the gzip body is byte-identical (98,771 bytes, sha256 35a3b7681744937b).
      4 new tests.
- [x] **Polls and retries (F6).** Shipped v2.6.7. `/api/sessions` is cached for
      `SCENESTER_SESSIONS_TTL` (default 15 s, 0 turns it off), `plex.fetch_image`
      retries once 0.2 s later, and `/api/subtitle/{id}` serves a WebVTT cached
      under the subtitle's (size, mtime) fingerprint in `/data/cache/vtt`
      instead of re-reading the .srt on every request. 5 new tests (406 total).
      Measured on the live container after deploy: `/api/subtitle/8434` 64.4 ms
      cold then 2.2 ms cached (the 20 ms Done-when met on the route), and
      `/api/sessions` 6.3 ms cold then 3.2 ms. The 90% session-call drop and
      "no 502 in a week" are a log-read after a normal day of use. ~1 h as
      estimated.
- [x] **Frame single-flight and beat prewarm (F3).** Shipped v2.6.8. One task
      per frame cache filename (`_FRAME_INFLIGHT`, awaited through
      `asyncio.shield`), so a strip request and a beat-row request for the same
      `(media_id, t)` share one ffmpeg instead of two; a request that finds the
      extraction already running bumps `scenester_cache_total{cache="frame",result="coalesced"}`
      and every real spawn logs `frame.spawn`. When a beat build finishes, the
      default preset's cover frames are extracted sequentially in a background
      task on the same `_FRAME_SEM`, skipping what is cached, stopping at the
      first failure, logged as `frames.prewarmed` / `frames.prewarm_stopped`,
      and unable to fail the build. `FRAME_WIDTH` and the seek form untouched.
      8 new tests (414 total). Measured on the live container after deploy:
      four simultaneous requests for one uncached frame returned in ~2.06 s
      wall with one `frame.spawn`, `frame.total{ok}` +1, `miss` +1 and
      `coalesced` +3; a 1.6-minute film's build (3 beats) logged
      `frames.prewarmed warmed 3 cached 0` and the covers then answered in
      7.8 / 6.0 / 11.7 ms.
- [x] **Beat scan throughput, measured (F2, v2.6.13).** One experiment cleared
      the bar: VAAPI decode (decode only) on the two video passes, 1.58x
      faster with identical signals, on a 641 s clip of Lady Battle Cop
      (media 12566): base 63.5 s / 10.1x realtime, hwdec 40.1 s / 16.0x, same
      56 shots and grids, same pauses and fades, same 11 beats.
      `scripts/bench_scan.py` commits the harness. Rejected with numbers:
      `scale=640` before `select` was identical but 0.92x (slower), and
      SAMPLE_FPS 3 -> 2 changed the shots (10 beats, not 11) for 0.97x. The
      merge of the two video passes was not attempted: it repeats the
      single-pass build that died at 2.7 GB inside the 3 GB cap, and the bar
      was already met. `SCENESTER_DISABLE_VAAPI=1` or a missing render node
      leaves the commands exactly as they were.
- [x] **Quote store on SQLite + FTS5, behind a flag (F5, v2.6.12).**
      `SCENESTER_QUOTE_STORE=sqlite|json` (json default), endpoint and shape
      unchanged. FTS5 narrows candidates and `_quote_pattern` still decides
      every row, so parity is exact: 29 recorded queries on the real library
      returned byte-identical bodies (sha256) from the live JSON container and a
      side-by-side SQLite container, 0 diffs. Summed query time 31,661 ms ->
      3,763 ms (`aaa`: 2,845 ms -> 7.9 ms). RSS 823.7 MiB -> 55.5 MiB. Cold
      load 4.12 s -> 0.21 s (verify + reuse, zero re-parses; one-off build from
      no cache parsed 1,536 subtitles in ~2.5 min, quotes.sqlite 168 MB).
      `tests/test_quote_sqlite.py` (10 tests): 21 recorded queries row for row,
      caps, per-film limit, route body, rename/drop/new film, FTS5 fallback.
      Live runs it: `SCENESTER_QUOTE_STORE=sqlite` is set in
      `~/Git/scenester/.env` on plexy-1; reverting is removing that line and
      running `./deploy.sh` (quotes.json is still on disk).
- [x] **Pull the pure rules out of `main.py`.** Done v2.6.5. `naming.py`
      (slugify, clip variant, basename, cut digest) and `captions.py` (SRT
      parsing, word chunking, sequencing, style, burn) now own those rules;
      `tests/openapi_snapshot.json` pins the HTTP surface (27 paths, 5 models)
      and is the guard for every later extraction. `main.py` 3,336 to 3,022
      lines, 398 tests, coverage 81.7 %.
- [x] **Split the HTTP layer by cluster (v2.7.0).** Seven `APIRouter` modules
      (`routes_auth`, `routes_library`, `routes_frames`, `routes_beats`,
      `routes_quotes`, `routes_media`, `routes_clips`, flat files so the
      container layout is unchanged) over three engines (`clips.py`,
      `frames.py`, `quotes.py`); the shared layer lives in `config.py`,
      `eventlog.py`, `metrics.py`, `state.py`, `access.py`, `middleware.py`
      and `housekeeping.py`. `main.py` is 228 lines: app, middleware,
      lifespan, static mount, `/healthz`, `/metrics`. `app.openapi()` still
      matches the snapshot byte for byte, every route moved with no redirect,
      430 tests green, coverage 84.09 %, ruff clean.
- [x] **One module per concern in the frontend (v2.8.0).** `app.js` (4,151
      lines of globals) and `mobile.js` became native ES modules under
      `frontend/static/js/` with no bundler: `main.js` (entry, init, the
      window surface for the 46 inline handlers), `store.js` (shared state
      `S`, `sel` and `applySelection()`), `dom.js`, `api.js` (the shared
      JSON call), `library.js`, `editor.js`,
      `player.js`, `ribbon.js`, `beats.js`, `lines.js`, `tray.js`,
      `export.js`, `sessions.js`, `mobile.js`, `auth.js`. Values more than one
      module assigns live on `S`; the only globals are the inline handlers,
      guarded by `tests/test_frontend_modules.py`. `index.html` loads one
      module entry and both `?v=` are the release version (2.8.0), so a
      release bumps two numbers and not three; `sw.js` is unchanged because
      it is network-first and derives paths from `self.registration.scope`.
      The 22 Playwright runs stay green, coverage 84 %, ruff clean.
- [x] **Duplication and dead-code sweep (v2.6.17 closes the named pair).**
      First pass 2026-12-22 (AST scan of `backend/` plus every
      `.py`/`.js`/`.sh`/`.md` in the repo): deleted the unused `StreamingResponse`
      import in `main.py`, the unreferenced `MAX_INDEX_AGE` constant in
      `beats.py`, and four unused test imports; no duplicate function bodies
      and no uncalled definitions remain. Second pass 2026-12-25: the two
      ffmpeg progress parsers (`beats._run_pass`'s pump and the `_pump` inside
      `main`'s clip encode) are one function now, `beats.progress_seconds`
      (reads `out_time_us=`, falls back to `out_time_ms=`, refuses the final
      `N/A` block), used by both; `tests/test_beats_pure.py` pins the parsing.
      `scripts/beat_preview.py` was left on its own silence/black copies at
      first; done the same day, see the ticked bullet below.
- [x] **Give `scripts/beat_preview.py` the shared stderr parser too.** Done
      2026-12-25, no deploy (the script is not in the image). `audio_markers`
      now calls `beats.parse_stderr` for both passes instead of re-spelling the
      silence and `black_start`/`black_end` regexes, so the contact sheet reads
      the same pause and fade pairs (clamped by `beats._pairs`) that the scan
      does; the script imports `beats` from `backend/` the way
      `scripts/bench_scan.py` already does. `detect_shots` has nothing to
      share: it uses scenedetect's `AdaptiveDetector`, not an ffmpeg
      `pts_time` regex, so the earlier wording ("`detect_shots` re-spells the
      `pts_time` regex") was wrong and is corrected here.
- [x] **Close the two mutation survivors** from the 2026-12-22 probe: a
      MIN_BEAT boundary case for `merge_beats`, and a byte-exact pin on the
      library body. Done 2026-12-22: tests sit exactly on MIN_BEAT (claimed)
      and just under it (not claimed) and exactly on MAX_BEAT, and the raw
      JSON bytes are pinned by sha256. The gzip bytes are deliberately not
      pinned: they differ by zlib version (1.2.12 on the Mac, 1.3.1 in
      python:3.12-slim), so that half stays a round-trip assertion.
- [x] **The lint gate is ruff (v2.6.16).** `ruff check .` runs in the Backend
      tests job before pytest, configured by `ruff.toml` at the repo root and a
      dev-only dependency in `backend/requirements-dev.txt`. Selection: E4, E7,
      E9, F, I, B; E501 and B904 are left out with the reasoning in the file.
      The first run's 54 findings were fixed rather than excluded: 21 unsorted
      import blocks, an unused import and two unused locals, a `ContextVar`
      default of `{}` (one dict shared by every task), a mutable `msg_id=[0]`
      default in `scripts/shoot_widths.py`, eight `zip()` calls given an
      explicit `strict=` decision, four `l` loop variables renamed `ln`, and 16
      semicolon one-liners split. No formatter: `ruff format` would rewrite
      every string quote and line wrap in one commit for no behaviour change,
      and the roadmap's own rule is that a formatter lands alone after review
      by eye.

**Not in this phase:** rewriting the clip engine, the beat index, or the
graphite look (fixed constraints), and any rename that touches the public API
or a clip filename (the clip cache is keyed on the filename, so a name change
invalidates every existing clip).

## P2.8 · Phone flow audit (adversarial UX pass 2026-12-24; findings, nothing fixed yet)

One non-editor (63, phone-only, no video-editing background) on a 390x844
phone, one task: get a 15-20s clip of *Little Forest* out to X. Driver: raw
CDP with real touch taps and the console captured, because the tailnet URL is
refused by the browser tools. Every number below is measured, not an
impression; screenshots are in the session scratch, not committed.

- [x] **A play pill over the opening frame (v2.6.10).** The film opened to a
      black rectangle with 0:00 on it, and the only play control is the native
      one in the corner of the video. A real button ("▶ Tap to play", 149x52)
      now sits over the player until something plays and goes on the first
      play; it does not return for a pause mid-film. Measured at 390x844:
      hidden false, paused true, t 0 before the tap; hidden true, paused false,
      t 2.08 after.
- [x] **Duration presets: 20s and 30s added (v2.6.9).** The row is Free, 5, 10, 15, 45,
      60, and 30 is the step the skip buttons beside it already use, so its
      absence is the surprise. Done when 20s and 30s exist and the row meets
      the 44px floor at 360 and 390 (see the accessibility item in P2). Done v2.6.9: eight chips in two rows of four, 51x44 at 360 and wider at 390, every one over the 44px floor; tapping 20s sets 0:00.00 to 0:20.00.
- [x] **"Export clip" names the outcome and its length (v2.6.9).** One tap produced `Little_Forest_SummerAutumn_2014_20486_156.8-171.8.mp4`
      with no filename or length shown first. Rename to Export clip and put
      the name and duration on the control, or add one confirm. Done when the
      label names the outcome. *At v2.6.6 the length is now shown: a tapped
      beat prints `Beat 17:21 → 18:09 · 46.8s · IN and OUT set` and the export
      reports the file it downloaded; the label still reads "Set clip" and the
      name is still the machine one.* Done v2.6.9: the bar reads "Export clip", and armed it reads "Export clip · 15.0s" (measured from a 30s to 45s mark).
- [x] **A synopsis line on library cards (v2.6.11) - reversed 2026-12-28 (v2.17.0).**
      Three "Little Forest" poster cards differed only by year and runtime, so
      `_get_section_items` carried a 120-char cut of the Plex synopsis and every
      card rendered it in a fixed two-line box. On a two-across phone grid it
      read as neither the film nor a blurb, and at 120 chars x 2,100 items it
      was ~250 KB of `/api/library`. Withdrawn: the card is poster, title,
      runtime and year again, the listing carries no `summary`, and the full
      synopsis now lives in the editor as its own element under the
      title/year/director line (`#detail-summary`, its own copy button, hidden
      when Plex has no summary for the film). `get_metadata` still returns the
      full paragraph.
- [x] **Plain-language pass on the editor copy (v2.6.11).** The vocabulary
      table is `docs/UI-VOCABULARY.md` (developer term, old string, new
      string). Beats/tab -> Moments, "Build beat index" -> "Scan for moments",
      With beats/No beats -> Scanned/Not scanned, Free -> Any ("any length"),
      IN/OUT -> Start/End, -1f/+1f -> -1 frame/+1 frame, "Cut · 0 ranges" ->
      "Clip · 0 parts", "+ Add current range" -> "+ Add this part", beat
      readout -> "Moment 17:21 -> 18:09 · 46.8s · start and end set". The API,
      cache names, logs and docs keep the original words on purpose.
- [x] **Layout below the fold (v2.6.11).** Switching a tab only toggled
      visibility, so on 390x844 the Lines list started under the nudge rows at
      scroll 0 and read as an empty panel. `setEditorTab` now calls
      `_mobRevealPanel`, which scrolls the tab row to the top of the scroll
      area whenever it is not already there (a no-op on the library), so the
      active panel's first row is on screen without a scroll.

**Second pass, same evening, at v2.6.6.** A different non-editor (61, retired
welder, shaky hands), same 390x844 viewport, one task: get a clip of *Tampopo*
out to X. Same driver; read-only except the one export the task needed, which
landed as `/opt/hms-docker/apps/scenester/clips/Tampopo_1985_19829_1041.3-1088.1.mp4`
(34,948,352 bytes). What it added:

- [x] **A zero-result search names the query and offers Clear search (v2.6.9).** Query
      "zzqqxx": `.grid-meta` reads "0 films", `#empty-state` is `display:none`
      (and its copy, "Nothing here yet. Add media to your Plex library", is the
      wrong message for this case anyway), and `.search-wrap` holds the input
      and the "Dialogue" button and nothing else, so there is no clear control.
      The only escape is select-all and backspace. Add a no-matches state that
      names the query and offers a clear button. Done when a zero-result query
      shows one sentence and one tap clears it. Done v2.6.9: "No films match \"zzqqxx\"" plus a 107x44 Clear search button. Root cause of the blank page: `hideQuoteResults()` ran after `renderLibrary()` and set `#empty-state` back to display:none on every keystroke.
- [x] **A film with no sidecar subtitle keeps Lines on the row, disabled, reading "No subtitles" (v2.6.9).**
      *Tampopo* at v2.6.6: `#tab-lines` is `display:none`, so the tab row holds
      Beats and Film strip only and nothing on screen says why. *Little Forest*
      (871 lines) shows all three, and embedded subtitles look identical to
      none because `_find_subtitle_path` matches sidecar `.srt` only. Show the
      tab disabled with "no subtitle file" beside it. Done when a film with no
      subtitles says why Lines is unavailable. Done v2.6.9: Tampopo's tab measures 127x49, disabled, with `title` and `aria-disabled` set.
- [x] **The beat build button states its estimate (v2.6.9).** The Beats tab answers "No beats yet. Build the index under ... in
      the footer", and BEAT INDEX in the Clip options sheet offers "Build beat
      index" with no time estimate. Server-side `beats.built` events on 2.6.6
      measure 1819.6s (BURN, 291 shots) and 4277.0s (Heaven's Story, 1284
      shots), and only 23 of 2,121 films carry an index. Fix: put the estimate
      on the button and queue the build from the sheet, or make the film strip
      the documented answer for a cold film. Done when a first visit to a film
      says how long the build takes before it starts. Done v2.6.9: "Build beat index (about 35 min)" for a 114-minute film, from the measured 3.3x realtime, rounded to five minutes with a floor of five.
- [x] **Clips is a view, one 44px tap from the library (v2.6.10).** At 2,121
      films the library grid is 345,348px tall and starts at 344, so
      `#clip-gallery` began at 345,692 behind a 50x27 anchor. The control is
      now a 44px button in the grid's meta row that switches to a Clips view:
      grid hidden, gallery at the top of main (height 787), label "Back to
      films", and back to 2,121 cards on the second tap. The gallery no longer
      renders inline under the grid.
- [x] **The downloaded clip has a readable name (v2.6.9).**
      `Tampopo_1985_19829_1041.3-1088.1.mp4` is what lands on a phone that has
      to post it, and it is also what the success line prints. Done when a
      downloaded clip can be identified in a camera roll. Done v2.6.9: the server filename stays the cache key; the download attribute carries `Tampopo (1985) 0m30s-0m45s.mp4` (title capped at 60 chars, year added, m:ss or h:mm stamps) and the success line prints the same name. Verified through a real export on a preview container.

**Not in this phase:** performance (P2.6 is measured and closed), the back
control and the preset-chip sizes (they belong to the accessibility item in
P2), and anything moment-first, which stays declined. Also still unmeasured and
left as open questions rather than checkboxes: the Clips re-download flow, the
library's Dialogue search mode, and a 360px width sweep. The second pass did
cover the Film strip tab (it opens a row of 92x52 frames inside the player card
and the tab underline stays on Beats, which reads as a toggle) and a one-cut
tray, which showed "Cut · 1 range · 3.3s" and renamed the primary button to
"Make cut (1)".

**Effort:** about two evenings for the first pass including the dead-zone fix
and the sizes, plus about one more for the second pass.

## P2.9 · Export size (audit 2026-12-26, shipped v2.11.0)

Every number here was measured in the live container on 2026-12-26 and the full
evidence is in `docs/audits/2026-12-26-clip-size.md`. A 58 s clip of *100 Yen
Love* came out at 29.4 MB; captions were suspected and were not the cause (that
film's captionless clip the day before was 6.2 Mbps against the captioned one's
3.9). The causes were a constant-quality quantiser with no size bound, exports
costing 2-6x the bitrate of the source they were cut from (13 of 15 recent
clips above source, median 2.19x, max 6.03x), and `scale=1920:-2` upscaling the
52% of the library narrower than 1920.

- [x] **Quantiser 23 -> 30.** Shipped v2.11.0. `clips.VAAPI_ENCODE_QUALITY`
      "30" (and `FALLBACK_X264_CRF` "26" for the libx264 fallback and the
      multi-range concat re-encode). Measured on 100 Yen Love with captions
      burned: 4.00 -> 1.93 Mbps, SSIM 0.984 against the old render, PSNR 43 dB,
      same encode time (6.9 s vs 7.1 s per 20 s). Grainy *The Loneliest Planet*
      -50%, vertical 1080x1920 *Oh Lucy!* -52%. Phone-scale frames
      indistinguishable across the ladder; edge energy on a 1:1 crop 96.8% of
      source at q23 and 93.9% at q30. Done when: an export of the reference
      range lands at ~14 MB (0.483x, measured). No hard cap: `-maxrate` beside
      `-global_quality` is ignored by this ffmpeg build (byte-identical output)
      and VBR at the same bitrate measured worse (SSIM 0.9851 at 2.70 Mbps vs
      q28's 0.9867 at 2.28 Mbps); worst case after the change is ~2.9 Mbps.
- [x] **Stop upscaling.** Shipped v2.11.0. `scale_filter(False)` is
      `scale=w='trunc(min(1920,iw)/2)*2':h=-2` and the full-GPU tier's
      `scale_vaapi` matches. 31 of 60 sampled sources are narrower than 1920
      (9 below 720p). *Blue Moon* (1280x720, 1.77 Mbps source): 5.37 Mbps
      before, 2.56 at the same quantiser, 1.27 at q30. Done when: a 720p source
      exports at its own 1280x720 and no longer at 1920x1080 (measured).
      The vertical branch still fills 1080x1920 on purpose: its crop out of a
      1080p source is ~607x1080, so capping it would ship 607-wide verticals.
- [x] **Encoder token in the filename (`-q30`).** Shipped v2.11.0. The clip
      cache is the filename, so a range with a q23 render on disk would have
      answered `ready` with the old large file. `naming.ENCODE_TAG` +
      `naming.encode_tag(is_gif)`, appended in `routes_clips.create_clip` for
      mp4 only; a test pins `ENCODE_TAG` to `VAAPI_ENCODE_QUALITY`.
      451 backend tests green, 4 new.

**Not in this phase:** a per-clip quality control in the UI (the default is the
change; a control only pays if a smaller or larger ladder step is wanted),
vertical exports from sub-1080p sources (3 of 136 clips), and re-encoding the
existing 5.49 GB of clips (their names carry no token, so they stay untouched
and downloadable).

## P2.10 · Editor trims (2026-12-28, shipped v2.16.0)

- [x] **Context-aware fine tuning.** The nudge row shows only the pinned
      edge's group (hidden, not dimmed); unsetting the last edge closes it.
- [x] **Easily editable Start/End timestamps.** Tap selects the whole time on
      touch; invalid input flags the field (`aria-invalid`), reverts, and says
      why. 14 px, 44 px tall.
- [x] **Optional hiding of the preview shots.** Clip options → Frame previews →
      Show/Hide (persisted); Hide also skips the `/api/frame` request.
- [x] **Redundant controls and dead code.** Removed `#range-summary`, the dead
      `#mob-time-*` refs and six unused JS functions, and ~330 lines of dead
      editor CSS. Player, timeline, film strip, tabs and footer architecture
      were left alone.

## P3 — Distribution

- [x] **Write it up on returnspace.net.** Live at
      `returnspace.net/p/a1653e07d1a8c8562744/` (1,761 words, vale clean) and
      linked from the `/work/` card. It carries the iGPU work (129 to 142
      seconds on the CPU, 9.1 to 9.2 on the VAAPI path, re-measured back to back
      on one film at one offset rather than assembled from two sessions) and the
      pure-green failure, with the colour probe in the post (R=0.0 G=225.7 B=0.0
      against a libx264 reference of 82.2/85.3/80.7) instead of an assertion that
      the encode looked green. Shipped with one soft spot on purpose: the opening
      states the problem in general instead of writing out one specific evening
      of it. That is an edit for later, not a reason to hold a finished piece.
- [ ] **An `awesome-selfhosted` PR and one r/selfhosted post.** Not for stars;
      for the fact that other people's setups will find the edges mine did not.
- [x] **Per-screenshot descriptions.** All nine README images carry real alt
      text, not a filename repeated.
- [~] **An OG image** so shared links preview deliberately instead of cropping
      the first screenshot. `screenshots/social-card.png` is committed at
      1280x640, generated from `screenshots/social-card.html` rather than
      hand-drawn, and carries no film artwork so the card cannot date. Uploading
      it under Settings > Social preview is a GitHub web UI step; there is no
      API for it.

---

## P4 — Semantic beats (not started, and deliberately last)

**Status change (2026-12-11):** briefly promoted into the moment-first plan, then
returned here when that plan was declined. The API-key question is answered for
any future attempt (off unless `SCENESTER_LLM_*` is configured, subtitle text
only, beat ids back rather than prose); the design notes below still hold.

The beat index is deterministic on purpose: 240 cuts become 17 places without a
model, because a model is slower, invents cuts that are not there, and cannot be
explained in a code review. The gap that leaves is not detection, it is
*selection*: "find the scene where she walks through the market" is a ranking
question over ~17 candidates that already carry a timecode, a colour descriptor
and their first line of dialogue.

- [ ] **An LLM picks from the index, it never looks at the film.** Send the beat
      list (timecode, length, first line, descriptor) plus the request, and take
      back a ranked subset with a one-line reason each. The index stays the
      evidence; the model is a reader of it. Rejecting any design that has the
      model watch frames is part of the item, not a caveat on it.
- [ ] **A failure mode worth designing for:** a thin index (a slow film with 31
      shots) gives the model very little to work with, and it will still answer.
      The UI should show what the model was given so an obviously thin answer is
      visible rather than trusted.
- [ ] **Effort:** one or two evenings for the ranking call. Measured costs, if it
      is ever attempted: about $0.002 per film at cheap-model pricing and ~4 KB of
      cache each, so a five-film trial is about a cent and ten minutes.

---

## Resume bullets (keep this current as items ship)

Written to be pasted, with numbers that are measured rather than estimated:

- Built and shipped a self-hosted Plex clipping tool (FastAPI, vanilla JS,
  Docker) that streams, scrubs, and exports frame-accurate 1080p clips from a
  library of 2,000+ films, used daily on desktop and mobile.
- Cut 60-second clip export from about 130s on the CPU to 9s on an integrated
  GPU by routing decode, scale and encode through VAAPI on a Haswell iGPU, with
  automatic tiered fallback to CPU when the source codec or hardware cannot
  be used. Re-measured twice (129 and 142s as host load moved, 9.2 and 9.1s),
  and reproducible with `scripts/bench_encode.sh`.
- Diagnosed and fixed a pure-green-encode defect caused by a corrupt NV12
  surface returning from `hwdownload` on i965, by forcing colour conversion
  immediately after download; documented the diagnostic method as a reusable
  recipe.
- Removed a class of silent corruption in exports: artefacts are written to a
  `.part` file, verified with `ffprobe` for a positive duration, and only then
  promoted, after finding that `-movflags +faststart` leaves a playable-looking
  file no player can open when an encode is killed.
- Instrumented the encode path with a dependency-free `/metrics` endpoint in
  Prometheus format (encode duration by encoder tier, queue depth, time waiting
  for a slot, cache hit rates, per-route request timing, bounded labels only) and
  used it to find a defect the UI hid: requests past `CLIP_CONCURRENCY=2` waited
  up to 2.5s with progress pinned at 0% and no ETA, because admission happened
  inside the task rather than in a visible queue.
- Rebuilt encode admission from "two semaphores and hope" into a queue with a
  shape: capped admission (`429` + `Retry-After`), per-job `state` and
  `queue_position` so a waiting export stops looking hung, a `DELETE` that
  cancels and kills only that job's ffmpeg child, a deadline on every encode, and
  queue depth in `/healthz`. Found the defect first with the metrics above: one
  request waiting 2.5s behind `CLIP_CONCURRENCY=2` with no signal at all.
- Additional tests since (multi-range cuts, the Lines basket, the beat index,
  line ticks, cut preview, the selection refactor) bring the suite to 398
  backend tests, all green in CI.
- Split a 3,336-line FastAPI module into focused ones (clip naming, caption
  rules) with zero behaviour change, guarded by a committed OpenAPI snapshot
  and 398 unit tests.
- Made beat scans yield to interactive work: every scan pass now runs behind
  `nice -n 10` and `ionice -c 3`, which took cold frame extraction during a
  135-minute scan from a 2554 ms mean to 1540 ms on the same host, at the cost
  of a scan about 25 % slower while Plex transcodes.
- Cut a page-load payload from 115 ms to 3 ms by encoding and gzipping the
  532 KB library listing once per refresh instead of on every request, with
  the response bytes proven identical (same size and sha256 before and after).
- Hardened the deployment: container off the published host port behind a
  reverse proxy on a shared Docker network, non-root with all capabilities
  dropped, shared-secret API layer with Plex PINs bound to the requesting
  client, and CPU/memory limits so an export cannot starve the host's
  transcoder. Pinned base images, ffmpeg and a hashed Python lockfile installed
  with `--require-hashes`.

## Explicit non-goals

- Multiple users, OIDC, or a hosted SaaS version. It is one household's tool.
- Kubernetes, Helm, or an operator. One container on one host, on purpose.
- A native mobile app. The PWA is already installed on the phone it is used
  from.
- Streamable upload / share targets. Cancelled: Streamable no longer hosts
  media. A share target is an open question, not a backlog item.

## Order and effort

| Phase | Effort | When |
|---|---|---|
| P0 hardening | ~4-6 h | Done 2026-11-10 |
| P1 first 90 seconds | ~6-10 h | Done 2026-11-11 |
| P2.5 scene index | ~2-3 evenings | Done, v1.3.0 |
| P2 depth | ~3-4 evenings | Ongoing, one item per sitting |
| P2.6 performance | ~3 evenings | After the 2026-12-22 audit, cheapest item first |
| P2.7 code craft | ~3-4 evenings | Started 2026-12-22, one extraction per commit |
| P2.8 phone flow audit | ~3 evenings | After P2.7 (the P2 dead-zone item was withdrawn 2026-12-24) |
| P2.9 export size | ~1 h | Done 2026-12-26, v2.11.0 |
| P3 distribution | ~2-3 h plus publishing | After P1 |
| P4 semantic beats | ~1-2 evenings | Not doing: the direction it belonged to was declined |

The moment-first proposal that was briefly written into this file as its own
phase table is recorded, with its measured costs, under "Not doing" near the top.

The ordering is deliberate in one respect only: P0 is not about polish. It is
the only phase where the cost of a reader finding it out is higher than the
cost of fixing it.

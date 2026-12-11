# Roadmap

Scenester is a tool I actually use to clip films out of my Plex library, not a
demo built to look like one. This roadmap is ordered by what a stranger hits
first: the repo, the README, the code, then the details.

Last updated 2026-12-10. Current state: P0 and P1 are shipped (unprivileged
container, no published port, shared-secret API gate, pinned build inputs, a
shipped compose file, a generated demo loop, a rebuilt README and tagged
releases through v2.1.0), and P3 is most of the way: the write-up is live, the
social card is committed, and what is left is a social-preview upload and one
`awesome-selfhosted` PR. The next phase is **M**, below, agreed on 2026-12-10.

v1.2.0 shipped multi-range cuts: `POST /api/clip` takes an ordered `ranges`
list and stitches the pieces into one file, with a cut tray in the editor. That
was the one thing the tool could not do that every other clip tool could, so it
went ahead of the remaining P2 defects. 177 backend tests, CI green on every
push.

v1.2.1 to v1.2.3 finished the job for actual use: a Lines search basket, per-line
ticks in the editor with automatic merging of touching ranges, and a cut preview
that plays the tray back to back in the source player before anything is
encoded.

v1.3.0 added the beat index: one cached pass set per film turns its camera cuts
into a grid of tappable beats, so an edit can start from a picture instead of a
dragged playhead. See `docs/ARCHITECTURE.md` for the signals, the grouping and
the memory failure that shaped the design.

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

## M: moment-first (agreed 2026-12-10)

The next phase changes what the product is for: from "open a film, mark a range,
export one clip" to "many good clips out of 2,100 films with little scrubbing".
The engine, the deterministic beat index and the graphite look do not change.
The order is fixed for one reason: the first useful step is also the cheapest
test of whether the rest is worth building.

| # | Step | Done when | Effort |
|---|---|---|---|
| M0 | Trimmed hardening: encoded bytes into `compare_digest` at all four call sites, an OpenAPI snapshot test, a CI check that fails on test-count drift, one HDR grep of the library | A non-ASCII token returns 401 and never 500, the snapshot test fails if a route's shape changes, no count disagrees | one sitting |
| M1 | Quote to share sheet: `navigator.share` with the MP4, download as the fallback, the title line as the share text | three taps from a dialogue search to the phone's share sheet | one or two sittings |
| M2 | Suggestion experiment: subtitle text plus the beat list to an OpenAI-compatible endpoint, beat ids back, validated and cached | five films scored blind against a pass mark written down beforehand, with a cost report | an evening plus the scoring |
| M3 | Review feed and batch export, only if M2 passes | twenty suggestions reviewed and the kept ones exported without opening the editor | two or three sittings |
| M4 | Split `main.py` (2,650 lines, 27 routes) into routers, guarded by the M0 snapshot | no route, path or response shape changed | one long sitting |
| M5 | Scan scheduler: overnight window, on-open priority, pause and resume | a night indexes films without touching the editor's responsiveness | two sittings |

Rulings, recorded so they are not re-argued:

- **No drag on mobile.** No In/Out handles on the ribbon, no snap-height sheet,
  no magnified frame above the finger. Taps only. Drag controls are desktop-only,
  and the sticky one-tap Set Start / Set End pair stays where it is. (The owner
  clips from a phone with limited fine motor control; this is a ship blocker.)
- **The Lines tab stays.** Re-homing dialogue under beats loses line selection
  for films with no beat index and for the eight multi-part items where beats
  exist only for part 1.
- **No pub/sub selection store.** `applySelection` is already the only writer.
  Subscribers that fire side effects from the 4Hz follow tick are the bug class
  v1.8.0 removed; side effects stay at the action site.
- **Review previews play the source range in the existing player**, never an
  encode per card.
- **Blind scoring, if M2 ships:** eight suggestions per film rather than twenty,
  the model's reason hidden while scoring, and the pass mark fixed in writing
  before the run (keep-rate at or above 50%, median five taps or fewer from
  suggestion to share, and at least a third of kept suggestions more than 15s
  from any clip already made, so the model is judged on finding new moments
  rather than agreeing with old habits).

### What M costs, measured

Measured on this host on 2026-12-10, not estimated. The reason to write it down
is that two of these are free and one is enormous.

| Thing | Time | Storage |
|---|---|---|
| Suggestion call, one film | 5-20s for the call | ~4 KB of ids, reasons and hook lines |
| M2, five films | under 10 minutes including scoring | under 50 KB |
| Suggestion pass, whole library | 3-5 hours if batched overnight | ~8 MB |
| Model cost per film | - | $0.002 at $0.15/$0.60 per million, $0.045 mid, $0.23 frontier |
| Model cost, five films / whole library | - | ~1 cent / $4.40 cheap; $96 mid; $479 frontier |
| Review feed, per candidate | 1.3s cold seek, 0.14s warm | zero |
| Batch export, 20 clips of 45s | ~4 minutes of encode, 6-8 with seeks | 0.57 GB |
| Beat scan, one 100-minute film | 28 minutes | 260-937 KB of index |
| Beat scan, one 8-hour overnight window | ~17 films | ~7 MB |
| Beat scan, the whole library | ~125 nights, 42 days of continuous compute | 0.5-1 GB |

The basis, so the numbers can be checked rather than believed:

- **Tokens:** a real `.srt` in this library is 1,800-2,300 lines, about 33 KB,
  which is roughly 9,200 input tokens per film.
- **Clip density:** 32 to 46 MB/min across the clips already on disk, average 38,
  so a 45-second clip is about 28 MB.
- **Encode speed:** about 4x realtime on the VAAPI tier.
- **Scan speed:** 17 seconds per film-minute on four cores, measured on an
  11.5-minute episode (196s).
- **Index size:** 4.9 MB for the 19 films indexed so far, 260 KB to 937 KB each.
- **Disk at the time of measuring:** DriveA 551 GB free (95% used), NVMe root
  645 GB free.

Nothing in M1 to M4 threatens that headroom. M5 does not either, but it is about
125 nights of spinner time for the whole library, so it should be framed as a
months-long background job rather than as "leave it running overnight".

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
- [ ] **A real queue instead of semaphores.** Two semaphores bound fan-out but
      not footprint. A supervised FIFO with a per-client quota, queue depth in
      `/healthz`, and a deadline on every subprocess would make the load
      behaviour a design instead of a hope.
- [ ] **`/metrics` and structured logs.** Encode duration by tier (VAAPI vs
      libx264), cache hit rate, queue depth, request timing. This is what turns
      "feels faster" into a number I can quote.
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
- [ ] **Coverage in CI, plus the tests that are missing.** Coverage report,
      target 80% on the backend, and the specific gaps: `_env` precedence
      (`SCENESTER_*` beating `CLIPARR_*`) is a documented compatibility promise
      with no test behind it, and Pydantic validation of clip ranges deserves
      property-based tests rather than example-based ones.
- [ ] **Frontend tests.** There is no frontend test framework at all — CI only
      syntax-checks the JS. A headless Playwright smoke of the clip flow,
      running in CI, would catch the class of regression that currently only
      real-device testing catches.
- [ ] **Accessibility pass.** Keyboard traversal of the mark/fine-tune flow,
      `aria-label` on every icon control, a 44px touch floor enforced in CSS
      rather than by convention, visible focus rings. The delete control was
      once a 22x20px unlabelled x next to Download; that was found by review,
      not by a test, which is the point of adding one.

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

## P4 — Semantic beats (promoted into M2 and M3 on 2026-12-10)

**Status change:** this was "deliberately last" and is now the first thing after
M1, because it is the cheapest test of the whole direction and the API-key
decision it was waiting on has been made (off unless configured, subtitle text
only, never frames, beat ids back rather than prose). The contract below still
holds and is what M2 builds. The effort line at the end of this section is
superseded by the measured costs under M.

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
- [ ] **Effort:** superseded. M2 is one evening for the ranking call plus the
      blind scoring pass; the measured costs (tokens, dollars, cache size) are in
      the M section. The blocker this item was waiting on, an API-key decision,
      is resolved: the feature stays off unless `SCENESTER_LLM_*` is configured.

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
- Additional tests since (multi-range cuts, the Lines basket, the beat index,
  line ticks, cut preview, the selection refactor) bring the suite to 177
  backend tests, all green in CI.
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
| P3 distribution | ~2-3 h plus publishing | After P1 |
| M0-M1 hardening and share sheet | ~1 day | Next |
| M2 suggestion experiment | an evening plus scoring | Next; decides whether M3 happens |
| M3 review feed and batch export | ~2-3 sittings | Only if M2 passes |
| M4 router split | one long sitting | After M1, guarded by the M0 snapshot |
| M5 scan scheduler | ~2 sittings | After M4 |
| P4 semantic beats | folded into M2/M3 | Promoted 2026-12-10 |

Time and storage per step, with the measurement behind each number, are in the
M section above. The one figure worth remembering is the last row of that table:
indexing the whole library is about 125 nights of spinner time, so the scan
scheduler is a background job measured in months, not an overnight run.

The ordering is deliberate in one respect only: P0 is not about polish. It is
the only phase where the cost of a reader finding it out is higher than the
cost of fixing it.

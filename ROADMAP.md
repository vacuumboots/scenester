# Roadmap

**Complete as of 2026-12-30 (v2.18.1).** Every planned phase shipped. The
shipped record, with the measurements and decisions behind each item, is in
[docs/HISTORY.md](docs/HISTORY.md); per-release notes are in
[CHANGELOG.md](CHANGELOG.md). This file is the status: where it stands, the
little that is optional, what is deliberately not done, and the resume bullets.

## Where it stands

| Phase | Shipped |
|---|---|
| P0 hardening | 2026-11-10, v1.0.0 |
| P1 first 90 seconds | 2026-11-11, v1.0.0 |
| P2.5 beat index (Moments) | v1.3.0 - v1.5.0 |
| P2 depth | closed v2.8.0 |
| P2.6 performance | v2.6.3 - v2.6.13 |
| P2.7 code craft | v2.6.5 - v2.8.0 |
| P2.8 phone flow audit | v2.6.9 - v2.6.11 |
| P2.9 export size | v2.11.0 |
| P2.10 editor trims | v2.16.0 |
| TV mode and its back navigation | v2.18.0, v2.18.1 |
| README stills and demo loop | 2026-12-30, docs only |

468 backend tests, 60 Playwright runs (390x844 and 360x800), coverage 85%
measured against a 79% gate, CI green, ruff clean. One household's tool, in
daily use on desktop and phone. The library it runs against is a large
personal collection of films and TV shows, with some films carrying a beat index.

## Optional, not started

Neither is engineering, both face outward, so they wait for a day the repo wants
attention rather than a code session.

- [ ] **An `awesome-selfhosted` PR and one r/selfhosted post.** Not for stars;
      for other people's setups finding edges this one did not.
- [~] **The social preview image.** `screenshots/social-card.png` is committed
      (1280x640, generated from `screenshots/social-card.html`, no film
      artwork); uploading it under GitHub Settings > Social preview is a web UI
      step with no API.

## Not doing (recorded so it is not proposed again)

**Moment-first** (costed 2026-12-10, declined 2026-12-11). "Suggest moments,
review a feed, batch export" fails this project's own test: one user, one
household, and the path that matters is one good clip when I want one. It would
also have cut into the editor that had just been rebuilt and reviewed on a
phone. The reasoning and the measured costs are in
[docs/HISTORY.md](docs/HISTORY.md#not-doing-moment-first-costed-2026-12-10-declined-2026-12-11).

**Semantic beats** (P4, parked 2026-12-11). The beat index stays deterministic:
240 cuts become ~17 places without a model, because a model is slower, invents
cuts that are not there, and cannot be explained in a code review. If it is ever
attempted the boundary is already written down: an LLM ranks candidate beat ids
from the index (timecode, length, first line, descriptor) and never looks at a
frame; beat ids come back, never timestamps; every id is validated against the
index; off unless `SCENESTER_LLM_*` is configured; subtitle text only leaves the
host; results are cached per film keyed on subtitle hash, index version and
prompt version. The failure worth designing for is a thin index: a slow film
with 31 shots gives the model almost nothing, and it will still answer, so the
UI has to show what the model was given.

## Explicit non-goals

- Multiple users, OIDC, or a hosted SaaS version. It is one household's tool.
- Kubernetes, Helm, or an operator. One container on one host, on purpose.
- A native mobile app. The PWA is already installed on the phone it is used
  from.
- Streamable upload / share targets. Cancelled: Streamable no longer hosts
  media. A share target is an open question, not a backlog item.

## Resume bullets (keep this current as items ship)

Written to be pasted, with numbers that are measured rather than estimated:

- Built and shipped a self-hosted Plex clipping tool (FastAPI, vanilla JS,
  Docker) that streams, scrubs, and exports frame-accurate 1080p clips from a
  large personal library of films and TV shows, used daily on desktop and phone.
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
- Built a deterministic beat index over the library: ffmpeg scene scores, a 3 fps
  colour descriptor stream, and silence and fade detection merged in plain
  Python (three passes, 19x realtime on an M1 Max, 3.3x on a 4-core host, no
  model, no GPU), exposed as tappable Moments that replace playhead scrubbing.
- Added a TV mode without touching the film workflow: a separate `GET /api/tv`
  payload (shows -> seasons -> episodes), its own grid, search and recents, and
  a history entry for the show view so the phone's back button walks editor ->
  show -> all shows -> Movies.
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
- 468 backend tests and 60 Playwright runs (touch floor, keyboard path, clip
  flow, TV mode) against recorded API fixtures, green in CI with a coverage gate.
- Split a 3,336-line FastAPI module into focused ones (clip naming, caption
  rules, then seven router modules) and a 4,151-line frontend globals file into
  ES modules with no bundler and no behaviour change, guarded by a committed
  OpenAPI snapshot and 468 tests.
- Made beat scans yield to interactive work: every scan pass now runs behind
  `nice -n 10` and `ionice -c 3`, which took cold frame extraction during a
  135-minute scan from a 2554 ms mean to 1540 ms on the same host, at the cost
  of a scan about 25 % slower while Plex transcodes.
- Cut a page-load payload from 115 ms to 3 ms by encoding and gzipping the
  532 KB library listing once per refresh instead of on every request, with
  the response bytes proven identical (same size and sha256 before and after).
- Cut export size roughly in half without a visible loss (SSIM 0.984 against
  the old render) by raising the quantiser to 30, stopping 720p sources being
  upscaled to 1080p, and keying the clip cache on the encoder setting.
- Hardened the deployment: container off the published host port behind a
  reverse proxy on a shared Docker network, non-root with all capabilities
  dropped, shared-secret API layer with Plex PINs bound to the requesting
  client, and CPU/memory limits so an export cannot starve the host's
  transcoder. Pinned base images, ffmpeg and a hashed Python lockfile installed
  with `--require-hashes`.

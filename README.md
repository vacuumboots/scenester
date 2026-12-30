# Scenester

**Clip movies from your Plex library by picking the lines of dialogue you
want.** Browse, scrub a live preview, mark a range, and download a
frame-accurate 1080p clip.

[![CI](https://github.com/vacuumboots/scenester/actions/workflows/ci.yml/badge.svg)](https://github.com/vacuumboots/scenester/actions/workflows/ci.yml)
[![Publish image](https://github.com/vacuumboots/scenester/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/vacuumboots/scenester/actions/workflows/docker-publish.yml)
[![tests](https://img.shields.io/badge/tests-468%20passing-brightgreen)](#development)
[![python](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)
[![release](https://img.shields.io/github/v/release/vacuumboots/scenester)](https://github.com/vacuumboots/scenester/releases)

Self-hosted, one container, no database. It runs unprivileged, exports through
ffmpeg on the server, and uses an Intel iGPU if you have one.

<p align="center">
  <img src="screenshots/demo.webp" alt="Jumping to a moment, selecting six dialogue lines, and making a cut from The Passion of Joan of Arc" width="88%">
  <br>
  <sub>Jump to a moment, pick a run of dialogue, make the cut. Recorded from a live instance on
  a public-domain film by <code>scripts/record_demo.py</code>.</sub>
</p>

<p align="center">
  <img src="screenshots/library-desktop.jpg" alt="Scenester movie library grid on desktop" width="62%">
  <br>
  <sub>The library grid, searchable and sortable. Shown with a demo library of fourteen
  public-domain films: the real one is 2,124 titles, and their artwork is not mine to
  republish.</sub>
</p>

<p align="center">
  <img src="screenshots/editor-desktop-clean.jpg" alt="Clip editor on desktop with a live video preview" width="62%">
  <br>
  <sub>The editor. The movie streams in the page. Mark a start and an end, then download the clip.</sub>
</p>

<p align="center">
  <img src="screenshots/editor-desktop-multi-lines.jpg" alt="Selecting a run of dialogue lines marks the matching clip range" width="62%">
  <br>
  <sub>Editing by dialogue. Select lines and the clip range follows. Six lines here make a 117.1s clip.</sub>
</p>

<details>
<summary>More screenshots: TV mode, quote search, the film strip, transcript search, mobile</summary>

<p align="center">
  <img src="screenshots/library-desktop-tv.jpg" alt="TV mode: the library switch set to TV, shows as a poster grid" width="62%">
  <br>
  <sub>TV is a mode of its own on the same switch, never mixed with the films: shows are a
  poster grid with their seasons inside. Shown with the same demo library listed as shows.</sub>
</p>

<p align="center">
  <img src="screenshots/library-desktop-quote-search.jpg" alt="Searching every movie's dialogue by quote" width="62%">
  <br>
  <sub>Quote search, for when you remember the line and forgot the movie. Every hit is a click
  from clipping; this query is from the 1928 film, so the result set is deliberately small.</sub>
</p>

<p align="center">
  <img src="screenshots/editor-desktop-finetune-filmstrip.jpg" alt="The film strip: a row of scene thumbnails under the ribbon" width="62%">
  <br>
  <sub>The film strip, when you want it: one thumbnail per scene across the whole film, a tap
  to jump. The ribbon above it is the entire film in 20 pixels, with a mark for every beat.</sub>
</p>

<p align="center">
  <img src="screenshots/editor-desktop-line-search.jpg" alt="Searching lines within a movie's transcript" width="36%">
  <img src="screenshots/library-mobile-manual.jpg" alt="Movie library on mobile" width="180">
  <img src="screenshots/editor-mobile-manual.jpg" alt="Clip editor on mobile" width="180">
  <br>
  <sub>Searching within one movie's transcript, and the whole workflow on a phone</sub>
</p>

</details>

<p align="center">
  <sub>Every screenshot here is from a public-domain film, and the grid is a demo library of
  pre-1930 titles; <code>scripts/fetch_demo_posters.py</code> and
  <code>scripts/shoot_screenshots.py</code> regenerate them.</sub>
</p>

## What it does

Most clip tools make you drag slider handles and hope. Scenester reads your
subtitles, so the clip range follows the script instead of an abstract
timeline.

- **Edit by dialogue.** Every line under the playhead is listed with its
  timestamp. Tap a line to select it, shift-tap to extend, and the clip's start
  and end snap to the dialogue you picked. Mark Start/End instead and the
  covered lines light up. Both views edit the same range.
- **Or edit by place.** A beat index turns the film's camera cuts into a grid
  of tappable beats, a shot list grouped into locations, so the edit starts
  from a picture instead of a dragged playhead. One pass set per film, cached;
  three granularities; tap to seek and mark, `+` to append it to the cut. The
  button then shows that range's number in the tray, and tapping it again takes
  the range back out.
- **Scans run on the server, so you can walk away.** Start an index and leave
  the page: the build is a server task, not a browser one. The library grid
  marks indexed films, shows a live percentage on the one scanning, and says
  `queued` when a film is waiting behind it.
- **Filter the grid by beat index.** All, With beats, or No beats, in the
  library header, so finding the films you can edit by beat (or the ones you
  have not scanned yet) is a tap rather than a scroll through 2,000 posters.
- **Quote search across the whole library.** Flip the search box to **Dialogue**,
  type a phrase, and see which film says it and when. One click opens it ready
  to clip.
- **TV, in its own mode.** A small Movies | TV switch on the library row opens
  the TV collection; Movies stays the default. Shows are a poster grid of their
  own, and a tap opens the show with its seasons as headings over episode
  cards (`S01E02 · runtime`) instead of a flat list. The two libraries never
  mingle: TV has its own search (shows, then episodes) and its own recents, and
  the Dialogue quote search stays on the film library.
- **Audition before committing.** Double-tap a line to loop exactly that span.
- **Frame-precise nudging.** Ten buttons per edge, −30s through +30s, with
  single-frame steps as well (1 frame ≈ 0.04s). Buttons, because fat thumbs
  exist.
- **Captions that look like captions.** Burn in word-chunked lines with a live
  preview over the player that mirrors the encoder: **Bold outline**, **Box**,
  **TikTok** (heavier stroke and shadow) and **Karaoke** (a sweep that fills the
  spoken word in your chosen highlight colour), across four positions, three
  sizes, one to four words per caption, two text colours and a pop or fade
  entrance. Presets, not sliders, and chunks are timed so one line never lands
  on top of the last.
- **Extras.** 9:16 vertical crop, MP4 or GIF output.
- **Full editing on a phone**, portrait and landscape, with a two-up library
  grid and 44px-plus touch targets throughout.
- **Plex login** through OAuth (PIN flow) or a preset token. A now-playing
  banner offers Quick Clip for whatever is paused in Plex.
- **The audio track you want.** Files with a dub carry it as the first stream,
  so this follows the track Plex marks as selected (the original language) and
  lets you pick another when there is more than one. Clips always re-encode to
  AAC, which also means a silent preview still exports with sound.

## Architecture

```mermaid
flowchart LR
  subgraph browser
    UI["vanilla JS SPA<br/>PWA, no build step"]
  end

  subgraph host
    PX["Caddy or any proxy<br/>handle_path /scenester"]
    subgraph container["container: uid 1000, cap-drop ALL, loopback port only"]
      API["FastAPI<br/>gate → Plex client → ffmpeg"]
    end
    GPU[/"/dev/dri/renderD128<br/>(optional)"/]
    CACHE[("clips + frame cache<br/>bind-mounted")]
    MEDIA[("media library<br/>read-only")]
  end

  PLEX["Plex Media Server"]

  UI -->|"relative /api and Range requests"| PX
  PX -->|"scenester:8096 on a docker network"| API
  API -->|"HTTP + token"| PLEX
  API -->|"decode → scale → encode"| GPU
  API -->|"reads, ffprobe, seeks"| MEDIA
  API -->|"writes clips, caches frames"| CACHE
```

No database. Configuration is environment variables. The Plex token and the
derived-artefact cache share one volume, and clips are plain files on disk.

## Design decisions

Each of these replaced something measurably worse. The code has a comment next
to each one explaining the failure behind it.

- **Re-encode, never stream copy.** Stream copy can only cut on keyframes, which
  can land seconds away from the line you clicked. Every clip is decoded and
  re-encoded so the cut lands on the frame you marked.
- **Subtitles drive the editor.** The `.srt` parser feeds line selection,
  cross-library quote search, and caption burning. The clip range and the
  script are the same object.
- **Caption chunks are sequential by construction.** Each line is split into
  word groups and paced inside its own airtime, then a forward-only pass pushes
  any group that still collides. Overlapping events are not cosmetic: libass
  stacks them, so the second line renders *above* the first instead of after
  it, which is exactly what used to happen on fast dialogue.
- **The burn is a generated ASS document, not SRT plus `force_style`.** Two
  measured reasons: ffmpeg hands `force_style`'s `Alignment` to libass in legacy
  SSA numbering (which drew the Top preset middle-left and Middle top-left), and
  per-word karaoke highlighting only exists in ASS. The preview in the browser
  mirrors the same PlayRes numbers and word timing, and a parity test runs the
  JS chunker against the Python one so the two cannot drift apart.
- **The filename is the cache key.** It carries title, year, media id, range,
  and every render option. Any option that changes pixels has to change the
  name, or an export silently re-serves the previous render. Title-only names
  collided across same-titled films (this library has three called *Mother*)
  and across non-Latin titles, which all slugged to `unknown`.
- **Write to `.part`, then verify.** Encodes write `<name>.part`, get checked
  with `ffprobe` for a positive duration, and only then get `os.replace`d into
  place. `-movflags +faststart` writes the index last, so a killed encode
  leaves a file that looks fine and opens nowhere.
- **Beats from ffmpeg's own signals, in three passes.** Shot boundaries come
  from ffmpeg's scene score, the grouping descriptors from a 3 fps raw frame
  stream, pauses from `silencedetect` and fades from `blackdetect`. An earlier
  version bundled all of that into one ffmpeg with three video outputs; it
  queued raw frames for every output at once and the container's 3 GB limit
  killed it on the first film. One decode per pass is slower and cannot do that.
- **The beat index stores measurements, not conclusions.** It keeps shots,
  colour descriptors, pauses, fades and subtitle lines; the beats themselves are
  re-merged per request. That is what makes the granularity presets free and
  what makes the feature re-tunable without another decode of the film.
- **Unprivileged, with the gate in the app.** A reverse proxy can't
  authenticate per app when one Caddy terminates TLS for twenty services. So
  the shared secret lives in the app, the container runs as uid 1000 with no
  capabilities, and the only port binding left is on loopback. Nothing on the
  LAN can reach it until a proxy is put in front.
- **Relative URLs everywhere.** The same build works at `:8096/`, at
  `/scenester/` behind `handle_path`, and behind any other prefix-stripping
  proxy. No configuration, no `<base>` tag.

## Measured

Numbers from the host this runs on (4-core Haswell i5, media on spinning
disks). The encode pair was re-measured on 2026-12-01, both paths back to back
on one film at the same offset, twice: at load average 1.5 and again at 2.9.
The CPU tier moves with whatever else the host is doing; the GPU tier does not.
`scripts/bench_encode.sh` reproduces both, and prints each output's mean
colour so a green encode cannot hide behind a zero exit code:

| What | Before | After |
|---|---|---|
| 60s clip encode, 1080p H.264 | 129 to 142s (libx264) | 9.1 to 9.2s (VAAPI) |
| 12s clip encode, measured end to end | n/a | 3.21s (3.7× realtime) |
| 58s 1080p clip with captions, file size | 29.4 MB (4.0 Mbps) | ~14 MB (1.9 Mbps) |
| 292s 1080p clip, file size vs the source | 31.9 MB (0.74 Mbps, 0.35x source) | 84 MB (2.3 Mbps, 1.08x source) |
| Library listing payload | ~490 KB | ~88 KB gzipped |
| Library listing, warm | n/a | ~0.26s |
| Cold film-strip frame | n/a | ~1.3s per frame (a real seek) |
| Beat index build, 1080p film on this host | n/a | 196s for 10.7 min (3.3× realtime) |
| Beat index build, same 11.5-min episode on an M1 Max | n/a | 37s (19× realtime) |
| Beat index, cached film | n/a | instant; presets re-merge in memory |
| Quote index, 1,521 films with subtitles | 53.4s (parsed every boot) | 2.5s from a 75 MB cache |
| Tests | 0 | 468 |
| Image rebuild, frontend-only change | 10 to 15 min | ~2.5s |

## Limitations

In the order they're likely to bite:

- **Multi-part films only clip in part 1.** The timeline uses Plex's whole-item
  duration, but path translation returns one part, so a range past the first
  part seeks past EOF. Eight items in this library are affected.
- **`.srt` only.** One directory has `.ass`/`.ssa` files with no `.srt`, and
  about a quarter of titles have no subtitle file at all. Those get no line
  selection and no captions.
- **Previews stream the original file.** There's no 480p proxy, so scrubbing a
  4K remux is limited by the disk, not the CPU. This is a deliberate trade (no
  transcode chain to tune) and the reason the film strip is opt-in.
- **A preview is silent when the audio is AC-3, E-AC-3, DTS or TrueHD.** The
  same no-transcode rule: browsers can't decode those, so the picture plays and
  the volume control greys out. 42 of a 300-film sample of this library are
  affected. The editor says so above the player and names the codec; the export
  is unaffected, because clips always re-encode to AAC.
- **One library, one user, one Plex server.** No accounts, no sharing, nothing
  multi-tenant.
- **Dialogue search covers films, not TV.** The quote index is built from the
  movie sections, so the Dialogue toggle is hidden in TV mode; there the search
  field matches show and episode titles.
- **Quote search parses subtitles once and caches the result.** ~2,100 films
  and ~1.2M lines cost tens of seconds of seeks on the first build, which is why
  the index is written to `/data/cache/quotes.json` and loaded back on restart
  (2.5s, versus 53.4s to rebuild). Each film carries the size and mtime of the
  subtitle it came from, so a new or edited `.srt` re-parses that film alone.
- **Beat scans run one at a time.** Each is roughly a third of realtime on this
  4-core host, so a feature film is half an hour of one core. A second film
  queues behind it and the UI says so rather than pretending to work.
- **No share targets.** Uploading straight to a platform is an open question.
  The tool ends at "download the file".

## Setup

One container. Everything not shown below has a default.

```bash
git clone https://github.com/vacuumboots/scenester.git
cd scenester
cp .env.example .env          # set PLEX_URL and (recommended) an access token
docker compose up -d
```

Open `http://localhost:8096` and sign in with Plex, or put `PLEX_TOKEN` in
`.env`.

Two things the compose file expects you to know about your machine:

1. **`PLEX_MEDIA_PATH`**: the left side of the media bind mount has to be the
   folder your Plex library reports its files in. It's mounted read-only
   because Scenester never writes media.
2. **Ownership**: the container runs as uid 1000, so the clip and cache binds
   must be writable by it:
   `mkdir -p clips data && sudo chown -R 1000:1000 clips data`.
   If your ids differ, the compose file has `PUID`, `PGID`, and `RENDER_GID`.
   `getent group render` gives the gid the VAAPI device needs.

<details>
<summary>Not using Compose?</summary>

```bash
docker run -d --name scenester \
  --user 1000:1000 --group-add 992 \
  --cap-drop=ALL --security-opt=no-new-privileges \
  --memory=3g --cpus=3 --pids-limit=512 \
  --add-host=host.docker.internal:host-gateway \
  --device /dev/dri/renderD128 \
  --env-file .env \
  -p 127.0.0.1:8096:8096 \
  -v /path/to/your/media:/media:ro \
  -v "$PWD/clips:/tmp/clips" -v "$PWD/data:/data" \
  --restart unless-stopped \
  ghcr.io/vacuumboots/scenester:latest
```

On a host with no render node, drop `--device` and set
`SCENESTER_DISABLE_VAAPI=1`. If a reverse proxy reaches the container by name on
a shared Docker network, drop `-p` as well. This instance runs that way.
</details>

### Behind a reverse proxy

Any proxy that strips a path prefix works. Caddy:

```
handle_path /scenester/* {
    reverse_proxy scenester:8096
}
```

`scenester:8096` is the container name on a shared Docker network. You can point
the proxy at a published host port instead, but then that port exists for no
reason.

## Configuration

Every setting is optional and documented with its default in
[`.env.example`](.env.example). These are the ones that change behaviour:

| Variable | Default | What it does |
|---|---|---|
| `PLEX_URL` | `http://host.docker.internal:32400` | Where Plex is |
| `PLEX_TOKEN` | none | Skip the in-app login |
| `SCENESTER_ACCESS_TOKEN` | none | Shared secret for the API. Unset means open |
| `SCENESTER_FRAME_CONCURRENCY` | `2` | Concurrent frame extractions. **The load lever** |
| `SCENESTER_CLIP_CONCURRENCY` | `2` | Concurrent encodes (each is a full pipeline) |
| `SCENESTER_CLIP_QUEUE_MAX` | `8` | Requests allowed to wait behind those; beyond it answers `429` |
| `SCENESTER_CLIP_ENCODE_TIMEOUT_FACTOR` | `30` | Encode deadline = requested length x this, floor 120s |
| `SCENESTER_MAX_REQUEST_BYTES` | `262144` | Largest request body accepted, refused before parsing |
| `SCENESTER_LOG_LEVEL` | `info` | `debug`, `info`, `warning` or `error` for the JSON log lines |
| `SCENESTER_CACHE_MAX_AGE_DAYS` | `14` | Prune cached frames/thumbnails |
| `SCENESTER_CLIP_MAX_AGE_DAYS` | `0` | Prune finished clips (0 = keep) |
| `SCENESTER_DISABLE_VAAPI` | none | Decode on the CPU instead of the iGPU (encoding is always libx264) |
| `SCENESTER_BEAT_FFMPEG_THREADS` | none | Decoder threads for a beat scan (scans already run niced at idle I/O) |
| `SCENESTER_SESSIONS_TTL` | `15` | Seconds `/api/sessions` (Now Playing) is cached; `0` turns the cache off |
| `SCENESTER_QUOTE_STORE` | `json` | `sqlite` keeps the subtitle-line index on disk (FTS5) instead of in memory; same answers, ~300 MB less RSS |

On a dedicated host, only `PLEX_URL` and `PLEX_TOKEN` matter. On a box shared
with Plex, the two concurrency settings decide whether opening the film strip
slows everything else down. 12 concurrent frame requests once took this host
from load 2.1 to 8.6, because each frame is a physical seek.

## Security

Scenester is built to sit on a private network behind a reverse proxy.

- **Shared-secret gate on the API.** Set `SCENESTER_ACCESS_TOKEN` and every
  `/api/*` route requires it: `X-Scenester-Token: <token>` for scripts, or the
  browser's unlock screen, which trades the token for an HttpOnly cookie.
  Unset turns the gate off, which is only sane when nothing but you can reach
  the container.
- **Nothing is published beyond loopback.** The compose file binds
  `127.0.0.1:8096` so you can open the app on the host itself. That address is
  not reachable from the LAN; reach it from anywhere else through a proxy.
- **Unprivileged container.** uid 1000, `--cap-drop=ALL`, `no-new-privileges`,
  and only the render device. It never needs root: no package installs, no
  privileged ports, no writes outside its two volumes.
- **Plex PINs are bound to the client that created them.** Without that, any
  reachable client could start a PIN, approve it with its own Plex account,
  and overwrite the stored token.
- **The Plex token is a file in `/data`**, not in the image or the
  environment, unless you pass `PLEX_TOKEN`.

The gate is one shared secret. It tells "someone on my network" apart from "me"
and nothing more. If you need user accounts, look elsewhere. Multi-user support
is a stated non-goal in the [roadmap](ROADMAP.md).

## Development

The frontend has no build step: native ES modules loaded straight by the
browser, one stylesheet, relative URLs. `frontend/index.html` loads one entry
script (`static/js/main.js?v=<version>`, the same version string as
`style.css?v=<version>`, so a release bumps two numbers, not three); every
module under `frontend/static/js/` is imported by name.

```bash
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
uvicorn main:app --reload --app-dir backend
python -m pytest -q
python -m ruff check .                               # lint gate (ruff.toml)
```

`ruff.toml` at the repo root selects the pycodestyle error codes, pyflakes,
isort and bugbear; the reasoning for what is in and what is left out is in the
file. Ruff is a dev dependency: it never reaches the runtime image.

The backend is flat modules under `backend/`. `main.py` assembles the app;
`routes_*.py` is one `APIRouter` per cluster (auth, library, frames, beats,
quotes, media, clips) over an engine module (`clips.py`, `frames.py`,
`quotes.py`, `beats.py`, `captions.py`, `naming.py`, `plex.py`); the shared
layer is `config.py`, `eventlog.py`, `metrics.py`, `state.py`, `access.py`,
`middleware.py` and `housekeeping.py`. `docs/ARCHITECTURE.md` has the map.

The frontend is the same shape: `main.js` is the entry (boot plus the
`Object.assign(window, {...})` block that backs the inline `on*` handlers in
`index.html`), `store.js` owns the selection and the shared state, `dom.js`
and `api.js` are the two shared helpers, and each view is a module
(`library.js`, `editor.js`, `player.js`, `ribbon.js`, `beats.js`, `lines.js`,
`tray.js`, `export.js`, `sessions.js`, `mobile.js`, `auth.js`). CI
syntax-checks every module with `node --check`.

`pytest.ini` carries the coverage flags, so a plain `python -m pytest -q` prints
per-file coverage and fails below the floor. A local run and CI therefore measure
the same thing, and the floor only ever moves up:

```bash
python -m pytest -q                                  # coverage + gate (79%)
python -m pytest -q --cov-report=html                # htmlcov/index.html
python -m pytest -q --no-cov -x                      # fast loop, one failure at a time
```

The image installs dependencies from `backend/requirements.lock.txt` with
`--require-hashes`. After changing `requirements.txt`, regenerate it:

```bash
pip-compile --generate-hashes --output-file requirements.lock.txt requirements.txt
```

`STATIC_DIR` resolves automatically (container layout first, then the repo's
`frontend/`). CI runs ruff and the pytest suite, the Playwright checks in
`tests/frontend` (`npx playwright test`), builds the image, and smoke-tests it
against `/healthz` before anything is published.

`/healthz` is the real readiness probe. It checks cache writability, ffmpeg and
ffprobe, and the media mount. `/` and `/api/auth/status` stay 200 even when the
app is useless, so the container healthcheck doesn't use them.

`/metrics` is the other read-only endpoint: Prometheus text format, no exporter
and no dependency. It reports encode wall time by tier, how long a request waited
for a free slot, queue depth, frame and thumbnail cache timings, beat scan time,
per-route request timing, and the clips directory size. Labels are bounded enums
only, so nothing in it names a film. Like `/healthz` it sits outside the access
gate, which is what makes it scrapeable; keep it on a private network, as here.

### Queue, cancel and limits

Encoding is bounded twice. `SCENESTER_CLIP_CONCURRENCY` caps how many encodes run
at once; `SCENESTER_CLIP_QUEUE_MAX` caps how many may wait behind them, and beyond
that `POST /api/clip` answers `429` with `Retry-After` rather than accepting a job
that will not start. A waiting job is not a mystery: `GET /api/clip/status/{file}`
reports `state` (`queued` / `running` / `done` / `cancelled`), `queue_position` and
`queue_depth`, and `DELETE /api/clip/{file}` cancels it, killing the ffmpeg child
if one is already writing. Every encode also has a deadline
(`max(120s, length x 30)`, capped at four hours) so a wedged process cannot hold a
slot until a restart, and request bodies are refused above
`SCENESTER_MAX_REQUEST_BYTES` before they are parsed. `/healthz` reports the queue (waiting, running, oldest wait) without ever going unhealthy for it.

### Logs

Every line on stdout is one JSON object, and a record emitted inside a request
carries that request's id, which `asyncio.create_task` copies into the encode it
starts:

    docker logs scenester | grep '"request_id":"ab12cd34ef56"'

returns the request and the encode together. `X-Request-ID` is honoured from a
client or proxy and echoed back, `SCENESTER_LOG_LEVEL` filters by level, static
assets are not logged per request, and uvicorn's own access log is off so there is
one shape of request line rather than two. The event list and field names are in
`docs/ARCHITECTURE.md`.

The demo loop is generated, not hand-recorded. `scripts/record_demo.py` drives
a real instance in headless Chrome over the DevTools Protocol, clicks the app's
own buttons, and captures frames; `scripts/assemble_demo.py` turns them into the
animated WebP. (A GIF of the same frames is 4 MB; the WebP is 0.5 MB.) Point it
at your own instance to re-shoot the loop.

### Keyboard shortcuts

| Key | Action |
|-----|--------|
| I / O | Mark clip start / end |
| Space | Play / pause |
| ← → | Nudge start ±1s (Shift = ±10s) |
| Alt + ← → | Nudge end ±1s (Shift = ±10s) |
| Enter | Download clip |
| Escape | Back to library |

## How this was built

I built this for something I actually do: cutting clips out of films to post.
It has been in daily use since July, and the bug stories are in
[`CHANGELOG.md`](CHANGELOG.md), the self-audit is in
[`docs/audits/`](docs/audits/), a short piece from the first commit to an
imagined finish is in [`docs/STORY.md`](docs/STORY.md), the state of the project
is in [ROADMAP.md](ROADMAP.md), and the phase-by-phase record behind it is in
[`docs/HISTORY.md`](docs/HISTORY.md).

An AI assistant (DeepSeek) did much of the typing. I say so up front because it
changes what the code is evidence of. The design decisions, the debugging, the
measurements, and every claim in this README are mine to defend, and the
mistakes are in the changelog next to the fixes. Take the pure-green encode,
caused by a corrupt NV12 surface coming back from `hwdownload` on i965. Finding
that took a session with `ffmpeg -loglevel debug` and a colour histogram, and I
did it myself.

## License

MIT

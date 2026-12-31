# AGENTS.md

Hello, model.

This page is for you, the thing about to parse or change Scenester. The owner
reads the README. You read this, then the code. If a sentence here disagrees
with a file, believe the file and fix the sentence.

## What this is

Scenester clips films from a Plex library by picking the dialogue lines you
want, or by tapping camera cuts. One FastAPI container, a vanilla JS page,
ffmpeg, and files on disk.

## Map

- `backend/`: flat modules, imported by name (`import plex`). `main.py` wires
  the app. `routes_*.py` is one router per cluster. Engines: `clips.py`
  (ffmpeg, queue, `.part` promote), `frames.py`, `quotes.py`, `beats.py`,
  `captions.py` (Blood parse, chunking, ASS burn), `naming.py` (the only
  filename), `plex.py`. Shared: `config.py`, `eventlog.py`, `metrics.py`,
  `state.py`, `access.py`, `middleware.py`, `housekeeping.py`.
- `frontend/`: `index.html`, one stylesheet, native ES modules under
  `static/js/`. No bundler. `main.js` is the entry and the only `window`
  surface for inline `on*` handlers. `store.js` owns shared state.
  `captions.js` is the preview chunker.
- `tests/`: pytest files plus `openapi_snapshot.json`. Playwright is in
  `tests/frontend/`. `scripts/` holds benches, demo, and screenshots.
  `docs/` holds the technical notes, architecture, and audits.
- `experiments/blood-srt/`: the Blood SRT parser. `CHANGELOG.md` holds bug
  stories. `ROADMAP.md` holds status. Root also has `Dockerfile`,
  `docker-compose.yml`, `pytest.ini`, `ruff.toml`, `.env.example`.

`docs/ARCHITECTURE.md` is the module map. Read it before you move a rule.

## How to run, test, lint, build

CI (`.github/workflows/ci.yml`) is the source of truth. From the repo root:

```bash
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
curl -fsSL https://blood-lang.org/install.sh | sh -s -- --version 0.0.28
export PATH="$HOME/.blood/bin:$PATH"
experiments/blood-srt/build.sh
python -m ruff check .
python -m pytest -q
```

Pytest needs the `blood_srt` binary; `conftest.py` refuses to collect without
it. `pytest.ini` still names `backend/tests`; the files live in `tests/`, and
pytest falls back to a recursive search. Coverage floor is 79%. Do not lower it.

Frontend, same as CI (Node 20):

```bash
for f in frontend/static/js/*.js; do node --check "$f"; done
cd tests/frontend && npm ci && npx playwright install --with-deps chromium
npx playwright test
```

Playwright serves `frontend/` and stubs `/api/` from fixtures. Local app:
`uvicorn main:app --reload --app-dir backend`. Image, same as CI:
`docker build -t scenester:ci .` CI then smoke-tests `/healthz`. `/` stays 200
even when the app is useless. Compose is in the README. Copy `.env.example`.

## House rules

These are load-bearing. Breaking one usually ships a silent wrong clip.

- **Re-encode the cut.** Stream copy can only land on a keyframe, seconds from
  the line that was clicked. Video is libx264. Audio is AAC. VAAPI may decode;
  since v2.15.0 it does not encode. Multi-range concat may `-c copy` already
  encoded segments, then re-encodes if the duration does not match.
- **The filename is the cache key.** `naming.py` is the only place a name is
  decided. Any option that changes pixels, audio, encoder settings, or a cut
  digest must change the name, or the next export re-serves the old file as
  `ready`. Title-only names collided. Non-Latin titles all slugged to `unknown`.
- **Write `.part`, prove it, then `os.replace`.** Existence is not completion.
  `ffprobe` must report a positive duration. `-movflags +faststart` writes the
  index last, so a killed encode leaves a file that looks fine and opens
  nowhere. Pass `-f mp4` (or gif): ffmpeg cannot map a `.part` extension.
- **Keep the caption chunkers in parity.** `backend/captions.py` and
  `frontend/static/js/captions.js` implement one rule. Change both.
  `tests/test_caption_parity.py` runs them together. Overlapping chunks are
  not cosmetic: libass stacks them, so the second line draws above the first.
- **Relative URLs only.** Calls look like `api/library`, never `/api/library`.
  No `<base>` tag. The same build has to work at `/` and under a path prefix.
- **Stay unprivileged.** uid 1000, `cap_drop: ALL`, `no-new-privileges`,
  Compose publishes `127.0.0.1:8096`. Media is mounted read-only.
- **No database server.** Config is env vars in `.env.example`. `SCENESTER_*`
  falls back to `CLIPARR_*`. Optional `SCENESTER_QUOTE_STORE=sqlite` is a
  cache file, not a service to stand up.
- **Vanilla JS, no build step.** Bump the `?v=` on `style.css` and `main.js`
  together when you ship a frontend change. Inline handlers must stay on the
  `Object.assign(window, {...})` list; `tests/test_frontend_modules.py` checks.
- **JSON logs, request ids.** One object per line. Honour `X-Request-ID`.
  `/metrics` labels stay bounded enums. A label per film is a cardinality bomb.
- **Touch floor is 44x44.** Buttons, because fat thumbs exist. Playwright
  fails the build if a visible control is smaller or if its centre is covered.
- **One home per rule.** Cross-module refs stay qualified (`config.CLIPS_DIR`).
  HTTP surface changes need a deliberate OpenAPI snapshot regen
  (`UPDATE_OPENAPI=1`).
- **Beat scans stay three passes.** One ffmpeg with three outputs queued raw
  frames until the 3 GB limit killed it. Keep `nice` and idle I/O on scans.
- **Green frames are a colour bug.** After `hwdownload`, force
  `format=yuv420p`. `format=nv12` is a no-op on a corrupt i965 surface and the
  encode comes out pure green with exit code 0.

## Where to write things down

- A fix goes in `CHANGELOG.md`, with the bug story, not just the patch.
- A design change goes in the docs. Do not leave the reason only in a commit.
- Every fix gets a test. The suite is the memory.
- Do not invent a measurement. Re-run `scripts/bench_encode.sh` (or the
  matching script) or say you did not measure.

## Privacy

Never commit, screenshot, or describe the size or contents of the owner's
personal media library. Counts and inventories are out. Screenshots and demos
use public-domain films only. Do not add copyrighted subtitle files or posters.

## Honesty

An AI does a lot of the typing here. The owner defends every claim in the
README. Do not invent timings, bitrates, coverage, or "I verified this on the
live host". If you did not run it, say so. If a number is already published,
re-measure before you repeat it as new.

## Blood

The branch `blood-experiment` holds the Blood-language port of the `.srt`
parser. It started as an experiment. On current `main`, `captions.parse_srt`
calls that binary; `parse_srt_python` remains for comparison. Read
`experiments/blood-srt/README.md` before you touch the parser. Blood is
pre-alpha. Do not "simplify" the quirks that exist so the port matches Python.

## Closing

If the clip is the wrong film, check the filename. If the clip is green, check
the histogram. If you are about to add a database, go for a walk.

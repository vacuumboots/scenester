# Scenester

**Clip movies from your Plex library by picking the lines of dialogue you want.**

[![CI](https://github.com/vacuumboots/scenester/actions/workflows/ci.yml/badge.svg)](https://github.com/vacuumboots/scenester/actions/workflows/ci.yml)
[![Publish image](https://github.com/vacuumboots/scenester/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/vacuumboots/scenester/actions/workflows/docker-publish.yml)
[![python](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org)
[![license](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)
[![release](https://img.shields.io/github/v/release/vacuumboots/scenester)](https://github.com/vacuumboots/scenester/releases)

<p align="center">
  <img src="screenshots/demo.webp" alt="Jumping to a moment, selecting six dialogue lines, and making a cut from The Passion of Joan of Arc" width="88%">
  <br>
  <sub>Jump to a moment, pick a run of dialogue, make the cut. Recorded from a live instance on
  a public-domain film by <code>scripts/record_demo.py</code>.</sub>
</p>

## Why I built it

I like posting clips from films, and I wanted an easier way to cut them out of
my own Plex library. Most clip tools make you drag slider handles and hope. With
Scenester, I find the lines I want, pick them, and download the clip. It's a fun
project that I started in July 2026, and I've been using it daily on my desktop
and my phone.

It's self-hosted: one Docker container, no database. Your clips are saved as
plain files on your own server.

## What it can do

- **Edit by dialogue or by scene.** Pick subtitle lines, or scan a film for its
  camera cuts and choose from a grid of moments. Then fine-tune the start and
  end, down to a single frame.
- **Find a quote.** Remember a line but not the movie? Search the dialogue
  across your whole film library. TV shows have their own separate mode.
- **Add captions and export.** Burn in styled captions with a live preview,
  crop to 9:16 for vertical video, and download the result as a frame-accurate 1080p MP4 or as a
  GIF.
- **Use it on your phone.** The whole editor works on a phone in portrait or
  landscape, as well as on desktop.

<p align="center">
  <img src="screenshots/library-desktop.jpg" alt="Scenester movie library grid on desktop" width="62%">
  <br>
  <sub>The library grid, searchable and sortable. Shown with a demo library of fourteen
  public-domain films: the real one is 2,124 titles, and their artwork is not mine to
  republish.</sub>
</p>

<p align="center">
  <img src="screenshots/editor-desktop-multi-lines.jpg" alt="Selecting a run of dialogue lines marks the matching clip range" width="62%">
  <br>
  <sub>Editing by dialogue. Select lines and the clip range follows. Six lines here make a 117.1s clip.</sub>
</p>

The demo and screenshots use public-domain films, and the library grid is a demo
library of pre-1930 titles. [More screenshots](docs/TECHNICAL.md#screenshots) are
in the technical docs.

## Quick start

You need Docker with Compose v2 and a Plex Media Server. Compose pulls the
published image from GitHub Container Registry.

1. Clone the repository and create your settings file:

   ```bash
   git clone https://github.com/vacuumboots/scenester.git
   cd scenester
   cp .env.example .env
   ```

2. Edit `.env`. Set `PLEX_URL` to your Plex server and `PLEX_MEDIA_PATH` to the
   folder where Plex reports your media files. Scenester mounts that folder
   read-only. I recommend setting `SCENESTER_ACCESS_TOKEN` too, especially if
   anyone else can reach the app.

3. Create the folders for clips and cached data, and make them writable by the
   container user:

   ```bash
   mkdir -p clips data && sudo chown -R 1000:1000 clips data
   ```

4. Start Scenester:

   ```bash
   docker compose up -d
   ```

5. Open `http://localhost:8096` and sign in with Plex, or put `PLEX_TOKEN` in
   `.env`.

If your user IDs differ from 1000, `docker-compose.yml` has `PUID`, `PGID`, and
`RENDER_GID`. `getent group render` gives the group ID the hardware acceleration
device needs. On a host with no render device, remove the `devices` entry from
`docker-compose.yml` and set `SCENESTER_DISABLE_VAAPI=1` in `.env`.

Prefer plain `docker run`? See
[Not using Compose?](docs/TECHNICAL.md#not-using-compose). All other settings
have defaults, listed in [`.env.example`](.env.example).

## Under the hood

Scenester is a Python FastAPI backend, a plain JavaScript frontend with no build
step, and ffmpeg for making the clips.

- **One locked-down container.** It runs as an unprivileged user (uid 1000 by
  default), drops all Linux capabilities (`cap_drop: ALL`), and prevents new
  privileges. By default the port is only published on the host itself
  (`127.0.0.1`), and an optional shared secret protects the API. See
  [`docker-compose.yml`](docker-compose.yml) and [`Dockerfile`](Dockerfile).
- **Works behind a reverse proxy.** Relative URLs let the same build run at the
  root or under a path prefix with Caddy or any proxy that strips the prefix.
  [Setup details](docs/TECHNICAL.md#behind-a-reverse-proxy).
- **Configured with environment variables.** Settings live in `.env`. An Intel
  iGPU can optionally be passed through for hardware acceleration, and CPU and
  memory limits keep exports from crowding out other services on the host.
- **Reproducible, easy-to-monitor service.** The multi-stage image pins base
  images and verifies dependency hashes. The container reports its health
  through `/healthz`, writes JSON logs, and exposes Prometheus metrics.
- **Continuous integration and publishing.**
  [GitHub Actions](.github/workflows/ci.yml) runs linting, backend tests with a
  coverage gate, and Playwright browser tests on pushes to `main` and on pull
  requests, and builds and smoke-tests the image. A separate
  [publishing workflow](.github/workflows/docker-publish.yml) runs tests before
  publishing to GHCR for changes on `main` and version tags.
- **A record of every change.** Bugs and their fixes are in the
  [`CHANGELOG.md`](CHANGELOG.md). You can also browse the
  [releases](https://github.com/vacuumboots/scenester/releases) and the
  [Git history](https://github.com/vacuumboots/scenester/commits/main).

## Documentation

- [Technical reference](docs/TECHNICAL.md): configuration, design decisions,
  performance measurements, known limitations, security, and local development.
- [Architecture](docs/ARCHITECTURE.md): how the code is organized.
- [Keyboard shortcuts](docs/KEYBOARD.md) and [captions](docs/CAPTION-MOTION.md).
- [Roadmap](ROADMAP.md), [project history](docs/HISTORY.md),
  [project story](docs/STORY.md), and [self-audits](docs/audits/).

## How this was built

I made Scenester for my own use. An AI assistant (DeepSeek) did much of the
typing, which I mention because it changes what the code is evidence of. The
design decisions, the debugging, the measurements, and every claim in this README
are mine to defend. The mistakes are recorded in the
[`CHANGELOG.md`](CHANGELOG.md) next to their fixes. One example I tracked down
myself was an encode that came out pure green, caused by a corrupt frame from the
Intel graphics driver.

## License

[MIT](LICENSE)

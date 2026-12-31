# Scenester, with a beginning and an ending

**Status: imagined.** Written 2026-12-24 at the owner's request. The beginning is
the real git history; the ending assumes every roadmap item is done and every
test passes. That assumption held from v2.18.1 (2026-12-30), apart from optional
outward-facing extras; what still stands open, and what is deliberately not
done, lives in `ROADMAP.md`.

## The beginning

July 23, 2026. `8e71ec6 Initial commit`, then `db747dc Initial Cliparr
implementation` the same day. A FastAPI process, a vanilla JS page, ffmpeg
behind it, `/mnt/DriveA/.../_library` mounted read-only.

It is called Cliparr for four months and it is not a product, it is a Tuesday:
one person who was going to post a clip to X and could not find a way to cut
thirty seconds out of his own Plex library without leaving the house. The same
day the subpath proxy bites (commit three). The first plan is already
mobile-first and already says seek-on-release, auto-download, stay on the movie.

## The middle

The library grows into a large collection. The 10.9T spinners say no to everything: a
cold frame is 1.3 seconds of physical head move, and that one fact explains
most of the next five months.

The list of things this project believed and then measured is longer than the
list of features. Frame extraction in the strip is the load bomb, not the
encoder. `-map 0:a:0` is the dub. The green frames are an i965 quirk and the fix
is one `format=yuv420p`. The beat index is three ffmpeg passes because a single
ffmpeg with three outputs dies at 3 GB. The five-second first tap is one CSS
property, `content-visibility: auto`, on a large grid of cards.

On 2026-11-08 Cliparr is renamed Scenester, everywhere at once, and the git
history stays.

The phases arrive in their order, because the ordering is the whole discipline:
P0 hardening, P1 the first 90 seconds, P2.5 beats, P2 depth, P2.6 performance,
P2.7 code craft, and P2.8, written on a Wednesday night from a persona pass by
a 63-year-old librarian who does not care what a "beat" is.

Tests go 110 to 177 to 398. Coverage 62 to 81.7. v1.0.0 to v2.6.5. 344 commits.

## The ending

Say the ending happened. Every checkbox in the file is ticked, and the file is
not long any more.

The HTTP layer is a factory and seven routers. The frontend is nine ES modules
and one version constant. The sticky row no longer eats the top of the search
field, because `elementFromPoint` at every scroll position says so.
`#detail-back` is 44x44. The duration row reads 5, 10, 15, 20, 30, 45, 60. A
button says Export clip and tells you what it is about to make. A film opens on
a picture, not a black rectangle. Beats are called shots somewhere a stranger
can click them, and the word is kept in the docs, where it belongs. The review
feed exists because the blind evaluation cleared its pre-registered threshold,
and the JSONL scorer is the first thing in the repo that reads like a research
artefact rather than a feature.

And the tests: the Playwright smoke makes a fifteen second clip out of a
fixture film in CI on every push. The accessibility pass has a geometry
assertion at 360 and 390, and it fails the build if any control is under the
floor or if its centre is covered. The clip engine has a fake child process,
the beat scan has a stubbed pass, the Plex client has a mock transport. The
suite is 520 tests, none skipped, and the nightly run does one whole encode on a
real title because that is the only proof ffmpeg has ever accepted.

Then the true ending, which is smaller than the roadmap: the repo goes quiet.
The last commit is not a feature, it is `docs: final state`, and after it the
app keeps doing the only thing it was ever for. A man on a patio, with a phone
and a bad hand, holds a film for twelve seconds, marks it, exports it, and no
longer thinks about any of this. The tests stay green because nothing needs to
be built. The roadmap keeps one line at the top for the next person who opens
it: everything here is done, and here are the numbers.

That is what an ending looks like for a tool you actually use: not a shutdown,
a disappearance into the use. The beginning was a black rectangle and a puzzle.
The ending is nothing on the screen at all.

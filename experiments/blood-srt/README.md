# Blood SRT parser experiment

This folder holds the Blood SRT parser. `captions.parse_srt` now calls the `blood_srt` binary. The original Python regex parser remains as `captions.parse_srt_python` for comparison.

## What was ported

Scenester reads `.srt` files in `backend/captions.py` (`parse_srt`). That function is what line selection, quote search, and caption burn use. This experiment ports that parser only. Caption chunking, ASS burn, and quote indexing stay in Python.

The Python parser:

1. Reads the path as UTF-8 text. On `UnicodeDecodeError` it retries as latin-1. On `OSError` it returns `[]`.
2. Uses `Path.read_text`, so `\r\n` and lone `\r` become `\n` before parsing.
3. Finds cues with one regular expression: a digit index, timestamps `HH:MM:SS,mmm` or `HH:MM:SS.mmm`, then cue text.
4. Strips HTML tags matching `<[^>]+>`, collapses whitespace, and drops a cue whose text is empty after that.

The Blood port follows the same rules, including the regex quirks that showed up while probing:

- A blank line ends a cue, so a second text line after a blank line is dropped.
- Two cues with no blank line between them become one cue, with the second cue's index and timestamps folded into the text.
- `\s*` around timestamps can swallow blank or space-only lines, because Python `\s` matches newlines.
- Python `\d` matches Unicode decimal digits, and `int()` accepts those digits. Arabic-Indic timestamps therefore parse.
- A UTF-8 BOM is left in the decoded text. The scan still finds the first cue after it.
- Hours, minutes, and seconds must be exactly two digits. Milliseconds must be exactly three.

The repo has no committed `.srt` fixture files. Differential fixtures here are original synthetic files, plus copies of the inline subtitle strings already used in the Python tests.

## Compiler

Installed on this Linux x86-64 VM with the official installer:

```sh
curl -fsSL https://blood-lang.org/install.sh | sh
export PATH="$HOME/.blood/bin:$PATH"
blood --version
```

Exact version recorded here: `blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)`.

The first public Blood release was v0.0.19 on 2026-12-22. The official installer on 2026-12-31 installed the current release, 0.0.28. The package pins `toolchain: "0.0.28"`.

Linux needs glibc 2.27+ and Clang 16+. This VM had glibc 2.39 and Clang 18.1.3.

## Build and run

```sh
cd experiments/blood-srt
./build.sh
./blood_srt fixtures/comma.srt
python3 differential.py
python3 bench.py
```

`./build.sh` runs `blood test` and `blood build --release -o ./blood_srt`.

`./blood_srt FILE.srt` prints one JSON array of `{start, end, text}` objects.

## Tests

`blood test` ran 14 tests, all passing:

- timestamp conversion to seconds
- comma milliseconds, including HTML strip
- period milliseconds
- multiline text collapsed to one line
- latin-1 fallback
- missing file returns empty
- UTF-8 BOM
- CRLF bytes
- malformed blocks skipped
- blank line inside text ends the cue
- missing blank line swallows the next cue
- HTML-only cue dropped
- one-digit hours rejected
- Arabic-Indic timestamp digits

## Differential check

`python3 differential.py` ran the Python parser and `./blood_srt` on 19 cases: the 18 fixtures in `fixtures/`, plus a missing path. Both sides were compared as parsed JSON (cue count, start, end, text).

Result on this VM: 19 cases, 0 mismatches.

That check is only as wide as those fixtures. It is not a proof that every possible byte sequence matches.

## Timing

Machine: KVM guest, Linux 6.12.120+, x86_64, 4 vCPU, Intel Xeon Processor, 15 GiB RAM. Python 3.12.3. Blood 0.0.28, release build. Clang 18.1.3.

Synthetic files, original generated lines, not committed. Each timed sample repeats the parse and divides by the repeat count. Seven samples per size. One untimed warmup parse first. Python time is in-process `parse_srt`. Blood time is in-process via `./blood_srt --bench`, so process startup is not in the Blood number.

| Cues | File size | Repeats per sample | Python median | Blood median |
| --- | --- | --- | --- | --- |
| 1,500 | 113,286 bytes | 20 | 0.0058 s | 0.0021 s |
| 20,000 | 1,557,788 bytes | 5 | 0.0792 s | 0.0293 s |

Python samples, 1,500 cues: 0.0058, 0.0058, 0.0059, 0.0061, 0.0060, 0.0058, 0.0058 s.
Blood samples, 1,500 cues: 0.0021 s on every sample.
Python samples, 20,000 cues: 0.0811, 0.0799, 0.0792, 0.0792, 0.0788, 0.0792, 0.0786 s.
Blood samples, 20,000 cues: 0.0294, 0.0301, 0.0294, 0.0292, 0.0291, 0.0293, 0.0293 s.

On this VM and these synthetic files, the Blood parser was faster than CPython. That is one machine, one compiler build, and generated subtitles. It is not a claim about real libraries, other hardware, or later Blood releases.

## Blood notes

Pleasant:

- `blood check` and `blood test` were fast on this small package. A full test run after a one-line edit was well under a second once the cache was warm.
- `provide { std.sys.MemFs }` made the latin-1 and missing-file tests straightforward. The parser asks for `std.sys.Fs`; the test swaps the filesystem.
- `blood new` produced a working package, `.gitignore`, and a first test without extra setup.
- Release build of this parser produced a single binary of about 281 KiB.

Painful:

- Blood is not Python, Rust, or Go. `if let` is rejected; the form is `if value is .Some(x)`. Tests cannot declare `needs`; they `provide` layers instead.
- A read parameter cannot be moved into a struct field. The test helper had to `.clone()` cue text.
- There is no standard `regex` module. A first-party `regex` package exists, but matching Python's `re` here also needs Unicode `\d`, Unicode `\s`, and the exact backtracking of this one pattern. A hand scanner was easier to check against `captions.parse_srt`.
- The standard library can decode UTF-8 and has `is_whitespace` (Unicode White_Space). It does not expose Unicode decimal-digit values. Python `\d` is category Nd, which is a slightly different set from "ASCII digits". The port carries an Nd range table for that reason.
- `Path.read_text` newline translation is easy to miss. A Blood port that splits on `\n` without turning `\r` into `\n` will not match Python on CR-only files.
- Lint warned that test-only helpers were public and unused by `main`. Those helpers are private now. One remaining advice is that `timestamp_seconds` takes four `str` arguments.

Bugs hit: none that blocked the port. The compiler errors above were language rules, not crashes.

## Caveats

Blood is early pre-alpha. There is no backward compatibility before 1.0. Syntax, std APIs, and the local cache format can change between 0.x releases.

Blood's cryptography and TLS are unaudited. This experiment does not use them.

The app now calls this binary from `captions.parse_srt`. The Python regex parser remains available as `captions.parse_srt_python`.

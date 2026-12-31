#!/bin/sh
# Build the Blood SRT parser. Needs Blood 0.0.28 on PATH and Clang 16+.
set -eu
cd "$(dirname "$0")"
if ! command -v blood >/dev/null 2>&1; then
    if [ -x "$HOME/.blood/bin/blood" ]; then
        PATH="$HOME/.blood/bin:$PATH"
        export PATH
    else
        echo "blood not found. Install from https://blood-lang.org and retry." >&2
        exit 1
    fi
fi
blood test
blood build --release -o ./blood_srt
echo "built ./blood_srt"

#!/bin/sh
# Gets the projects of pins.toml, and what headers.toml names, into
# tests/corpus/cache/, each at its commit. With --toolchain, get only
# the three sources used by tests/trophies/toolchain.py.
# Nothing of theirs is run.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
case "$#:${1:-}" in
    0:) set -- "$here/pins.toml" "$here/headers.toml" ;;
    1:--toolchain) set -- "$here/toolchain.toml" ;;
    *) echo "usage: $0 [--toolchain]" >&2; exit 2 ;;
esac
pins=$(python3 - "$@" <<'P'
import sys, tomllib
for file in sys.argv[1:]:
    for name, p in tomllib.load(open(file, "rb")).items():
        print(name, p["repo"], p["commit"])
P
)
printf '%s\n' "$pins" | while read -r name repo commit; do
    dir="$here/cache/$name"
    if [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null || true)" != "$commit" ]; then
        mkdir -p "$dir"
        git -C "$dir" init -q
        git -C "$dir" fetch -q --depth 1 "$repo" "$commit"
        git -C "$dir" -c advice.detachedHead=false checkout -q "$commit"
    fi
    echo "$name $commit"
done

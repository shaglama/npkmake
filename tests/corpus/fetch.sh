#!/bin/sh
# Gets the projects of pins.toml, and what headers.toml names, into
# tests/corpus/cache/, each at its commit.
# Nothing of theirs is run.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
python3 - "$here/pins.toml" "$here/headers.toml" <<'P' | while read -r name repo commit; do
import sys, tomllib
for file in sys.argv[1:]:
    for name, p in tomllib.load(open(file, "rb")).items():
        print(name, p["repo"], p["commit"])
P
    dir="$here/cache/$name"
    if [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null || true)" != "$commit" ]; then
        mkdir -p "$dir"
        git -C "$dir" init -q
        git -C "$dir" fetch -q --depth 1 "$repo" "$commit"
        git -C "$dir" -c advice.detachedHead=false checkout -q "$commit"
    fi
    echo "$name $commit"
done

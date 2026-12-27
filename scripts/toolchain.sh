#!/bin/sh
# Puts the pinned Nitpick at .nitpick and builds its compiler there.
#
#   LLVM_BIN=/path/to/llvm-20.1.8/bin scripts/toolchain.sh
#
# With NITPICK_DIR set, .nitpick becomes a link to that checkout; its commit
# has to be the pinned one, and its build/ is written to.
set -eu
cd "$(dirname "$0")/.."
. scripts/pins.sh
want_llvm

commit=$(pin nitpick commit)
if [ ! -e .nitpick ]; then
    if [ -n "${NITPICK_DIR:-}" ]; then
        ln -s "$(cd "$NITPICK_DIR" && pwd)" .nitpick
    else
        git clone --quiet --no-checkout "$(pin nitpick repo)" .nitpick
        git -C .nitpick checkout --quiet --detach "$commit"
    fi
fi
head=$(git -C .nitpick rev-parse HEAD)
[ "$head" = "$commit" ] || die ".nitpick is at $head, and $commit is pinned"
[ -z "$(git -C .nitpick status --porcelain --untracked-files=no)" ] || die ".nitpick has changes in it"

want=$(pin nitpick npkc_ll_sha256)
[ -n "$want" ] || die "no digest for npkc.ll in tests/tools.toml"
cd .nitpick
llc="$LLVM_BIN/llc -O0 -filetype=obj -relocation-model=static"
sum() { sha256sum "$1" | cut -d ' ' -f 1; }
mkdir -p build
if [ ! -x build/npkc ] || [ ! -f build/npkrt.o ] || [ ! -f build/npkc.ll ] || [ "$(sum build/npkc.ll)" != "$want" ]; then
    $llc runtime/npkrt.ll -o build/npkrt.o
    $llc bootstrap/seed/stage1.ll -o build/builder.o
    "$LLVM_BIN/ld.lld" -static -o build/builder build/builder.o build/npkrt.o
    ./build/builder src/npkc.npk -o build/npkc.ll
    [ "$(sum build/npkc.ll)" = "$want" ] || die "npkc.ll has digest $(sum build/npkc.ll), and $want is pinned"
    $llc build/npkc.ll -o build/npkc.o
    "$LLVM_BIN/ld.lld" -static -o build/npkc build/npkc.o build/npkrt.o
fi
echo "Nitpick $commit is ready, npkc.ll $want"

#!/bin/sh
# Compiles one program.
#
#   LLVM_BIN=... scripts/build.sh [-O0|-O2] SOURCE.npk PROGRAM
#
# PROGRAM.ll and PROGRAM.o stay beside it. Run scripts/toolchain.sh first.
set -eu
cd "$(dirname "$0")/.."
. scripts/pins.sh
want_llvm
opt=-O2
case "${1:-}" in -O0|-O2) opt=$1; shift ;; esac
[ $# -eq 2 ] || die "usage: build.sh [-O0|-O2] SOURCE.npk PROGRAM"
[ -x .nitpick/build/npkc ] || die "there's no compiler; run scripts/toolchain.sh"
mkdir -p "$(dirname "$2")"
.nitpick/build/npkc "$1" -o "$2.ll" --extra-picky=no-wildx
runtime=$PWD/.nitpick/build/npkrt.o
# LLVM writes the name of the file that it reads into what it makes, so it runs
# beside it: the same source gives the same program from any directory.
cd "$(dirname "$2")"
name=$(basename "$2")
ir=$name.ll
if [ "$opt" = -O2 ]; then
    "$LLVM_BIN/opt" -O2 -S "$name.ll" -o "$name.opt.ll"
    ir=$name.opt.ll
fi
"$LLVM_BIN/llc" "$opt" -filetype=obj -relocation-model=static "$ir" -o "$name.o"
"$LLVM_BIN/ld.lld" -static -o "$name" "$name.o" "$runtime"

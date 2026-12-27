# Sourced by the other scripts, from the repository's root. Reads
# tests/tools.toml and finds LLVM where LLVM_BIN says, and nowhere else.

pin() { # pin SECTION KEY
    awk -v s="[$1]" -v k="$2" '
        $0 == s { on = 1; next }
        /^\[/   { on = 0 }
        on && $1 == k { gsub(/"/, "", $3); print $3; exit }' tests/tools.toml
}

die() { echo "$0: $*" >&2; exit 1; }

want_llvm() {
    [ -n "${LLVM_BIN:-}" ] || die "set LLVM_BIN to the directory with llc, opt and ld.lld of LLVM $(pin llvm version)"
    for t in llc opt ld.lld; do
        [ -x "$LLVM_BIN/$t" ] || die "there's no $LLVM_BIN/$t"
        case $t in ld.lld) mark="LLD " ;; *) mark="LLVM version " ;; esac
        v=$("$LLVM_BIN/$t" --version | sed -n "s/.*$mark\([0-9.]*\).*/\1/p" | head -n 1)
        [ "$v" = "$(pin llvm version)" ] || die "$LLVM_BIN/$t is version '$v', and $(pin llvm version) is pinned"
    done
}

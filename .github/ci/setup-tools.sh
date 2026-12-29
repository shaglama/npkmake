#!/usr/bin/env bash
# .github/ci/setup-tools.sh TOOLS_DIR [--standard | --toolchain]
#
# Gets every tool that tests/run.py --no-nikos (--standard, the default) or
# tests/trophies/toolchain.py (--toolchain) needs onto a GitHub-hosted Ubuntu 24.04 runner,
# from the pins in tests/tools.toml, tests/corpus/*.toml and .github/ci/pins.env, and writes
# TOOLS_DIR/env.sh for the next step to source. Every download and built compiler artifact is
# checked against its sha256 before use, on a cache hit too.
#
# NPKMAKE_CI_SKIP_APT=1 still fetches and checks the LLVM packages, but skips apt installs
# and uses the LLVM 20.1.8 and system packages already on the host (for a local trial without
# root); their versions and headers are still asserted.
set -euo pipefail

[[ $# -ge 1 && $# -le 2 ]] || { echo "usage: $0 TOOLS_DIR [--standard | --toolchain]" >&2; exit 2; }
T="$(mkdir -p "$1" && cd "$1" && pwd)"
MODE="${2:---standard}"
case "$MODE" in
    --standard|--toolchain) ;;
    *) echo "[setup] error: unknown mode $MODE" >&2; exit 2 ;;
esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
cd "$REPO"

# shellcheck source=../../scripts/pins.sh
source "$REPO/scripts/pins.sh"
# shellcheck source=pins.env
source "$HERE/pins.env"

say() { echo "[setup, ${SECONDS}s] $*"; }
die() { echo "[setup] error: $*" >&2; exit 1; }
sha_of() { sha256sum "$1" | cut -d' ' -f1; }
check_sha() { # file sha256
    local got
    got="$(sha_of "$1")"
    [[ "$got" == "$2" ]] || die "$1: sha256 $got, expected $2"
}
fetch_any() { # file sha256 url [url ...]
    local dst="$1" want="$2" url
    shift 2
    if [[ -f "$dst" && "$(sha_of "$dst")" == "$want" ]]; then
        return 0
    fi
    rm -f "$dst" "$dst.part"
    for url in "$@"; do
        if curl -fsSL --retry 3 --connect-timeout 15 -o "$dst.part" "$url"; then
            break
        fi
        rm -f "$dst.part"
    done
    [[ -f "$dst.part" ]] || die "failed to download $(basename "$dst")"
    check_sha "$dst.part" "$want"
    mv "$dst.part" "$dst"
}
verify_repo_clean() { # dir expected_commit
    local dir="$1" want="$2" head dirty
    [[ -d "$dir/.git" ]] || die "$dir is not a git checkout"
    head="$(git -C "$dir" rev-parse HEAD)"
    [[ "$head" == "$want" ]] || die "$dir is at $head, expected $want"
    dirty="$(git -C "$dir" status --porcelain)"
    [[ -z "$dirty" ]] || die "$dir has unexpected changes:\n$dirty"
}

LLVM_VERSION="$(pin llvm version)"
NITPICK_REPO="$(pin nitpick repo)"
NITPICK_COMMIT="$(pin nitpick commit)"
NITPICK_IR_SHA256="$(pin nitpick npkc_ll_sha256)"

# 1. LLVM 20.1.8 (llc, opt, ld.lld) and mode-specific system packages
mkdir -p "$T/debs"
debs=()
while read -r spec; do
    [[ -n "$spec" ]] || continue
    pkg="${spec%%:*}"; sha="${spec#*:}"
    f="$T/debs/${pkg}_${LLVM_DEB_VER}_amd64.deb"
    fetch_any "$f" "$sha" "$LLVM_POOL/${pkg}_${LLVM_DEB_VER}_amd64.deb"
    debs+=("$f")
done <<< "$LLVM_DEBS"
say "${#debs[@]} LLVM packages fetched and checked"

if [[ "$MODE" == "--standard" ]]; then
    # shellcheck disable=SC2206
    apt_extra=($APT_PACKAGES_STANDARD)
else
    # shellcheck disable=SC2206
    apt_extra=($APT_PACKAGES_TOOLCHAIN)
fi

if [[ "${NPKMAKE_CI_SKIP_APT:-0}" != "1" ]]; then
    say "installing ${#debs[@]} LLVM packages and ${apt_extra[*]}"
    sudo apt-get update -qq
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
        "${debs[@]}" "${apt_extra[@]}" >/dev/null
    LLVM_BIN=/usr/lib/llvm-20/bin
else
    LLVM_BIN="${LLVM_BIN:-/usr/lib/llvm-20/bin}"
    [[ -x "$LLVM_BIN/llc" ]] || LLVM_BIN="$(dirname "$(readlink -f "$(command -v llc)")")"
fi
export LLVM_BIN
want_llvm
say "LLVM $LLVM_VERSION verified at $LLVM_BIN"

if [[ "$MODE" == "--standard" ]]; then
    for cmd in gcc g++ bash file; do
        command -v "$cmd" >/dev/null || die "required tool missing: $cmd"
    done
    [[ -f /usr/include/png.h ]] || die "/usr/include/png.h missing (install libpng-dev)"
    compgen -G "/usr/lib/*/libreadline.so.8" >/dev/null || die "libreadline.so.8 missing"
else
    for cmd in strace tar; do
        command -v "$cmd" >/dev/null || die "required tool missing: $cmd"
    done
fi

# 2. The Nitpick compiler at NITPICK_COMMIT, built via scripts/toolchain.sh
NPK_DIR="$T/nitpick"
if [[ -d "$NPK_DIR/.git" ]] \
   && [[ "$(git -C "$NPK_DIR" rev-parse HEAD 2>/dev/null || true)" == "$NITPICK_COMMIT" ]] \
   && [[ -z "$(git -C "$NPK_DIR" status --porcelain 2>/dev/null || true)" ]]; then
    say "Nitpick source checkout at $NITPICK_COMMIT from cache"
else
    rm -rf "$NPK_DIR"
    git init -q "$NPK_DIR"
    git -C "$NPK_DIR" fetch -q --depth 1 "$NITPICK_REPO" "$NITPICK_COMMIT"
    git -C "$NPK_DIR" checkout -q --detach FETCH_HEAD
    say "Nitpick source fetched at $NITPICK_COMMIT"
fi
verify_repo_clean "$NPK_DIR" "$NITPICK_COMMIT"

if [[ -L "$REPO/.nitpick" ]]; then
    rm -f "$REPO/.nitpick"
fi
(
    ulimit -n 1024
    NITPICK_DIR="$NPK_DIR" LLVM_BIN="$LLVM_BIN" sh "$REPO/scripts/toolchain.sh"
)
# Keep only the verified build outputs in the cache (build/ is gitignored in .nitpick).
rm -f "$NPK_DIR/build/builder" "$NPK_DIR/build/builder.o" "$NPK_DIR/build/npkc.o"
verify_repo_clean "$REPO/.nitpick" "$NITPICK_COMMIT"
check_sha "$REPO/.nitpick/build/npkc.ll" "$NITPICK_IR_SHA256"
check_sha "$REPO/.nitpick/build/npkc" "$NPKC_SHA256"
check_sha "$REPO/.nitpick/build/npkrt.o" "$NPKRT_O_SHA256"
say "npkc.ll, npkc and npkrt.o match their pinned sha256"

mkdir -p "$T/dl"

if [[ "$MODE" == "--standard" ]]; then
    # 3. GNU Make 4.4.1
    GNU_MAKE_VERSION="$(pin gnu_make version)"
    MAKE_TAR="$T/dl/make-${GNU_MAKE_VERSION}.tar.gz"
    # shellcheck disable=SC2086
    fetch_any "$MAKE_TAR" "$GNU_MAKE_SHA256" $GNU_MAKE_URLS
    GNU_MAKE="$T/make-${GNU_MAKE_VERSION}/bin/make"
    if [[ -x "$GNU_MAKE" && -f "$T/make-${GNU_MAKE_VERSION}/.built-sha" \
          && "$(cat "$T/make-${GNU_MAKE_VERSION}/.built-sha")" == "$GNU_MAKE_SHA256" ]]; then
        say "GNU Make $GNU_MAKE_VERSION from cache"
    else
        rm -rf "$T/make-${GNU_MAKE_VERSION}" "$T/make-src"
        mkdir -p "$T/make-src"
        tar -xzf "$MAKE_TAR" -C "$T/make-src"
        (
            cd "$T/make-src/make-${GNU_MAKE_VERSION}"
            ./configure --prefix="$T/make-${GNU_MAKE_VERSION}" --disable-nls --without-guile >/dev/null
            make -s -j"$(nproc)" >/dev/null
            make -s install >/dev/null
        )
        echo "$GNU_MAKE_SHA256" > "$T/make-${GNU_MAKE_VERSION}/.built-sha"
        rm -rf "$T/make-src"
        say "GNU Make $GNU_MAKE_VERSION built"
    fi
    got_make="$("$GNU_MAKE" --version | head -n 1)"
    [[ "$got_make" == "GNU Make $GNU_MAKE_VERSION" ]] || die "GNU_MAKE says '$got_make', expected 'GNU Make $GNU_MAKE_VERSION'"

    # 4. Z3 4.16.0
    Z3_VERSION="$(pin z3 version)"
    Z3_ZIP="$T/dl/z3-${Z3_VERSION}.zip"
    fetch_any "$Z3_ZIP" "$Z3_SHA256" "$Z3_URL"
    Z3="$T/z3/z3-${Z3_VERSION}-x64-glibc-2.39/bin/z3"
    if [[ -x "$Z3" && -f "$T/z3/.zip-sha" && "$(cat "$T/z3/.zip-sha")" == "$Z3_SHA256" ]]; then
        say "Z3 $Z3_VERSION from cache"
    else
        rm -rf "$T/z3"
        mkdir -p "$T/z3"
        python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$Z3_ZIP" "$T/z3"
        chmod +x "$Z3"
        echo "$Z3_SHA256" > "$T/z3/.zip-sha"
        say "Z3 $Z3_VERSION unpacked"
    fi
    got_z3="$("$Z3" --version)"
    [[ "$got_z3" == "Z3 version $Z3_VERSION "* ]] || die "Z3 says '$got_z3', expected 'Z3 version $Z3_VERSION ...'"

    # 5. jsonschema 4.26.0 in a venv, every wheel checked with --require-hashes
    JSONSCHEMA_VERSION="$(pin jsonschema version)"
    REQ_SHA="$(sha_of "$HERE/requirements.txt")"
    PY_TAG="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
    if [[ -x "$T/venv/bin/python" && -f "$T/venv/.req-sha" && -f "$T/venv/.py-tag" \
          && "$(cat "$T/venv/.req-sha")" == "$REQ_SHA" && "$(cat "$T/venv/.py-tag")" == "$PY_TAG" ]]; then
        say "jsonschema venv from cache"
    else
        rm -rf "$T/venv"
        python3 -m venv "$T/venv"
        "$T/venv/bin/pip" install -q --disable-pip-version-check --no-deps --only-binary=:all: \
            --require-hashes -r "$HERE/requirements.txt"
        echo "$REQ_SHA" > "$T/venv/.req-sha"
        echo "$PY_TAG" > "$T/venv/.py-tag"
        say "jsonschema venv built"
    fi
    JSONSCHEMA="$T/venv/bin/python"
    got_js="$("$JSONSCHEMA" -I -c 'import jsonschema; from importlib.metadata import version; print(version("jsonschema"))')"
    [[ "$got_js" == "$JSONSCHEMA_VERSION" ]] || die "jsonschema is '$got_js', expected '$JSONSCHEMA_VERSION'"

    # 6. The seven C projects + stb headers at their pinned commits
    sh "$REPO/tests/corpus/fetch.sh"
    corpus_files=("$REPO/tests/corpus/pins.toml" "$REPO/tests/corpus/headers.toml")
else
    # 3. The three Nitpick tool sources for Rung 6 at their pinned commits
    sh "$REPO/tests/corpus/fetch.sh" --toolchain
    corpus_files=("$REPO/tests/corpus/toolchain.toml")
fi

# Verify every fetched or cached corpus repository is at its exact pinned commit and clean.
while read -r name commit; do
    verify_repo_clean "$REPO/tests/corpus/cache/$name" "$commit"
done < <(python3 - "${corpus_files[@]}" <<'PY'
import sys, tomllib
for path in sys.argv[1:]:
    for name, entry in tomllib.load(open(path, "rb")).items():
        print(name, entry["commit"])
PY
)
say "all corpus repositories verified at pinned commits"

cat > "$T/env.sh" <<EOF
export LLVM_BIN="$LLVM_BIN"
EOF
if [[ "$MODE" == "--standard" ]]; then
    cat >> "$T/env.sh" <<EOF
export GNU_MAKE="$GNU_MAKE"
export Z3="$Z3"
export JSONSCHEMA="$JSONSCHEMA"
EOF
fi
say "tools ready; source $T/env.sh"

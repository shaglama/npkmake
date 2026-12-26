# `npkmake` — Clean-Room Make-Inspired Deterministic Build Tool & Proof-Ledger Orchestrator (`Master Blueprint`)

**`npkmake`** is a zero-libc, Make-inspired deterministic build system and Z3 proof-ledger orchestrator written **100% in `--extra-picky=no-wildx` Nitpick (`.npk`)**. It bridges two worlds cleanly:

1. **Drop-In `Makefile` Compatibility + Zero Make Footguns**: Builds real C17 and Nitpick suites (`c-testsuite`, Lua, LZ4, xxHash, QOI, `chibicc`, TinyCC, zlib, `noom`, `npkcee`) with `-jN` parallel scheduling and full **GNU Make 4.4 FIFO (`--jobserver-auth=fifo:PATH`) & pipe (`R,W`) jobserver** interoperability—while fixing Make's notorious pain points (`-Otarget` non-interleaved output by default, `.DELETE_ON_ERROR` by default, deterministic byte-sorted `$(wildcard ...)`, and indentation-friendly `Npkfile` native syntax that eliminates TAB-vs-4-space errors).
2. **Verifying-Trace Soundness, Early Cutoff & Out-of-Tree Nitpick `--elide` Proof Caching**: Uses `statx` nanosecond metadata fast-paths over FIPS 180-4 SHA-256 digests (`lib/nhash.npk`) plus command `argv`, tracked `env`, and **compiler/tool binary SHA-256 tracking** (so upgrading `npkcee` or toggling `-O2` to `-O0` triggers exact minimal rebuilds, with **early cutoff** when `.ll` or `.o` outputs regenerate byte-identically). Directly solves `npkcee`'s `FINDINGS.md` #1 by orchestrating out-of-tree Nitpick builds and incremental Z3 `--obligations` -> `--elide` proof-ledger caching without requiring `runtime/npkrt.ll` inside the user's repo!

## 1. Blueprint Manifest & Reading Order

| File | Scope & Engineering Purpose |
| :--- | :--- |
| [`00-ARCHITECTURE-AND-NITPICK-STRESS-MATRIX.md`](./00-ARCHITECTURE-AND-NITPICK-STRESS-MATRIX.md) | Dual-mode (`Npkfile` native + `Makefile` compat) architecture, Nitpick `lib/{nsys,nfs,nproc,nhash,nio,nstr}.npk` reuse + `src/sys_ext.npk` Linux x86-64 syscall table (`statx` 332, `wait4` 61, `mknodat` 259, `poll` 7, `signalfd4` 289, `setpgid` 109), frozen **12-Port Catalog (`PORT-01`..`PORT-12`)**, and `npkc` / Z3 / `NIKOS` stress matrix. |
| [`01-NPKFILE-MAKEFILE-FRONTEND-AND-VARIABLE-ENGINE-SPEC.md`](./01-NPKFILE-MAKEFILE-FRONTEND-AND-VARIABLE-ENGINE-SPEC.md) | Indentation-clean `Npkfile` DSL + POSIX 2024 / GNU Make 4.4 `Makefile` frontend (`=`, `:=`, `::=`, `?=`, `+=`, `!=`, pattern/static-pattern/suffix rules, `$@`/`$<`/`$^`/`$?`/`$*`, order-only `/`, conditionals, 26 core functions with sorted `wildcard`, and `-MMD -MF .d` depfile parser). |
| [`02-CONTENT-LEDGER-EARLY-CUTOFF-AND-Z3-PROOF-CACHE-SPEC.md`](./02-CONTENT-LEDGER-EARLY-CUTOFF-AND-Z3-PROOF-CACHE-SPEC.md) | *Build Systems à la Carte* verifying-trace soundness & minimality, `statx` `(dev, ino, size, mtime_sec, mtime_nsec)` fast-path over SHA-256, `argv` + `env` + `tool_bin_hash` invalidation, early-cutoff pruning, atomic `.npkmake/state` persistence via `renameat2`, `--explain` causality ledger, and out-of-tree Nitpick Z3 `--obligations` / `--elide` proof cache. |
| [`03-PARALLEL-SCHEDULER-AND-POSIX-JOBSERVER-SPEC.md`](./03-PARALLEL-SCHEDULER-AND-POSIX-JOBSERVER-SPEC.md) | Iterative Kahn topological sort & Tarjan cycle path reporter, **GNU Make 4.4 FIFO & legacy pipe jobserver master/client protocol** (`0 <= held_tokens <= N - 1`), `poll` + `signalfd4` event loop, `setpgid` process-group teardown, `-Otarget` linear `Cap` buffering, and `wait4` `rusage` Chrome Trace (`--trace=build.json`) profiler. |
| [`04-VERIFICATION-ORACLES-AND-TARGET-LADDER.md`](./04-VERIFICATION-ORACLES-AND-TARGET-LADDER.md) | Z3 + `NIKOS` proofs (topological soundness, jobserver token conservation, state-cache serialization injectivity, depfile zero-OOB), differential rebuild oracle vs GNU Make 4.4, `SIGINT` crash-cleanup fault injector, and **6-Rung Trophy Ladder**. |
| [`05-MASTER-PARALLEL-EXECUTION-PLAN.md`](./05-MASTER-PARALLEL-EXECUTION-PLAN.md) | 6-stage roadmap (`Stage 0`..`Stage 5`), **6 zero-collision tracks (`Tracks A`..`F`)** + single-writer fast-path notes, **34 work packages (`WP-00`..`WP-33`)**, **12 ports (`PORT-01`..`PORT-12`)**, and **24 acceptance gates (`AT-01`..`AT-24`)**. |
| [`npkmake-contracts.schema.json`](./npkmake-contracts.schema.json) | Draft 2020-12 JSON Schema validating `--explain` JSON causality reports, `--graph=json` DAG exports, Chrome Trace events, and workspace configs. |
| [`npkmake-workspace.toml`](./npkmake-workspace.toml) | Reference TOML 1.0 toolchain & scheduler configuration (`llvm = "20.1.8"`, `z3 = "4.16.0"`). |
| [`check_npkmake_plan.py`](./check_npkmake_plan.py) | Zero-dependency Python 3.11+ verifier checking schemas, TOML parity, 34 WPs, zero parallel path collisions, 12-port ownership, 24 acceptance gates, and `.npk` Phase-0 seed parity under `python3 -Werror -B`. |
| [`phase0-seed/`](./phase0-seed/PHASE0-DISPATCH-BRIEF.md) | Live `npkc --extra-picky=no-wildx` compiled & `NIKOS`-proved `SAFE` Phase-0 Nitpick seed (`src/contracts/*.npk`, `src/npkmake_seed.npk`, `verify_seed.sh`). |

## 2. One-Command Verification (Runs Offline Today)

```bash
python3 -Werror -B check_npkmake_plan.py
bash phase0-seed/verify_seed.sh
```

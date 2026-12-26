# 00 — `npkmake` Architecture, Nitpick Stdlib/Syscall Audit & Stress Matrix

## 1. Nitpick Standard Library Reuse & Exact Linux x86-64 Syscall Delta

Auditing Nitpick's `lib/` (`3f8b455`) confirms that Nitpick's standard library already provides hardened, zero-libc foundations for a build tool:
- **`lib/nhash.npk`**: Pure-Nitpick FIPS 180-4 SHA-256 (`sha256_bytes`, `sha256_hex`) using `uint64` widened sums + `=>! uint32` truncation.
- **`lib/nfs.npk`**: `RESOLVE_BENEATH | RESOLVE_NO_MAGICLINKS` (`openat2` 437) sandboxed `open_beneath`/`create_beneath`, `rename_at` (`renameat2` 316), `unlink_at` (263), and byte-sorted deterministic `dir_list` (`getdents64` 217).
- **`lib/nproc.npk`**: `ProcArgs`, `@npk_clone_exec` child spawning, `pidfd` tracking, linear-doubling `Cap` stdout/stderr buffers (which solved a 17-minute O(n^2) concatenation bottleneck in `npkg`), and infallible `proc_reap` `defer` cleanup.
- **`src/sys_ext.npk` (Exact Linux x86-64 Syscalls Added by `npkmake`)**:
  - `SYS_POLL = 7` (single-threaded event multiplexing across child pipes, `pidfd`s, jobserver FIFO, and `signalfd4`),
  - `SYS_RT_SIGPROCMASK = 14` + `SYS_SIGNALFD4 = 289` (race-free `SIGINT`/`SIGTERM`/`SIGCHLD` delivery),
  - `SYS_WAIT4 = 61` (reaping children with `struct rusage` `ru_utime`, `ru_stime`, and `ru_maxrss` for `--trace=build.json`),
  - `SYS_KILL = 62` + `SYS_SETPGID = 109` (process-group isolation & clean `kill(-pgid, SIGTERM)` teardown on Ctrl-C or recipe failure),
  - `SYS_MKNODAT = 259` (`S_IFIFO | 0600` for GNU Make 4.4 named-FIFO jobservers; Linux x86-64 has no separate `mkfifoat` syscall),
  - `SYS_NEWFSTATAT = 262` & `SYS_STATX = 332` (`STATX_BASIC_STATS` nanosecond `stx_mtime` + `(stx_dev_major, stx_dev_minor, stx_ino, stx_size)` metadata stamps).

## 2. Dual-Frontend Pipeline & CLI Exit Codes (`0` / `1` / `2` / `3`)

```
Npkfile (Native) or Makefile (Compat) + CLI VAR=VAL + -MMD .d Depfiles
  -> Variable & Function Evaluator -> Target/Rule Graph + Kahn/Tarjan Cycle Gate
  -> Verifying-Trace Causality Engine (statx fast-path -> SHA-256 + argv + env + tool_hash)
  -> Poll + Signalfd4 Parallel Scheduler <-> GNU Make 4.4 FIFO/Pipe Jobserver
  -> Early-Cutoff Output Re-Hash + Atomic .npkmake/state & Z3 .npkmake/proofs Commit
```
- Exit codes: `0` all goals up-to-date/built; `1` recipe failure, missing prerequisite, or `-q` out-of-date check; `2` syntax error, dependency cycle, CLI usage error, or pinned toolchain hash mismatch; `3` internal `npkmake` defect (`failsafe`).

## 3. Frozen 12-Port Catalog (`PORT-01`..`PORT-12`)

| Port ID | Contract Module / Interface | Owner WP | Primary Path |
| :--- | :--- | :--- | :--- |
| `PORT-01` | `HandlesAndDagSpecV1` (`FileId`..`ProofId`, `EvalMode`, `RebuildReason`) | `WP-01` | `src/contracts/handles.npk` |
| `PORT-02` | `DiagAndSessionV1` (`NPKMAKE-*` catalog, CLI config, single `Session`) | `WP-02` | `src/contracts/session.npk` |
| `PORT-03` | `LinuxSysExtV1` (`statx`, `wait4_rusage`, `mknodat_fifo`, `poll`, `signalfd4`) | `WP-06` | `src/sys/sys_ext.npk` |
| `PORT-04` | `StringInternAndVarEngineV1` (`=`, `:=`, `::=`, `?=`, `+=`, `!=`, 26 Make funcs) | `WP-09` | `src/eval/vars.npk` |
| `PORT-05` | `MakefileAndNpkfileParserV1` (`Npkfile` blocks, `Makefile` rules/conditionals) | `WP-13` | `src/parse/makefile.npk` |
| `PORT-06` | `GccDepfileParserV1` (`-MMD -MF .d` escaped whitespace & header edges) | `WP-15` | `src/parse/depfile.npk` |
| `PORT-07` | `DagTopoAndCycleFinderV1` (pattern stem resolver, Kahn topo, Tarjan cycle path) | `WP-18` | `src/graph/topo.npk` |
| `PORT-08` | `VerifyingTraceStateCacheV1` (`statx`+SHA-256 ledger, `tool_hash`, early cutoff) | `WP-21` | `src/cache/state.npk` |
| `PORT-09` | `NitpickZ3ProofLedgerV1` (out-of-tree `--obligations` -> parallel Z3 -> `--elide`) | `WP-23` | `src/cache/proof.npk` |
| `PORT-10` | `PosixJobserverProtocolV1` (GNU Make 4.4 `fifo:PATH` & `R,W` master/client) | `WP-26` | `src/sched/jobserver.npk` |
| `PORT-11` | `ParallelPollSchedulerV1` (`poll` loop, `-Otarget` `Cap` sync, `.DELETE_ON_ERROR`) | `WP-28` | `src/sched/scheduler.npk` |
| `PORT-12` | `ExplainGraphAndChromeTraceV1` (`--explain`, `--graph=dot/json`, `--trace=json`) | `WP-30` | `src/report/trace_json.npk` |

## 4. Top 10 Make / Ninja Failure Modes Eliminated by `npkmake`

| Classic Build-Tool Trap | Symptom in Make / Ninja | `npkmake` Engineered Solution |
| :--- | :--- | :--- |
| **TAB vs 4-space `missing separator`** | Fatal parse error on invisible whitespace | `Npkfile` uses indentation-agnostic `{ ... }` / block recipes; `Makefile` mode accepts consistent 4-space recipes (warning if mixed) unless `--posix` is set. |
| **Stale binaries after `CFLAGS` or compiler change** | Changing `-O2` to `-O0` or rebuilding `npkcee` skips `.o` rebuilds | Hashes full command `argv`, tracked `env`, and resolved `argv[0]` compiler binary SHA-256 in `.npkmake/state`. |
| **Unnecessary downstream relinks after comment edit** | Touching a comment in `a.c` relinks the entire world | **Early Cutoff**: re-hashes regenerated `.ll`/`.o`; if SHA-256 matches prior build, prunes downstream rebuilds (`early-cutoff hit`). |
| **Locale/filesystem-dependent `$(wildcard *.c)`** | Non-reproducible link order across ext4 / tmpfs / machines | Delegates to `lib/nfs.npk` `dir_list`, which byte-sorts every directory scan deterministically. |
| **Half-written corrupt `.o` left after `SIGINT` / crash** | Second `make` sees fresh `mtime` on truncated `.o` and fails at link | `.DELETE_ON_ERROR` is **on by default**: failed or signaled jobs `unlinkat` outputs before releasing jobserver tokens. |
| **Garbled interleaved `-j8` compiler errors** | Interleaved lines across 8 parallel `npkcee` invocations | Default `-Otarget` captures per-job stdout/stderr into `nproc` linear `Cap` buffers and flushes atomically on job completion. |
| **Recursive `make` `N * M` fork-bomb** | Sub-make spawns `-j8` inside `-j8` = 64 processes | Speaks native GNU Make 4.4 `fifo:PATH` and `R,W` jobserver as both master and client (`0 <= held_tokens <= N - 1`). |
| **1-second `mtime` race on fast filesystems** | Newly generated header has same second timestamp as stale `.o` | Combines `statx` nanosecond `tv_nsec` stamps with 256-bit SHA-256 content digests. |
| **Opaque rebuilds ("why did everything recompile?")** | Hours lost debugging `.PHONY` or timestamp cascades | `--explain` logs exact `RebuildReason` (`ToolBinaryChanged`, `CommandArgvChanged`, `DepfileHeaderChanged`, etc.) per target. |
| **`npkg` blocked outside Nitpick's own repo** | `"runtime/npkrt.ll could not be read for the allowlist"` | Native `npk_binary` rule in `Npkfile` runs `npkc` -> `opt` -> `llc` -> `npkld`/`ld.lld` + cached Z3 `--obligations` -> `--elide` out of tree! |

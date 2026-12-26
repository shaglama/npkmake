# 05 — `npkmake` Master Execution Plan (34 Work Packages, 6 Tracks, 24 Gates)

> **Single-Writer vs Multi-Agent Note**: All shared types reside in `src/contracts/*.npk` (`WP-00`..`WP-04`). A single writer (npkcee) can execute `Stage 0 -> Stage 5` sequentially, or 6 parallel workers can execute `Tracks A..F` (`WP-05`..`WP-30`) with `0` file-path collisions (enforced mechanically by `check_npkmake_plan.py`).

## 1. Stage Roadmap (`Stage 0`..`Stage 5`)

- **Stage 0 (`WP-00`..`WP-04`)**: Frozen contracts (`handles.npk`, `dag_spec.npk`, `diag_catalog.npk`, `session.npk`), `scripts/build.sh`, and `NIKOS` seed proof.
- **Stage 1 (`WP-05`..`WP-10`)**: CLI & `MAKEFLAGS` parser, `src/sys/sys_ext.npk` (`statx`, `wait4`, `mknodat`, `poll`, `signalfd4`, `setpgid`), flat `StringPool`, variable flavors (`=`, `:=`, `::=`, `?=`, `+=`, `!=`), and 26 core Make functions (byte-sorted `wildcard`).
- **Stage 2 (`WP-11`..`WP-16`)**: `Npkfile` native block parser, `Makefile` compatibility parser (eager `\\`-`\n` join, conditionals, `include`/`-include`, explicit/pattern/static-pattern/suffix rules), and `-MMD -MF .d` depfile parser.
- **Stage 3 (`WP-17`..`WP-23`)**: Rule/stem instantiator, iterative Kahn topological sort + Tarjan cycle path reporter, `.npkmake/state` `statx` + SHA-256 + `tool_bin_hash` verifying-trace cache with early cutoff, and `.npkmake/proofs` out-of-tree Nitpick Z3 `--obligations` / `--elide` orchestrator.
- **Stage 4 (`WP-24`..`WP-30`)**: GNU Make 4.4 FIFO & pipe jobserver master/client, `poll` + `signalfd4` parallel scheduler, `-Otarget` `Cap` output sync, `.DELETE_ON_ERROR` + `setpgid` cleanup, `--explain`, `--graph=dot|json`, Chrome Trace `--trace=json`, and Z3/NIKOS invariant proofs.
- **Stage 5 (`WP-31`..`WP-33`)**: Top-level `npkmake` static executable, GNU Make 4.4 differential & `SIGINT` fault-injection suites, 100k malformed fuzzer, and Rungs 1–6 trophy targets.

## 2. Work Package Table (`WP-00`..`WP-33`)

| WP ID | Stage / Track | Tier | Owned Paths | Ports (`Consumed -> Provided`) | Deliverables & Gate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-00` | `Stage 0` | `TIER-S` | `scripts/build.sh` | `NONE -> NONE` | Out-of-tree `npkc --extra-picky=no-wildx` builder (`AT-01`) |
| `WP-01` | `Stage 0` | `TIER-M` | `src/contracts/handles.npk`, `src/contracts/dag_spec.npk` | `NONE -> PORT-01` | 10 `int64` handles, `StatStamp`, causality & jobserver rules (`AT-01`, `AT-02`) |
| `WP-02` | `Stage 0` | `TIER-M` | `src/contracts/diag_catalog.npk`, `src/contracts/session.npk` | `PORT-01 -> PORT-02` | `NPKMAKE-*` catalog, CLI options, single `Session` (`AT-01`) |
| `WP-03` | `Stage 0` | `TIER-M` | `src/contracts/ast_rules.npk` | `PORT-01, PORT-02 -> NONE` | Frozen `VarEntry`, `Rule`, `PatternRule`, `NpkTargetSpec` (`AT-02`) |
| `WP-04` | `Stage 0` | `TIER-M` | `src/contracts/graph_nodes.npk` | `PORT-01, PORT-02 -> NONE` | Frozen `Node`, `Edge`, `TraceRecord`, `JobSlot` structs (`AT-02`) |
| `WP-05` | `Stage 1 / Track A` | `TIER-M` | `src/driver/cli.npk`, `src/driver/makeflags.npk` | `PORT-01, PORT-02 -> NONE` | CLI (`-f`, `-C`, `-j`, `-l`, `-k`, `-n`, `-B`, `-O`, `--explain`) & `MAKEFLAGS` (`AT-03`) |
| `WP-06` | `Stage 1 / Track A` | `TIER-H` | `src/sys/sys_ext.npk` | `PORT-01, PORT-02 -> PORT-03` | Linux x86-64 `statx`, `wait4`, `mknodat`, `poll`, `signalfd4`, `setpgid` (`AT-04`) |
| `WP-07` | `Stage 1 / Track A` | `TIER-S` | `src/sys/path_tool_hash.npk` | `PORT-03 -> NONE` | `PATH` executable resolver & per-run cached `tool_bin_hash` (`AT-04`) |
| `WP-08` | `Stage 1 / Track B` | `TIER-M` | `src/eval/strpool.npk` | `PORT-01, PORT-02 -> NONE` | Flat byte-backed FNV-1a string interner & line-join `LineMap` (`AT-05`) |
| `WP-09` | `Stage 1 / Track B` | `TIER-H` | `src/eval/vars.npk` | `PORT-02, PORT-03 -> PORT-04` | Variable flavors (`=`, `:=`, `::=`, `?=`, `+=`, `!=`), precedence, `$@..$*` (`AT-05`) |
| `WP-10` | `Stage 1 / Track B` | `TIER-H` | `src/eval/functions.npk` | `PORT-03, PORT-04 -> NONE` | 26 Make functions including byte-sorted `wildcard`, `patsubst`, `call`, `foreach` (`AT-06`) |
| `WP-11` | `Stage 2 / Track C` | `TIER-M` | `src/parse/npkfile.npk` | `PORT-04 -> NONE` | Native `Npkfile` block parser & `npk_binary` declarative lowerer (`AT-07`) |
| `WP-12` | `Stage 2 / Track C` | `TIER-M` | `src/parse/cond_include.npk` | `PORT-04 -> NONE` | Iterative `ifdef`/`ifeq`/`else`/`endif` & `include`/`-include` engine (`AT-08`) |
| `WP-13` | `Stage 2 / Track C` | `TIER-H` | `src/parse/makefile.npk` | `PORT-04 -> PORT-05` | `Makefile` explicit, `::`, `%` pattern, static-pattern, & suffix rule parser (`AT-08`, `AT-09`) |
| `WP-14` | `Stage 2 / Track C` | `TIER-S` | `src/parse/tab_guard.npk` | `PORT-05 -> NONE` | Consistent 4-space recipe support + `--posix` strict TAB diagnostic (`AT-09`) |
| `WP-15` | `Stage 2 / Track C` | `TIER-M` | `src/parse/depfile.npk` | `PORT-04 -> PORT-06` | `-MMD -MF .d` depfile lexer/parser with deleted-header resilience (`AT-10`) |
| `WP-16` | `Stage 3 / Track D` | `TIER-H` | `src/graph/instantiate.npk` | `PORT-05, PORT-06 -> NONE` | Goal reachability & shortest-stem `%` pattern rule instantiator (`AT-11`) |
| `WP-17` | `Stage 3 / Track D` | `TIER-M` | `src/graph/cycle_report.npk` | `PORT-05 -> NONE` | Iterative 3-color DFS minimal cycle-path extractor (`A -> B -> A`) (`AT-11`) |
| `WP-18` | `Stage 3 / Track D` | `TIER-H` | `src/graph/topo.npk` | `PORT-05, PORT-06 -> PORT-07` | Iterative Kahn topological sort & critical-path priority weights (`AT-11`) |
| `WP-19` | `Stage 3 / Track D` | `TIER-M` | `src/cache/serialize.npk` | `PORT-03 -> NONE` | Length-prefixed `"NPKMK01\n"` binary serializer + self-SHA-256 + `renameat2` (`AT-12`) |
| `WP-20` | `Stage 3 / Track D` | `TIER-M` | `src/cache/early_cutoff.npk` | `PORT-03, PORT-07 -> NONE` | Post-recipe output re-hash & downstream dirty-bit cancellation (`AT-13`) |
| `WP-21` | `Stage 3 / Track D` | `TIER-H` | `src/cache/state.npk` | `PORT-03, PORT-07 -> PORT-08` | `statx` fast-path + SHA-256 + `argv`/`env`/`tool_hash` causality engine (`AT-12`, `AT-13`) |
| `WP-22` | `Stage 3 / Track D` | `TIER-M` | `src/cache/pin_check.npk` | `PORT-03 -> NONE` | `--strict-npkc` toolchain binary SHA-256 verifier (`npkc`, LLVM 20, `z3`) (`AT-14`) |
| `WP-23` | `Stage 3 / Track D` | `TIER-H` | `src/cache/proof.npk` | `PORT-03, PORT-08 -> PORT-09` | Out-of-tree `npkc --obligations` -> cached parallel Z3 -> `--elide` builder (`AT-14`) |
| `WP-24` | `Stage 4 / Track E` | `TIER-M` | `src/sched/loadavg.npk` | `PORT-03 -> NONE` | `/proc/loadavg` non-float fixed-point parser for `-l LOAD` throttling (`AT-15`) |
| `WP-25` | `Stage 4 / Track E` | `TIER-M` | `src/sched/output_sync.npk` | `PORT-03 -> NONE` | `-Otarget` / `-Oline` / `-Onone` linear `Cap` pipe drainer (`AT-16`) |
| `WP-26` | `Stage 4 / Track E` | `TIER-H` | `src/sched/jobserver.npk` | `PORT-03 -> PORT-10` | GNU Make 4.4 `fifo:PATH` & `R,W` jobserver master/client + guaranteed return (`AT-15`, `AT-17`) |
| `WP-27` | `Stage 4 / Track E` | `TIER-M` | `src/sched/cleanup_pgid.npk` | `PORT-03, PORT-10 -> NONE` | `signalfd4` abort handler, `kill(-pgid)`, `.DELETE_ON_ERROR` `unlinkat` (`AT-18`) |
| `WP-28` | `Stage 4 / Track E` | `TIER-H` | `src/sched/scheduler.npk` | `PORT-07, PORT-08, PORT-09, PORT-10 -> PORT-11` | Single-threaded `poll` parallel execution engine & `wait4` `rusage` reaper (`AT-16`..`AT-18`) |
| `WP-29` | `Stage 4 / Track F` | `TIER-M` | `src/report/explain_graph.npk` | `PORT-07, PORT-08 -> NONE` | `--explain` causality log & `--graph=dot/json` DAG exporter (`AT-19`) |
| `WP-30` | `Stage 4 / Track F` | `TIER-M` | `src/report/trace_json.npk`, `tests/proofs.py` | `PORT-08, PORT-11 -> PORT-12` | Chrome Trace `--trace=json` writer + Z3/NIKOS DAG & token proofs (`AT-19`, `AT-20`) |
| `WP-31` | `Stage 5` | `TIER-M` | `src/npkmake.npk` | `PORT-01, PORT-02, PORT-03, PORT-04, PORT-05, PORT-06, PORT-07, PORT-08, PORT-09, PORT-10, PORT-11, PORT-12 -> NONE` | Top-level `npkmake` static binary & `failsafe` exit contract (`AT-21`) |
| `WP-32` | `Stage 5` | `TIER-H` | `tests/diff_gnumake.py`, `tests/fault_sigint.py`, `tests/malformed.py` | `PORT-11, PORT-12 -> NONE` | 500 GNU Make 4.4 diff scenarios, `SIGINT`/crash fault tests, 100k fuzzer (`AT-22`, `AT-23`) |
| `WP-33` | `Stage 5` | `TIER-H` | `tests/trophies/` | `PORT-09, PORT-11, PORT-12 -> NONE` | Rungs 1–6: self-build, `noom`, `projects.sh`, nested jobserver, `--elide`, full 4-tool bootstrap (`AT-24`) |

## 3. Acceptance Gates (`AT-01`..`AT-24`)

| Gate ID | Verification Command / Pass Criterion |
| :--- | :--- |
| `AT-01` | `bash phase0-seed/verify_seed.sh` compiles under `npkc --extra-picky=no-wildx` and passes `-O0 == -O2`. |
| `AT-02` | `NIKOS` proves `npk.npkmake_seed.nikos_proof_harness` `SAFE` (`0` unsafe checks, `0` warnings). |
| `AT-03` | CLI & `MAKEFLAGS` parser round-trips `-jN`, `--jobserver-auth=fifo:PATH`, `--jobserver-auth=R,W`, `-O`, and `VAR=VAL`. |
| `AT-04` | `sys_ext.npk` passes live Linux x86-64 `statx` nanosecond, `mknodat` FIFO, `wait4` `rusage`, and `signalfd4` tests. |
| `AT-05` | Variable flavors (`=`, `:=`, `::=`, `?=`, `+=`, `!=`), CLI/override precedence, and cycle-cap diagnostics match GNU Make 4.4. |
| `AT-06` | All 26 Make functions pass unit tests and `$(wildcard ...)` produces deterministic byte-sorted output across filesystems. |
| `AT-07` | Native `Npkfile` parser lowers `npk_binary` and block recipes cleanly with spaces or tabs. |
| `AT-08` | `ifdef`/`ifeq`/`else`/`endif` and `include`/`-include` retry semantics match GNU Make 4.4. |
| `AT-09` | Explicit, `::`, `%` pattern, static-pattern, and `.c.o:` suffix rules + `--posix` strict TAB check pass 120 rule fixtures. |
| `AT-10` | `-MMD -MF .d` depfile parser handles `\ ` spaces, continuations, and deleted headers without `"No rule to make"` aborts. |
| `AT-11` | Kahn topological sort & Tarjan cycle finder pinpoint exact `A -> B -> C -> A` cycles and exit `2`. |
| `AT-12` | `.npkmake/state` `statx` fast-path skips hashing untouched files and detects `argv`, `env`, and `tool_bin_hash` changes. |
| `AT-13` | Early cutoff cancels downstream relinks when regenerated `.ll` or `.o` SHA-256 digests are unchanged. |
| `AT-14` | Rung 5: Out-of-tree `npkmake verify && npkmake build --elide` caches Z3 obligations and builds an `--elide` Nitpick binary! |
| `AT-15` | `-l LOAD` load-average throttling and master FIFO creation (`N - 1` `'+'` bytes) pass concurrency assertions. |
| `AT-16` | `-Otarget` flushes parallel `-j8` job banners & compiler diagnostics atomically with zero mid-line interleaving. |
| `AT-17` | Rung 4: 3-level nested GNU Make 4.4 <-> `npkmake` jobserver keeps active processes `<= N` and leaks `0` tokens. |
| `AT-18` | `.DELETE_ON_ERROR` and `SIGINT` `setpgid` cleanup remove partial outputs, kill process groups, and return all held tokens. |
| `AT-19` | `--explain`, `--graph=dot/json`, and `--trace=build.json` validate against `npkmake-contracts.schema.json`. |
| `AT-20` | Z3 & `NIKOS` proofs (`tests/proofs.py`) verify topological ordering, token conservation, and state-cache injectivity. |
| `AT-21` | Rung 1: `npkmake` self-builds `npkmake` (`0` commands on warm no-op rerun in `< 10 ms`). |
| `AT-22` | 500 incremental edit scenarios in `tests/diff_gnumake.py` pass soundness & minimality checks vs GNU Make 4.4. |
| `AT-23` | 100,000 mutated `Makefile`/`Npkfile`/`.d`/state inputs in `tests/malformed.py` produce `0` exit-code-3 defects. |
| `AT-24` | Rungs 2, 3, & 6 pass: `noom` 720-tic lockstep, `npkcee` `projects.sh` corpus (`MAKE=npkmake -j4`), and full 4-tool Nitpick bootstrap! |

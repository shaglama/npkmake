# `npkmake` — Clean-Room Make-Inspired Deterministic Build Tool Written in Nitpick (`Master Blueprint`)

**`npkmake`** is a build tool without libc, written **100% in `--extra-picky=no-wildx` Nitpick (`.npk`)**. It has two sides:

1. **It runs Makefiles as GNU Make 4.4.1 does**, for a stated subset (doc 01 §2): the same commands, the same exit codes, parallel jobs, and one jobserver shared with GNU Make above and below it. What's outside the subset is refused by name.
2. **It has a build file of its own, the `Npkfile`**, where a target is rebuilt because its content, command, environment or tools changed, and not because of a time. If a step gives the same bytes as before, what follows from it doesn't run. The promise and its condition are in doc 02 §1.

It can also keep the solver's answers for Nitpick programs, so that proving a program again is quick. Leaving out the checks that were proved, for programs outside Nitpick's own tree, needs one addition to `npkg` first (doc 02 §5).

## 1. Blueprint Manifest & Reading Order

| File | Scope & Engineering Purpose |
| :--- | :--- |
| [`00-ARCHITECTURE-AND-NITPICK-STRESS-MATRIX.md`](./00-ARCHITECTURE-AND-NITPICK-STRESS-MATRIX.md) | What Nitpick's library gives and lacks, system calls, the two modes, exit codes, options, the **12 ports**, known traps. |
| [`01-NPKFILE-MAKEFILE-FRONTEND-AND-VARIABLE-ENGINE-SPEC.md`](./01-NPKFILE-MAKEFILE-FRONTEND-AND-VARIABLE-ENGINE-SPEC.md) | The `Npkfile` with its grammar; for Makefiles the variables, 37 functions, rules, the search for a pattern rule, text; depfiles. |
| [`02-CONTENT-LEDGER-EARLY-CUTOFF-AND-Z3-PROOF-CACHE-SPEC.md`](./02-CONTENT-LEDGER-EARLY-CUTOFF-AND-Z3-PROOF-CACHE-SPEC.md) | The promise, when a stamp may be trusted, what decides that a target runs, the state file's bytes and commit, solver answers. |
| [`03-PARALLEL-SCHEDULER-AND-POSIX-JOBSERVER-SPEC.md`](./03-PARALLEL-SCHEDULER-AND-POSIX-JOBSERVER-SPEC.md) | Order and cycles, how a job starts, the jobserver, signals and cleaning up, output, the trace. |
| [`04-VERIFICATION-ORACLES-AND-TARGET-LADDER.md`](./04-VERIFICATION-ORACLES-AND-TARGET-LADDER.md) | Proofs and what they cover, comparison with GNU Make, the model for `hash` mode, faults, and the **5-rung ladder**. |
| [`05-MASTER-PARALLEL-EXECUTION-PLAN.md`](./05-MASTER-PARALLEL-EXECUTION-PLAN.md) | Stages, **36 work packages**, 27 gates with their answers, who waits for whom, and the questions that were settled. |
| [`npkmake-contracts.schema.json`](./npkmake-contracts.schema.json) | JSON Schema (2020-12) with four entry points: `ExplainReportV1`, `GraphReportV1`, `ChromeTraceV1` and `WorkspaceConfigV1`. |
| [`npkmake-workspace.toml`](./npkmake-workspace.toml) | Reference TOML 1.0 toolchain & scheduler configuration (`llvm = "20.1.8"`, `z3 = "4.16.0"`). |

## 2. Status

The 0.1.0 milestones are complete, along with `-p`, `-f -`, Makefile `--hash` mode and Rung 6. The [four-tool build](../../tests/trophies/toolchain.py) uses pinned sources and audits program launches. The separate [npkld check](../../tests/trophies/npkld.py) compares two generations of npkmake and checks early cutoff and tool pins.

`AT-10` covers depfiles from GCC, Clang and npkcee. npkasm at `d15e986` still lacks depfile output. [Use explicit assembly inputs](../../README.md#assembly-with-npkasm) in the meantime. Rung 5 (`AT-14`) requires npkg to generate proof manifests outside the Nitpick tree and query the solver cache. The `AT-13` model still needs an independent implementation.

The pinned GNU Make 4.4.1 decides the comparisons. The earlier plan used GNU Make 4.3, GCC 13.3 and Clang 18.1.3 on Ubuntu 24.04, with the GNU Make manual for the FIFO, `.WAIT`, `let` and `intcmp` in 4.4. The descriptions of Nitpick's library come from its source. The gates specify what Z3 and NIKOS must check. Doc 05 records what they checked.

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

This is a plan, and its Stages 0 to 3 are built: the contracts, the seed, the thin path, the command line, system calls, the start of jobs, hashing, the variables and functions of Makefiles, the parsers for `Npkfile`s, Makefiles and depfiles, the run of a Makefile, one job at a time, and for `Npkfile`s the stamps, the use of depfiles and the check of tools, and the cache of solver answers, which nothing asks yet (doc 05 §1, gates `AT-01` to `AT-13` and `AT-25` to `AT-27`; one part of `AT-10` is open). Nothing of the later stages is. "Tried" in these documents means tried with GNU Make 4.4.1 for what's built, and for the rest with GNU Make 4.3, GCC 13.3 and Clang 18.1.3 on Ubuntu 24.04; the pinned GNU Make 4.4.1 decides where it differs, and what's new in 4.4 (the FIFO, `.WAIT`, `let`, `intcmp`) comes from its manual. What the plan says of Nitpick's library was read in its source. What it says that Z3 or NIKOS will do is a task with a gate, and not a result.

# 05 — `npkmake` Work Plan (36 Work Packages, 6 Tracks, 27 Gates)

> **One writer or several.** All shared types live in `src/contracts/*.npk` (`WP-00`..`WP-04`). One writer goes through the stages in order. Several can share the tracks after the thin path (`AT-25`), each keeping to its own files; §4 says who waits for whom.

## 1. Stages

- **Stage 0 (`WP-00`..`WP-04`, `WP-31`)**: The pinned toolchain and builder, contracts, and **the thin path**: `src/npkmake.npk` reads an `Npkfile` with two `run` rules, works out the order, starts one job at a time with `lib/nproc.npk`, hashes every file each time, and keeps its traces in the format of doc 02 §4. Five runs show it: the first builds both; the second starts nothing; a changed input that gives the same first output runs one rule; a changed command runs its rule; a recipe that fails after half its output gives exit 1 and leaves no file. Ports are frozen when they pass.
- **Stage 1 (`WP-05`..`WP-10`, `WP-34`, `WP-35`)**: Command line, system calls, the start of jobs, hashing, strings, variables, functions; and the corpus with the count of features that its Makefiles use.
- **Stage 2 (`WP-11`..`WP-15`)**: The `Npkfile` in full, the `Makefile` parser, depfiles.
- **Stage 3 (`WP-16`..`WP-23`)**: The rule search, the graph, the trace store, the cache of solver answers. Everything here is tested with the serial scheduler of the thin path.
- **Stage 4 (`WP-24`..`WP-30`)**: The jobserver, parallel jobs, output, signals, reports, proofs.
- **Stage 5 (`WP-32`, `WP-33`)**: The large comparisons, faults, damaged input and the rungs.

**First release, 0.1.0.** `Npkfile` and `gnu` mode, parallel jobs with the jobserver, `hash` mode with early cutoff, rung 1, the first four projects of rung 3, and rung 4. Then, each by itself: the rest of rung 3, rung 5, rung 6. This cut is settled (§5).

`WP-31` writes the first, small version of each file it needs. After `AT-25` each file belongs to the package that the table names.

**Stage 0 as it was built.** What the plan left open, and what changed while building:

- **How a tool is pinned.** Nitpick by its commit and by the digest of `npkc.ll`, the compiler's own text form, which is the same on every machine with the same LLVM release. LLVM and NIKOS by their version, since two builds of one release have different bytes. LLVM is looked for in `LLVM_BIN` only, and NIKOS in `NIKOS_BIN`.
- **What `AT-02` covers.** Every function of the seed but `main`, and one step of the token counts again with all its numbers unknown. NIKOS 2.5.2 can't read the compiler's text form as it is; three passes of LLVM bring it into shape first (`tests/run.py`). The analysis for uninitialized values shows what was reached, and its warnings don't count: it takes the result of each addition with an overflow check for uninitialized.
- **What's in the thin path** besides the five runs: `let`, several outputs, `tools`, `default`, `-B` and `--explain`, the commit with its lock and merge, and the reader that trusts no byte of the state file. The rest of the `Npkfile` grammar is refused by name.
- **Small files of the later packages** that `WP-31` wrote: `src/base/text.npk`, `src/sys/sys_ext.npk`, `src/sys/file_hash.npk`, `src/parse/npkfile.npk`, `src/graph/topo.npk`, `src/cache/key.npk`, `serialize.npk` and `state.npk`, and `src/sched/scheduler.npk`.
- **Planted faults** begin here: `tests/planted.py` had 30, and the tests found each.

**Stage 1 as it was built.**

- **At most 16 children.** The plan said 64 at each place. The runtime's table holds 64 numbers and a child takes four, which the first test with 17 jobs showed.
- **More files than the table names.** `WP-05` and `WP-09` also own `src/eval/words.npk` (words, patterns, numbers), `expand.npk`, `assign.npk` (the operators, `define`, `export` and what else sets a variable) and `presets.npk` (the variables that are there from the start), and `WP-10` owns `glob.npk`.
- **What the program uses of it.** `src/npkmake.npk` reads its command line with the new module, starts its jobs through the launcher, and takes directories as inputs and tools. The options that need a later stage are refused by name. The variables and functions wait for the `Makefile` parser, and their tests run them through `tests/drive/eval.npk`, which reads assignments and nothing else.
- **`MAKEFLAGS`** is read and written by the module and compared with GNU Make in both directions. The program itself doesn't read it from the environment yet, because an `Npkfile` build has no use for it before the job server is there.
- **A job's own process group** can be asked for and is tested, and the scheduler doesn't ask yet: that begins with `WP-27`, which passes Ctrl-C on to the groups. Until then a job in a group of its own would outlive a Ctrl-C.
- **Where GNU Make 4.4.1 itself crashes,** as on `A = $(call A)`, there's no answer to compare with. The run counts those cases and leaves them out; what `npkmake` does there is among its own cases.
- **`AT-06` on two file systems:** the cases of `wildcard` run in the temporary directory and once more in the first of `/dev/shm`, `/var/tmp` and `/tmp` that's another file system. Here that was ext4 and tmpfs.
- **NIKOS** still covers `src/contracts/dag_spec.npk` only.
- **Planted faults:** 77.

**Stage 2 as it was built.**

- **More files than the table names.** `WP-11` also owns `src/parse/npk_glob.npk` (`glob` of an `Npkfile`), `WP-12` owns `remake.npk` (Makefiles that a rule makes), and `WP-13` owns `target_vars.npk` (variables of targets and patterns) and `print.npk` (what was read, in the shape of `make -p`, for the tests).
- **What the program uses of it.** An `Npkfile` may use the whole grammar, and the serial scheduler runs all of it but `depfile`: a rule that names one is refused when a goal needs it. The reader of depfiles is there and tested by itself; what it finds is hashed and remembered with `WP-21`. Makefiles are read and not run, so the program still refuses them: which rule makes a target, and when it's due, is Stage 3.
- **A Makefile that a rule makes** is made by a small serial run of explicit and static pattern rules in `remake.npk`. One that only a pattern rule could make is refused by name until `WP-16`. Then that run goes, and the scheduler does it.
- **How `AT-09` compares.** Both programs read a file, and what they hold afterwards is compared: every variable with its place, every rule, recipe and search path, the output and each message with a line number. Beside the fixed files, `tests/makefiles.py PROGRAM GNU_MAKE SEED COUNT` mixes lines at random. In 56,000 such files about one in 200 differed. What was looked at were lines without a sense, such as `%.o a: b` followed by a wrong `ifeq`, where both refuse the file for another reason. The gate runs 5,000 of them and asks only that `npkmake` ends by itself.
- **The seven projects' 18 Makefiles** are read the same as by GNU Make, each with four answers of a shell that does nothing. That found a buffer which `vpath %.S .` left behind.
- **Meant to differ from GNU Make:** members of archives and `load` are refused by name; conditionals more than 10,000 deep and includes more than 100 deep are errors; a Makefile that changes each time it's made is given up after 100 readings, where GNU Make goes on for ever; an error in a recipe names the line that failed, also behind a line that goes on; a command always goes through the shell, so one that isn't there is the shell's message; `$(file)` says less of why a file can't be written, because the language names only five of the kernel's answers.
- **`AT-10` at Stage 2** covered files written by GCC and Clang. Tests of a missing header followed in `WP-21` for an `Npkfile` and `WP-16` for a Makefile. The npkcee fixtures came after Stage 5.
- **NIKOS** still covers `src/contracts/dag_spec.npk` only.
- **Planted faults:** 122.

**Stage 3, its first part, as it was built.** `WP-16`, `WP-17` and `AT-11` are done, and `gnu` mode runs. `WP-18` is done but for the two orders of doc 03 §1, which parallel jobs need; `.WAIT` does nothing while there's one job. `WP-19` to `WP-23` were open then.

- **More files than the table names.** `src/sched/make_run.npk` brings a Makefile's files up to date, `src/driver/make_main.npk` goes from the command line to the exit code, and `src/eval/builtin_rules.npk` has the built-in rules. `WP-17` has no file of its own: the path of a cycle is in `topo.npk`, and GNU's dropped edge in `make_run.npk`.
- **The way down is a list,** in both modes, so 100,000 targets in a line are no trouble. GNU Make 4.4.1 ends there with a fault of its stack.
- **What the search does beyond the manual,** as seen in GNU Make 4.4.1: a name that's only mentioned as another target's prerequisite counts as a file in a second pass, when the first found nothing; a rule without a slash in its pattern counts the directory into its stem's length; a pattern rule without a recipe takes a built-in rule away, and doesn't make its target's suffix a kind of file.
- **Files between** that are missing are looked at with the time of the file that asked, and made in a second round, once that file is due.
- **A command of plain words** is started without a shell, as GNU Make does. So the message for a program that isn't there is ours again, and not the shell's.
- **How `AT-11` compares.** The scenarios are Makefiles with files of given ages. `make` in `PATH` is the program under test, so sub-makes are too. Of 1,000 random builds about 45 differ. Nearly three in four of those have a circle, where which edge GNU Make drops hangs on the order of its walk; the rest are mostly files between with several makers, and which one it takes first.
- **`-j` in `MAKEFLAGS`** is let through and one job runs. On the command line it's refused until Stage 4.
- **The part of `AT-10` that waited for `WP-16`** is closed: a header that's gone and has an empty rule makes its target due, and one without a rule is an error. The part for an `Npkfile` waits for `WP-21`.
- **NIKOS** still covers `src/contracts/dag_spec.npk` only.
- **Planted faults:** 173.

**Stage 3, its second part, as it was built.** `WP-19` to `WP-21`, `AT-12` and `AT-13` are done, including the `AT-10` test for a missing header in an `Npkfile`. `WP-22` and `WP-23` were open then.

- **Stamps have a file of their own** (doc 02 §2), `src/sys/stamps.npk` holds them, and the state file's format is what it was. The plan had them in the state file, once for each target that reads a file.
- **An input written during the recipe.** The plan hashed a depfile's inputs after the recipe and didn't say what holds if one was changed meanwhile. Then the trace would have named content that the recipe never saw. Now it isn't written (doc 02 §3).
- **Two clocks.** Files get their times from a clock that goes in steps of some milliseconds, and since Linux 6.13 some get the exact time, up to a step ahead. So before the first recipe with a depfile `npkmake` waits until the first clock has passed the exact time, once in a build. Without that a header saved just before the build looked like one written during it.
- **`AT-12`** stops the commit with `ptrace` before and after each system call that it makes with the lock held, kills it there, and looks at what's left. A stamp's use is shown by a wrong digest in the stamps' file: it's believed, and with `--rehash`, or with one field of the stamp changed, it isn't.
- **`AT-13`'s model** stands in `tests/hashes.py`, and `WP-32` takes it from there. It says which recipes run, for which reason, and what each file holds. Beside the table it takes random projects with random edits. The plan asks for somebody else to write it than who writes the source. That wasn't so here, and stays to be done.
- **Both levels run at the same time** in `tests/run.py`.
- **`NIKOS`** still covers `src/contracts/dag_spec.npk` only, with the two decisions about times that are new there.
- **Planted faults:** 212.

**Stage 3, its last part, as it was built.** `WP-22`, `WP-23` and `AT-26` completed the stage.

- **The list for `--strict-tools`** had no form in the plan. It has the one of `sha256sum` now (doc 02 §6).
- **Nothing asks the cache of answers yet.** `src/cache/proof.npk` is there and tested by itself. Who asks is `npkg`, by a hook that it doesn't have yet (doc 02 §5.2), so `--fresh-proofs` is still refused.
- **Z3 4.16.0** is pinned by its version, as Nitpick does it. `npkcee`'s questions aren't in the test: its 50 files are what `npkc` writes about `src/npkmake.npk`, with the options in Nitpick's own `nitpick.toml`.
- **One solver at a time.** That proof jobs take a slot (doc 03 §3.5) begins with Stage 4.
- **Planted faults:** 237.

**Stage 4 as it was built.** `WP-24` to `WP-30` and `AT-15` to `AT-20` are done.

- **More files than the table names.** `src/sched/crew.npk` has the places for jobs and the one `poll` that waits for everything, and both schedulers use it, `scheduler.npk` for an `Npkfile` and `make_run.npk` for a Makefile. `src/driver/make_jobs.npk` decides how many jobs there are and whose job server counts.
- **A Makefile's walk with several jobs.** Where one job would wait, the target goes to sleep with its place on the list and wakes when what it needs is done. The order in which targets start is the one of GNU Make in 87 fixed builds. With several jobs a random build has no one right answer, so 600 of them are compared with the same build with one job, and with GNU Make where they differ.
- **15 jobs for a Makefile.** `$(shell)` needs a child while the jobs run, so one of the runtime's 16 places is kept. The job server gets the full number.
- **The lock of `--sync-mutex`** is `fcntl`'s, as in GNU Make, and not `flock` (doc 03 §5).
- **`-n`, `-q`, `-k` and `-s` for an `Npkfile`** came with this stage. The plan had them in doc 00's table and in no package.
- **`MAKEFLAGS` in an `Npkfile`'s recipes** names the job server and nothing else, and isn't in the key (doc 02 §3), or `-j2` after `-j4` would run everything again.
- **`--explain-file` and `--graph`** show the inputs that a depfile named as edges of their own kind. `--graph` for a Makefile still makes the Makefiles that a rule makes, since without them there's no graph to show.
- **What `AT-20` covers.** Z3 decides the contracts in `dag_spec.npk`, with overflow, and the bounds of the one function through which the depfile and state readers read a byte. That neither of them indexes a text itself is a test of the source. The plan had NIKOS for the two readers. Its interval domain gives each number a range by itself, so it can't tell that an index is below a length that's only known at run time. That different records have different bytes is proved by hand in doc 04 §1. Writing that down showed that the writer didn't keep the reader's limit of 16 MiB for a field: one rule with 300,000 inputs would have cost the whole state file. Both have the same limit now, and it's 1 GiB.

**Stage 5 as it was built.** `WP-32` is done with `AT-22` and `AT-23`, and `WP-33` covers rungs 1, 3, 4 and 6. The standard suite includes `AT-17`, `AT-21` and `AT-24`, the last for rung 3 with all seven projects.

- **Where things stand.** The comparisons are in `tests/makeruns.py` and `tests/makejobs.py`, the model in `tests/hashes.py`, the faults beside what they're faults of, and `tests/planted.py` is one file with all planted faults. The rungs are `tests/trophies/itself.py` and `projects.py`; rung 4 is a part of `makejobs.py` and `npkjobs.py`.
- **Rung 1** needed an `Npkfile` in this repository, and nothing else.
- **Rung 3** found one fault: with a second expansion in a pattern rule, `lz4`'s Makefile names files that aren't files between, and `npkmake` deleted them. How GNU Make goes about that was then tried in some forty small cases, which are in `makeruns.py` now. `lua`'s tests need a link to readline's library, and `qoi` needs two headers of stb, which `tests/corpus/headers.toml` pins, and libpng; `tests/corpus/pins.toml` says what's added. `lz4` asks for as many jobs as the machine has, so its `-n` is compared with one job.
- **`AT-23`** found eight: lists of an `Npkfile` 30,000 deep, and paths of 100,000 names, ended the program's stack; and six kinds of file took time or memory with the square of a line's length, such as a rule with 3,000 targets and 3,000 prerequisites. More than 1,500,000 changed files went through since the last of them.
- **The time without work** (`AT-21`) is in the test's output. On an Intel Xeon Gold 6146 with 3.2 GHz, one build of 1,000 files with nothing to do takes 79 ms, and 4,000 files take about four times that. So the goal of 10 ms is missed. No one part stands out: the most is asking for the stamps of files, a search of `PATH` for each recipe, and reading the state.
- **`AT-22`'s planted faults** take longer than all other tests together, so `tests/run.py` doesn't run them; `tests/planted.py` does. One of them, the wait for the next step of the clock taken out, shows only when a recipe begins within a thousandth of a second after a write. On a busy machine it's mostly missed, so what's missed is tried up to four times more by itself.
- **After Stage 5**, `AT-10` gained eight [depfiles](../../tests/depfiles/) written by npkcee at `4da0a2f`. Regenerate them with `python3 tests/depfiles/make.py --npkcee ../npkcee` from a built checkout. The [live check](../../tests/trophies/npkcee.py) builds a program with a header and an embedded file, checks the tools reported by `-print-programs` and compares builds in two directories. The seven projects also pass with npkcee as `CC` under both makes.
- **Post-Stage 5 additions and fixes**:
  - **`-p`, `-f -`, and `--hash` for Makefiles**: `-p` (`--print-data-base`, including `MAKEFLAGS += -p`) dumps variables with GNU origin headers, pattern-specific variables, implicit rules, files and `vpath`/`VPATH`; `-f -` reads Makefiles from stdin; `--hash` runs Makefiles in content-addressed `hash` mode (SHA-256 of inputs, outputs, expanded recipes, exported env excluding `MAKEFLAGS`/`MFLAGS`, and resolved tools; early cutoff; canonical traces for grouped `&:`; upfront cycle check with exit 2; automatic half-made output cleanup on failure unless `.PRECIOUS`; `--rehash` and `--strict-tools`; `-Otarget` default in parallel; and schema-validated `ExplainReportV1` with `buildFileKind: "Makefile", evalMode: "Hash"`).
  - **GNU Make 4.4.1 parity and core bug fixes**: global `private` variables hidden in targets/recipes/exports, target- and pattern-specific `unexport`, `unexport X = ...` / `unexport override` / `unexport define`, modifier-prefixed `define` (`override`/`export`/`unexport`/`private`) and `define = 1` inside false conditionals, CRLF normalization in `$(shell)` and `!=`, multi-rule `.SECONDEXPANSION` when the recipe rule stands first, single execution of pattern-specific `!=`, `MAKEFLAGS += --no-print-directory` / `-r` / `-R` / `-p`, `--eval` `$(info)`/`$(warning)`/`$(error)` diagnostics without `:0:`, `Permission denied` for non-executable/directory commands, `-l` with jobserver `poll` fix, `jobserver` FIFO type validation, `NPKMAKE-RECIPE-006` logged in `--explain-file`, relative `PATH` with `cwd`, `-f /Npkfile`, CR whitespace in `shell`, and avoiding unused pipe creation for `own_output` jobs.
  - **Performance**: single-allocation zero-copy SHA-256 (`digest_buf`, `digest_slice`), intra-build stamp generation caching (`stamps_bump`), cached `PATH`/default environment/resolved programs/tool trees/single-tool digest in `scheduler.npk`, lazy `crew_clock`, zero-copy `Npkfile` string/list parsing and `p_is_clean` fast path, and O(1) goal lookup in `topo.npk` — reducing the 1,000-file idle build from ~107 ms (~12,000 syscalls) to **~31–33 ms** (~2,289 syscalls, >3× faster). New records are appended and only their order is kept sorted, so rebuilding 10,000 targets went from 24 s to 8.4 s. A text is copied once in a sort, and a Makefile's environment digest is kept from one target to the next, which halves an idle `--hash` build.
  - **Live `npkld` integration**: `npkld` reached Stage 5 (`8a7d4bb`). [`tests/trophies/npkld.py`](../../tests/trophies/npkld.py) verifies two-generation bit-for-bit `npkmake` self-builds linked by `npkld`, early cutoff, `--strict-tools`, and `npkcee --ld-path=npkld` two-directory C23 `#embed` reproducibility (`tests/trophies/npkcee.py --ld`).
  - **Rung 6** builds npkc, npkld, npkasm and npkcee from source and runs two C programs. [Run it separately](../../README.md#build-the-four-nitpick-tools). The planner now follows generated tools for single goals, including cycle checks, dry runs and strict pin checks.
- **Open work** includes npkasm depfiles for `AT-10` (Stage 5 at `d15e986` still rejects `-MD`), `AT-14` / Rung 5 / `--fresh-proofs` waiting for npkg out-of-tree proof manifests, and a model by a second author for `AT-13`.
- **Planted faults:** 341.

## 2. Work Package Table (`WP-00`..`WP-35`)

| WP ID | Stage / Track | Tier | Owned Paths | Consumed -> Provided | Deliverables & Gate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `WP-00` | `Stage 0` | `TIER-S` | `scripts/toolchain.sh`, `scripts/build.sh`, `tests/tools.toml` | `NONE -> NONE` | Pinned Nitpick, `npkrt.o`, LLVM and NIKOS; the builder; Z3 and GNU Make 4.4.1 with the first gate that uses them; the seed and its gate as §6 asks (`AT-01`, `AT-02`) |
| `WP-01` | `Stage 0` | `TIER-M` | `src/contracts/handles.npk`, `src/contracts/dag_spec.npk` | `NONE -> PORT-01` | 10 `int64` handles, `StatStamp` with its fields apart, `Flavor` and `Origin` apart, reasons, token functions (`AT-01`, `AT-02`) |
| `WP-02` | `Stage 0` | `TIER-M` | `src/contracts/diag_catalog.npk`, `src/contracts/session.npk` | `PORT-01 -> PORT-02` | `NPKMAKE-*` catalog with a fixture for each code, options, single `Session` (`AT-01`) |
| `WP-03` | `Stage 0` | `TIER-M` | `src/contracts/ast_rules.npk` | `PORT-01, PORT-02 -> NONE` | `VarEntry`, `Rule`, `PatternRule`, `Recipe` as both parsers write them (`AT-25`) |
| `WP-04` | `Stage 0` | `TIER-M` | `src/contracts/graph_nodes.npk` | `PORT-01, PORT-02 -> NONE` | `Node` with several outputs, `Edge`, `TraceRecord`, `JobSlot` (`AT-25`) |
| `WP-05` | `Stage 1 / Track A` | `TIER-M` | `src/driver/cli.npk`, `src/driver/makeflags.npk` | `PORT-01, PORT-02 -> NONE` | The options of doc 00 §2, `MAKEFLAGS` in both directions (`AT-03`) |
| `WP-06` | `Stage 1 / Track A` | `TIER-H` | `src/sys/sys_ext.npk` | `PORT-01, PORT-02 -> PORT-03` | The calls of doc 00 §1 with typed wrappers and their errors (`AT-04`) |
| `WP-07` | `Stage 1 / Track A` | `TIER-S` | `src/sys/file_hash.npk`, `src/sys/path_tool_hash.npk` | `PORT-03 -> NONE` | SHA-256 in pieces, the read of doc 02 §2, search in `PATH`, tool trees (`AT-04`, `AT-12`) |
| `WP-08` | `Stage 1 / Track B` | `TIER-M` | `src/eval/strpool.npk` | `PORT-01, PORT-02 -> NONE` | String pool: 64-bit FNV-1a to find, bytes to decide; `LineMap` for joined lines (`AT-05`) |
| `WP-09` | `Stage 1 / Track B` | `TIER-H` | `src/eval/vars.npk` | `PORT-02, PORT-03, WP-08 -> PORT-04` | Doc 01 §2.1 (`AT-05`) |
| `WP-10` | `Stage 1 / Track B` | `TIER-H` | `src/eval/functions.npk` | `PORT-03, PORT-04 -> NONE` | The 37 functions of doc 01 §2.2 (`AT-06`) |
| `WP-11` | `Stage 2 / Track C` | `TIER-M` | `src/parse/npkfile.npk` | `PORT-04, PORT-05 -> NONE` | Doc 01 §1, and `npk_binary` as ordinary nodes (`AT-07`) |
| `WP-12` | `Stage 2 / Track C` | `TIER-M` | `src/parse/cond_include.npk` | `PORT-04, WP-35 -> NONE` | Conditionals, includes and their rebuilding (`AT-08`) |
| `WP-13` | `Stage 2 / Track C` | `TIER-H` | `src/parse/makefile.npk` | `PORT-04, WP-10, WP-12, WP-14, WP-35 -> PORT-05` | Doc 01 §2.3 and §2.4, and the function `file`, which the corpus needs (`AT-08`, `AT-09`) |
| `WP-14` | `Stage 2 / Track C` | `TIER-S` | `src/parse/recipe_line.npk` | `PORT-04 -> NONE` | What a recipe line is; the message for a missing TAB; `.RECIPEPREFIX`, `.ONESHELL`, the marks `@ - +` (`AT-09`) |
| `WP-15` | `Stage 2 / Track C` | `TIER-M` | `src/parse/depfile.npk` | `PORT-04 -> PORT-06` | Doc 01 §3 (`AT-10`) |
| `WP-16` | `Stage 3 / Track D` | `TIER-H` | `src/graph/instantiate.npk` | `PORT-05, PORT-06 -> NONE` | What the goals reach; the search of doc 01 §2.3 in two rounds; intermediate files (`AT-11`) |
| `WP-17` | `Stage 3 / Track D` | `TIER-M` | `src/graph/cycle_report.npk` | `PORT-05 -> NONE` | A cycle's path, or GNU's dropped edge (`AT-11`) |
| `WP-18` | `Stage 3 / Track D` | `TIER-H` | `src/graph/topo.npk` | `PORT-05, PORT-06, WP-16, WP-17 -> PORT-07` | Counts, the two orders of doc 03 §1, `.WAIT` (`AT-11`) |
| `WP-19` | `Stage 3 / Track D` | `TIER-M` | `src/cache/serialize.npk` | `PORT-03 -> NONE` | The state file's bytes, limits and commit (`AT-12`) |
| `WP-20` | `Stage 3 / Track D` | `TIER-M` | `src/cache/key.npk` | `PORT-01, PORT-03, WP-07 -> NONE` | The parts of the key and the first reason that holds (`AT-12`, `AT-13`) |
| `WP-21` | `Stage 3 / Track D` | `TIER-H` | `src/cache/state.npk` | `PORT-03, PORT-07, WP-19, WP-20 -> PORT-08` | Stamps, traces, merge of two builds, discovered inputs (`AT-12`, `AT-13`) |
| `WP-22` | `Stage 3 / Track D` | `TIER-S` | `src/cache/pin_check.npk` | `PORT-03, WP-07 -> NONE` | `--strict-tools`: tools against a list of digests (`AT-12`) |
| `WP-23` | `Stage 3 / Track D` | `TIER-H` | `src/cache/proof.npk` | `PORT-03, PORT-08 -> PORT-09` | Doc 02 §5.3, first with a fake solver (`AT-26`) |
| `WP-24` | `Stage 4 / Track E` | `TIER-S` | `src/sched/loadavg.npk` | `PORT-03 -> NONE` | `/proc/loadavg` in hundredths for `-l`; one job always runs (`AT-15`) |
| `WP-25` | `Stage 4 / Track E` | `TIER-M` | `src/sched/output_sync.npk` | `PORT-03 -> NONE` | Doc 03 §5, with the file beyond 8 MiB (`AT-16`) |
| `WP-26` | `Stage 4 / Track E` | `TIER-H` | `src/sched/jobserver.npk` | `PORT-03, WP-05 -> PORT-10` | Doc 03 §3 (`AT-15`, `AT-17`) |
| `WP-27` | `Stage 4 / Track E` | `TIER-M` | `src/sched/cleanup_pgid.npk` | `PORT-03, PORT-10, WP-34 -> NONE` | Doc 03 §4 (`AT-18`) |
| `WP-28` | `Stage 4 / Track E` | `TIER-H` | `src/sched/scheduler.npk` | `PORT-07, PORT-08, PORT-09, PORT-10, WP-24, WP-25, WP-27, WP-34 -> PORT-11` | The `poll` loop that joins them (`AT-16`..`AT-18`) |
| `WP-29` | `Stage 4 / Track F` | `TIER-M` | `src/report/explain_graph.npk` | `PORT-07, PORT-08 -> NONE` | `--explain`, `--graph=dot` and `json` (`AT-19`) |
| `WP-30` | `Stage 4 / Track F` | `TIER-M` | `src/report/trace_json.npk`, `tests/proofs.py` | `PORT-08, PORT-11, WP-29 -> PORT-12` | `--trace-file`; the proofs of doc 04 §1 (`AT-19`, `AT-20`) |
| `WP-31` | `Stage 0` | `TIER-M` | `src/npkmake.npk` | `PORT-01, PORT-02, WP-00, WP-03, WP-04 -> NONE` | The thin path (§1); later the whole program, `failsafe` and its exit codes (`AT-25`, `AT-21`) |
| `WP-32` | `Stage 5` | `TIER-H` | `tests/makeruns.py`, `tests/makejobs.py`, `tests/hashes.py`, `tests/malformed.py`, `tests/planted.py` | `PORT-11, PORT-12 -> NONE` | Doc 04 §2 to §4 (`AT-22`, `AT-23`) |
| `WP-33` | `Stage 5` | `TIER-H` | `tests/trophies/` | `PORT-09, PORT-11, PORT-12, WP-35 -> NONE` | Doc 04 §5, a gate for each rung (`AT-14`, `AT-17`, `AT-21`, `AT-24`) |
| `WP-34` | `Stage 1 / Track A` | `TIER-H` | `src/sys/launch.npk` | `PORT-03 -> NONE` | Doc 03 §2: the job's start, its end with `rusage`, the limit of 16 (`AT-27`) |
| `WP-35` | `Stage 1 / Track F` | `TIER-M` | `tests/corpus/` | `WP-00 -> NONE` | The projects pinned, their commands and tests, and a count of the features that their Makefiles use (`AT-24`, `AT-09`) |

## 3. Gates (`AT-01`..`AT-27`)

A gate counts from the stage it names. "GNU Make 4.4.1" is the pinned program. Where an answer comes from another program, the fixture says beforehand what's due, and "both failed" is no pass unless failing is due.

| Gate | From | Passes when | Where the answer comes from |
| :--- | :---: | :--- | :--- |
| `AT-01` | 0 | The builder, run twice in two directories, gives the same seed program. It prints exactly what §6 says and exits 0, built with `-O0` and with `-O2`. | Pinned tools; expected text in the repository |
| `AT-02` | 0 | NIKOS ran and ended well, reached each function that `tests/run.py` lists, did checks there and gave 0 warnings. If it can't run, the gate fails. | NIKOS's own database |
| `AT-03` | 1 | 200 command lines and `MAKEFLAGS` values, both directions; the last server wins; negative descriptors; `--` and values with spaces and `$`. | GNU Make 4.4.1, through a Makefile that prints `MAKEFLAGS` |
| `AT-04` | 1 | Each call of doc 00 §1 with a success and an error; `statx` with a missing field; SHA-256 of NIST's vectors and of a file over 4 GiB. | Linux; NIST; `sha256sum` |
| `AT-05` | 1 | Every operator with every flavor and origin; `!=` is recursive; `MAKE` can be overridden; a variable that names itself. | GNU Make 4.4.1 |
| `AT-06` | 1 | The 37 functions, 10 cases each or more; `wildcard` with two patterns that overlap, on two file systems. | GNU Make 4.4.1 |
| `AT-07` | 2 | 60 `Npkfile`s: each form of doc 01 §1.2, each error with its place, the same file with other white space. | Expected graphs written by hand |
| `AT-08` | 2 | Conditionals 10,000 deep; an include that's made by a rule, one that changes twice, one that never settles. | GNU Make 4.4.1; our limit for the last |
| `AT-09` | 2 | 150 rule fixtures, those from the count of features first; spaces instead of a TAB are refused at the right line; each refused feature is refused by name. | GNU Make 4.4.1 |
| `AT-10` | 2 | Depfiles that GCC, Clang, `npkcee` and `npkasm` wrote, with the names of doc 01 §3; a header that's gone, in both roads. | The producers' own files; GNU Make 4.4.1 |
| `AT-11` | 3 | The rule search, with the longer stem that wins; chains; intermediate files; cycles of 1, 2 and 50 in both modes; 100,000 nodes in a line. | GNU Make 4.4.1; graphs made with a known cycle |
| `AT-12` | 3 | The fixtures of doc 02 §2 and §4: old `mtime` put back, recent stamps, a stop after each step of the commit, two builds at once, the 64-byte file. | Known answers in doc 02 |
| `AT-13` | 3 | Each row of doc 04 §3's table with a serial run. | The model |
| `AT-14` | 5 | Rung 5. | `npkg`'s manifest; waits for `npkg` (§5) |
| `AT-15` | 4 | Doc 03 §3.1 and §3.3; `-l` with a fake `/proc/loadavg`. | Known answers; the jobs' record |
| `AT-16` | 4 | 8 jobs that write long lines in pieces: each job's text in one piece and whole; one job with 100 MiB; two sub-makes at once. | The text that each job was told to write |
| `AT-17` | 4 | Rung 4, and the cases at the end of doc 03 §3. | GNU Make 4.4.1; the jobs' record |
| `AT-18` | 4 | Doc 03 §4, with a job that ignores `SIGTERM`, a precious output and an output that wasn't touched. | Files and processes that are left |
| `AT-19` | 4 | `--explain-file`, `--graph=json` and `--trace-file` of 20 builds hold to their named shapes in the schema, and say what the jobs' record says. | A standard JSON Schema validator; the record |
| `AT-20` | 4 | The proofs of doc 04 §1, with a change to each statement that must fail. | Z3 and NIKOS, pinned |
| `AT-21` | 5 | Rung 1. The time of a run without work is measured on a named machine and written down; 10 ms for 1,000 files is a goal and not a condition. | Doc 04 §5 |
| `AT-22` | 5 | 500 scenarios against GNU Make, the model's table with `-j8`, and all planted faults found. | GNU Make 4.4.1; the model |
| `AT-23` | 5 | 100,000 changed inputs within their limits, none with exit 3. | Limits of doc 04 §4 |
| `AT-24` | 5 | Rungs 3 and 6, each reported by itself. | Doc 04 §5 |
| `AT-25` | 0 | **The thin path** (§1), its five runs. | Files, exit codes and the jobs' record |
| `AT-26` | 3 | The cache with a fake solver: an answer too few, a word it doesn't know, a kill, other options, a changed entry, no files. Then the pinned Z3 on 50 files, asked twice. | The fake's script; Z3 asked without the cache |
| `AT-27` | 1 | A job that prints its signal mask, signal actions, group, descriptors, directory and environment; a program that doesn't exist; 16 at once and the 17th; an inherited pipe on 3 and 4 that arrives unharmed. | Known answers in doc 03 §2 |

## 4. Who waits for whom

- **Track A** (system) can work alone after Stage 0. `WP-34` comes right after `WP-06`, since each later test starts jobs.
- **Track B** (variables) and **Track F's corpus** can work beside A. The corpus's count goes to B and C before they choose what to write first.
- **Track C** (parsers) waits for `PORT-04`. `WP-11` also waits for the shape of `PORT-05`, and works with a table written by hand until then.
- **Track D** needs rules, and works with hand-written rule tables until C is done. Inside it: 16 and 17, then 18; 19 and 20, then 21; then 23.
- **Track E** needs `PORT-07` and `PORT-08` for `WP-28` only. The jobserver, output and signals are tested with a small program that starts jobs and nothing else.
- **Stage 5** needs the whole program.

So four can work at the same time at most (A, B, C's `Npkfile`, the corpus), and later two or three.

## 5. Questions that were settled

Nothing is open at present. These four were, and the answers bind the rest of the plan.

| | Question | Answer |
| :--- | :--- | :--- |
| 1 | Is 0.1.0 the cut in §1? | Yes. It's of use without the other three tools and without proofs. |
| 2 | Who writes the manifest for a program outside Nitpick's tree (doc 02 §5.2)? | `npkg`, given an entry file and an output path. `npkmake` caches the solver's answers and never writes a verdict. Until `npkg` can do it, rung 5 waits and `elide = true` is an error. |
| 3 | Can `npkc` write a depfile with the source files it read? | Not at Nitpick `2ab8d2c4`. So `npk_binary` depends on all `.npk` files below its directories, which is safe and does too much. No package may assume a depfile until the compiler has one. |
| 4 | Where are the source, input recording and digest procedure of *noom* pinned? | Nowhere public yet, so rung 2 is out. It can come back with a public commit. |

## 6. The seed

The seed program isn't part of this plan's text. What it owes before `AT-01` and `AT-02` count:

- a build directory that the script makes itself, and removes only if it made it;
- the pinned tools, with their versions asserted, and no search of `PATH` or of a home directory;
- exact output and exit code for both builds, and a NIKOS step that fails when it can't run;
- `StatStamp` with the fields of doc 02 §2, and a test in which only `ctime` differs;
- flavor and origin as two types, with the order of doc 01 §2.1;
- the token functions with the states of doc 04 §1, a failed start and a stop among them;
- a line of output that says what was tested and no more.

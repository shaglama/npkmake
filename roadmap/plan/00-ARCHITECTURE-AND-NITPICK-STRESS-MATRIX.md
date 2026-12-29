# 00 — `npkmake` Architecture, Nitpick Stdlib/Syscall Audit & Stress Matrix

## 1. What Nitpick's library gives, and what's missing

Read in the pinned Nitpick's `lib/` and run-time floor. Each line is a fact about the present source and is checked again when the pin moves.

| Module | Use | What it doesn't do |
| :--- | :--- | :--- |
| `lib/nhash.npk` | SHA-256 of bytes in memory | It has no form that takes a file in pieces. `src/sys/file_hash.npk` has one of its own for that, with NIST's vectors and a file over 4 GiB as tests. |
| `lib/nfs.npk` | Sorted directory lists; create, rename and unlink below a directory | `open_beneath` refuses `..`, absolute paths and links that lead out. That's right for `.npkmake/`. It can't open `/usr/include/stdio.h` or `../common.mk`, which depfiles and Makefiles name. Inputs are opened with plain `openat`. |
| `lib/nproc.npk` | Starts a child, collects its output, waits with a deadline | Standard input is always `/dev/null`; no process group; no way to reset the signal mask; no `rusage`; the output is a pipe for each stream. So `npkmake` starts its jobs itself (doc 03 §2) with the same floor primitive. |
| The floor's `clone_exec` | The only way to start a process | **At most 16 children at once.** Its table has 64 numbers, and a child takes four of them: the 17th start is refused. The child gets descriptors 0 to 2 and maybe 3, dies with its parent, and can't gain privileges. |

**System calls added in `src/sys/sys_ext.npk`** (Linux x86-64 numbers):

| Call | Number | For |
| :--- | :---: | :--- |
| `poll` | 7 | waiting for pipes, `pidfd`s, the server and signals |
| `rt_sigaction`, `rt_sigprocmask` | 13, 14 | blocking signals; undoing it in the launcher |
| `execve` | 59 | the launcher |
| `wait4` | 61 | a job's end with `rusage` |
| `kill` | 62 | a signal to a process group |
| `fcntl` | 72 | `F_GETFD`, `F_GETFL`; `F_SETLKW` for the output of two processes |
| `flock`, `fsync` | 73, 74 | the state file |
| `chdir` | 80 | `-C` |
| `setpgid`, `getpgid` | 109, 121 | a job's process group |
| `mknodat` | 259 | the FIFO (`S_IFIFO`) |
| `signalfd4` | 289 | signals in the `poll` loop |
| `renameat2` | 316 | commits; `lib/nfs.npk` has it already |
| `statx` | 332 | stamps, with the mask that was filled in |

`sys` checks no argument for us, so each call has one wrapper with types, and a test for its error returns.

## 2. Two frontends, two ways to decide

```
Npkfile, or Makefile with command-line variables
  -> variables and rules -> pattern search -> graph -> cycle check
  -> hash mode: key and trace (doc 02)   or   gnu mode: timestamps
  -> scheduler and jobserver (doc 03)
  -> outputs hashed, state committed, reports
```

| | `gnu` mode | `hash` mode |
| :--- | :--- | :--- |
| Chosen for | a `Makefile` | an `Npkfile`, always; a `Makefile` with `--hash` |
| A target runs when | a normal prerequisite is newer, it's missing, or it's phony | its key differs (doc 02 §3) |
| A changed command, environment or compiler | isn't noticed, as in GNU Make | runs the target |
| Early cutoff | no | yes |
| State file | none | `.npkmake/state` |
| A cycle | the edge is dropped with GNU's message | an error |
| Output | not collected unless `-O` | `-Otarget` |
| Half-made outputs after a failure | kept unless `.DELETE_ON_ERROR` | deleted |

So a `Makefile` does under `npkmake` what it does under GNU Make, faults included, and the better behaviour is one option or an `Npkfile` away. The differences that stay in `gnu` mode are listed here and nowhere else: at most 15 jobs in one process (one of the 16 children is kept for `$(shell)` and what else is asked on the way), no archive members, the built-in rules of doc 01 §2.3 only, `/dev/null` as standard input, no `sudo` inside a recipe, a clearer text for a line without its TAB.

`npkmake` looks for `Npkfile`, `GNUmakefile`, `makefile` and `Makefile`, in this order. `-f` names a file; a name that ends in `Npkfile` or `.npkfile` is read as one, and any other as a Makefile. `--npkfile=FILE` and `--makefile=FILE` name a file and say what it is, where the name doesn't.

### Exit codes

| Code | `gnu` mode, as GNU Make | `hash` mode |
| :---: | :--- | :--- |
| 0 | All goals are up to date | the same |
| 1 | Only with `-q`: something isn't up to date | with `-q`: something isn't up to date; else: a recipe failed, a file or output is missing, or a tool failed `--strict-tools` (`NPKMAKE-TOOL-001`) |
| 2 | Any error: a recipe failed, no rule for a file, wrong syntax, wrong option | wrong syntax, cycle, wrong option, or a missing/malformed `npkmake.tools` (`NPKMAKE-TOOL-002`) |
| 3 | A defect in `npkmake` | the same |

Tried with GNU Make: a failed recipe and a missing prerequisite give 2, `-q` with work to do gives 1, a cycle alone gives 0.

### Command line

| Options | |
| :--- | :--- |
| As GNU Make | `-B -C -e -f -h -i -I -j -k -l -n -o -O -p -q -r -R -s -S -t -v -w -W --no-print-directory --no-silent --warn-undefined-variables --eval` and `NAME=VALUE`; short ones may be joined, long names are accepted |
| Refused by name | `-b -d -L -m --debug --trace --shuffle --jobserver-style --check-symlink-times --temp-stdin`: options of GNU Make that aren't in the first release |
| Ours | `--hash`, `--npkfile=FILE`, `--makefile=FILE` (in GNU Make another name for `--file`), `--explain`, `--explain-file=PATH`, `--graph=dot`, `--graph=json`, `--trace-file=PATH`, `--rehash`, `--fresh-proofs`, `--strict-tools` |

Each GNU option in the table is in the comparison (doc 04 §2). An unknown option is exit 2. There's no `--posix`: GNU Make 4.4.1 doesn't have it, and `.POSIX` in the Makefile is what it reads. Options reach a sub-make through `MAKEFLAGS`: first the joined single letters without a dash, then the long ones, then ` -- ` and the variables. For `make -k -j3 V=1` it's `k -j3 --jobserver-auth=... -- V=1`: tried. Our own options aren't written there, since a GNU Make further down would refuse them.

## 3. Frozen 12-Port Catalog (`PORT-01`..`PORT-12`)

"Frozen" begins when the thin path runs (doc 05, `AT-25`). Until then a port may change with its first user.

| Port ID | Contract Module / Interface | Owner WP | Primary Path |
| :--- | :--- | :--- | :--- |
| `PORT-01` | `HandlesAndDagSpecV1` (`FileId`..`ProofId`, `StatStamp`, `EvalMode`, `Flavor`, `Origin`, `RebuildReason`) | `WP-01` | `src/contracts/handles.npk` |
| `PORT-02` | `DiagAndSessionV1` (`NPKMAKE-*` catalog, CLI config, single `Session`) | `WP-02` | `src/contracts/session.npk` |
| `PORT-03` | `LinuxSysExtV1` (the calls of §1) | `WP-06` | `src/sys/sys_ext.npk` |
| `PORT-04` | `VarEngineV1` (doc 01 §2.1) | `WP-09` | `src/eval/vars.npk` |
| `PORT-05` | `RuleTableV1` (rules as both parsers write them) | `WP-13` | `src/parse/makefile.npk` |
| `PORT-06` | `DepfileParserV1` (doc 01 §3) | `WP-15` | `src/parse/depfile.npk` |
| `PORT-07` | `GraphV1` (nodes, edges, order, cycles) | `WP-18` | `src/graph/topo.npk` |
| `PORT-08` | `TraceStoreV1` (doc 02 §2 to §4) | `WP-21` | `src/cache/state.npk` |
| `PORT-09` | `SolverAnswerCacheV1` (doc 02 §5.3) | `WP-23` | `src/cache/proof.npk` |
| `PORT-10` | `JobserverV1` (doc 03 §3) | `WP-26` | `src/sched/jobserver.npk` |
| `PORT-11` | `SchedulerV1` (doc 03) | `WP-28` | `src/sched/scheduler.npk` |
| `PORT-12` | `ReportsV1` (`--explain`, `--graph`, `--trace-file`) | `WP-30` | `src/report/trace_json.npk` |

One name for one thing: the digest of a tool is `toolSha256` in reports and `tool_sha256` in the source.

## 4. Known traps

| Trap | What happens elsewhere | Here |
| :--- | :--- | :--- |
| TAB or spaces | `missing separator` | An `Npkfile` has no such rule. A `Makefile` keeps GNU's, with a clearer message. |
| Stale files after a change of `CFLAGS` or of the compiler | Make looks at times only. Ninja does record the command. | `hash` mode has the command, environment and tools in the key. `gnu` mode is as Make. |
| Relinking after a change of a comment | Everything that depends on the object runs | Early cutoff, `hash` mode. With debug information a comment can move line numbers and so change the object; then the link does run, rightly. |
| Order of `$(wildcard)` | Depends on the file system in GNU Make before 4.3 | Sorted for each pattern, as in GNU Make since 4.3. |
| Half-written outputs after a stop | The next run takes them for finished | Deleted; and if that didn't happen, the trace doesn't fit them. |
| Mixed-up output of parallel jobs | Lines of several jobs in each other | `-Otarget` |
| Sub-makes multiply jobs | 8 times 8 processes | One server for the whole tree |
| Two writes within one clock step | The second isn't seen | A recent stamp isn't trusted, and `ctime` counts |
| "Why did that rebuild?" | Guesswork | `--explain` gives the first reason that held |
| `npkg verify` needs Nitpick's own tree | Programs outside it are built with all checks | Doc 02 §5, once `npkg` can write a manifest for them |

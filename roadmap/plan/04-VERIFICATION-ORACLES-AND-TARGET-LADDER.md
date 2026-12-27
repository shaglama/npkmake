# 04 — `npkmake` Verification Oracles & 5-Rung Trophy Ladder

## 1. Proofs

What's proved is a statement about the function or the model that's named, under the assumptions written beside it. "The build is sound" isn't among them.

| Statement | Of | By |
| :--- | :--- | :--- |
| A node starts only when its count of unfinished prerequisites is 0, and the count falls only when one finishes | the scheduler's step function, with a recorded graph | contracts in the code, `npkg`'s solver |
| `0 <= held <= N - 1` and `running <= held + 1` after each step; `held = 0` when nothing runs | the token functions, for each of: token read, `EAGAIN`, job started, start failed, job ended, stop | the same |
| Two different records have different bytes | the record format | a proof by hand from the length prefixes, and a reader that gives each record back |
| No access outside a buffer | the depfile and state readers | NIKOS on the emitted code, with its version and options recorded, 0 warnings and all functions reached |

A proof run that couldn't start, or proved a file with no statements in it, is a failed run. The token proof doesn't cover a process that's killed, and doc 03 §3.3 says so.

## 2. Comparison with GNU Make 4.4.1 (`gnu` mode)

`tests/diff_gnumake.py` runs both programs on copies of one directory. Each scenario is a small Makefile, a list of edits, and a statement of **what's due**, written before either program runs. Compared are the exit code, the commands in their order (`-j1`), the set of commands (`-j4`), the bytes of each file, and which files are left. "Both failed" is a pass only if the scenario says that it fails and with which kind of error.

500 scenarios from generators for: variables (flavor by origin by operator), functions with their edge cases, the rule search, included files that are rebuilt, phony and order-only, `-k -n -q -t -B -W`, exit codes, `MAKEFLAGS` through three levels, and depfiles with missing headers. The features that the corpus uses come first.

Each difference is a bug or a line in doc 00 §2.

## 3. The model for `hash` mode

GNU Make can't judge `hash` mode. A second program, in Python and written from doc 02 by somebody who doesn't write the source, works out for each scenario which recipes must run.

| Edit | Must run |
| :--- | :--- |
| none | nothing |
| a comment in `a.c`, object unchanged | `a.o` |
| a comment in `a.c`, and another file of the link changed | `a.o`, that file's object, the link |
| `-O2` to `-O0` | all objects, then what they changed |
| the compiler's file replaced by one with other bytes, or a file in its tool tree | everything it made |
| `.SHELLFLAGS`, the directory, a passed-on variable | the targets that use it |
| a variable that isn't passed on | nothing |
| an output edited by hand | that target; what follows from it only if the new bytes differ from the recorded ones |
| a file rewritten with equal length and its old `mtime` | the targets that read it |
| a header that a generated depfile names is deleted | the objects that had it |
| a generated header that's in the depfile and not declared | an error with the edge to add |
| one of two outputs deleted | the recipe, once |
| a new file that `glob` matches | the targets that use the list |
| a phony prerequisite | the target, each time |

**Order is judged by the jobs.** Each test recipe appends "start name" and "end name" to one file with `O_APPEND`. For each edge the prerequisite's end must stand before the start of what needs it. The same file gives the greatest number of jobs at once.

## 4. Faults

`tests/fault_sigint.py`:
- a recipe killed after half its output; `SIGINT`, `SIGTERM` and `SIGHUP` to `npkmake` while 1 and 8 jobs run; a job that ignores `SIGTERM`; a second signal;
- the write of the state file stopped after each of its steps (write, `fsync`, rename, `fsync` of the directory), and a disk that's full;
- a job server that's closed, that has too few tokens, that holds other bytes;
- two builds at once in one directory.

After each: no job left running, no half-made output that a next run would take, a state file that's the old or the new one, and the outer server's tokens complete, except where `npkmake` itself was killed with `SIGKILL`.

**Planted faults.** At least 25 changes to the program are kept as patches, and each must be found by the suite: a target that starts when its prerequisite starts; `mtime` without `ctime`; a recent stamp trusted; the device and inode combined; the shell, directory or environment left out of the key; an output not compared; a token kept after a failed start; a token invented when `poll` woke; `O_NONBLOCK` set on the shared pipe; the signal mask not reset; an order-only prerequisite in the key; an answer stored after a time limit; and so on.

`tests/malformed.py`: 100,000 changed `Makefile`, `Npkfile`, depfile and state files, with a time limit of 5 seconds and a memory limit of 512 MiB for each. Exit 3, a signal or a limit that's hit is a failure. Changed Makefiles run with `-n`, with `$(shell)`, `!=` and rebuilt includes turned off by a build switch for the test, so that a changed file can't start commands.

## 5. The ladder

Five rungs, numbered 1 and 3 to 6. Number 2 was *noom*, which has no public commit to pin; it's out until there is one, and the others keep their numbers.

Each rung stands by itself, with its own inputs pinned by commit or SHA-256 in `tests/corpus/pins.toml`. `tests/corpus/fetch.sh` gets them once into a directory that isn't part of the repository, since each project has its own license, and the run after that needs no network. For each project the file says which target is built, with which command, and which of the project's own tests must pass.

| Rung | Target | What Must Pass |
| :---: | :--- | :--- |
| **Rung 1** | **`npkmake` builds itself** | From an `Npkfile`, with the pinned `npkc` and LLVM. The second run starts no process. A changed comment starts the compile and, if the object is unchanged, not the link. The program that it built builds it again with the same bytes. |
| **Rung 3** | **Makefiles from the world** | First `lua`, `lz4`, `xxhash`, `qoi`; then `zlib`, `libtommath`, `chibicc` with its own stages. In `gnu` mode, with `MAKE=npkmake -j4`, the same commands as GNU Make and the projects' own tests. |
| **Rung 4** | **One jobserver** | GNU Make 4.4.1, `npkmake`, GNU Make in three levels and in each other order, `-j6`: at most 6 jobs at once by the jobs' own record, and 5 tokens at the end. |
| **Rung 5** | **Programs with proved checks left out** | `npkasm` and `npkld` outside Nitpick's tree, with a manifest that `npkg` wrote and answers from the cache. A changed source leaves out fewer checks until it's proved again, and never a wrong one. Waits for `npkg` (doc 02 §5.2). |
| **Rung 6** | **The four tools** | `npkmake` with `npkc`, `npkcee`, `npkasm` and `npkld` builds the four tools and a list of C programs. |

**Rung 6 in full.** Allowed to run during the build: those four, `npkmake`, `/bin/sh`, and LLVM's `opt` and `llc`, since `npkc` writes LLVM's text form. Not allowed: `make`, `nasm`, `gcc`, `clang`, `as`, `ld`, `ld.lld`. A list of every program started, from the jobs' record and from `PATH` with only the allowed names in it, is the evidence. The first `npkc` and `npkmake` are the pinned ones, built the ordinary way, and are named as such. The rung is a goal for after 0.1.0, because it needs the other three finished.

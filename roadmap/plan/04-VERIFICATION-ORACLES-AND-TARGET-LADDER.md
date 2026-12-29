# 04 — `npkmake` Verification Oracles & 5-Rung Trophy Ladder

## 1. Proofs

What's proved is a statement about the function or the model that's named, under the assumptions written beside it. "The build is sound" isn't among them.

| Statement | Of | By |
| :--- | :--- | :--- |
| A node starts only when its count of unfinished prerequisites is 0, and the count falls only when one finishes | the scheduler's step function, with a recorded graph | contracts in the code, `npkg`'s solver |
| `0 <= held <= N - 1` and `running <= held + 1` after each step; `held = 0` when nothing runs | the token functions, for each of: token read, `EAGAIN`, job started, start failed, job ended, stop | the same |
| Two different records have different bytes | the record format | a proof by hand from the length prefixes, and a reader that gives each record back |
| No access outside a buffer | the depfile and state readers | Z3 for the one function through which both read a byte, and a test that neither file indexes a text itself. The plan had NIKOS here, and it can't relate an index to a length that's only known at run time (doc 05 §1) |

**Two different records have different bytes.** The format is in doc 02 §4. Suppose that the records R and S have the same bytes.

1. *The bytes say where each field ends.* A field begins with its tag, one byte, and its length, four bytes. Both start at the same place in R and in S for the first field, so its tag and its length are equal, and so it ends at the same place. Then the same holds for the second, and so on to the end of the record, which its own length gives. So R and S have the same tags with the same bytes behind each. A length fits into its four bytes, because the writer leaves out a record with a field over 1 GiB.
2. *Target, digests and duration.* The bytes of these fields are the value itself: the name's bytes, 32 bytes of a digest, 8 bytes of a number below 2^64. Equal bytes are equal values.
3. *Lists.* A list begins with its count in four bytes, so R's and S's have as many members. Each member is a length, a path of that length and 32 bytes. By the argument of step 1 the first member of both ends at the same place, and then the second, and so on. So the paths and the digests are equal, one by one and in their order.
4. *The field that may be missing.* Discovered inputs are left out when there's no depfile. By step 1 the tag is in both or in neither.

So R and S are the same record. The same holds for the whole file, where the header has the count and each record its length, and for the parts of the key (doc 02 §3), whose fields and lists have their lengths and counts in eight bytes. What this doesn't say is that two different texts have different digests: that's SHA-256's part, and it's assumed.

A proof run that couldn't start, or proved a file with no statements in it, is a failed run. The token proof doesn't cover a process that's killed, and doc 03 §3.3 says so.

## 2. Comparison with GNU Make 4.4.1 (`gnu` mode)

`tests/makeruns.py` and `tests/makejobs.py` run both programs on copies of one directory. Each scenario is a small Makefile, a list of edits, and a statement of **what's due**, written before either program runs. Compared are the exit code, the commands in their order (`-j1`), the set of commands (`-j4`), the bytes of each file, and which files are left. "Both failed" is a pass only if the scenario says that it fails and with which kind of error.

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

In `tests/makejobs.py`, `tests/npkjobs.py`, `tests/jobs.py` and `tests/hashes.py`:
- a recipe killed after half its output; `SIGINT`, `SIGTERM` and `SIGHUP` to `npkmake` while 1 and 8 jobs run; a job that ignores `SIGTERM`; a second signal;
- the write of the state file stopped after each of its steps (write, `fsync`, rename, `fsync` of the directory), and a disk that's full, which is a call that `ptrace` lets fail;
- a job server that's closed, that has too few tokens, that holds other bytes;
- two builds at once in one directory.

After each: no job left running, no half-made output that a next run would take, a state file that's the old or the new one, and the outer server's tokens complete, except where `npkmake` itself was killed with `SIGKILL`.

**Planted faults.** At least 25 changes to the program are kept in `tests/planted.py`, each as a piece of the source and what's put in its place, and each must be found by the suite: a target that starts when its prerequisite starts; `mtime` without `ctime`; a recent stamp trusted; the device and inode combined; the shell, directory or environment left out of the key; an output not compared; a token kept after a failed start; a token invented when `poll` woke; `O_NONBLOCK` set on the shared pipe; the signal mask not reset; an order-only prerequisite in the key; an answer stored after a time limit; and so on.

`tests/malformed.py`: 100,000 changed `Makefile`, `Npkfile`, depfile and state files, with a time limit of 5 seconds and a memory limit of 512 MiB for each. Exit 3, a signal or a limit that's hit is a failure. Changed Makefiles run with `-n`, with a `SHELL` that isn't there and with a `PATH` in which there's nothing, so that a changed file can't start commands. So the program that's tested is the one that people use, and no switch in it is only for the test. A file that asks for more than 32 MiB of messages gets a minute: two thousand times two thousand circles are as many lines, and GNU Make writes them too.

## 5. The ladder

Five rungs, numbered 1 and 3 to 6. Number 2 was *noom*, which has no public commit to pin; it's out until there is one, and the others keep their numbers.

Each rung stands by itself. `tests/corpus/fetch.sh` fetches the [seven projects and their test inputs](../../tests/corpus/pins.toml). Use `tests/corpus/fetch.sh --toolchain` for the [Rung 6 sources](../../tests/corpus/toolchain.toml). Both commands populate the ignored `tests/corpus/cache/` directory. [Tool versions and the Nitpick commit](../../tests/tools.toml) are pinned separately. Once the inputs and build tools are ready, the tests run offline.

| Rung | Target | What Must Pass |
| :---: | :--- | :--- |
| **Rung 1** | **`npkmake` builds itself** | From an `Npkfile`, with the pinned `npkc` and LLVM. The second run starts no process. A changed comment starts the compile and, if the object is unchanged, not the link. The program that it built builds it again with the same bytes. |
| **Rung 3** | **Makefiles from the world** | First `lua`, `lz4`, `xxhash`, `qoi`; then `zlib`, `libtommath`, `chibicc` with its own stages. In `gnu` mode, with `MAKE=npkmake -j4`, the same commands as GNU Make and the projects' own tests. |
| **Rung 4** | **One jobserver** | GNU Make 4.4.1, `npkmake`, GNU Make in three levels and in each other order, `-j6`: at most 6 jobs at once by the jobs' own record, and 5 tokens at the end. |
| **Rung 5** | **Programs with proved checks left out** | `npkasm` and `npkld` outside Nitpick's tree, with a manifest that `npkg` wrote and answers from the cache. A changed source leaves out fewer checks until it's proved again, and never a wrong one. Waits for `npkg` (doc 02 §5.2). |
| **Rung 6** | **The four tools** | `npkmake` with `npkc`, `npkcee`, `npkasm` and `npkld` builds the four tools and a list of C programs. |

**Rung 6 in full.** Run [the four-tool check](../../README.md#build-the-four-nitpick-tools) separately. The test extracts `src/` at each pinned commit. It uses the repository's pinned Nitpick compiler and runtime sources, the npkmake under test, and a seed npkld prepared by the ordinary builder with `ld.lld`. It prints the bootstrap executable digests.

The [Npkfile](../../tests/trophies/toolchain/Npkfile) requests only `sum` and `embed`. Its generated tool dependencies bring in all four tools. The seed linker links npkld. The new linker links npkc, npkasm, the npkcee driver and core, and both programs. The new compiler builds npkasm and both parts of npkcee. The new assembler produces the binary blob and the ELF64 entry point that reads it.

During the build, only LLVM's `opt` and `llc` are on `PATH`. The test requires `--strict-tools` and checks both the recipe trace and the process tree with `strace`, including the driver's children. It permits the named tools, seeds, LLVM pair and npkmake itself, including launcher re-execution via `/proc/self/exe`. Any other program, including `make`, `nasm`, `gcc`, `clang`, `as`, `ld` or `ld.lld`, fails the check.

Each build must run exactly the expected recipes and both applications must return the expected values. Changing the blob rebuilds both programs. Editing only a comment in a `%include` stops at assembly. A header or embedded file edit rebuilds just its C object and executable. An idle build launches no tool.

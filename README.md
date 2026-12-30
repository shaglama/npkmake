# npkmake

npkmake is a build tool for Linux x86-64 written in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick). It reads two kinds of build file.

- An **`Npkfile`** tracks the content of inputs, outputs, commands, environments and tools. When a step produces the same bytes as before, downstream steps can stay idle.
- A **Makefile** uses GNU Make 4.4.1 timestamp rules by default. Use `--hash` for content tracking. Recursive builds can share a job server with GNU Make.

npkmake builds itself and the [four Nitpick tools](#build-the-four-nitpick-tools). The test suite compares its builds of Lua, zlib, LZ4, xxHash, LibTomMath, chibicc and QOI with GNU Make’s builds. The [roadmap](roadmap/plan/README.md) tracks the remaining integration work. Assembler depfiles need support in npkasm, and proof manifests for external programs need support in npkg.

## Build it and test it

To build npkmake, install Git, Python 3.11 or later and [LLVM 20.1.8](https://github.com/llvm/llvm-project/releases/tag/llvmorg-20.1.8). Set `LLVM_BIN` to the directory containing `llc`, `opt` and `ld.lld`. The build scripts look only there.

The standard suite checks the [pinned versions](tests/tools.toml) of [NIKOS 2.5.2](https://github.com/alternative-intelligence-cp/nikos), [Z3 4.16.0](https://github.com/Z3Prover/z3), [GNU Make 4.4.1](https://ftp.gnu.org/gnu/make/) and Python’s `jsonschema` 4.26.0. The seven projects also need `gcc`, `g++`, Bash, libpng with its headers and the readline library.

```sh
git clone https://github.com/shaglama/npkmake
cd npkmake
export LLVM_BIN=/path/to/llvm-20.1.8/bin
export NIKOS_BIN=/path/to/nikos-2.5.2/bin
export GNU_MAKE=/path/to/make-4.4.1/bin/make
export Z3=/path/to/z3-4.16.0/bin/z3
python3 -m venv /path/to/venv && /path/to/venv/bin/pip install jsonschema==4.26.0
export JSONSCHEMA=/path/to/venv/bin/python

tests/corpus/fetch.sh                             # gets the seven projects that the tests read and build
scripts/toolchain.sh                              # gets the pinned Nitpick and builds its compiler
scripts/build.sh src/npkmake.npk build/npkmake    # npkmake, a static program of about 1 MB
tests/run.py                                      # standard suite at -O0 and -O2, plus project builds
tests/planted.py                                  # separate mutation suite, 344 planted faults
```

`tests/run.py` builds the seven projects and runs their own tests in a temporary directory, so commands from those projects run on your machine.

Run `build/npkmake -j4` in this directory to build npkmake from its own [`Npkfile`](Npkfile). The result is byte-identical to the executable from `scripts/build.sh`.

`tests/run.py --no-nikos` leaves the analyzer out. It then ends with exit code 2 and says which gate is open, because a gate that didn't run hasn't passed.

### Build the four Nitpick tools

The [Rung 6 test](tests/trophies/toolchain.py) builds `npkc`, `npkld`, `npkasm` and both parts of `npkcee` from source. It then runs two freestanding C programs that use an assembly entry point. In addition to the build requirements above, install `tar` and `strace` and allow tracing of child processes.

```sh
tests/corpus/fetch.sh --toolchain
python3 tests/trophies/toolchain.py build/npkmake
```

If you have sibling clones containing the [pinned commits](tests/corpus/toolchain.toml), skip the fetch and run `python3 tests/trophies/toolchain.py build/npkmake ..`. The test extracts those commits into a temporary directory. Your working trees and their build outputs stay untouched.

The test starts with the ordinary builds of npkmake and npkc. It uses `scripts/build.sh` and `ld.lld` to prepare a seed npkld. During the [Npkfile build](tests/trophies/toolchain/Npkfile), only LLVM's `opt` and `llc` are on `PATH`. The recipes use explicit paths to the seeds and newly built tools. The test runs with `-j4 --strict-tools`, checks every program launch against an allowlist and prints the counts. It also checks two idle builds, a changed binary input, a comment-only assembly edit, a C header change and a C23 `#embed` change.

### Other live integration checks

The standard suite reads [checked-in depfiles](tests/depfiles/) from GCC, Clang and npkcee. These optional checks use already built sibling tools.

```sh
# C23 rebuilds, pins and reproducible output in two directories with GNU as and ld
python3 tests/trophies/npkcee.py build/npkmake ../npkcee/build/npkcee

# Two generations of npkmake linked by npkld, then the C23 check with npkld
python3 tests/trophies/npkld.py build/npkmake ../npkld/build/npkld ../npkcee/build/npkcee

# All seven projects with npkcee as CC under both make programs
python3 tests/trophies/projects.py --cc ../npkcee/build/npkcee build/npkmake
```

## An `Npkfile`

```hcl
# A name is given a value once, and used in strings or by itself.
let OUT := "out"

rule "${OUT}/upper.txt" : ["mid/plain.txt"] {
    run ["./upper", "mid/plain.txt", "${OUT}/upper.txt"]
}

rule "mid/plain.txt" : ["in.txt"] {
    tools = ["strip.sed"]
    run ["sed", "-f", "strip.sed", "in.txt", "-n", "-e", "w mid/plain.txt"]
}

default ["${OUT}/upper.txt"]
```

- `rule` names what's made, what it's made from, and the steps. `run` starts a program with exactly these arguments and no shell. Several outputs go in brackets.
- `tools` names files and directories that the recipe reads and that aren't inputs. A directory there counts with everything below it, and as an input it counts by its list of names. The program that `run` starts is counted without being named.
- `shell "..."` gives a text to `/bin/sh -e -c` instead. npkmake can't see what a shell starts, so it counts the shell and the first word, and `--explain` says `tools: partly known`.
- `order_only = [...]` names what has to be there first and doesn't make the rule run, `env = ["CC"]` passes variables on, `cwd` is where the steps run, and `outside = true` allows an output outside the directory.
- `@phony` behind the inputs marks a target that isn't a file, and `@precious` keeps what a failed recipe wrote.
- A value is a string, a list, or `true` or `false`. `+` joins two strings or two lists, a list in a list gives its members to it, `glob("src/**/*.c")` finds files, and `env("HOME")` reads a variable.
- `default` names the goals when the command line has none. Without it the first rule is the goal.
- In a string, `${NAME}` is the value of a `let`, and `\$` is a plain dollar sign.
- A recipe inherits `PATH`, `HOME`, `TMPDIR`, `LANG`, `LC_ALL` and variables named by `env`. Parallel builds also pass job server settings through `MAKEFLAGS`.
- `depfile = "out/a.d"` names a file that the recipe writes and that lists what it read, as `gcc -MD` does. What it names counts from then on like an input. If a rule makes one of those files, name that file in `order_only` too, so that it's there first; npkmake stops with the line to add when it's missing.

A Nitpick program is one block, which becomes three rules, for the compile, the object and the link:

```hcl
let LLVM := env("LLVM_BIN") + "/"

npk_binary "build/hello" {
    entry     = "src/hello.npk"
    compiler  = ".nitpick/build/npkc"
    optimizer = LLVM + "opt"
    llc       = LLVM + "llc"
    linker    = LLVM + "ld.lld"
    opt       = "-O2"
    tools     = [".nitpick/lib"]
}
```

Its inputs are every `.npk` file below the entry's directory and below the directories in `tools`, because the compiler can't say yet which ones it read. The whole grammar is in [the plan](roadmap/plan/01-NPKFILE-MAKEFILE-FRONTEND-AND-VARIABLE-ENGINE-SPEC.md).

### Assembly with npkasm

Set `NPKASM` and `NPKLD` to the absolute paths of the two executables. For a freestanding example, put `%define SYS_EXIT 60` in `exit.inc`, `db 2` in `bias.asm`, and the following in `start.asm`.

```asm
%include "exit.inc"
section .text
global _start:function
_start:
    movzx edi, byte [rel bias]
    mov eax, SYS_EXIT
    syscall
section .rodata
bias: incbin "bias.bin"
```

Save these three rules in `Npkfile`. Run `npkmake -j4 --explain` and then `./app`. The program exits with the value from `bias.asm` (2).

```hcl
rule "app" : ["start.o"] {
    run [env("NPKLD"), "-static", "-o", "app", "start.o"]
}
rule "start.o" : ["start.asm"] {
    order_only = ["bias.bin"]
    depfile = "start.d"
    run [env("NPKASM"), "-f", "elf64", "-g", "-MD", "-MF", "start.d", "-MQ", "start.o",
         "start.asm", "-o", "start.o"]
}
rule "bias.bin" : ["bias.asm"] {
    run [env("NPKASM"), "-f", "bin", "bias.asm", "-o", "bias.bin"]
}
```

With [npkasm](https://github.com/shaglama/npkasm) at `3874a6a`, the depfile names every `%include` and `incbin` file, nested includes too. `bias.bin` is made by a rule, so it also stands in `order_only` and is there first. A comment change in `exit.inc` runs the assembler. If `start.o` stays byte-identical, the link is skipped. An npkasm from before `-MD` needs all these files as normal inputs. The [four-tool example](tests/trophies/toolchain/Npkfile) links a similar entry point with C.

### Tools built in the same project

A `run` program named by path, such as `bin/npkasm`, or a path in `tools` can be another rule's output. Requesting the final goal builds that tool first, regardless of declaration order. The graph shows this ordering as an `OrderOnly` edge unless you already listed the tool as a normal input. The tool's content still counts toward the recipe key. A changed tool can trigger `ToolChanged`.

A rule that reads a directory, as an input or in `tools`, also waits for the files that other rules make below it. Files made from the rule’s own outputs are the exception, because they can’t come first. For `npk_binary` a generated `.npk` file beside the entry or in `tools` counts as a source even before it exists.

Use a path with a slash for generated programs. For a bare command found through `PATH` or a program launched by a shell or driver, declare its path in `tools`. A relative `run` path starts at the rule's `cwd`. A `tools` path starts at the directory containing the `Npkfile`.

### C with npkcee

With npkcee at `4da0a2f`, the depfile includes both headers and files read by C23's `#embed`. Changing either makes npkmake rebuild the program. Use `-MQ` to put the output name in the depfile, including any spaces or dollar signs.

```hcl
let CC := env("NPKCEE")
rule "app" : ["main.c"] {
    depfile = "app.d"
    tools = [CC + "_core", "/usr/bin/opt-20", "/usr/bin/llc-20",
             "/usr/bin/llvm-mc-20", "/usr/bin/ld.lld-20"]
    run [CC, "-std=c23", "-MD", "-MP", "-MF", "app.d", "-MQ", "app",
         "main.c", "-o", "app"]
}
```

Set `NPKCEE` to the absolute path of the compiler. Check the five example paths with `"$NPKCEE" -print-programs` using the same options and environment as the recipe. If you set `NPKCEE_HOME` or `NPKCEE_LLVM`, pass them through the rule's `env` too. Update `tools` when you change the selection, for example with `--as-path` or `--ld-path` (including `--ld-path=/path/to/npkld`). The driver counts automatically. For `--strict-tools`, record the driver and the declared helpers in `npkmake.tools` using `sha256sum`. The [npkcee](tests/trophies/npkcee.py) and [npkld](tests/trophies/npkld.py) integration tests show how to get and pin the paths from the compiler and linker.

## A Makefile

Without `-f`, npkmake looks for `Npkfile`, `GNUmakefile`, `makefile` and `Makefile`, in this order. `-f -` reads a Makefile from standard input. By default (`gnu` mode) a Makefile is built by GNU Make's rules: a target runs when it's missing or phony, or when something that it needs is newer, and nothing is recorded.

With **`--hash`**, a Makefile runs in content-addressed `hash` mode instead: targets are decided by SHA-256 content digests of inputs, outputs, expanded recipes, exported environments (excluding jobserver/flag plumbing in `MAKEFLAGS`), and resolved tools, with early cutoff, `.npkmake/state` / `.npkmake/stamps`, `--rehash`, `--strict-tools`, `-Otarget` by default in parallel, upfront cycle rejection (exit 2), automatic deletion of half-made outputs on failure unless `.PRECIOUS`, and `hash`-mode exit codes (0 up to date, 1 build/missing/tool-pin/`-q` due, 2 syntax/cycle/option/tool-list). `-t` cannot be combined with `--hash`.

Times decide nothing there, so a few things differ from GNU Make's:

- `$?` names every prerequisite, whichever of them changed.
- `$@` in a group (`a b &: c`) is always the group's first name in the order of the bytes, whichever of them was asked for.
- A file between that's gone isn't made again for nothing: its digest from the last build stands for it, until its own inputs change.
- A target that's a directory counts by being there. As a prerequisite it counts by the names in it, so `| out` is the way to ask for one.
- A recipe has to make its target. A Makefile that leaves a target out on purpose, to run it every time, has to declare it `.PHONY`.
- A new terminal is no reason to build again. These variables don't count when they come from outside: `_`, `SHLVL`, `OLDPWD`, `TERM`, `COLORTERM`, `TERM_PROGRAM`, `TERM_PROGRAM_VERSION`, `TERM_SESSION_ID`, `WINDOWID`, `COLUMNS`, `LINES`, `SSH_CLIENT`, `SSH_CONNECTION`, `SSH_TTY`, `SSH_AUTH_SOCK`, `TMUX`, `TMUX_PANE`, `STY`, `GPG_TTY` and `XDG_SESSION_ID`. A recipe that reads one of them doesn't run again when only that changes. One that the Makefile or the command line sets does count.

These options work: `-B -C -e -f -i -I -j -k -l -n -o -O -p -q -r -R -s -S -t -w -W --eval --no-print-directory --no-silent --warn-undefined-variables`, `NAME=VALUE`, and the same ones in `MAKEFLAGS`, from outside or in the Makefile. Other GNU Make options outside this subset are refused by name. `--hash`, `--rehash`, `--strict-tools` (with `--hash`), `--explain`, `--explain-file`, `--graph` and `--trace-file` are ours and work here too. Exit codes in `gnu` mode are GNU Make's: 0, 2 for any error, and 1 only with `-q`.

With `-j`, npkmake opens a job server of the kind that GNU Make has since 4.4, or takes part in the one that a make above it opened, also in the older kind. So a tree of makes never has more jobs than the first one was given, whichever program each of them is.

What's different from GNU Make on purpose:

- Archive members and `load` are refused by name.
- The built-in rules are those for C, C++, assembler, Fortran, Objective-C, Pascal, Ratfor, shell, yacc and lex. The ones for TeX, lint, RCS and SCCS are missing.
- `.FEATURES` names only what's there. `.EXTRA_PREREQS` has no effect.
- A recipe reads nothing: its standard input is `/dev/null`.
- One process runs at most 15 jobs at once. With a larger `-j` it says so, and makes below it can use the rest.
- `sudo` and other programs that change the user don't work in a recipe. `sudo npkmake install` does.

## The command line for an `Npkfile`

```
npkmake [-B] [-C DIR] [-f NPKFILE] [-j[N]] [-l[N]] [-O[KIND]] [-k] [-n] [-q] [-s] [--explain] [--rehash] [--strict-tools] [target ...]
```

| Option | |
| :--- | :--- |
| `-B`, `--always-make` | Runs every recipe that the targets need. |
| `-C DIR` | Goes to this directory first. |
| `-f FILE`, `--npkfile=FILE` | Reads this file. With `-f` its name ends in `Npkfile` or `.npkfile`. Names in it start from the directory where it lies. |
| `-j[N]`, `--jobs[=N]` | Runs up to N recipes at once, and at most 16. Without a number it's 16, without the option one. What has the longest way before it, by the times of the last build, starts first. |
| `-l[N]`, `--load-average[=N]` | Starts no other recipe while the machine's load is N or more. One always runs. |
| `-O[KIND]`, `--output-sync[=KIND]` | With several jobs, what a recipe wrote is printed in one piece when it ends: `target`, which is also what holds without the option. `line` prints it after each step, `none` as it comes, and `recurse` is the same as `target` here. |
| `-k`, `--keep-going` | After an error goes on with what doesn't need the target that failed. |
| `-n`, `--just-print` | Prints the recipes that would run, and runs none. One whose inputs would be made first gets the line `# if what it needs changes`, since what they'll hold isn't known. |
| `-q`, `--question` | Runs and prints nothing; exit code 1 says that something would run. |
| `-s`, `--silent` | Doesn't print the recipes. |
| `--explain` | Says for each target why it runs, or that it's up to date. |
| `--explain-file=FILE` | Writes the same as JSON, with what each target needs. |
| `--trace-file=FILE` | Writes when each recipe ran and what it used, for a viewer such as Perfetto or `chrome://tracing`. |
| `--graph=dot`, `--graph=json` | Prints what needs what, and runs no recipe. |
| `--rehash` | Reads each file at least once, also one that looks unchanged by its times. |
| `--strict-tools` | Stops at a tool that `npkmake.tools` doesn't have with its present SHA-256. |
| `-h`, `-v` | Help and version. |

`npkmake.tools` lies beside the `Npkfile` and has the lines that `sha256sum` writes, so `sha256sum /usr/bin/gcc > npkmake.tools` begins one. A generated tool needs no pin once its file-producing rule has passed in this build. A phony target or an unrelated rule with the same name grants no exemption. With a `shell` step only the shell and the first word are checked.

The reports hold to [a JSON Schema](roadmap/plan/npkmake-contracts.schema.json). From `MAKEFLAGS` an `Npkfile` takes the job server and `-j -k -l -n -O -q -s`. A recipe gets `MAKEFLAGS` with the job server when there's more than one job, so a make or a compiler that it starts takes part.

GNU Make's other options are refused with a message for an `Npkfile`, because one that did nothing in silence would mislead.

| Exit code | |
| :---: | :--- |
| 0 | Everything is up to date |
| 1 | A recipe failed, or a file or program is missing |
| 2 | Wrong syntax, a cycle, or a wrong option |
| 3 | A defect in npkmake. Please report it. |

## What it promises

After a build that exits 0, each target has the content that its recipe gives for the present inputs, **if** each recipe reads only what the rule or its depfile names, writes only its outputs, and depends on nothing else that changes, such as the time or the network. npkmake doesn't watch what a recipe reads, so it can't see when that fails.

What was built is recorded in `.npkmake/state`. The file is replaced in one step and flushed to the disk, and one that's damaged is set aside with a warning, after which everything is built again. Two builds at once in one directory keep each other's records.

A file whose size, times, inode and mode are what they were when it was last read isn't read again. These stamps are kept in `.npkmake/stamps`. One is kept only when the file's times were more than 2 seconds old, because a later write could otherwise leave the same ones, so the first build after a change still reads what it made. A clock that was set back, a network file system with weak times, or a program that goes on writing to a file it has mapped can fool a stamp. `--rehash` is for these cases, and for a release build.

If a file that only the depfile names is written while the recipe runs, npkmake can't tell which content the recipe read. It says so, and the target runs again next time.

Ctrl-C, `SIGTERM` or `SIGHUP` ends the jobs too. One that doesn't go within 2 seconds is killed, or at once when the signal comes again. Files that a stopped recipe changed are deleted, what had ended is recorded, and a job server gets its tokens back. A process that has left its job's group isn't caught, and neither can npkmake clean up when it's killed with `SIGKILL` itself: then the next build notices the half-written file.

## Known limits

- npkmake can keep a solver's answers to Nitpick's proof questions and give them again, and nothing uses that yet: Nitpick's own tool has to ask for them, and can't so far. A Nitpick program is built with all its run-time checks.
- An output is a file. A directory is refused.
- One process has at most 16 jobs at once, because Nitpick's runtime has room for no more children.
- A step that runs for 20 days is stopped.

## How it's checked

| Gate | |
| :--- | :--- |
| `AT-01` | The builder gives the same program from two directories, and the seed prints its exact line at `-O0` and `-O2`. |
| `AT-02` | NIKOS reaches every function of the seed but `main` and warns of nothing. It covers the decisions in `src/contracts/dag_spec.npk` and not the rest of the program. |
| `AT-03` | 708 command lines and `MAKEFLAGS` values, read and written as GNU Make 4.4.1 does. |
| `AT-04` | Each system call with a success and an error, NIST's vectors for SHA-256, a file over 4 GiB, a file that changes while it's read, and directories as tools. |
| `AT-05` | 689 cases covering every operator with every flavor and origin, `export`/`unexport`/`private`, `define`, line numbers and errors, compared with GNU Make 4.4.1. |
| `AT-06` | The 37 functions (3,821 cases), each by itself and 3,000 random mixtures, compared with GNU Make 4.4.1, and `wildcard` on two file systems. The few cases where GNU Make itself crashes are counted and left out. |
| `AT-07` | 111 `Npkfile`s: each form of the grammar with the rules that it means, also with other white space, and each error with its line. Rules that use all of it are built, and `npk_binary` builds the seed with the real compiler. |
| `AT-08` | Makefiles that a rule makes, compared with GNU Make 4.4.1: missing ones, old ones, ones that fail and ones that never settle; and the function `file`. |
| `AT-09` | 328 Makefiles and the 18 of the seven projects, each read by GNU Make 4.4.1 and by npkmake: the variables, rules, recipes, search paths and messages must be equal. 14 more that are meant to differ, and 5,000 random ones that npkmake must come through by itself. |
| `AT-10` | 27 depfiles from GCC 13.3, Clang 18.1.3, npkcee `4da0a2f` and npkasm `3874a6a`, covering 30 awkward names, C23 `#embed` and `incbin`. The `Npkfile` reader checks the names or expected errors. The Makefile reader is compared with GNU Make. There are also 36 handwritten cases and three file errors. |
| `AT-11` | 572 builds from Makefiles, each by GNU Make 4.4.1 and by npkmake in a directory of its own: the exit code, both outputs and every file that's left must be equal. Plus 85 checks of `-f -`, `-p` and `--hash` mode, the seven projects' Makefiles in 180 runs, 2,000 random builds of which at most 6 in 100 may differ, circles of 1, 2 and 50 in both kinds of file, and 100,000 targets in a line, where GNU Make's stack ends. |
| `AT-12` | Stamps: what's kept, that it's used, and that a change of any field, a file from the future and a rewrite within the same clock step aren't taken for unchanged; damaged files of both kinds; the commit killed before and after each of its system calls, and each of them failing for want of room on the disk; wrong and misleading depfiles. |
| `AT-13` | A second program, the model, says for each build which recipes run, for which reason, and what every file holds: 20 rows by hand, once with one job and once with 8, and 120 random projects through 9 builds each with random edits between them, half of them also with several jobs. Then 300 random Makefiles with `--hash` through 5 rounds of edits each: every file has to be as a build from nothing makes it, and the next build has nothing to do. |
| `AT-15` | The job server, made and taken over, as a FIFO and as a pipe, with odd tokens and lost ones, and `-l`. 87 builds from Makefiles with several jobs, compared with GNU Make 4.4.1, and 600 random ones that must end as with one job. How many jobs run at once is counted by the jobs. |
| `AT-16` | What 8 jobs write at once comes out whole and in one piece, 100 MiB from one of them, 300 MB from one job without npkmake's memory growing past 64 MiB, and two sub-makes that share a lock with GNU Make. |
| `AT-17` | GNU Make and npkmake over three levels in each order, with both kinds of build file: never a job too many, and every token back at the end. |
| `AT-18` | Interrupts, a second signal, sub-makes and a background child that ignores Ctrl-C after its shell exits. The checks look for surviving processes, half-written outputs and missing tokens. |
| `AT-19` | The reports of 120 builds (337 JSON reports, including `Npkfile`, `Makefile` in `Gnu` mode, and `Makefile` in `Hash` mode) hold to the schema, by a validator that others wrote, and say what the jobs' own record says. |
| `AT-20` | Z3 proves the job server's counts, that a target starts only when nothing that it needs is open, and that the two readers of files read no byte beside them. Each statement is changed, and the code is, and none of the changed ones goes through. |
| `AT-21` | npkmake builds itself, the result builds itself again, and all three have the same bytes. |
| `AT-22` | The builds of `AT-11` and `AT-15`, the model's rows with 8 jobs, and `tests/planted.py`. |
| `AT-23` | 100,000 damaged Makefiles, `Npkfile`s, depfiles and state files: each run ends by itself in 5 seconds and 512 MiB, and never with exit code 3. |
| `AT-24` | The seven projects, built with `-j4` by GNU Make and by npkmake: the same output, the same files, the same commands with `-n`, nothing to do the second time, and their own tests pass; QOI has none. |
| `AT-25` | The thin path's five runs. Around them: each reason to run, each message, the state file read by a second program written from the specification, damaged state files, 1,500 damaged `Npkfile`s, six builds at once, generated tools, and a kill in the middle of a recipe. What ran is taken from the jobs' own record. |
| `AT-26` | The cache of solver answers, with a solver of the test's own that gives too few answers, other words, crashes, hangs, or changes its file; damaged entries; other options. Then Z3 on 50 files that Nitpick's compiler wrote about npkmake: the same answers as without the cache, and none asked twice. |
| `AT-27` | What a job finds when it starts: signals, group, descriptors, directory, environment; 16 jobs at once and the 17th; a job that leaves something in the background. |

In `AT-09` and `AT-11` the seven projects' Makefiles are read and run with a shell that does nothing. `AT-24` runs their real commands. They're pinned in [`tests/corpus/pins.toml`](tests/corpus/pins.toml), with a [count of what they use](tests/corpus/FEATURES.md).

The proofs cover only the named functions. Testing has been on Linux x86-64. The author also wrote the model for `AT-13`, and the code still needs independent review. Leaving out proved checks (`AT-14`) waits for Nitpick's package tool.

## License

[Apache License 2.0](LICENSE)

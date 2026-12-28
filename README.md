# npkmake

A build tool written in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick). It rebuilds a target because its content, its command, its environment or its tools changed, and not because of a file's time. If a step gives the same bytes as before, what follows from it doesn't run.

**Status: four stages of six.** It builds from an `Npkfile` or from a Makefile, one job at a time, on Linux x86-64. A Makefile runs as with GNU Make 4.4.1: by times, with pattern rules, files made on the way, sub-makes and the usual options. **Parallel jobs aren't there yet**, so `-j` is refused; they and the rest are planned. The plan is in [`roadmap/plan/`](roadmap/plan/README.md).

## Build it and test it

You need git, Python 3.11 or later, and LLVM **20.1.8** (`llc`, `opt`, `ld.lld`), for example from [LLVM's release page](https://github.com/llvm/llvm-project/releases/tag/llvmorg-20.1.8). For the whole test run you also need [NIKOS](https://github.com/alternative-intelligence-cp/nikos) 2.5.2 and [Z3](https://github.com/Z3Prover/z3) **4.16.0**, and [GNU Make](https://ftp.gnu.org/gnu/make/) **4.4.1**, which npkmake is compared with; another version gives other answers and is refused. LLVM is looked for in the directory that `LLVM_BIN` names, and nowhere else.

```sh
git clone https://github.com/shaglama/npkmake
cd npkmake
export LLVM_BIN=/path/to/llvm-20.1.8/bin
export NIKOS_BIN=/path/to/nikos-2.5.2/bin
export GNU_MAKE=/path/to/make-4.4.1/bin/make
export Z3=/path/to/z3-4.16.0/bin/z3

tests/corpus/fetch.sh                             # gets the seven projects whose Makefiles the tests read
scripts/toolchain.sh                              # gets the pinned Nitpick and builds its compiler
scripts/build.sh src/npkmake.npk build/npkmake    # npkmake, a static program of about 700 KB
tests/run.py                                      # every check up to this stage, a few minutes
tests/planted.py                                  # plants 237 faults, and the tests must find each
```

`tests/run.py --no-nikos` leaves the analyzer out. It then ends with exit code 2 and says which gate is open, because a gate that didn't run hasn't passed.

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
- A recipe gets `PATH`, `HOME`, `TMPDIR`, `LANG`, `LC_ALL` and what the rule's `env` names, and no other variable.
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

## A Makefile

Without `-f`, npkmake looks for `Npkfile`, `GNUmakefile`, `makefile` and `Makefile`, in this order. A Makefile is built by GNU Make's rules: a target runs when it's missing or phony, or when something that it needs is newer. Nothing is recorded, and nothing of what's below under "What it promises" holds for it.

These options work: `-B -C -e -f -i -I -k -n -o -q -r -R -s -S -t -w -W --eval --no-print-directory --no-silent --warn-undefined-variables`, `NAME=VALUE`, and the same ones in `MAKEFLAGS`, from outside or in the Makefile. `-j`, `-l`, `-O` and `-p` are refused on the command line. A `-j` in `MAKEFLAGS` is let through, because one job at a time is within what it allows. Exit codes are GNU Make's: 0, 2 for any error, and 1 only with `-q`.

What's different from GNU Make on purpose:

- Archive members and `load` are refused by name.
- The built-in rules are those for C, C++, assembler, Fortran, Objective-C, Pascal, Ratfor, shell, yacc and lex. The ones for TeX, lint, RCS and SCCS are missing.
- `.FEATURES` names only what's there. `.EXTRA_PREREQS` has no effect.
- A recipe reads nothing: its standard input is `/dev/null`.

## The command line for an `Npkfile`

```
npkmake [-B] [-C DIR] [-f NPKFILE] [--explain] [--rehash] [--strict-tools] [target ...]
```

| Option | |
| :--- | :--- |
| `-B`, `--always-make` | Runs every recipe that the targets need. |
| `-C DIR` | Goes to this directory first. |
| `-f FILE`, `--npkfile=FILE` | Reads this file. With `-f` its name ends in `Npkfile` or `.npkfile`. Names in it start from the directory where it lies. |
| `--explain` | Says for each target why it runs, or that it's up to date. |
| `--rehash` | Reads each file at least once, also one that looks unchanged by its times. |
| `--strict-tools` | Stops at a tool that `npkmake.tools` doesn't have with its present SHA-256. |
| `-h`, `-v` | Help and version. |

`npkmake.tools` lies beside the `Npkfile` and has the lines that `sha256sum` writes, so `sha256sum /usr/bin/gcc > npkmake.tools` begins one. Tools that the build itself makes needn't be in it. With a `shell` step only the shell and the first word are checked.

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

## Known limits of this stage

- npkmake can keep a solver's answers to Nitpick's proof questions and give them again, and nothing uses that yet: Nitpick's own tool has to ask for them, and can't so far. A Nitpick program is built with all its run-time checks.
- One job at a time. For an `Npkfile` the output of a job is printed when it ends.
- Ctrl-C ends npkmake and its job at once. What had finished in that run is built again next time, and a file that was half written is noticed and made again.
- An output is a file. A directory is refused.
- `MAKEFLAGS` in the environment is read for a Makefile and not for an `Npkfile`.
- When parallel jobs come, there will be at most 16 at once: Nitpick's runtime has room for no more children.
- A step that runs for 20 days is stopped.

## How it's checked

| Gate | |
| :--- | :--- |
| `AT-01` | The builder gives the same program from two directories, and the seed prints its exact line at `-O0` and `-O2`. |
| `AT-02` | NIKOS reaches every function of the seed but `main` and warns of nothing. It covers the decisions in `src/contracts/dag_spec.npk` and not the rest of the program. |
| `AT-03` | 708 command lines and `MAKEFLAGS` values, read and written as GNU Make 4.4.1 does. |
| `AT-04` | Each system call with a success and an error, NIST's vectors for SHA-256, a file over 4 GiB, a file that changes while it's read, and directories as tools. |
| `AT-05` | Every operator with every flavor and origin, `export`, `define`, line numbers and errors, compared with GNU Make 4.4.1. |
| `AT-06` | The 37 functions, each by itself and 3,000 random mixtures, compared with GNU Make 4.4.1, and `wildcard` on two file systems. The few cases where GNU Make itself crashes are counted and left out. |
| `AT-07` | 107 `Npkfile`s: each form of the grammar with the rules that it means, also with other white space, and each error with its line. Rules that use all of it are built, and `npk_binary` builds the seed with the real compiler. |
| `AT-08` | Makefiles that a rule makes, compared with GNU Make 4.4.1: missing ones, old ones, ones that fail and ones that never settle; and the function `file`. |
| `AT-09` | 326 Makefiles and the 18 of the seven projects, each read by GNU Make 4.4.1 and by npkmake: the variables, rules, recipes, search paths and messages must be equal. 14 more that are meant to differ, and 5,000 random ones that npkmake must come through by itself. |
| `AT-10` | Depfiles that GCC 13.3 and Clang 18.1.3 wrote for 30 odd names, read for an `Npkfile` and as a part of a Makefile, and 36 texts with their names or their errors. |
| `AT-11` | 498 builds from Makefiles, each by GNU Make 4.4.1 and by npkmake in a directory of its own: the exit code, both outputs and every file that's left must be equal. The seven projects' Makefiles in 180 runs, 2,000 random builds of which at most 6 in 100 may differ, circles of 1, 2 and 50 in both kinds of file, and 100,000 targets in a line, where GNU Make's stack ends. |
| `AT-12` | Stamps: what's kept, that it's used, and that a change of any field, a file from the future and a rewrite within the same clock step aren't taken for unchanged; damaged files of both kinds; the commit killed before and after each of its system calls; wrong and misleading depfiles. |
| `AT-13` | A second program, the model, says for each build which recipes run, for which reason, and what every file holds: 20 rows by hand, and 120 random projects through 9 builds each with random edits between them. |
| `AT-25` | The thin path's five runs. Around them: each reason to run, each message, the state file read by a second program written from the specification, damaged state files, 1,500 damaged `Npkfile`s, six builds at once, and a kill in the middle of a recipe. What ran is taken from the jobs' own record. |
| `AT-26` | The cache of solver answers, with a solver of the test's own that gives too few answers, other words, crashes, hangs, or changes its file; damaged entries; other options. Then Z3 on 50 files that Nitpick's compiler wrote about npkmake: the same answers as without the cache, and none asked twice. |
| `AT-27` | What a job finds when it starts: signals, group, descriptors, directory, environment; 16 jobs at once and the 17th; a job that leaves something in the background. |

The seven projects' Makefiles are read and run with a shell that does nothing, so none of their commands runs. What npkmake really builds of them is a later gate. They're pinned in [`tests/corpus/pins.toml`](tests/corpus/pins.toml), with a [count of what they use](tests/corpus/FEATURES.md).

Not done: no part of npkmake is proved with a solver yet, nothing was run on another machine than Ubuntu 24.04, and nobody but its author has reviewed the code.

## License

[Apache License 2.0](LICENSE)

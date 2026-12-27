# npkmake

A build tool written in [Nitpick](https://github.com/alternative-intelligence-cp/nitpick). It rebuilds a target because its content, its command, its environment or its tools changed, and not because of a file's time. If a step gives the same bytes as before, what follows from it doesn't run.

**Status: two stages of six.** What works today is an `Npkfile` with `run` rules, one job at a time, on Linux x86-64. For Makefiles the variables, the operators and 37 functions are written and answer as GNU Make 4.4.1 does, but the parser that would use them isn't, so **no Makefile can be run yet**. That, parallel jobs and the rest are planned. The plan is in [`roadmap/plan/`](roadmap/plan/README.md).

## Build it and test it

You need git, Python 3.11 or later, and LLVM **20.1.8** (`llc`, `opt`, `ld.lld`), for example from [LLVM's release page](https://github.com/llvm/llvm-project/releases/tag/llvmorg-20.1.8). For the whole test run you also need [NIKOS](https://github.com/alternative-intelligence-cp/nikos) 2.5.2 and [GNU Make](https://ftp.gnu.org/gnu/make/) **4.4.1**, which npkmake is compared with; another version gives other answers and is refused. LLVM is looked for in the directory that `LLVM_BIN` names, and nowhere else.

```sh
git clone https://github.com/shaglama/npkmake
cd npkmake
export LLVM_BIN=/path/to/llvm-20.1.8/bin
export NIKOS_BIN=/path/to/nikos-2.5.2/bin
export GNU_MAKE=/path/to/make-4.4.1/bin/make

scripts/toolchain.sh                              # gets the pinned Nitpick and builds its compiler
scripts/build.sh src/npkmake.npk build/npkmake    # npkmake, a static program of about 400 KB
tests/run.py                                      # every check up to this stage, about a minute
tests/planted.py                                  # plants 77 faults, and the tests must find each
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
- `default` names the goals when the command line has none. Without it the first rule is the goal.
- In a string, `\$` is a plain dollar sign.
- A recipe gets `PATH`, `HOME`, `TMPDIR`, `LANG` and `LC_ALL`, and no other variable.
- The rest of the planned grammar (`shell`, `glob`, `env`, `depfile`, `@phony`, `npk_binary` and more) is refused by name, so no file changes its meaning later.

```
npkmake [-B] [-C DIR] [-f NPKFILE] [--explain] [target ...]
```

| Option | |
| :--- | :--- |
| `-B`, `--always-make` | Runs every recipe that the targets need. |
| `-C DIR` | Goes to this directory first. |
| `-f FILE`, `--npkfile=FILE` | Reads this file. With `-f` its name ends in `Npkfile` or `.npkfile`. Names in it start from the directory where it lies. |
| `--explain` | Says for each target why it runs, or that it's up to date. |
| `-h`, `-v` | Help and version. |

GNU Make's other options are known and refused with a message, because one that did nothing in silence would mislead.

| Exit code | |
| :---: | :--- |
| 0 | Everything is up to date |
| 1 | A recipe failed, or a file or program is missing |
| 2 | Wrong syntax, a cycle, or a wrong option |
| 3 | A defect in npkmake. Please report it. |

## What it promises

After a build that exits 0, each target has the content that its recipe gives for the present inputs, **if** each recipe reads only what the rule names, writes only its outputs, and depends on nothing else that changes, such as the time or the network. npkmake doesn't watch what a recipe reads, so it can't see when that fails.

What was built is recorded in `.npkmake/state`. The file is replaced in one step and flushed to the disk, and one that's damaged is set aside with a warning, after which everything is built again. Two builds at once in one directory keep each other's records.

## Known limits of this stage

- One job at a time, and the output of a job is printed when it ends.
- Each file is read whole and hashed on each run. That's right and not fast; the shortcut by stamps comes later.
- Ctrl-C ends npkmake and its job at once. What had finished in that run is built again next time, and a file that was half written is noticed and made again.
- An output is a file. A directory is refused.
- `MAKEFLAGS` in the environment isn't read.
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
| `AT-25` | The thin path's five runs. Around them: each reason to run, each message, the state file read by a second program written from the specification, damaged state files, 1,500 damaged `Npkfile`s, six builds at once, and a kill in the middle of a recipe. What ran is taken from the jobs' own record. |
| `AT-27` | What a job finds when it starts: signals, group, descriptors, directory, environment; 16 jobs at once and the 17th; a job that leaves something in the background. |

The seven projects whose Makefiles npkmake has to run one day are pinned in [`tests/corpus/pins.toml`](tests/corpus/pins.toml), with a [count of what they use](tests/corpus/FEATURES.md).

Not done: no part is proved with a solver yet, nothing was run on another machine than Ubuntu 24.04, and nobody but its author has reviewed the code.

## License

[Apache License 2.0](LICENSE)

#!/usr/bin/env python3
"""Runs every check up to this stage.

    LLVM_BIN=/path/to/llvm-20.1.8/bin NIKOS_BIN=/path/to/nikos-2.5.2/bin GNU_MAKE=/path/to/make-4.4.1 Z3=/path/to/z3 JSONSCHEMA=/path/to/venv/bin/python tests/run.py

--no-nikos leaves the analyzer out. The run then ends with exit code 2 and says
that AT-02 is open, because a gate that didn't run hasn't passed.
Only Python's own library is used, but for the validator of AT-19. tests/corpus/fetch.sh gets the seven projects
whose Makefiles are read. AT-24 builds them and runs their own tests in a temporary directory, and nothing else
here runs a command of theirs.
"""
import concurrent.futures
import filecmp
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent / "trophies")]
sys.dont_write_bytecode = True
import answers  # noqa: E402
import depfiles  # noqa: E402
import hashes  # noqa: E402
import hashmakes  # noqa: E402
import itself  # noqa: E402
import jobs  # noqa: E402
import makejobs  # noqa: E402
import makefiles  # noqa: E402
import makeruns  # noqa: E402
import malformed  # noqa: E402
import npkfiles  # noqa: E402
import npkjobs  # noqa: E402
import options  # noqa: E402
import projects  # noqa: E402
import proofs  # noqa: E402
import remake  # noqa: E402
import reports  # noqa: E402
import system  # noqa: E402
import thin_path  # noqa: E402
import variables  # noqa: E402

SEED_SAYS = b"npkmake seed: 11 stamp cases, 16 cases of times, 15 reason cases and 462 token steps gave their known answers\n"

# The analyzer reads neither `switch` nor `select`, and wants one return for a
# function. These passes give it that and leave the program's own checks in.
SHAPE = ("function(lower-switch,simplifycfg<no-switch-to-lookup;no-hoist-common-insts;"
         "no-sink-common-insts>,sroa)")
# Buffers, division, null pointers, assertions, signed overflow, shifts, calls.
ANALYSES = ["boa", "dbz", "nullity", "prover", "sio", "shc", "fca"]
# `uva` (uninitialized values) looks at each statement, so what it looked at is
# what was reached. Its warnings don't count: NIKOS 2.5.2 takes the result of an
# addition with an overflow check for uninitialized, and warns at each one.
# Nitpick's compiler refuses a binding that has no value.
REACH = "uva"
UVA_ID = 5   # its number in the analyzer's own database
# Where the analysis begins, and what it has to reach from there. The first is
# the whole seed but for `main`. `token_case` takes its four numbers unknown, so
# it stands for all of them; `reason_name` has no caller in the seed.
ENTRIES = {
    "npkmake_seed.check_all": [
        "npkmake_seed.check_stamps", "npkmake_seed.base", "dag_spec.stamp_same",
        "npkmake_seed.check_times", "dag_spec.stamp_settled", "dag_spec.stamp_touched", "dag_spec.long_before",
        "npkmake_seed.check_reasons", "npkmake_seed.quiet", "dag_spec.decide", "dag_spec.must_run",
        "npkmake_seed.check_tokens", "dag_spec.tokens_can_start",
        "npkmake_seed.check_grid", "npkmake_seed.event_of", "dag_spec.tokens_valid", "dag_spec.tokens_step"],
    "npkmake_seed.token_case": ["dag_spec.tokens_valid", "dag_spec.tokens_step", "npkmake_seed.event_of"],
    "dag_spec.reason_name": [],
}


def sh(*args, **kw):
    r = subprocess.run([str(a) for a in args], capture_output=True, **kw)
    if r.returncode != 0:
        raise SystemExit(f"{args[0]} ended with {r.returncode}\n{r.stdout.decode()}{r.stderr.decode()}")
    return r


def need(ok, what):
    if not ok:
        raise SystemExit(f"FAILED: {what}")


def build(level, source, program):
    sh(ROOT / "scripts/build.sh", level, source, program)


def at_01(tmp):
    """The same seed from two places, and its exact line at both levels."""
    copy = tmp / "elsewhere" / "npkmake"
    copy.mkdir(parents=True)
    for part in ("src", "scripts", "tests"):
        shutil.copytree(ROOT / part, copy / part)
    (copy / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
    sh(copy / "scripts/build.sh", "-O2", "tests/seed/npkmake_seed.npk", "build/seed-O2")
    for level in ("-O0", "-O2"):
        program = tmp / f"seed{level}"
        build(level, "tests/seed/npkmake_seed.npk", program)
        r = subprocess.run([program], capture_output=True)
        need((r.returncode, r.stdout, r.stderr) == (0, SEED_SAYS, b""),
             f"AT-01: the seed at {level} gave {r.returncode} {r.stdout!r} {r.stderr!r}")
    need(filecmp.cmp(tmp / "seed-O2", copy / "build/seed-O2", shallow=False),
         "AT-01: two directories gave two programs")
    print("AT-01  passed: one seed from two directories, its line exact at -O0 and -O2")


def at_02(tmp, nikos):
    """NIKOS ends well, reaches what it should, finds checks to do and warns of none."""
    pins = tomllib.loads((ROOT / "tests/tools.toml").read_text())
    said = subprocess.run([nikos / "ikos", "--version"], capture_output=True, text=True).stdout.split("\n")[0]
    need(said == "ikos " + pins["nikos"]["version"], f"AT-02: the analyzer says {said!r}")
    sh(Path(os.environ["LLVM_BIN"]) / "opt", "--passes=" + SHAPE, tmp / "seed-O0.ll", "-o", tmp / "a.bc")
    sh(nikos / "ikos-pp", "-opt=none", tmp / "a.bc", "-o", tmp / "b.bc")
    def one(entry):
        reached = ENTRIES[entry]
        db = tmp / (entry + ".db")
        sh(nikos / "ikos-analyzer", "-d=interval", *["-a=" + a for a in ANALYSES + [REACH]],
           "--entry-points=npk." + entry, "--log=error", "-o", db, tmp / "b.bc", timeout=300)
        with sqlite3.connect(db) as c:
            status = dict(c.execute("select status, count(*) from checks where checker != ? group by status", (UVA_ID,)))
            names = {n for (n,) in c.execute(
                "select distinct f.name from call_contexts k join functions f on f.id = k.function_id")}
            names |= {n for (n,) in c.execute(
                "select distinct f.name from checks k join statements s on s.id = k.statement_id "
                "join functions f on f.id = s.function_id")}
        # 0 is safe, 3 is code that the analysis found no way to; 1 and 2 are warnings and errors
        missing = [n for n in reached + [entry] if "npk." + n not in names]
        need(not missing, f"AT-02: from {entry} the analyzer didn't reach {missing}")
        need(status.get(0) and set(status) <= {0, 3}, f"AT-02: from {entry} the checks by status are {status}")
        return status[0]

    with concurrent.futures.ThreadPoolExecutor(len(ENTRIES)) as pool:
        total = sum(pool.map(one, ENTRIES))
    print(f"AT-02  passed: NIKOS {pins['nikos']['version']}, {len(ENTRIES)} entry points, "
          f"{total} checks, 0 warnings")


def gnu_make():
    """The pinned GNU Make, or an end with the reason. Another version gives other answers."""
    program = os.environ.get("GNU_MAKE")
    need(program, "AT-03, AT-05, AT-06, AT-08 to AT-10: set GNU_MAKE to GNU Make's program")
    due = "GNU Make " + tomllib.loads((ROOT / "tests/tools.toml").read_text())["gnu_make"]["version"]
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, env={}).stdout.split("\n")[0]
    except OSError as e:
        said = str(e)
    need(said == due, f"GNU_MAKE has to be {due}, and it says {said!r}")
    return program


def solver():
    """The pinned Z3."""
    program = os.environ.get("Z3")
    need(program, "AT-26: set Z3 to the solver's program")
    due = "Z3 version " + tomllib.loads((ROOT / "tests/tools.toml").read_text())["z3"]["version"] + " "
    try:
        said = subprocess.run([program, "--version"], capture_output=True, text=True, env={}).stdout
    except OSError as e:
        said = str(e)
    need(said.startswith(due), f"Z3 has to be {due}, and it says {said!r}")
    return str(Path(program).resolve())


def validator():
    """A Python that has the pinned JSON Schema validator."""
    python = os.environ.get("JSONSCHEMA")
    need(python, "AT-19: set JSONSCHEMA to a Python that has the package jsonschema")
    due = tomllib.loads((ROOT / "tests/tools.toml").read_text())["jsonschema"]["version"]
    try:
        said = subprocess.run([python, "-c", "from importlib.metadata import version; print(version('jsonschema'))"], capture_output=True, text=True).stdout.strip()
    except OSError as e:
        said = str(e)
    need(said == due, f"jsonschema has to be {due}, and it says {said!r}")
    return python


def differences(gate, bad):
    for case, gnu, ours in bad[:5]:
        print(f"{gate}: {case!r}\n    due:  {gnu!r}\n    ours: {ours!r}", file=sys.stderr)
    need(not bad, f"{gate}: {len(bad)} cases differ")


def driver(tmp, level, name):
    """A small program that calls the parts of npkmake one by one."""
    program = tmp / f"{name}{level}"
    build(level, f"tests/drive/{name}.npk", program)
    return program


# Each group of gates needs only npkmake, and builds what else it runs, so all of
# them run at the same time.

def options_group(tmp, level, npkmake):
    n, bad = options.run_all(driver(tmp, level, "options"), gnu_make(), tmp / f"options{level}.d")
    differences("AT-03", bad)
    print(f"AT-03  passed at {level}: {n} command lines and MAKEFLAGS values")


def system_group(tmp, level, npkmake):
    calls, jobs = system.run_all(driver(tmp, level, "system"), tmp / f"system{level}.d", level == "-O2")
    print(f"AT-04  passed at {level}: {calls} system calls and digests" + (", one of a file over 4 GiB" if level == "-O2" else ""))
    print(f"AT-27  passed at {level}: {jobs} cases of a job's start and end")


def values_group(tmp, level, npkmake):
    at5, at6, crashed, bad = variables.run_all(driver(tmp, level, "eval"), gnu_make(), tmp / f"eval{level}.d")
    differences("AT-05 and AT-06", bad)
    print(f"AT-05  passed at {level}: {at5} cases of variables")
    print(f"AT-06  passed at {level}: {at6} cases of the 37 functions; {crashed} more were left out, because GNU Make itself crashes there")


def thin_group(tmp, level, npkmake):
    n = thin_path.run_all(npkmake, tmp / f"work{level}")
    print(f"AT-25  passed at {level}: the five runs, and {n} more cases")


def npkfile_group(tmp, level, npkmake):
    n, bad, runs = npkfiles.run_all(driver(tmp, level, "npkfile_"), npkmake, tmp / f"npkfile{level}.d")
    differences("AT-07", bad)
    got = npkfiles.real(npkmake, ROOT, Path(os.environ["LLVM_BIN"]).resolve(), tmp / f"npkfile{level}.d")
    need(got == (0, SEED_SAYS), f"AT-07: the seed that npk_binary built gave {got}")
    print(f"AT-07  passed at {level}: {len(npkfiles.GOOD) + len(npkfiles.BAD)} Npkfiles in {n} forms, {runs} checks of builds, and the seed built by npk_binary")


def makefile_group(tmp, level, npkmake):
    gnu, reads = gnu_make(), driver(tmp, level, "makefile_")
    n, bad = remake.run_all(reads, gnu, tmp / f"remake{level}.d")
    differences("AT-08", bad)
    print(f"AT-08  passed at {level}: {n} Makefiles that rules make, and calls of $(file)")
    n, bad = makefiles.run_all(reads, gnu, tmp / f"makefile{level}.d", makefiles.CASES)
    differences("AT-09", [(text, {k: a for k, (a, _) in d.items()}, {k: b for k, (_, b) in d.items()}) for text, d in bad])
    own, bad = makefiles.own(reads, tmp / f"own{level}.d")
    differences("AT-08 and AT-09", bad)
    real, bad = makefiles.real(reads, gnu, tmp / f"real{level}.d", ROOT / "tests/corpus/cache")
    differences("AT-09", [(text, {k: a for k, (a, _) in d.items()}, {k: b for k, (_, b) in d.items()}) for text, d in bad])
    texts = list(makefiles.mixed(random.Random(21), 5000))
    bad = makefiles.never_breaks(reads, tmp / f"mixed{level}.d", texts)
    differences("AT-09", bad)
    print(f"AT-09  passed at {level}: {n} Makefiles read as GNU Make reads them, {own} more that are meant to differ, "
          f"{real} readings of the seven projects' Makefiles, and {len(texts)} random ones that each ended well")
    n, k, bad = depfiles.run_all(driver(tmp, level, "depfile_"), makefiles, (reads, gnu), tmp / f"depfile{level}.d")
    differences("AT-10", bad)
    print(f"AT-10  passed at {level}: {n} depfiles for an Npkfile, and {k} in a Makefile")


def answers_group(tmp, level, npkmake):
    z3, drive = solver(), driver(tmp, level, "answers_")
    n = answers.run_all(drive, tmp / f"answers{level}.d")
    many, said = answers.real(drive, tmp / f"answers{level}.d", z3, ROOT)
    print(f"AT-26  passed at {level}: {n} cases with a solver of our own, and {many} files asked of Z3 once and answered twice, "
          f"with {said['unsat']} unsat, {said['sat']} sat and {said['unknown']} unknown")


def hashes_group(tmp, level, npkmake):
    fixtures, stops, rows, builds = hashes.run_all(npkmake, tmp / f"hashes{level}.d", 120)
    print(f"AT-12  passed at {level}: {fixtures} cases of stamps, state files and depfiles, and the commit stopped, or without room on the disk, at each of {stops} places")
    print(f"AT-13  passed at {level}: {rows} rows of the model's table, half of them with 8 jobs, and {builds} builds of random projects, each file and each reason as the model has them")


def hashmakes_group(tmp, level, npkmake):
    n, bad = hashmakes.run_all(npkmake, tmp / f"hashmakes{level}.d", 300)
    need(not bad, f"AT-13: {len(bad)} of {n} Makefiles with --hash, the first:\n" + "".join(bad[:1]))
    print(f"AT-13  passed at {level}: {n} random Makefiles with --hash through 5 rounds of edits, each file as a build from nothing makes it, and nothing to do after that")


def makeruns_group(tmp, level, npkmake):
    gnu, root = gnu_make(), tmp / f"runs{level}.d"
    differences("AT-11", makeruns.run_all(npkmake, gnu, root / "cases", makeruns.CASES))
    own, bad = makeruns.own(npkmake, root / "own")
    differences("AT-11", bad)
    hp, bad = makeruns.hash_and_p(npkmake, root / "hash_p")
    differences("AT-11", bad)
    differences("AT-11", makeruns.graphs(npkmake, root / "graphs"))
    n, bad = makeruns.real(npkmake, gnu, root / "real", ROOT / "tests/corpus/cache")
    differences("AT-11", bad)
    print(f"AT-11  passed at {level}: {len(makeruns.CASES)} builds from Makefiles end as with GNU Make, {own} that are meant to differ, "
          f"{hp} checks of -f -, -p and --hash, {n} runs of the seven projects' Makefiles, circles of 1, 2 and 50, and {makeruns.LINE} targets in a line")


def random_makeruns_group(tmp, level, npkmake):
    # a random build may be nonsense that nobody writes, and there GNU Make's own answer is chance
    many = 2000
    bad = makeruns.run_all(npkmake, gnu_make(), tmp / f"mixedruns{level}.d", makeruns.mixed(20000, many))
    if len(bad) * 100 > many * makeruns.MAY_DIFFER:
        differences("AT-11", bad)
    print(f"AT-11  passed at {level}: all but {len(bad)} of {many} random builds end as with GNU Make")


def jobs_group(tmp, level, npkmake):
    servers, output, signals = jobs.run_all(driver(tmp, level, "jobs_"), tmp / f"jobs{level}.d")
    print(f"AT-15  passed at {level}: {servers} cases of a job server and of -l")
    print(f"AT-16  passed at {level}: {output} cases of what jobs write at once")
    print(f"AT-18  passed at {level}: {signals} cases of signals to jobs alone")


def makejobs_group(tmp, level, npkmake):
    (n, bad), three, signals = makejobs.run_all(npkmake, gnu_make(), tmp / f"makejobs{level}.d")
    differences("AT-15 and AT-16", bad)
    print(f"AT-15  passed at {level}: {n} builds from Makefiles with several jobs, as with GNU Make")
    print(f"AT-17  passed at {level}: {three} builds with GNU Make and npkmake over three levels, and never a job too many")
    print(f"AT-18  passed at {level}: {signals} builds from Makefiles that a signal ended")


def random_makejobs_group(tmp, level, npkmake):
    many = 600
    bad = makejobs.random_builds(npkmake, gnu_make(), tmp / f"mixedjobs{level}.d", 20000, many)
    if len(bad) * 100 > many:
        differences("AT-15", bad)
    print(f"AT-15  passed at {level}: all but {len(bad)} of {many} random builds end with 3 jobs as with one, or differ with GNU Make too")


def npkjobs_group(tmp, level, npkmake):
    many, output, three, signals = npkjobs.run_all(npkmake, gnu_make(), tmp / f"npkjobs{level}.d")
    print(f"AT-15  passed at {level}: {many} cases of several jobs from an Npkfile")
    print(f"AT-16  passed at {level}: {output} cases of what they write")
    print(f"AT-17  passed at {level}: {three} builds that share a job server with GNU Make above and below")
    print(f"AT-18  passed at {level}: {signals} builds from an Npkfile that a signal ended")


def reports_group(tmp, level, npkmake):
    builds, many = reports.run_all(npkmake, tmp / f"reports{level}.d", validator())
    print(f"AT-19  passed at {level}: {builds} builds whose reports say what the jobs' own record says, and {many} reports that hold to the schema")


def proofs_group(tmp, level, npkmake):
    if level == "-O0":      # it's about the source
        n, changes = proofs.run_all(tmp / "proofs.d", solver())
        print(f"AT-20  passed: {n} statements proved for all numbers, and none of {changes} changes to them or to the code went through")


GROUPS = (makejobs_group, npkjobs_group, jobs_group, random_makejobs_group, makeruns_group, hashes_group, hashmakes_group, random_makeruns_group, makefile_group, values_group, npkfile_group,
          reports_group, proofs_group, system_group, answers_group, options_group, thin_group)


def trophies(tmp, npkmake):
    """The rungs of the ladder that this release has to stand on, with the program that people would use."""
    root = tmp / "rung1"
    size, same = itself.itself(npkmake, root)
    need(same, "AT-21: npkmake built itself, and scripts/build.sh makes another program")
    print(f"AT-21  passed: npkmake built itself, {size} bytes, the same as scripts/build.sh makes")
    built = projects.run_all(npkmake, gnu_make(), tmp)
    need(not any(bad for _, bad, *_ in built), "AT-24:\n" + "\n".join(f"{name}: {b}" for name, bad, *_ in built for b in bad))
    print(f"AT-24  passed: {len(built)} projects build as with GNU Make, {sum(b[3] for b in built)} files, and the tests of the {sum(b[4] > 0 for b in built)} that have some pass")
    ends, bad = malformed.run_all(npkmake, tmp, 100000)
    need(not bad, f"AT-23: {len(bad)} files, the first is {bad[:1]}")
    print(f"AT-23  passed: {sum(sum(e.values()) for e in ends.values())} changed files, each ended by itself in its time and memory")
    print(f"       a build of 1000 files without work takes {itself.idle(npkmake, root, 1000):.1f} ms")


def main():
    args = sys.argv[1:]
    need(args in ([], ["--no-nikos"]), "usage: tests/run.py [--no-nikos]")
    nikos = os.environ.get("NIKOS_BIN")
    need(args or nikos, "AT-02: set NIKOS_BIN to the directory with ikos and ikos-analyzer")
    need(os.environ.get("LLVM_BIN"), "set LLVM_BIN to the directory with llc, opt and ld.lld")
    gnu_make(), solver(), validator()
    need((ROOT / "tests/corpus/cache/zlib/Makefile").exists(), "AT-09: run tests/corpus/fetch.sh first")
    with tempfile.TemporaryDirectory(prefix="npkmake-tests-") as t:
        tmp = Path(t)
        at_01(tmp)
        levels = ("-O0", "-O2")
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda level: build(level, "src/npkmake.npk", tmp / f"npkmake{level}"), levels))
        # a group has its own programs and directories; most of what it does is to wait for others
        with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
            work = [] if args else [pool.submit(at_02, tmp, Path(nikos))]
            for j in work + [pool.submit(g, tmp, level, tmp / f"npkmake{level}") for g in GROUPS for level in levels]:
                j.result()
        # Each of these fills the machine by itself. LLVM writes a file's name into what it
        # makes, so the program has the name that it gets when it builds itself.
        (tmp / "first").mkdir()
        build("-O2", "src/npkmake.npk", tmp / "first/npkmake")
        trophies(tmp, tmp / "first/npkmake")
    if args:
        print("AT-02 did NOT run (--no-nikos), so this isn't shown to be good")
        raise SystemExit(2)
    print("tests/run.py passed. AT-10 still needs depfiles from npkasm.")


if __name__ == "__main__":
    main()

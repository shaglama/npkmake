#!/usr/bin/env python3
"""Runs every check up to this stage.

    LLVM_BIN=/path/to/llvm-20.1.8/bin NIKOS_BIN=/path/to/nikos-2.5.2/bin GNU_MAKE=/path/to/make-4.4.1 Z3=/path/to/z3 tests/run.py

--no-nikos leaves the analyzer out. The run then ends with exit code 2 and says
that AT-02 is open, because a gate that didn't run hasn't passed.
Only Python's own library is used. tests/corpus/fetch.sh gets the seven projects
whose Makefiles are read; none of their commands is run.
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True
import answers  # noqa: E402
import depfiles  # noqa: E402
import hashes  # noqa: E402
import makefiles  # noqa: E402
import makeruns  # noqa: E402
import npkfiles  # noqa: E402
import options  # noqa: E402
import remake  # noqa: E402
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
    total = 0
    for entry, reached in ENTRIES.items():
        db = tmp / (entry + ".db")
        sh(nikos / "ikos-analyzer", "-d=interval", *["-a=" + a for a in ANALYSES + [REACH]],
           "--entry-points=npk." + entry, "--log=error", "-o", db, tmp / "b.bc", timeout=120)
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
        total += status[0]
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


def differences(gate, bad):
    for case, gnu, ours in bad[:5]:
        print(f"{gate}: {case!r}\n    due:  {gnu!r}\n    ours: {ours!r}", file=sys.stderr)
    need(not bad, f"{gate}: {len(bad)} cases differ")


def stage_1(tmp, level, gnu):
    drive = {}
    for name in ("system", "eval", "options"):
        drive[name] = tmp / f"{name}{level}"
        build(level, f"tests/drive/{name}.npk", drive[name])
    n, bad = options.run_all(drive["options"], gnu, tmp / f"options{level}.d")
    differences("AT-03", bad)
    print(f"AT-03  passed at {level}: {n} command lines and MAKEFLAGS values")
    calls, jobs = system.run_all(drive["system"], tmp / f"system{level}.d", level == "-O2")
    print(f"AT-04  passed at {level}: {calls} system calls and digests" + (", one of a file over 4 GiB" if level == "-O2" else ""))
    at5, at6, crashed, bad = variables.run_all(drive["eval"], gnu, tmp / f"eval{level}.d")
    differences("AT-05 and AT-06", bad)
    print(f"AT-05  passed at {level}: {at5} cases of variables")
    print(f"AT-06  passed at {level}: {at6} cases of the 37 functions; {crashed} more were left out, because GNU Make itself crashes there")
    print(f"AT-27  passed at {level}: {jobs} cases of a job's start and end")


def stage_2(tmp, level, gnu, npkmake):
    drive = {}
    for name in ("npkfile", "makefile", "depfile"):
        drive[name] = tmp / f"{name}{level}"
        build(level, f"tests/drive/{name}_.npk", drive[name])
    n, bad, runs = npkfiles.run_all(drive["npkfile"], npkmake, tmp / f"npkfile{level}.d")
    differences("AT-07", bad)
    got = npkfiles.real(npkmake, ROOT, Path(os.environ["LLVM_BIN"]).resolve(), tmp / f"npkfile{level}.d")
    need(got == (0, SEED_SAYS), f"AT-07: the seed that npk_binary built gave {got}")
    print(f"AT-07  passed at {level}: {len(npkfiles.GOOD) + len(npkfiles.BAD)} Npkfiles in {n} forms, {runs} checks of builds, and the seed built by npk_binary")
    n, bad = remake.run_all(drive["makefile"], gnu, tmp / f"remake{level}.d")
    differences("AT-08", bad)
    print(f"AT-08  passed at {level}: {n} Makefiles that rules make, and calls of $(file)")
    n, bad = makefiles.run_all(drive["makefile"], gnu, tmp / f"makefile{level}.d", makefiles.CASES)
    differences("AT-09", [(text, {k: a for k, (a, _) in d.items()}, {k: b for k, (_, b) in d.items()}) for text, d in bad])
    own, bad = makefiles.own(drive["makefile"], tmp / f"own{level}.d")
    differences("AT-08 and AT-09", bad)
    real, bad = makefiles.real(drive["makefile"], gnu, tmp / f"real{level}.d", ROOT / "tests/corpus/cache")
    differences("AT-09", [(text, {k: a for k, (a, _) in d.items()}, {k: b for k, (_, b) in d.items()}) for text, d in bad])
    texts = list(makefiles.mixed(random.Random(21), 5000))
    bad = makefiles.never_breaks(drive["makefile"], tmp / f"mixed{level}.d", texts)
    differences("AT-09", bad)
    print(f"AT-09  passed at {level}: {n} Makefiles read as GNU Make reads them, {own} more that are meant to differ, "
          f"{real} readings of the seven projects' Makefiles, and {len(texts)} random ones that each ended well")
    n, k, bad = depfiles.run_all(drive["depfile"], makefiles, (drive["makefile"], gnu), tmp / f"depfile{level}.d")
    differences("AT-10", bad)
    print(f"AT-10  passed at {level}: {n} depfiles for an Npkfile, and {k} in a Makefile")


def stage_3(tmp, level, gnu, npkmake, z3):
    drive = tmp / f"answers{level}"
    build(level, "tests/drive/answers_.npk", drive)
    n = answers.run_all(drive, tmp / f"answers{level}.d")
    many, said = answers.real(drive, tmp / f"answers{level}.d", z3, ROOT)
    print(f"AT-26  passed at {level}: {n} cases with a solver of our own, and {many} files asked of Z3 once and answered twice, "
          f"with {said['unsat']} unsat, {said['sat']} sat and {said['unknown']} unknown")
    fixtures, stops, rows, builds = hashes.run_all(npkmake, tmp / f"hashes{level}.d", 120)
    print(f"AT-12  passed at {level}: {fixtures} cases of stamps, state files and depfiles, and the commit stopped at each of {stops} places")
    print(f"AT-13  passed at {level}: {rows} rows of the model's table, and {builds} builds of random projects, each file and each reason as the model has them")
    root = tmp / f"runs{level}.d"
    differences("AT-11", makeruns.run_all(npkmake, gnu, root / "cases", makeruns.CASES))
    own, bad = makeruns.own(npkmake, root / "own")
    differences("AT-11", bad)
    differences("AT-11", makeruns.graphs(npkmake, root / "graphs"))
    n, bad = makeruns.real(npkmake, gnu, root / "real", ROOT / "tests/corpus/cache")
    differences("AT-11", bad)
    # a random build may be nonsense that nobody writes, and there GNU Make's own answer is chance
    many = 2000
    bad = makeruns.run_all(npkmake, gnu, root / "mixed", makeruns.mixed(20000, many))
    if len(bad) * 100 > many * makeruns.MAY_DIFFER:
        differences("AT-11", bad)
    print(f"AT-11  passed at {level}: {len(makeruns.CASES)} builds from Makefiles end as with GNU Make, {own} that are meant to differ, "
          f"{n} runs of the seven projects' Makefiles, circles of 1, 2 and 50, {makeruns.LINE} targets in a line, "
          f"and all but {len(bad)} of {many} random builds")


def at_level(tmp, level, gnu, z3):
    stage_1(tmp, level, gnu)
    program = tmp / f"npkmake{level}"
    build(level, "src/npkmake.npk", program)
    n = thin_path.run_all(program, tmp / f"work{level}")
    print(f"AT-25  passed at {level}: the five runs, and {n} more cases")
    stage_2(tmp, level, gnu, program)
    stage_3(tmp, level, gnu, program, z3)


def main():
    args = sys.argv[1:]
    need(args in ([], ["--no-nikos"]), "usage: tests/run.py [--no-nikos]")
    nikos = os.environ.get("NIKOS_BIN")
    need(args or nikos, "AT-02: set NIKOS_BIN to the directory with ikos and ikos-analyzer")
    need(os.environ.get("LLVM_BIN"), "set LLVM_BIN to the directory with llc, opt and ld.lld")
    gnu, z3 = gnu_make(), solver()
    need((ROOT / "tests/corpus/cache/zlib/Makefile").exists(), "AT-09: run tests/corpus/fetch.sh first")
    with tempfile.TemporaryDirectory(prefix="npkmake-tests-") as t:
        tmp = Path(t)
        at_01(tmp)
        if not args:
            at_02(tmp, Path(nikos))
        # both levels at once: each has its own programs and directories
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for j in [pool.submit(at_level, tmp, level, gnu, z3) for level in ("-O0", "-O2")]:
                j.result()
    if args:
        print("AT-02 did NOT run (--no-nikos), so this isn't shown to be good")
        raise SystemExit(2)
    print("all gates up to stage 3 passed")


if __name__ == "__main__":
    main()

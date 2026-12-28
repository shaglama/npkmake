#!/usr/bin/env python3
"""AT-24, rung 3: projects from the world, built and tested by npkmake as by GNU Make.

    GNU_MAKE=/path/to/make python3 tests/trophies/projects.py [--cc PATH] NPKMAKE [PROJECT ...]

Each project of tests/corpus/pins.toml is copied, built with `make -j4`, and its own
tests are run, once with GNU Make and once with npkmake, which is `make` in PATH for
everything below it too. Both use the same directory, one after the other, because a
compiler writes the directory's name into what it makes. Compared are the exit code,
what the build says, a second build that has nothing to do, one after a change, the
commands that `-n` prints, and every file that's left.

Unlike the rest of the tests this runs the projects' own commands: their compilers,
scripts and test programs, in a temporary directory, without a network and with a
time limit.
"""
import argparse
import filecmp
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CORPUS = ROOT / "tests/corpus"
# Whose tests are heavy starts first.
ORDER = ("lz4", "libtommath", "xxhash", "chibicc", "zlib", "lua", "qoi")


def run(where, env, command, limit=600):
    """Exit code, output and errors. What's left of a run that takes too long is stopped."""
    p = subprocess.Popen(["/bin/sh", "-c", command], cwd=where, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return "it doesn't end", "", ""
    return p.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def lines(text):
    """With several jobs the order is chance."""
    return sorted(re.sub(r"\bmake(\[\d+\])?: ", "make: ", text).splitlines())


def files(root):
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() or p.is_symlink()}


def differing(a, b, but):
    left, right = files(a), files(b)
    out = [f"only with GNU Make: {f}" for f in sorted(left - right)] + [f"only with npkmake: {f}" for f in sorted(right - left)]
    for f in sorted(left & right):
        if (a / f).is_symlink() or (b / f).is_symlink():
            if not ((a / f).is_symlink() and (b / f).is_symlink() and os.readlink(a / f) == os.readlink(b / f)):
                out.append(f"another link: {f}")
        elif not filecmp.cmp(a / f, b / f, shallow=False):
            out.append(f"other bytes: {f}")
    return [x for x in out if not re.search(but, x)] if but else out


def one(name, p, programs, root):
    """What's different, and how long each build took."""
    bad, said, took = [], {}, {}
    box = root / name
    for kind, program in programs.items():
        (box / "bin").mkdir(parents=True, exist_ok=True)
        link = box / "bin/make"
        link.unlink(missing_ok=True)
        link.symlink_to(program)
        env = {"PATH": f"{box / 'bin'}:/usr/bin:/bin", "HOME": str(box), "LC_ALL": "C", "TMPDIR": str(box / "tmp"),
               "SOURCE_DATE_EPOCH": "1000000000"}
        (box / "tmp").mkdir(exist_ok=True)
        work = box / "work"
        shutil.copytree(CORPUS / "cache" / name, work, symlinks=True, ignore=shutil.ignore_patterns(".git"))
        for extra, at in p.get("extra", {}).items():
            shutil.copy(CORPUS / "cache" / extra, work / at)
        # all files are equally old, so what's due doesn't hang on the copy
        for f in work.rglob("*"):
            os.utime(f, (1e9, 1e9), follow_symlinks=False)
        s = said[kind] = {}
        j4 = lambda c: re.sub(r"^make\b", "make -j4", c)  # noqa: E731
        t = time.time()
        s["build"] = [run(work, env, j4(c)) for c in p["build"]]
        took[kind] = time.time() - t
        again = p["build"][-1]
        s["again"] = run(work, env, again)
        os.utime(work / p["touch"])
        s["what -n says after a change"] = run(work, env, again + " -n -j1")     # lz4 asks for more by itself
        s["a build after a change"] = run(work, env, j4(again))
        shutil.copytree(work, box / kind, symlinks=True)
        s["tests"] = [run(work, env, c) for c in p["test"]]
        shutil.rmtree(work)
    g, o = said["gnu"], said["own"]
    for r, c in zip(g["build"], p["build"]):
        if r[0] != 0:
            bad.append(f"{c} fails with GNU Make too: {r[0]} {r[2][-300:]}")
    for step in ("build", "again", "what -n says after a change", "a build after a change"):
        a, b = (x[step] if isinstance(x[step], list) else [x[step]] for x in (g, o))
        if step.startswith("what"):      # one job, so the order counts
            a, b = ([(r[0], r[1].splitlines(), lines(r[2])) for r in x] for x in (a, b))
        else:
            a, b = ([(r[0], lines(r[1]), lines(r[2])) for r in x] for x in (a, b))
        for x, y in zip(a, b):
            if x[0] != y[0]:
                bad.append(f"{step}: exit {x[0]} and {y[0]}")
            for k, stream in ((1, "output"), (2, "errors")):
                for l in [l for l in x[k] if l not in y[k]][:3]:
                    bad.append(f"{step}, {stream}, only with GNU Make: {l[:200]}")
                for l in [l for l in y[k] if l not in x[k]][:3]:
                    bad.append(f"{step}, {stream}, only with npkmake: {l[:200]}")
                if not bad and x[k] != y[k]:
                    bad.append(f"{step}, {stream}: the same lines, and not as often or in another order")
    bad += differing(box / "gnu", box / "own", p.get("varies", ""))[:5]
    for a, b, c in zip(g["tests"], o["tests"], p["test"]):
        if a[0] != 0:
            bad.append(f"the test `{c}` fails with GNU Make too: {a[0]} {(a[1] + a[2])[-300:]}")
        if b[0] != 0:
            bad.append(f"the test `{c}` fails with npkmake: {b[0]} {(b[1] + b[2])[-300:]}")
    return name, bad, took, len(files(box / "own")), len(p["test"])


def with_cc(command, assignment):
    # Lua sets CC in its makefile, so an environment setting alone won't
    # reach the build. zlib's configure needs it in the environment too.
    program, _, rest = command.partition(" ")
    if program == "make":
        return f"make {assignment} {rest}".rstrip()
    if program == "./configure":
        return f"{assignment} {command}"
    return command


def run_all(program, gnu, root, names=ORDER, cc=None):
    pins = tomllib.loads((CORPUS / "pins.toml").read_text())
    if cc:
        assignment = "CC=" + shlex.quote(str(Path(cc).resolve()))
        for name in names:
            for step in ("build", "test"):
                pins[name][step] = [with_cc(c, assignment) for c in pins[name][step]]
    programs = {"gnu": Path(gnu).resolve(), "own": Path(program).resolve()}
    with ThreadPoolExecutor(3) as pool:      # each starts 4 jobs
        return list(pool.map(lambda n: one(n, pins[n], programs, Path(root)), names))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", type=Path, help="use this C compiler with both makes")
    parser.add_argument("npkmake")
    parser.add_argument("projects", nargs="*")
    args = parser.parse_args()
    gnu = os.environ.get("GNU_MAKE")
    if not gnu:
        parser.error("set GNU_MAKE to the reference make")
    wrong = 0
    with tempfile.TemporaryDirectory(prefix="npkmake-rung3-") as t:
        for name, bad, took, count, tests in run_all(args.npkmake, gnu, t, args.projects or ORDER, args.cc):
            wrong += bool(bad)
            print(f"{'DIFFERS' if bad else 'ok':8}{name}: {count} files, built in {took['gnu']:.1f} s by GNU Make and {took['own']:.1f} s by npkmake, "
                  + (f"{tests} of its test commands pass" if tests else "no tests of its own"))
            for b in bad:
                print("        " + b)
    raise SystemExit(wrong > 0)


if __name__ == "__main__":
    main()

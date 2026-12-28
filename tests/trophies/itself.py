#!/usr/bin/env python3
"""AT-21, rung 1: npkmake builds itself from the Npkfile of this repository.

    LLVM_BIN=/path/to/llvm/bin tests/trophies/itself.py NPKMAKE [FILES]

In a copy of the sources: the program that scripts/build.sh made builds a second one.
Then there's nothing to do; a comment runs the compiler, and nothing after it; the
second program, which lies where the third goes, builds that, with the same bytes.
At the end the time of a build without work is measured, with FILES inputs (1,000).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STEPS = ["build/npkmake.ll", "build/npkmake.o", "build/npkmake"]


def need(ok, what):
    if not ok:
        raise SystemExit(f"FAILED: AT-21: {what}")


def build(program, work, *args):
    """Which recipes ran, by npkmake's own trace, and what it printed."""
    trace = work / "trace.json"
    r = subprocess.run([program, "--trace-file=" + str(trace), *args], cwd=work, capture_output=True, text=True, timeout=600)
    need(r.returncode == 0, f"{program} {args} gave {r.returncode} {r.stdout[-300:]} {r.stderr[-600:]}")
    return [e["name"] for e in json.loads(trace.read_text())], r.stdout + r.stderr


def itself(program, root):
    work = Path(root) / "npkmake"
    work.mkdir(parents=True)
    shutil.copytree(ROOT / "src", work / "src")
    shutil.copy(ROOT / "Npkfile", work)
    (work / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
    first = Path(program).resolve()
    made = work / "build/npkmake"
    ran, said = build(first, work, "-j4")
    need(ran == STEPS, f"the first build ran {ran}: {said[-300:]}")
    second = made.read_bytes()
    ran, said = build(first, work)
    need(ran == [], f"the second build ran {ran}")
    # nothing is due, so nobody asks for the compiler
    entry = work / "src/npkmake.npk"
    entry.write_text(entry.read_text() + "// a comment at the end\n")
    ran, said = build(first, work)
    need(ran == STEPS[:1], f"after a comment ran {ran}")
    need(made.read_bytes() == second, "a comment changed the program")
    # the program writes the file that it was started from
    ran, said = build(made, work, "-B")
    need(ran == STEPS, f"with -B ran {ran}")
    third = made.read_bytes()
    need(third == second, "the program that npkmake built builds another one")
    ran, said = build(made, work)
    need(ran == [], f"the third program finds something to do: {ran}")
    return len(third), third == first.read_bytes()


def idle(program, root, files):
    """The median of the times of builds without work, in milliseconds: processor and clock."""
    work = Path(root) / "idle"
    (work / "in").mkdir(parents=True)
    rules = []
    for i in range(files):
        (work / f"in/{i}.txt").write_text(f"{i}\n")
        rules.append(f'rule "out/{i}.txt" : ["in/{i}.txt"] {{ run ["cp", "in/{i}.txt", "out/{i}.txt"] }}\n')
    names = ", ".join(f'"out/{i}.txt"' for i in range(files))
    (work / "Npkfile").write_text(f'rule "all" : [{names}] @phony {{ }}\ndefault ["all"]\n' + "".join(rules))
    subprocess.run([program, "-j8"], cwd=work, check=True, capture_output=True)
    time.sleep(2.2)      # a stamp of a file younger than 2 seconds isn't kept
    subprocess.run([program], cwd=work, check=True, capture_output=True)
    took = []
    for _ in range(21):
        t = time.perf_counter()
        r = subprocess.run([program], cwd=work, capture_output=True, text=True)
        took.append((time.perf_counter() - t) * 1000)
        need(r.returncode == 0, f"a build without work gave {r.returncode} {r.stderr}")
    return sorted(took)[10]


def main():
    if len(sys.argv) < 2 or not os.environ.get("LLVM_BIN"):
        raise SystemExit(__doc__)
    program = Path(sys.argv[1]).resolve()
    files = int(sys.argv[2]) if len(sys.argv) > 2 else 1000
    with tempfile.TemporaryDirectory(prefix="npkmake-rung1-") as t:
        size, same = itself(program, t)
        print(f"AT-21  passed: npkmake built itself, {size} bytes, " + ("the same as scripts/build.sh makes" if same else "NOT the same as this one"))
        print(f"       a build of {files} files without work takes {idle(program, t, files):.1f} ms")


if __name__ == "__main__":
    main()

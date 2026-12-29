#!/usr/bin/env python3
"""Rung 6. Build all four tools and two freestanding C programs from pinned sources.

    LLVM_BIN=... python3 tests/trophies/toolchain.py build/npkmake [DIRECTORY_WITH_REPOS]

The default source directory is populated by tests/corpus/fetch.sh --toolchain.
With sibling clones, pass .. instead. Only committed sources are read.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "tests/corpus"
FIXTURES = Path(__file__).with_name("toolchain")
PROGRAMS = {"bin/npkc", "bin/npkasm", "bin/npkld", "bin/npkcee", "bin/npkcee_core"}
SEEDS = {"seed/npkc", "seed/npkld", "llvm/opt", "llvm/llc"}


def need(ok, message):
    if not ok:
        raise SystemExit(f"Rung 6 failed: {message}")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(work, repos, llvm):
    shutil.copytree(FIXTURES, work)
    nitpick = ROOT / ".nitpick"
    pin = tomllib.loads((ROOT / "tests/tools.toml").read_text())["nitpick"]
    seed_ir = nitpick / "build/npkc.ll"
    need(seed_ir.is_file() and digest(seed_ir) == pin["npkc_ll_sha256"],
         "unexpected Nitpick seed. Run scripts/toolchain.sh first")
    pins = tomllib.loads((CORPUS / "toolchain.toml").read_text())
    for name, source in {"nitpick": pin, **pins}.items():
        dest = work / name
        dest.mkdir()
        repo = nitpick if name == "nitpick" else repos / name
        paths = ["src", "lib", "runtime/npkrt.ll"] if name == "nitpick" else ["src"]
        archive = subprocess.run(["git", "-C", repo, "archive", source["commit"], *paths], capture_output=True)
        setup = "scripts/toolchain.sh" if name == "nitpick" else "tests/corpus/fetch.sh --toolchain"
        need(archive.returncode == 0, f"{name} at {source['commit']} unavailable. Run {setup}")
        subprocess.run(["tar", "-xf", "-"], cwd=dest, input=archive.stdout, check=True)
        if name != "nitpick":
            (dest / ".nitpick").symlink_to(work / "nitpick")
        print(name, source["commit"])

    (work / "llvm").mkdir()
    for name in ("opt", "llc"):
        (work / "llvm" / name).symlink_to(llvm / name)
    (work / "seed").mkdir()
    (work / "seed/npkc").symlink_to(nitpick / "build/npkc")
    # Break the linker's bootstrap cycle before measuring the build. The
    # ordinary builder checks LLVM and uses ld.lld for this seed alone.
    subprocess.run([ROOT / "scripts/build.sh", work / "npkld/src/npkld.npk", work / "seed/npkld"],
                   check=True, timeout=600)
    for name in ("seed/npkc", "seed/npkld"):
        print(name, digest(work / name))
    tools = sorted(SEEDS) + sorted("nitpick/lib/" + p.name for p in (work / "nitpick/lib").glob("*.npk"))
    (work / "npkmake.tools").write_text("".join(f"{digest(work / p)}  {p}\n" for p in tools))


def build(make, work, strace):
    # Follow both launchers (/proc/self/exe) and the compiler driver's children.
    # Per-process logs keep concurrent exec calls from interleaving.
    with tempfile.TemporaryDirectory(dir=work) as t:
        trace = Path(t) / "jobs.json"
        cmd = [strace, "-ff", "-qq", "-s", "4096", "-e", "trace=execve,execveat", "-e", "signal=none",
               "-o", Path(t) / "exec", make, "-j4", "--strict-tools", f"--trace-file={trace}"]
        r = subprocess.run(cmd, cwd=work, env={"PATH": str(work / "llvm"), "LC_ALL": "C", "HOME": str(work)},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1200)
        need(r.returncode == 0, f"build exited {r.returncode}\n{r.stdout}\n{r.stderr}")
        launched = Counter()
        for log in Path(t).glob("exec.*"):
            for line in log.read_text().splitlines():
                match = re.match(r'^execve\("([^"]+)",', line)
                need(match, f"unexpected process trace: {line}")
                path = match[1]
                if path == "/proc/self/exe":
                    continue
                if path == str(make):
                    launched["npkmake"] += 1
                    continue
                name = str(Path(path).relative_to(work)) if Path(path).is_relative_to(work) else path
                need(name in SEEDS | PROGRAMS, f"unexpected program: {line}")
                launched[name] += 1
        need(launched["npkmake"] == 1, f"missing npkmake execution: {launched}")
        print("exec:", ", ".join(f"{name} x{n}" for name, n in sorted(launched.items())))
        return Counter(e["name"] for e in json.loads(trace.read_text())), launched


def check(make, work, strace):
    def expect(targets, total, embedded):
        jobs, launched = build(make, work, strace)
        need(jobs == Counter(targets), f"expected {sorted(targets)}, got {jobs}")
        for name, code in (("sum", total), ("embed", embedded)):
            result = subprocess.run([work / name], cwd=work, timeout=5)
            need(result.returncode == code, f"{name} returned {result.returncode}, expected {code}")
        return launched

    first = {name + suffix for name in PROGRAMS for suffix in ("", ".ll", ".o")}
    first.update(["build/npkrt.o", "bias.bin", "start.o", "sum.o", "embed.o", "sum", "embed"])
    launched = expect(first, 47, 67)
    # Only the bootstrap compiler and linker may use seeds. Both driver
    # calls must reach the new core, and the new linker must link both apps.
    expected = {"npkmake": 1, "seed/npkc": 2, "seed/npkld": 1, "bin/npkc": 3,
                "bin/npkasm": 2, "bin/npkcee": 2, "bin/npkcee_core": 2, "bin/npkld": 6,
                "llvm/llc": 8, "llvm/opt": 3}
    need(launched == expected, f"expected {expected}, got {launched}")
    need(expect([], 47, 67) == {"npkmake": 1}, "idle build launched a tool")

    # The binary produced by one assembler job is read by the next one.
    (work / "bias.asm").write_text("db 3\n")
    expect(["bias.bin", "start.o", "sum", "embed"], 48, 68)
    (work / "exit.inc").write_text("%define SYS_EXIT 60 ; same code\n")
    expect(["start.o"], 48, 68)
    (work / "limit.h").write_text("#define LIMIT 10\n")
    expect(["sum.o", "sum"], 58, 68)
    (work / "data.txt").write_text("B\n")
    expect(["embed.o", "embed"], 58, 69)
    need(expect([], 58, 69) == {"npkmake": 1}, "last build launched a tool")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("npkmake", type=Path)
    parser.add_argument("repos", type=Path, nargs="?", default=CORPUS / "cache")
    args = parser.parse_args()
    need(os.environ.get("LLVM_BIN"), "set LLVM_BIN and run scripts/toolchain.sh first")
    strace = shutil.which("strace")
    need(strace, "strace is required to check the programs launched")
    make = args.npkmake.resolve()
    print("npkmake", digest(make))
    with tempfile.TemporaryDirectory(prefix="npkmake-tools-") as t:
        work = Path(t) / "build"
        prepare(work, args.repos.resolve(), Path(os.environ["LLVM_BIN"]).resolve())
        check(make, work, strace)
    print("Rung 6 passed with npkc, npkasm, npkcee and npkld, two C programs and four incremental edits")


if __name__ == "__main__":
    main()

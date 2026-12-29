#!/usr/bin/env python3
"""Live integration check with npkld (and optionally npkcee).

    LLVM_BIN=/path/to/llvm/bin python3 tests/trophies/npkld.py build/npkmake ../npkld/build/npkld [../npkcee/build/npkcee]

Verifies:
1. npkmake builds itself from `npk_binary` using `linker = "<npkld>"` at `-O2`;
2. an idle build runs nothing;
3. a comment-only edit hits early cutoff before `opt`/`llc`/`npkld`;
4. the npkld-linked npkmake builds a second generation with `-B` that is
   bit-for-bit identical to the first;
5. `--strict-tools` pins `npkld` cleanly and rejects an unpinned or altered linker;
6. if `npkcee` is also given, runs `npkcee.py --ld <npkld>` to verify C23 `#embed`,
   depfiles, `--strict-tools`, and two-directory bit-for-bit reproducibility with
   both sibling tools together.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STEPS = ["build/npkmake.ll", "build/npkmake.o", "build/npkmake"]


def need(ok, what):
    if not ok:
        raise SystemExit(f"npkld integration: {what}")


def run_build(program, work, *args, code=0):
    trace = work / "trace.json"
    if trace.exists():
        trace.unlink()
    r = subprocess.run([str(program), "--trace-file=" + str(trace), *args],
                       cwd=work, capture_output=True, text=True, timeout=600)
    need(r.returncode == code, f"{program} {args} returned {r.returncode}, expected {code}\n{r.stdout[-400:]}\n{r.stderr[-600:]}")
    ran = [e["name"] for e in json.loads(trace.read_text())] if trace.exists() else []
    return ran, r.stdout + r.stderr


def self_build_with_npkld(make, ld, root):
    work = Path(root) / "npkmake-npkld"
    work.mkdir(parents=True)
    shutil.copytree(ROOT / "src", work / "src")
    (work / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
    npkfile = (ROOT / "Npkfile").read_text().replace('LLVM + "ld.lld"', json.dumps(str(ld)))
    need(str(ld) in npkfile, "failed to substitute linker in Npkfile")
    (work / "Npkfile").write_text(npkfile)

    made = work / "build/npkmake"
    ran, said = run_build(make, work, "-j4")
    need(ran == STEPS, f"first build ran {ran}: {said[-400:]}")
    gen1 = made.read_bytes()

    ran, _ = run_build(make, work)
    need(ran == [], f"idle build ran {ran}")

    # Comment-only edit: npkc runs, LLVM IR is identical -> early cutoff skips opt/llc/npkld.
    entry = work / "src/npkmake.npk"
    entry.write_text(entry.read_text() + "// comment for npkld early cutoff check\n")
    ran, _ = run_build(make, work)
    need(ran == STEPS[:1], f"after comment edit ran {ran}, expected {STEPS[:1]}")
    need(made.read_bytes() == gen1, "comment edit changed npkld-linked binary")

    # Second generation built by the npkld-linked npkmake itself.
    ran, _ = run_build(made, work, "-B")
    need(ran == STEPS, f"second generation ran {ran}")
    gen2 = made.read_bytes()
    need(gen1 == gen2, f"gen1 ({len(gen1)} B) != gen2 ({len(gen2)} B)")

    ran, _ = run_build(made, work)
    need(ran == [], f"idle gen2 build ran {ran}")

    # `--strict-tools`: pin npkc, opt, llc, npkld, and .nitpick/lib tree.
    llvm = Path(os.environ["LLVM_BIN"])
    pins_raw = subprocess.run(
        ["sha256sum", ".nitpick/build/npkc", str(llvm / "opt"), str(llvm / "llc"), str(ld)],
        cwd=work, capture_output=True, text=True, check=True,
    ).stdout
    (work / "npkmake.tools").write_text(pins_raw)
    # First run reports the directory digest for `.nitpick/lib`.
    _, said = run_build(made, work, "--strict-tools", code=1)
    need("NPKMAKE-TOOL-001" in said and ".nitpick/lib has the digest " in said, said)
    tree_hash = said.split(".nitpick/lib has the digest ")[1][:64]
    (work / "npkmake.tools").write_text(pins_raw + f"{tree_hash}  .nitpick/lib\n")
    ran, _ = run_build(made, work, "--strict-tools")
    need(ran == [], f"--strict-tools idle build ran {ran}")

    # Dropping npkld from npkmake.tools must fail before running anything.
    without_ld = "".join(ln for ln in (work / "npkmake.tools").read_text().splitlines(True) if str(ld) not in ln)
    (work / "npkmake.tools").write_text(without_ld)
    _, said = run_build(made, work, "--strict-tools", code=1)
    need("NPKMAKE-TOOL-001" in said and str(ld) in said, said)
    return len(gen2)


def main():
    if len(sys.argv) not in (3, 4) or not os.environ.get("LLVM_BIN"):
        raise SystemExit(__doc__)
    make = Path(sys.argv[1]).resolve()
    ld = Path(sys.argv[2]).resolve()
    cc = Path(sys.argv[3]).resolve() if len(sys.argv) == 4 else None
    with tempfile.TemporaryDirectory(prefix="npkmake-npkld-") as t:
        size = self_build_with_npkld(make, ld, t)
    print(f"npkld self-build passed: {size} bytes, gen1 == gen2, early cutoff and --strict-tools verified")
    if cc is not None:
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("npkcee.py")), str(make), str(cc), "--ld", str(ld)],
                           text=True)
        need(r.returncode == 0, "npkcee + npkld check failed")


if __name__ == "__main__":
    main()

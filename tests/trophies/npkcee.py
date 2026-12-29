#!/usr/bin/env python3
"""Live companion to the checked-in AT-10 fixtures.

    python3 tests/trophies/npkcee.py build/npkmake ../npkcee/build/npkcee [--ld PATH]

Build a C23 program in two directories, then change only what the depfile
names. Use GNU as and ld (or `--ld PATH`, e.g. ../npkld/build/npkld) in place
of LLVM's assembler and linker.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DATA = "data #$.bin"
SOURCE = '''#include "value.h"
const unsigned char data[] = {
#embed "data #$.bin"
};
int main(void) { return VALUE + data[0]; }
'''


def need(ok, what):
    if not ok:
        raise SystemExit(f"npkcee integration: {what}")


def build(make, cc, work, ld="/usr/bin/ld"):
    work.mkdir()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work), "LC_ALL": "C"}

    def run(*args, code=0):
        r = subprocess.run(args, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        need(r.returncode == code, f"{args} returned {r.returncode}, expected {code}\n{r.stdout}{r.stderr}")
        return r.stdout if code == 0 else r.stdout + r.stderr

    (work / "main.c").write_text(SOURCE)
    header, data = work / "value.h", work / DATA
    header.write_text("#define VALUE 3\n")
    data.write_bytes(b"\x04")
    command = [cc, "-std=c23", "-g", f"-ffile-prefix-map={work}=.", "-fno-integrated-as",
               "--as-path=/usr/bin/as", f"--ld-path={ld}", "-MMD", "-MP", "-MF", "app.d", "-MQ", "app", "main.c", "-o", "app"]
    report = run(*command, "-print-programs")
    tools = dict(line.split(": ", 1) for line in report.splitlines())
    need(list(tools) == ["npkcee_core", "opt", "llc", "assembler", "linker"], report)
    need(tools["assembler"] == "/usr/bin/as" and tools["linker"] == ld, report)

    def words(values):
        return json.dumps(values, ensure_ascii=False).replace("$", "\\$")

    (work / "Npkfile").write_text('rule "app" : ["main.c"] {\n    depfile = "app.d"\n'
                                 f'    tools = {words(list(tools.values()))}\n    run {words(command)}\n}}\n')
    pins = work / "npkmake.tools"
    pins.write_text(run("sha256sum", cc, *tools.values()))

    def expect(reason, value):
        said = run(make, "--strict-tools", "--explain")
        need(f"explain: app: {reason}" in said, said)
        run("./app", code=value)

    expect("NoRecord", 7)
    first = (work / "app").read_bytes()
    expect("UpToDate", 7)
    # Even a same-size edit with the old mtime must change the program.
    stamp = data.stat().st_mtime_ns
    data.write_bytes(b"\x05")
    os.utime(data, ns=(stamp, stamp))
    expect("DiscoveredInputChanged", 8)
    header.write_text("#define VALUE 4\n")
    expect("DiscoveredInputChanged", 9)
    expect("UpToDate", 9)
    pins.write_text(run("sha256sum", cc, *(p for role, p in tools.items() if role != "assembler")))
    said = run(make, "--strict-tools", code=1)
    need("NPKMAKE-TOOL-001: /usr/bin/as " in said, said)

    # The same compiler output as an include. Without the -MP rule a
    # missing file would be an error (2) instead of making app due (1).
    (work / "Makefile").write_text("app: main.c\n\ttrue\ninclude app.d\n")
    run(make, "-f", "Makefile", "-q")
    data.unlink()
    run(make, "-f", "Makefile", "-q", code=1)
    return first


if __name__ == "__main__":
    args = sys.argv[1:]
    ld = "/usr/bin/ld"
    if len(args) == 4 and args[2] == "--ld":
        ld = str(Path(args[3]).resolve())
        args = args[:2]
    elif len(args) != 2:
        raise SystemExit(__doc__)
    make, cc = (str(Path(p).resolve()) for p in args)
    with tempfile.TemporaryDirectory(prefix="npkmake-cee-") as t:
        a, b = (build(make, cc, Path(t) / name, ld=ld) for name in ("one", "another"))
        need(a == b, "the two builds with mapped paths differ")
    print(f"npkcee passed ({Path(ld).name}): #embed, header edits, -MP, tool pins and identical builds in two directories")

#!/usr/bin/env python3
"""Regenerate the compiler output used by tests/depfiles.py.

    python3 tests/depfiles/make.py                        # GCC and Clang
    python3 tests/depfiles/make.py --npkcee ../npkcee     # a built checkout
    python3 tests/depfiles/make.py --npkasm ../npkasm PROGRAM

The regular tests read the checked-in files. made-by.txt records their origins.
"""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
NAMES = json.loads((HERE / "names.json").read_text())
WAYS = {
    "md": ["-MD", "-MF", "x.d"],
    "mmd-mp": ["-MMD", "-MP", "-MF", "x.d"],
    "mt": ["-MMD", "-MF", "x.d", "-MT", "o.o x.d"],
    "mt-space": ["-MMD", "-MF", "x.d", "-MT", "my out.o"],
    "mq": ["-MMD", "-MF", "x.d", "-MQ", "my $out#.o"],
    "two": ["-MMD", "-MP", "-MF", "x.d", "-MT", "o.o", "-MQ", "p q.o"],
}


def generate(cc):
    ways = {k: [*opts, "-c", "m.c", "-o", "o.o"] for k, opts in WAYS.items()}
    if cc.name == "npkcee":
        # These two also make valid Makefile includes, without the full set
        # of awkward names (some of which have a meaning of their own in make).
        ways["m"] = ["-M", "-MF", "x.d", "m.c"]
        ways["mm-mp"] = ["-MM", "-MP", "-MF", "x.d", "m.c"]
    for way, options in ways.items():
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "dep"
            (d / "d").mkdir(parents=True)
            names = NAMES if way in WAYS else ["plain.h"]
            for n in names:
                (d / n).write_text("")
            source = "".join(f'#include "{n}"\n' for n in names)
            if cc.name == "npkcee":
                (d / "data #$.bin").write_bytes(b"\0\xff")
                source += 'unsigned char data[] = {\n#embed "data #$.bin"\n};\n'
                options = ["-std=c23", *options]
            (d / "m.c").write_text(source + "int x;\n")
            subprocess.run([cc, *options], cwd=d, check=True)
            (HERE / f"{cc.name}-{way}.d").write_bytes((d / "x.d").read_bytes())


def generate_asm(npkasm):
    """The same names as %include files, and one that incbin reads. There's no -MMD."""
    ways = {k: [o for o in opts if o != "-MMD"] + ["-MD"] * ("-MMD" in opts) for k, opts in WAYS.items()}
    ways = {k: [*opts, "-f", "elf64", "m.asm", "-o", "o.o"] for k, opts in ways.items()} | {"m": ["-M", "-MF", "x.d", "m.asm"]}
    for way, options in ways.items():
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "dep"
            (d / "d").mkdir(parents=True)
            names = NAMES if way in WAYS else ["plain.h"]
            for n in names:
                (d / n).write_text("")
            (d / "data #$.bin").write_bytes(b"\0\xff")
            (d / "m.asm").write_text("".join(f'%include "{n}"\n' for n in names) + 'section .rodata\nincbin "data #$.bin"\n')
            subprocess.run([npkasm, *options], cwd=d, check=True)
            (HERE / f"npkasm-{way}.d").write_bytes((d / "x.d").read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--npkcee", type=Path, metavar="CHECKOUT")
    parser.add_argument("--npkasm", type=Path, nargs=2, metavar=("CHECKOUT", "PROGRAM"))
    args = parser.parse_args()
    checkout = args.npkcee
    versions = HERE / "made-by.txt"
    previous = versions.read_text().splitlines()
    if args.npkasm:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=args.npkasm[0], text=True).strip()
        generate_asm(args.npkasm[1].resolve())
        lines = [v for v in previous if not v.startswith("npkasm ")] + ["npkasm " + commit]
    elif checkout:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
        generate(checkout.resolve() / "build/npkcee")
        lines = [v for v in previous if not v.startswith("npkcee ")] + ["npkcee " + commit]
    else:
        lines = []
        for cc in ("gcc", "clang"):
            lines.append(subprocess.check_output([cc, "--version"], text=True).splitlines()[0])
            generate(Path(cc))
        lines += [v for v in previous if v.startswith(("npkcee ", "npkasm "))]
    versions.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()

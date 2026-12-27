#!/usr/bin/env python3
"""Has GCC and Clang write the depfiles that tests/depfiles.py reads.

    tests/depfiles/make.py

They're kept in the repository, so that the tests need neither compiler. The
first line of `made-by.txt` names the versions.
"""
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
NAMES = ["plain.h", "a b.h", " lead.h", "two  sp.h", "h#sh.h", "#.h", "do$lar.h", "$$.h", "per%cent.h", "co:lon.h", "back\\slash.h", "bs\\ sp.h", "tw\\\\ o.h",
         "ta\tb.h", "bs\\#.h", "\u00fc\u4e2d.h", "semi;.h", "pi|pe.h", "eq=x.h", "am&p.h", "st*r.h", "q?.h", "[br].h", "quo'te.h", "./dot.h",
         "d//dd.h", "../dep/up.h", "end\\.h", "~t.h", "x" * 90 + ".h"]
WAYS = {
    "md": ["-MD", "-MF", "x.d"],
    "mmd-mp": ["-MMD", "-MP", "-MF", "x.d"],
    "mt": ["-MMD", "-MF", "x.d", "-MT", "o.o x.d"],
    "mt-space": ["-MMD", "-MF", "x.d", "-MT", "my out.o"],
    "mq": ["-MMD", "-MF", "x.d", "-MQ", "my $out#.o"],
    "two": ["-MMD", "-MP", "-MF", "x.d", "-MT", "o.o", "-MQ", "p q.o"],
}

said = []
for cc in ("gcc", "clang"):
    said.append(subprocess.run([cc, "--version"], capture_output=True, text=True, check=True).stdout.split("\n")[0])
    for way, options in WAYS.items():
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "dep"
            (d / "d").mkdir(parents=True)
            for n in NAMES:
                (d / n).write_text("")
            (d / "m.c").write_text("".join(f'#include "{n}"\n' for n in NAMES) + "int x;\n")
            subprocess.run([cc, *options, "-c", "m.c", "-o", "o.o"], cwd=d, check=True)
            (HERE / f"{cc}-{way}.d").write_bytes((d / "x.d").read_bytes())
(HERE / "made-by.txt").write_text("\n".join(said) + "\n")
(HERE / "names.json").write_text(json.dumps(NAMES, indent=1) + "\n")

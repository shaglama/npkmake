"""AT-10: depfiles (doc 01 section 3).

tests/depfiles/make.py asks GCC, Clang, npkcee and npkasm to write the fixtures. The
reader has to recover the included files and the one used by #embed or incbin.
CASES are additional texts written here.
"""
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).parent / "depfiles"
ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C"}
NAMES = json.loads((HERE / "names.json").read_text())

# What each compiler does to a name before it writes it, tried with these versions
CHANGED = {
    "gcc": {},
    "npkcee": {},
    # npkasm doesn't double a backslash before a space, so it reads as the space's escape
    "npkasm": {"bs\\ sp.h": ["bs\\", "sp.h"], "tw\\\\ o.h": ["tw\\ o.h"]},
    # Clang writes every backslash as a slash, and a TAB without its escape
    "clang": {n: [n.replace("\\", "/")] for n in NAMES if "\\" in n} | {"ta\tb.h": ["ta", "b.h"]},
}
OUTPUTS = {"md": ["o.o"], "mmd-mp": ["o.o"], "mt": ["o.o"], "mt-space": ["my out.o"], "mq": ["my $out#.o"], "two": ["o.o", "p q.o"]}

# (text, outputs, the names, or the line and a part of the message)
CASES = [
    ("o: a b\n", ["o"], ["a", "b"]),
    ("o: b a b ./a a//c\n", ["o"], ["a", "a/c", "b"]),
    ("o:", ["o"], []),
    ("o:\n", ["o"], []),
    ("\n\no : a", ["o"], ["a"]),
    ("o: a \\\n b\\\n\tc\n", ["o"], ["a", "b", "c"]),
    ("o: a \\\r\n b\r\n", ["o"], ["a", "b"]),
    ("o:\\\n a\n", ["o"], ["a"]),
    ("o \\\n : a\n", ["o"], ["a"]),
    ("./o: a\n", ["o"], ["a"]),
    ("o: a\\ b\n", ["o"], ["a b"]),
    ("o: a\\\\ b\n", ["o"], ["a\\", "b"]),
    ("o: a\\\\\\ b\n", ["o"], ["a\\ b"]),
    ("o: a\\\\\\\\ b\n", ["o"], ["a\\\\", "b"]),
    ("o: C:\\inc\\x.h a\\b\n", ["o"], ["C:\\inc\\x.h", "a\\b"]),
    ("C:/o: C:/a\n", ["C:/o"], ["C:/a"]),
    ("o: a$$b $x $\n", ["o"], ["$", "$x", "a$b"]),
    ("o: a#b\\#c\n", ["o"], ["a#b#c"]),
    ("o: \xff\x80\n", ["o"], ["\xff\x80"]),
    ("o x.d: a\n", ["o"], ["a"]),              # the depfile itself, as many rules write it
    ("o p: a\n", ["o", "p"], ["a"]),
    ("o: a\np: b\n", ["o", "p"], ["a", "b"]),
    ("o: a\n\na:\nb c:\n", ["o"], ["a"]),       # the lines of -MP
    ("o: ../a a/../b\n", ["o"], ["../a", "a/../b"]),
    # npkcee's form: a line's end after 76 columns, one space, and empty lines before -MP's
    ("o.o: m.c a\\ b.h h\\#.h d$$.h ta\\\tb.h \\\n " + "x" * 80 + ".h\n\na\\ b.h:\n\nh\\#.h:\n", ["o.o"], ["a b.h", "d$.h", "h#.h", "m.c", "ta\tb.h", "x" * 80 + ".h"]),
    ("", ["o"], (1, "without a rule")),
    ("\n \n", ["o"], (1, "without a rule")),
    ("o a b\n", ["o"], (1, "no colon")),
    ("o: a\nb c\n", ["o"], (2, "no colon")),
    ("o:a\n", ["o"], (1, "no colon")),
    (": a\n", ["o"], (1, "no target")),
    ("p: a\n", ["o"], (1, "speaks of p,")),
    ("o: a\n\np: b\n", ["o"], (3, "speaks of p,")),
    ("o: a \\\n b\np: b\n", ["o"], (3, "speaks of p,")),
    ("my out.o: a\n", ["my out.o"], (1, "-MQ writes it")),
    ("o: a\0b\n", ["o"], (1, "NUL")),
]


def read(program, path, outputs):
    r = subprocess.run([program, path.name, *(o.encode("latin-1", "ignore") if o.isascii() else o for o in outputs)], cwd=path.parent, env=ENV,
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return r.returncode, r.stdout


def run_all(program, reader, gnu, root):
    """`reader` is tests/makefiles.py: in a Makefile the same files must be read as GNU Make reads them."""
    root.mkdir(parents=True)
    n, bad = 0, []

    def due(name, text, outputs, want):
        nonlocal n
        n += 1
        (root / "x.d").write_bytes(text)
        code, out = read(program, root / "x.d", outputs)
        if isinstance(want, tuple):
            line, part = want
            good = code == 1 and out.decode().startswith(f"{line} ") and part in out.decode()
        else:
            good = (code, out) == (0, b"".join(w + b"\0" for w in sorted(set(want))))
        if not good:
            bad.append((name, want, (code, out)))

    texts = []
    for cc, changed in CHANGED.items():
        ways = OUTPUTS
        if cc == "npkcee":
            ways = OUTPUTS | {"m": ["m.o"], "mm-mp": ["m.o"]}
        if cc == "npkasm":        # the last of -MT and -MQ counts, and -M drops the .o
            ways = OUTPUTS | {"m": ["m"], "two": ["p q.o"]}
        for way, outputs in ways.items():
            text = (HERE / f"{cc}-{way}.d").read_bytes()
            texts.append("a.o: m.c\n\ttrue\n" + text.decode())
            names = ["plain.h"] if way in ("m", "mm-mp") else NAMES
            want = [x for h in names for x in changed.get(h, [h])] + ["m.asm" if cc == "npkasm" else "m.c"]
            if cc in ("npkcee", "npkasm"):
                want.append("data #$.bin")
            if way == "md" and cc == "gcc":
                want.append("/usr/include/stdc-predef.h")
            want = [re.sub("/+", "/", re.sub(r"^\./", "", x)).encode() for x in want]
            if way == "mt-space":
                want = (1, "-MQ writes it")
            due(f"{cc}-{way}", text, outputs, want)
    for text, outputs, want in CASES:
        due(text, text.encode("latin-1"), outputs, want if isinstance(want, tuple) else [w.encode("latin-1") for w in want])

    with open(root / "x.d", "wb") as f:           # a hole, so it takes no room on the disk
        f.truncate((64 << 20) + 1)
    for path, want in (("x.d", b"1 a depfile of more than 64 MiB"), ("gone.d", b"0 the recipe didn't write its depfile"), (".", b"0 a depfile that can't be read")):
        n += 1
        r = subprocess.run([program, path, "o"], cwd=root, env=ENV, capture_output=True, timeout=60)
        if (r.returncode, r.stdout) != (1, want):
            bad.append((path, want, (r.returncode, r.stdout)))

    k, differ = reader.run_all(*gnu, root / "make", texts)
    return n, k, bad + [(t[:60], d, "in a Makefile") for t, d in differ]

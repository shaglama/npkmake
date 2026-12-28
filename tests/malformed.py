#!/usr/bin/env python3
"""AT-23: damaged Makefiles, Npkfiles, depfiles and state files.

    tests/malformed.py NPKMAKE [COUNT] [SEED]

Good files, most of them from the other tests, are changed at random: bytes are
turned, pieces taken out, doubled or moved, parts of another file and words of the
grammar put in. npkmake has to end by itself within 5 seconds and 512 MiB, and not
with exit 3, which says that something in it is wrong, and not by a signal. What it
answers is another test's question, but for a state file: a build never fails for it.
Some files ask for millions of lines, one for each of two thousand times two thousand
circles, and GNU Make writes them too. One that has written 32 MiB when its time is
over gets a minute, and has to end in that.

So that a changed file can't start a command, Makefiles run with `-n`, with a SHELL
that does nothing, and with a PATH in which there's nothing. What's left is a file
that `$(file)` or a shell's `>` writes, and that's below the test's own directory.

One in two state files gets a right digest again after the change, or nothing behind
the digest's check would ever be read.
"""
import hashlib
import os
import random
import resource
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
SECONDS, MEMORY = 5, 512 << 20
MUCH, LONGER = 32 << 20, 60
KINDS = ("makefile", "npkfile", "depfile", "state")
WORDS = {
    "makefile": ["$(", ")", "${", "}", "$", "$$", "%", ":", "::", "&:", "|", "=", ":=", "+=", "?=", "!=", "::=", ":::=", "\\", "\\\n", "\t", "\n", " ", "#", ";", ",", "'", '"',
                 "define x\n", "endef\n", "ifeq (", "ifneq '", "ifdef ", "else\n", "else ifeq (a,a)\n", "endif\n", "include ", "-include ", "override ", "export ", "unexport ",
                 "private ", "undefine ", "vpath % ", ".PHONY:", ".SECONDEXPANSION:\n", ".ONESHELL:\n", ".RECIPEPREFIX = ", ".SUFFIXES:", ".WAIT", ".DEFAULT:", ".INTERMEDIATE:",
                 "$(eval ", "$(call ", "$(foreach ", "$(let ", "$(if ", "$(or ", "$(and ", "$(word ", "$(wordlist ", "$(patsubst ", "$(subst ", "$(filter ", "$(sort ", "$(intcmp ",
                 "$(value ", "$(origin ", "$(wildcard ", "$(info ", "$(error ", "$(shell ", "$(abspath ", "$(realpath ", "$@", "$<", "$^", "$?", "$*", "$(@D)", "a", "b", "all",
                 "0", "-1", "9223372036854775807", "9223372036854775808", "99999999999999999999999", "MAKEFLAGS", "MAKEFILE_LIST", "VPATH"],
    "npkfile": ["rule ", "let ", "default ", "npk_binary ", "run ", "shell ", "glob(", "env(", "tools = ", "env = ", "cwd = ", "depfile = ", "order_only = ", "outside = ", "@phony",
                "@precious", "true", "false", "[", "]", "{", "}", "(", ")", ":", ":=", "=", "+", ",", '"', "\\", "\\\"", "\\n", "${", "$", "#", "\n", " ", "**", "*", "?", "[a-", "..", "/",
                "a", "all", "elide = true", 'opt = "-O2"'],
    "depfile": [":", " ", "\\", "\\\n", "\n", "$$", "$", "\\ ", "\\#", "#", "%", "a.h", "out.d", "/", "..", "\t", "\r\n", "x:", "::", "\\\\"],
    "state": ["\0", "\1", "\2", "\7", "\x08", "\t", "\xff", "\xff\xff\xff\xff", "\xff\xff\xff\x7f", "\0\0\0\0", "\0\0\0\x80", "\0\0\0\x01", "NPKTRC01", "a"],
}


def texts(kind):
    """The good files."""
    if kind == "makefile":
        import makefiles
        import makeruns
        import remake
        out = [c if isinstance(c, str) else c[0] for c in makefiles.CASES + makeruns.CASES + remake.CASES]
        # one that sets the shell, or that reads something without an end, isn't for this
        return [t for t in out if t and "SHELL" not in t and "/dev" not in t and "/proc" not in t and len(t) < 20000]
    if kind == "npkfile":
        import npkfiles
        return [c[0] for c in npkfiles.GOOD + npkfiles.BAD if len(c[0]) < 20000]
    import depfiles
    return [c[0] for c in depfiles.CASES] + [p.read_text(errors="surrogateescape") for p in sorted(depfiles.HERE.glob("*/*.d"))]


def changed(x, data, others, words):
    """The bytes with one to six changes."""
    b = bytearray(data)
    for _ in range(x.choice((1, 1, 1, 2, 3, 6))):
        n = len(b)
        i = x.randrange(n + 1)
        j = min(n, i + x.choice((1, 1, 2, 4, 16, 64, 1000)))
        how = x.randrange(8)
        if how == 0 and n:
            b[min(i, n - 1)] = x.randrange(256)
        elif how == 1:
            del b[i:j]
        elif how == 2:
            b[i:i] = b[i:j] * x.choice((1, 1, 2, 50, 1000))
        elif how == 3:
            k = x.randrange(n + 1)
            piece = b[i:j]
            del b[i:j]
            b[k:k] = piece
        elif how == 4:
            o = x.choice(others)
            k = x.randrange(len(o) + 1)
            b[i:i] = o[k:k + x.choice((5, 50, 500))]
        elif how == 5:
            del b[i:]
        else:
            b[i:i] = x.choice(words) * x.choice((1, 1, 1, 1, 2, 20, 3000))
    return bytes(b[:300000])


def limits():
    """For this process and all that it starts."""
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))


def good_state(program, d, env):
    """A small project after its build, whose state file has every kind of field."""
    (d / "Npkfile").write_text(
        'rule "o" : ["m"] { depfile = "o.d" shell "cat m > o; echo \'o: h g\' > o.d" }\n'
        'rule ["m", "m2"] : ["i"] { tools = ["t"] shell "cat i > m; cat i > m2" }\ndefault ["o"]\n')
    for f in "ihgt":
        (d / f).write_text(f + "\n")
    subprocess.run([program], cwd=d, env=env, check=True, capture_output=True)
    return (d / ".npkmake/state").read_bytes()


def ended(command, d, env, limit):
    try:
        r = subprocess.run(command, cwd=d, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
        return r.returncode, r.stderr
    except subprocess.TimeoutExpired as e:
        return "too long", e.stderr or b""


def some(program, root, kind, seed, count):
    """Runs `count` changed files of a kind; gives back how it ended, and what was wrong."""
    limits()
    x = random.Random(f"{kind} {seed}")
    d = Path(root) / f"{kind}-{seed}"
    (d / "nothing").mkdir(parents=True)
    env = {"PATH": str(d / "nothing"), "HOME": str(d), "LC_ALL": "C"}
    real = {"PATH": "/usr/bin:/bin", "HOME": str(d), "LC_ALL": "C"}
    words = [w.encode("latin-1") for w in WORDS[kind]]
    for f in ("a", "b", "c", "x", "a.c", "b.c", "a.h", "b.h", "m", "inc.mk") if kind != "state" else ():
        (d / f).write_text("" if f == "inc.mk" else f)
    if kind == "state":
        state = good_state(program, d, real)
        good = [state]
    else:
        good = [t.encode(errors="surrogateescape") for t in texts(kind)]
    ends, bad = Counter(), []
    for i in range(count):
        data = changed(x, x.choice(good), good, words)
        if kind == "makefile":
            name = d / "Makefile"
            command = [program, "-n", "-k", "SHELL=" + str(d / "no-shell"), "-f", "Makefile"]
        elif kind == "npkfile":
            name = d / "Npkfile"
            command = [program, "-n", "-k"]
        elif kind == "depfile":
            # `-n` would read none, so this one runs: a copy, and nothing of the changed text
            name = d / "in.d"
            env = real
            command = [program, "-B"]
            (d / "Npkfile").write_text('rule "o" : ["in.d"] { depfile = "o.d" run ["cp", "in.d", "o.d"] run ["cp", "in.d", "o"] }\n')
        else:
            name = d / ".npkmake/state"
            command = [program, "-n"]
            if x.random() < .5:
                body = data[32:-32] if len(data) >= 64 else data
                head = bytearray(data[:32].ljust(32, b"\0"))
                if x.random() < .7:
                    head = bytearray(state[:32])
                head[16:24] = len(body).to_bytes(8, "little")
                data = bytes(head) + body
                data += hashlib.sha256(data).digest()
        if kind == "npkfile":
            data = data.replace(b'"/', b'"a/')      # `**` from the root goes through the whole disk, and that's what was asked for
        name.write_bytes(data)
        code, err = ended(command, d, env, SECONDS)
        if code == "too long" and len(err) > MUCH:
            code, err = ended(command, d, env, LONGER)
        err = err[-300:]
        ends[code] += 1
        wrong = code in (3, "too long") or (isinstance(code, int) and (code < 0 or code > 3))
        if kind == "state" and code != 0:
            wrong = True
        if wrong:
            keep = Path(root) / f"wrong-{kind}-{seed}-{i}"
            keep.write_bytes(data)
            bad.append((str(keep), code, err.decode(errors="replace")))
    return kind, ends, bad


def run_all(program, root, count, seed=1, workers=None):
    """`count` files, a quarter of each kind, in parts of 500."""
    program = str(Path(program).resolve())
    ends, bad = {k: Counter() for k in KINDS}, []
    parts = [(k, seed * 1000 + s, min(500, count // 4 - s * 500)) for s in range((count // 4 + 499) // 500) for k in KINDS]
    with ProcessPoolExecutor(workers or max(2, (os.cpu_count() or 2) * 3 // 4)) as pool:
        for f in [pool.submit(some, program, str(root), *p) for p in parts]:
            kind, e, b = f.result()
            ends[kind] += e
            bad += b
    return ends, bad


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 100000
    root = tempfile.mkdtemp(prefix="npkmake-malformed-")
    ends, bad = run_all(sys.argv[1], root, count, int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    for k in KINDS:
        print(f"{k}: {sum(ends[k].values())} files, by exit code {dict(sorted(ends[k].items(), key=str))}")
    for path, code, err in bad[:10]:
        print(f"WRONG: {code} {path}: {err!r}")
    if bad:
        raise SystemExit(f"{len(bad)} files are wrong; they're in {root}")
    import shutil
    shutil.rmtree(root)
    print(f"AT-23  passed: {sum(sum(e.values()) for e in ends.values())} changed files, each within {SECONDS} s and {MEMORY >> 20} MiB")


if __name__ == "__main__":
    main()

"""AT-26: the cache of solver answers (doc 02 section 5.3).

First with a solver of our own, a script that does what the file tells it to,
and counts how often it was started. Then the pinned Z3, on questions that the
pinned compiler wrote about npkmake itself.
"""
import hashlib
import os
import shutil
import struct
import subprocess
import time
import tomllib

# A line `; do COMMAND` in the file is run.
FAKE = '#!/bin/sh\necho run >> calls\nfor f; do :; done\neval "$(sed -n \'s/^; do //p\' "$f")"\n'
LIMIT = 20000


def sha(b):
    return hashlib.sha256(b).digest()


def field(b):
    return struct.pack("<Q", len(b)) + b


def key(text, solver, options):
    """Doc 02 section 5.3, by a program that shares nothing with npkmake."""
    return sha(b"".join(map(field, [b"NPKPRF01", text, sha(solver), struct.pack("<Q", len(options)), *[o.encode() for o in options]])))


def entry(k, code, said):
    b = b"NPKPRF01" + k + struct.pack("<Q", code) + field(said)
    return b + sha(b)


class Place:
    def __init__(self, program, root, name):
        self.program, self.dir, self.name = program, root / name, name
        self.dir.mkdir(parents=True)
        self.write("fake", FAKE, 0o755)

    def write(self, name, data, mode=None):
        p = self.dir / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        if mode:
            p.chmod(mode)

    def kept(self):
        d = self.dir / ".npkmake/proofs"
        return sorted(os.listdir(d)) if d.exists() else []

    def ask(self, files, due, how="kept", options=("-smt2",), calls=None, limit=LIMIT, solver="./fake"):
        """`due` is the list of (how, code, output), or a part of the message."""
        (self.dir / "calls").unlink(missing_ok=True)
        r = subprocess.run([self.program, how, str(limit), solver, *options, "--", *files], cwd=self.dir, capture_output=True,
                           timeout=300, env={"PATH": "/usr/bin:/bin", "FOO": "1"})
        said = (r.stdout + r.stderr).decode(errors="replace")
        started = (self.dir / "calls").read_text().count("run") if (self.dir / "calls").exists() else 0
        if isinstance(due, str):
            self.want(r.returncode == 1 and due in r.stderr.decode(), f"{due!r} is due, and it's {r.returncode} {said!r}")
        else:
            text = "".join(f"{h} {c}\n{o}" for h, c, o in due)
            self.want(r.returncode == 0 and r.stdout.decode() == text, f"{text!r} is due, and it's {r.returncode} {said!r}")
        if calls is not None:
            self.want(started == calls, f"the solver was started {started} times, and {calls} are due")

    def want(self, ok, what):
        if not ok:
            raise SystemExit(f"FAILED: AT-26: {self.name}: {what}")


TWO = "; do echo unsat; echo unknown\n(check-sat)\n(push)\n(check-sat)\n"
TWO_SAID = "unsat\nunknown\n"

# what the solver does for a file with two questions, and a part of the message
NO_ANSWER = [
    ("echo sat", "isn't one answer for each of the 2 questions; it begins: sat"), ("echo sat; echo sat; echo sat", "isn't one answer"),
    ("echo sat; echo maybe", "isn't one answer"), ("echo sat; echo 'sat '", "isn't one answer"), ("echo sat; echo Sat", "isn't one answer"),
    ("echo sat; printf unsat", "isn't one answer"), ("echo sat; echo sat; printf x", "isn't one answer"), ("echo sat; echo; echo sat", "isn't one answer"), (":", "isn't one answer"),
    ("echo '(error \"line 1\")'; echo sat", "it begins: (error"), ("echo no such option >&2", "it begins: no such option"),
    ("echo sat; echo sat; kill -9 $$", "ended by signal 9"), ("echo sat; echo sat; exec sleep 30", "longer than its limit"),
    ("echo sat; echo sat; echo '(check-sat)' >> \"$f\"", "file changed"), ("echo sat; echo sat; echo '#' >> fake", "solver changed"),
]

COUNTS = [
    (1, "(check-sat)"), (1, "( check-sat\n)"), (3, "(check-sat)(check-sat) (push)(check-sat)"), (1, "; (check-sat)\n(check-sat)"),
    (1, '(echo "(check-sat)")(check-sat)'), (1, '(echo "a "" (check-sat) ")(check-sat)'), (1, "(declare-const |(check-sat)| Int)(check-sat)"),
    (1, "(check-sat-assuming (a))(check-sat)"), (1, "(check-satx)(check-sat)"), (1, "(check-sat)(check-sat"), (1, '(check-sat)"(check-sat)'),
]


def fake(program, root):
    n = 0
    c = Place(program, root, "kept")
    c.write("a.smt2", TWO)
    c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], calls=1)
    k = key(TWO.encode(), FAKE.encode(), ["-smt2"])
    c.want(c.kept() == [k.hex()], "the entry's name isn't the key")
    path = c.dir / ".npkmake/proofs" / k.hex()
    good = path.read_bytes()
    c.want(good == entry(k, 0, TWO_SAID.encode()), "the entry's bytes are wrong")
    c.ask(["a.smt2"], [("kept", 0, TWO_SAID)], calls=0)
    c.write("b.smt2", TWO)
    c.ask(["b.smt2", "a.smt2"], [("kept", 0, TWO_SAID)] * 2, calls=0)       # the name isn't in the key
    for o in (["-smt2", "x"], ["x", "-smt2"], ["-smt", "2"], ["-smt2", ""], []):
        c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], options=o, calls=1)
    c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], how="fresh", calls=1)
    c.write("fake", FAKE + "# another\n", 0o755)
    c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], calls=1)
    c.write("fake", FAKE, 0o755)
    c.ask(["a.smt2"], [("kept", 0, TWO_SAID)], calls=0)
    n += 12
    # with --fresh-proofs what's kept isn't believed, and is replaced
    path.write_bytes(entry(k, 0, b"sat\nsat\n"))
    c.ask(["a.smt2"], [("kept", 0, "sat\nsat\n")], calls=0)
    c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], how="fresh", calls=1)
    c.want(path.read_bytes() == good, "--fresh-proofs left the old entry")
    # entries that can't be used
    other = key(TWO.encode(), FAKE.encode(), [])
    fix = lambda b: b + sha(b)  # noqa: E731
    bad = [b"", good[:87], good[:-1], good + b"\0", (c.dir / ".npkmake/proofs" / other.hex()).read_bytes(), entry(k, 0, b"sat\n"),
           entry(k, 0, b"sat\nproved\n"), entry(k, 256, TWO_SAID.encode()), fix(b"NPKPRF02" + good[8:-32]),
           fix(good[:48] + struct.pack("<Q", 13) + good[56:-32])] + [good[:i] + bytes([good[i] ^ 1]) + good[i + 1:] for i in range(0, len(good), 5)]
    for i, b in enumerate(bad):
        c.name = f"entry number {i}"
        path.write_bytes(b)
        c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], calls=1)
        c.want(path.read_bytes() == good, "no good entry was written after it")
    n += 3 + len(bad)

    c = Place(program, root, "no_answer")
    for do, words in NO_ANSWER:
        c.name = f"no_answer, {do}"
        c.write("fake", FAKE, 0o755)
        c.write("a.smt2", f"; do {do}\n(check-sat)(check-sat)\n")
        t = time.monotonic()
        c.ask(["a.smt2"], words, calls=1, limit=500 if "sleep" in do else LIMIT)
        c.want(time.monotonic() - t < 15, "the limit didn't hold")
        c.want(not c.kept(), "what isn't an answer was kept")
    c.name = "no_answer, nothing asked"
    c.write("fake", FAKE, 0o755)
    c.ask([], "there's no file to ask", calls=0)
    c.write("none.smt2", "; (check-sat)\n(push)\n")
    c.ask(["none.smt2"], "none.smt2: the file asks nothing", calls=0)
    c.ask(["gone.smt2"], "gone.smt2: the file isn't there", calls=0)
    c.ask(["none.smt2"], "the solver can't be read", solver="./gone", calls=0)
    c.want(not c.kept(), "something was kept")
    c.write("code.smt2", "; do echo sat; exit 5\n(check-sat)\n")
    c.ask(["code.smt2"], [("asked", 5, "sat\n")], calls=1)
    c.ask(["code.smt2"], [("kept", 5, "sat\n")], calls=0)
    c.write("env.smt2", '; do [ -z "$FOO$HOME" ] && echo sat\n(check-sat)\n')
    c.ask(["env.smt2"], [("asked", 0, "sat\n")], calls=1)
    n += len(NO_ANSWER) + 7

    c = Place(program, root, "counts")
    for i, (k, text) in enumerate(COUNTS):
        c.name = f"counts, {text!r}"
        c.write("a.smt2", f"; do for i in {' '.join('x' * k)}; do echo sat; done\n{text}")
        c.ask(["a.smt2"], [("asked", 0, "sat\n" * k)], calls=1)
    n += len(COUNTS)

    # an answer that can't be kept is still one
    c = Place(program, root, "blocked")
    c.write(".npkmake", "")
    c.write("a.smt2", TWO)
    c.ask(["a.smt2"], [("asked", 0, TWO_SAID)], calls=1)
    # several at once, some with the same question
    c = Place(program, root, "at_once")
    for i in range(12):
        c.write(f"{i}.smt2", TWO + f"; {i % 8}\n")
    ps = [subprocess.Popen([program, "kept", str(LIMIT), "./fake", "--", f"{i}.smt2"], cwd=c.dir, stdout=subprocess.DEVNULL) for i in range(12)]
    c.want([p.wait(timeout=60) for p in ps] == [0] * 12 and len(c.kept()) == 8, f"twelve at once kept {len(c.kept())}, and 8 are due")
    c.want(not [x for x in os.listdir(c.dir / ".npkmake") if ".tmp." in x], "a temporary file stayed")
    c.ask([f"{i}.smt2" for i in range(12)], [("kept", 0, TWO_SAID)] * 12, options=(), calls=0)
    return n + 3


def real(program, root, z3, repo, many=50):
    """The pinned Z3 with Nitpick's own options: the same answers as without the cache, and none asked twice."""
    c = Place(program, root, "real")
    options = tomllib.loads((repo / ".nitpick/nitpick.toml").read_text())["verify"]["z3-options"] + ["-smt2"]
    r = subprocess.run([repo / ".nitpick/build/npkc", "src/npkmake.npk", "-o", c.dir / "x.ll", "--obligations", c.dir / "o"], cwd=repo, capture_output=True, text=True)
    c.want(r.returncode == 0, f"npkc ended with {r.returncode}: {r.stderr}")
    files = [f"o/{x}" for x in sorted(os.listdir(c.dir / "o")) if x.endswith(".smt2") and b"(check-sat)" in (c.dir / "o" / x).read_bytes()]
    files = files[::len(files) // many][:many]
    c.want(len(files) == many, f"there are {len(files)} files, and {many} are due")
    alone = [subprocess.run([z3, *options, f], cwd=c.dir, capture_output=True, text=True, env={}) for f in files]
    due = [(r.returncode, r.stdout) for r in alone]
    c.ask(files, [("asked", *d) for d in due], options=options, solver=z3, limit=300000)
    c.ask(files, [("kept", *d) for d in due], options=options, solver=z3)
    said = "".join(o for _, o in due).split()
    return many, {w: said.count(w) for w in ("unsat", "sat", "unknown")}


def run_all(program, root):
    shutil.rmtree(root, ignore_errors=True)
    return fake(program, root)

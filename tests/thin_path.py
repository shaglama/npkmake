"""AT-25: the thin path's five runs, and the cases around them.

What must run in each case is written here by hand, from doc 02 section 3 and
doc 04 section 3. The jobs keep their own record: each test recipe adds its
name to `jobs` with O_APPEND, so what ran is what the jobs say, and not what
npkmake prints.
"""
import fcntl
import hashlib
import json
import os
import random
import shutil
import signal
import struct
import subprocess
import threading
import time

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C"}

STRIP = """#!/bin/sh
echo strip >> jobs
grep -v '^#' "$1" > "$2"
"""
UPPER = """#!/bin/sh
echo upper >> jobs
tr a-z A-Z < "$1" > "$2"
"""
TWO = """# Two rules: a file without its comments, and that in capitals.
let OUT := "out"

rule "${OUT}/upper.txt" : ["mid/plain.txt"] {
    run ["./upper", "mid/plain.txt", "${OUT}/upper.txt"]
}

rule "mid/plain.txt" : ["in.txt"] {
    run ["./strip", "in.txt", "mid/plain.txt"]
}
"""


def nobody_writes(p):
    """A process that another thread just started may hold our open file for a moment,
    and a program that's open for writing can't be started. A lease for reading is
    only given when nobody has it open so."""
    f = os.open(p, os.O_RDONLY)
    try:
        for _ in range(2000):
            try:
                fcntl.fcntl(f, fcntl.F_SETLEASE, fcntl.F_RDLCK)
                fcntl.fcntl(f, fcntl.F_SETLEASE, fcntl.F_UNLCK)
                return
            except BlockingIOError:
                time.sleep(.001)
            except OSError:      # a file system without leases
                return
    finally:
        os.close(f)


class Case:
    def __init__(self, program, root, name):
        self.program, self.dir, self.name = program, root / name, name
        self.dir.mkdir(parents=True)

    def write(self, path, text, mode=None):
        p = self.dir / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode())
        if mode:
            p.chmod(mode)
        if p.stat().st_mode & 0o111:
            nobody_writes(p)

    def read(self, path):
        return (self.dir / path).read_bytes()

    def there(self, path):
        return (self.dir / path).exists()

    def two(self):
        self.write("strip", STRIP, 0o755)
        self.write("upper", UPPER, 0o755)
        self.write("in.txt", "# one\nhello\n")
        self.write("Npkfile", TWO)
        return self

    def run(self, code, *args, jobs=None, says=(), env=None):
        """One npkmake: its exit code, the jobs that ran, and words in its output."""
        (self.dir / "jobs").unlink(missing_ok=True)
        r = subprocess.run([self.program, *args], cwd=self.dir, env=env or ENV, capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        self.out = (r.stdout + r.stderr).decode(errors="replace")
        ran = self.read("jobs").decode().split() if self.there("jobs") else []
        self.want(r.returncode == code, f"exit {r.returncode}, and {code} is due")
        if jobs is not None:
            self.want(ran == jobs, f"the jobs were {ran}, and {jobs} are due")
        for s in [says] if isinstance(says, str) else says:
            self.want(s in self.out, f"{s!r} is due in the output")
        return self

    def want(self, ok, what):
        if not ok:
            raise SystemExit(f"FAILED: {self.name}: {what}\n--- output\n{getattr(self, 'out', '')}")


# --- the state file, read by a program that shares nothing with npkmake ---------

def field(b):
    return struct.pack("<Q", len(b)) + b


def num(n):
    return field(struct.pack("<Q", n))


def part(name, *fields):
    return hashlib.sha256(field(name) + b"".join(fields)).digest()


def seal(records):
    """A state file from raw records."""
    body = b"".join(struct.pack("<I", len(r)) + r for r in records)
    head = b"NPKMK01\n" + struct.pack("<IIQQ", 1, 0, len(body), len(records))
    return head + body + hashlib.sha256(head + body).digest()


def read_state(data):
    assert data[:8] == b"NPKMK01\n" and hashlib.sha256(data[:-32]).digest() == data[-32:]
    version, zero, size, count = struct.unpack("<IIQQ", data[8:32])
    assert (version, zero, size) == (1, 0, len(data) - 64)
    at, records = 32, []
    for _ in range(count):
        n, = struct.unpack_from("<I", data, at)
        at += 4
        end, fields = at + n, {}
        while at < end:
            tag, k = struct.unpack_from("<BI", data, at)
            fields[tag] = data[at + 5:at + 5 + k]
            at += 5 + k
        assert at == end and [t for t in fields if t != 7] == [1, 2, 3, 4, 5, 6, 8] and list(fields) == sorted(fields)
        records.append(fields)
    assert at == len(data) - 32
    assert [r[1] for r in records] == sorted(r[1] for r in records)
    return records


def file_list(pairs):
    return struct.pack("<I", len(pairs)) + b"".join(struct.pack("<I", len(p)) + p + d for p, d in pairs)


def make_record(target, digests, inputs, outputs, ms=b"\0" * 8):
    fs = [(1, target), (2, digests[0]), (3, digests[1]), (4, digests[2]),
          (5, file_list(inputs)), (6, file_list(outputs)), (8, ms)]
    return b"".join(struct.pack("<BI", t, len(b)) + b for t, b in fs)


# --- the cases ------------------------------------------------------------------

def five_runs(new):
    """Doc 05 section 1, word for word."""
    c = new("five_runs").two()
    c.run(0, jobs=["strip", "upper"])                               # the first builds both
    c.want(c.read("out/upper.txt") == b"HELLO\n", "the product is wrong")
    c.run(0, jobs=[], says="nothing to do")                         # the second starts nothing
    c.write("in.txt", "# two\nhello\n")
    c.run(0, "--explain", jobs=["strip"], says="out/upper.txt: EarlyCutoffHit")   # the same first output: one rule
    c.write("Npkfile", TWO.replace('run ["./upper", ', 'run ["./upper", "./mid/plain.txt", "out/upper.txt"]\n    run ["./upper", '))
    c.run(0, "--explain", jobs=["upper", "upper"], says="out/upper.txt: RecipeChanged")   # a changed command
    c.run(0, jobs=[])
    c.write("strip", '#!/bin/sh\necho strip >> jobs\necho half > "$2"\necho no >&2\nexit 7\n', 0o755)
    c.run(1, jobs=["strip"], says=["NPKMAKE-RECIPE-001", "exit code 7", "no\n"])  # fails half way
    c.want(not c.there("mid/plain.txt"), "half a file was left")
    c.want(c.read("out/upper.txt") == b"HELLO\n", "a target that didn't run was touched")
    c.write("strip", STRIP, 0o755)
    c.run(0, jobs=["strip"])


def reasons(new):
    c = new("reasons").two().run(0)
    c.run(0, "-B", "--explain", jobs=["strip", "upper"], says="AlwaysMakeFlag")
    c.run(0, "mid/plain.txt", jobs=[])
    (c.dir / "out/upper.txt").unlink()
    c.run(0, "--explain", jobs=["upper"], says="out/upper.txt: OutputMissing")
    c.write("mid/plain.txt", "edited\n")                     # an output edited by hand: it's made again
    c.run(0, "--explain", jobs=["strip"], says="mid/plain.txt: OutputChanged")
    c.write("upper", UPPER + "# more\n", 0o755)
    c.run(0, "--explain", jobs=["upper"], says="out/upper.txt: ToolChanged")
    c.write("in.txt", "# two\nother\n")
    c.run(0, "--explain", jobs=["strip", "upper"], says=["plain.txt: InputChanged", "upper.txt: InputChanged"])
    c.run(0, "--explain", jobs=["strip", "upper"], says="EnvironmentChanged", env={**ENV, "LANG": "C.UTF-8"})
    c.run(0, jobs=[], env={**ENV, "LANG": "C.UTF-8", "OTHER": "1"})     # one that isn't passed on


def old_times_put_back(new):
    c = new("old_times").two().run(0)
    p = c.dir / "in.txt"
    was = p.stat()
    with open(p, "r+b") as f:
        f.write(b"# one\njello\n")
    os.utime(p, ns=(was.st_atime_ns, was.st_mtime_ns))
    c.run(0, jobs=["strip", "upper"])
    c.want(c.read("out/upper.txt") == b"JELLO\n", "the old content was kept")


def named_tools(new):
    c = new("named_tools").two()
    c.write("table", "a")
    c.write("Npkfile", TWO.replace('    run ["./strip"', '    tools = ["table",]\n    run ["./strip"'))
    c.run(0, jobs=["strip", "upper"])
    c.write("table", "b")
    c.run(0, "--explain", jobs=["strip"], says="mid/plain.txt: ToolChanged")


def directories(new):
    """A directory as an input counts by its names, and as a tool by all that's in it."""
    c = new("directories")
    c.write("out", '#!/bin/sh\necho "$1" >> jobs\nls in > "$1"\n', 0o755)
    c.write("in/a", "1")
    c.write("in/sub/b", "1")
    c.write("Npkfile", """rule "n" : ["in"] { run ["./out", "n"] }
rule "t" : [] { tools = ["in/"] run ["./out", "t"] }
""")
    both = ["n", "t"]
    c.run(0, *both, jobs=both)
    c.run(0, *both, jobs=[])
    c.write("in/a", "2")
    c.run(0, "--explain", *both, jobs=["t"], says=["n: UpToDate", "t: ToolChanged"])
    c.write("in/sub/b", "2")
    c.run(0, *both, jobs=["t"])
    c.write("in/c", "")
    c.run(0, "--explain", *both, jobs=both, says=["n: InputChanged", "t: ToolChanged"])
    (c.dir / "in/a").chmod(0o755)
    c.run(0, *both, jobs=["t"])
    return 6


def build_file_elsewhere(new):
    """`-C`, `-f` and `--npkfile`: names in the file start from where it lies."""
    c = new("elsewhere")
    text = 'rule "o/x" : ["in"] { run ["cp", "in", "o/x"] }\n'
    c.write("a/Npkfile", text)
    c.write("a/in", "in a")
    c.write("a/b/my.npkfile", text)
    c.write("a/b/in", "in b")
    c.write("a/b/rules", text)
    c.run(0, "-C", "a")
    c.want(c.read("a/o/x") == b"in a", "-C a")
    c.run(0, "-C", "a", "-C", "b", "-f", "my.npkfile", says="cp in o/x")
    c.want(c.read("a/b/o/x") == b"in b", "-C a -C b -f")
    c.run(0, "-f", "a/Npkfile", says="nothing to do")
    c.run(0, "--npkfile=a/b/rules", "-B", "o/x", says="cp in o/x")
    c.run(2, "-f", "a/b/rules", says="No rule to make target")
    c.run(2, "-f", "a/Npkfile", "-f", "a/Npkfile", says="NPKMAKE-CLI-001")
    c.want(not c.there("o") and not c.there(".npkmake"), "something was made where nothing is due")
    return 6


def several_outputs(new):
    c = new("several_outputs")
    c.write("in", "x")
    c.write("Npkfile", 'rule ["a/one", "b/c/two"] : ["in"] { run ["cp", "in", "a/one"] run ["cp", "in", "b/c/two"] }\n')
    c.run(0, "b/c/two")
    c.want(c.read("a/one") == c.read("b/c/two") == b"x", "an output is wrong")
    (c.dir / "b/c/two").unlink()
    c.run(0, "--explain", says="a/one: OutputMissing")
    c.want(c.there("b/c/two"), "the output wasn't made again")
    c.run(0, says="nothing to do")


def failures_clean_up(new):
    c = new("clean_up")
    c.write("in", "x")
    c.write("keep", "mine")
    c.write("half", '#!/bin/sh\necho half > new\nkill -9 $$\n', 0o755)
    c.write("Npkfile", 'rule ["new", "keep"] : ["in"] { run ["./half"] }\n')
    c.run(1, says=["RECIPE-001", "signal 9"])
    c.want(not c.there("new") and c.read("keep") == b"mine", "a touched output stayed or an untouched one went")
    c.write("Npkfile", 'rule "gone" : ["in"] { run ["true"] }\nrule "last" : ["gone"] { run ["cp", "in", "last"] }\ndefault ["last"]\n')
    c.run(1, says="NPKMAKE-RECIPE-002")
    c.want(not c.there("last"), "a rule ran without what it needs")
    c.write("noexec", "not a program", 0o755)
    c.write("Npkfile", 'rule "o" : ["in"] { run ["./noexec"] }\n')
    c.run(1)


def finished_work_is_kept(new):
    c = new("kept").two()
    c.write("upper", "#!/bin/sh\nexit 1\n", 0o755)
    c.run(1, jobs=["strip"])
    c.write("upper", UPPER, 0o755)
    c.run(0, jobs=["upper"])


def order_and_stop(new):
    """Each input is made before what needs it, left to right; nothing starts after a failure."""
    c = new("order")
    c.write("add", '#!/bin/sh\necho "$1" >> jobs\n[ ! -e "$1.bad" ] && : > "$1"\n', 0o755)
    rule = lambda n, *needs: f'rule "{n}" : [{", ".join(chr(34) + x + chr(34) for x in needs)}] {{ run ["./add", "{n}"] }}\n'  # noqa: E731
    c.write("Npkfile", 'default ["top", "other"]\n' + rule("top", "l", "r") + rule("r", "base") + rule("l", "base") + rule("base") + rule("other"))
    c.run(0, jobs=["base", "l", "r", "top", "other"])
    c.write("r.bad", "")
    c.run(1, "-B", jobs=["base", "l", "r"])
    # The forced recipe failed without touching its file, and nothing in its key changed.
    c.run(0, jobs=[])


def output_and_words(new):
    c = new("words")
    c.write("say", '#!/bin/sh\nfor a; do printf "<%s>" "$a"; done\nhead -c 300000 /dev/zero | tr "\\0" z\necho x > o\n', 0o755)
    c.write("Npkfile", 'let A := "one"\nrule "o" : [] { run ["./say", "${A} \\${A}", "$A", "it\'s", "", "a\\tb\\\\\\"\\n"] }')
    c.run(0, says=["<one ${A}><$A><it's><><a\tb\\\"\n>" + "z" * 300000, "./say 'one ${A}' '$A' 'it'\\''s' ''"])


REFUSED = [
    # exit, code, words, Npkfile
    (2, "PARSE-001", "Npkfile:1:", 'rule'),
    (2, "PARSE-001", "Npkfile:2:", 'let A := "x"\nlet B = "y"'),
    (2, "PARSE-001", "no closing quote", 'let A := "x'),
    (2, "PARSE-001", "Npkfile:3:", '\n\nrule "a" : ["in"] { ruin ["true"] }'),
    (2, "PARSE-001", "backslash", 'let A := "\\q"'),
    (2, "PARSE-001", "${ needs", 'let A := "${"'),
    (2, "PARSE-001", "means nothing", 'let A := "a" ;'),
    (2, "PARSE-001", "NUL", b'let A := "a\0"'),
    (2, "PARSE-001", "needs a step", 'rule "a" : ["in"] { }'),
    (2, "PARSE-001", "needs a program", 'rule "a" : ["in"] { run [] }'),
    (2, "PARSE-001", "its name is empty", 'rule "a" : ["in"] { run [""] }'),
    (2, "PARSE-001", "something to make", 'rule [] : ["in"] { run ["true"] }'),
    (2, "PARSE-001", "below the Npkfile", 'rule "../a" : ["in"] { run ["true"] }'),
    (2, "PARSE-001", "below the Npkfile", 'rule "/tmp/a" : ["in"] { run ["true"] }'),
    (2, "PARSE-001", "below the Npkfile", 'rule "a/../../b" : ["in"] { run ["true"] }'),
    (2, "PARSE-001", "input is empty", 'rule "a" : ["./"] { run ["true"] }'),
    (2, "PARSE-001", "second default", 'default ["a"] default ["a"]'),
    (2, "PARSE-001", "second tools", 'rule "a" : [] { tools = [] tools = [] run ["true"] }'),
    (2, "PARSE-003", "to B", 'let A := B'),
    (2, "PARSE-003", "to B", 'let A := "${B}"'),
    (2, "PARSE-003", "second value", 'let A := "a" let A := "b"'),
    (2, "PARSE-001", "for", 'rule "a" : ["in"] @phony { depfile = "a.d" run ["true"] }'),
    (2, "PARSE-001", "a depfile has to be below", 'rule "a" : ["in"] { depfile = "../a.d" run ["true"] }'),
    (2, "PARSE-001", "can't be an input", 'rule "a" : ["in"] { depfile = "in" run ["true"] }'),
    (1, "RECIPE-004", "no directory can be made for in/a.d", 'rule "a" : [] { depfile = "in/a.d" run ["true"] }'),
    (2, "PARSE-002", "elide", 'npk_binary "a" { entry = "a.npk" elide = true }'),
    (1, "GRAPH-001", "no rule makes gone", 'rule "a" : ["in"] { order_only = ["gone"] run ["true"] }'),
    (2, "GRAPH-002", "on line 1", 'rule "a" : [] { run ["true"] }\nrule "./a" : [] { run ["true"] }'),
    (2, "GRAPH-002", "a is made", 'rule ["a", "a"] : [] { run ["true"] }'),
    (2, "GRAPH-004", "no rule", 'let A := "a"'),
    (2, "DAG-001", "b -> c -> b", 'rule "a" : ["b"] { run ["true"] }\nrule "b" : ["c"] { run ["true"] }\nrule "c" : ["b"] { run ["true"] }'),
    (2, "DAG-001", "a -> a", 'rule "a" : ["a"] { run ["true"] }'),
    (1, "GRAPH-001", "no rule makes z", 'default ["z"]'),
    (1, "GRAPH-001", "needed by a", 'rule "a" : ["nothere"] { run ["true"] }'),
    (1, "RECIPE-003", "nosuchprogram", 'rule "a" : ["in"] { run ["nosuchprogram"] }'),
    (1, "RECIPE-003", "no such tool", 'rule "a" : ["in"] { tools = ["gone"] run ["true"] }'),
    (1, "RECIPE-004", "no directory", 'rule "nowhere/a" : [] { run ["true"] }'),
    (1, "RECIPE-004", "no directory can be made", 'rule "in/a" : [] { run ["true"] }'),
    (1, "STATE-005", "can't be read", 'rule "a" : ["pipe"] { run ["true"] }'),
    (1, "STATE-005", "is a directory", 'rule "d" : [] { run ["true"] }'),
]


def refusals(new):
    c = new("refusals")
    c.write("in", "x")
    c.write("d/x", "x")
    (c.dir / "nowhere").symlink_to("not-there")
    os.mkfifo(c.dir / "pipe")
    for i, (code, diag, words, text) in enumerate(REFUSED):
        c.write("Npkfile", text)
        c.name = f"refusals, number {i}: {text!r}"
        c.run(code, says=["NPKMAKE-" + diag, words])
        c.want(not c.there("a"), "something was made")
    c.name = "refusals, command line"
    for idle in ("-t", "-i", "-w", "-p", "-e", "-r", "-R", "-Ix", "-ox", "-Wx", "--eval=x",
                 "--warn-undefined-variables", "--hash", "--fresh-proofs",
                 "--no-print-directory"):
        c.run(2, idle, says=["NPKMAKE-CLI-001", "has no effect in this version yet"])
    c.run(2, "--nope", says=["NPKMAKE-CLI-001", "usage:"])
    c.run(2, "-C", "not-there", says=["NPKMAKE-CLI-001", "no such directory"])
    c.run(2, "-f", "Makefile", says=["Makefile: No such file or directory", "No rule to make target 'Makefile'"])
    c.run(2, "-f", "not-there/Npkfile", says=["NPKMAKE-CLI-002", "no such directory"])
    c.run(2, "A=b", says="NPKMAKE-CLI-001")
    c.run(0, "--version", says="npkmake ")
    c.run(0, "--help", says="usage")
    (c.dir / "Npkfile").unlink()
    c.run(2, says="No targets specified and no makefile found")
    return len(REFUSED)


def deep_graph(new):
    """400 rules in a line, one after the other; and closed to a ring."""
    c = new("deep")
    n = 400
    line = "".join(f'rule "f{i}" : ["f{i - 1}"] {{ run ["cp", "f{i - 1}", "f{i}"] }}\n' for i in range(n, 0, -1))
    c.write("f0", "x")
    c.write("Npkfile", line)
    c.run(0)
    c.want(c.read(f"f{n}") == b"x", "the last of the line is wrong")
    c.run(0, says="nothing to do")
    c.write("Npkfile", line + f'rule "f0" : ["f{n}"] {{ run ["true"] }}')
    c.run(2, says=["NPKMAKE-DAG-001", "f0 -> f400"])


def file_that_never_rests(new):
    """An input that's written all the time is an error, and no digest of a mixture."""
    c = new("unsteady")
    c.write("in", b"x" * 6_000_000)
    c.write("Npkfile", 'rule "o" : ["in"] { run ["cp", "in", "o"] }')
    stop = threading.Event()

    def write():
        with open(c.dir / "in", "r+b", buffering=0) as f:
            while not stop.is_set():
                f.seek(0)
                f.write(os.urandom(1))
                time.sleep(0.0005)
    t = threading.Thread(target=write)
    t.start()
    try:
        c.run(1, says="NPKMAKE-STATE-004")
    finally:
        stop.set()
        t.join()
    c.run(0)


def state_bytes(new):
    """Each byte of the state file is what doc 02 section 4 says."""
    c = new("state_bytes").two().run(0)
    sha = lambda p: hashlib.sha256((c.dir / p).read_bytes()).digest()  # noqa: E731
    recs = read_state(c.read(".npkmake/state"))
    c.want([r[1] for r in recs] == [b"mid/plain.txt", b"out/upper.txt"], "the targets are wrong")
    env = [b"HOME=/nonexistent", b"LANG=C", b"PATH=/usr/bin:/bin"]
    for r, prog, src in zip(recs, ("./strip", "./upper"), ("in.txt", "mid/plain.txt")):
        argv = [prog.encode(), src.encode(), r[1]]
        recipe = part(b"recipe", num(1), field(b"hash"), field(b""), num(1), field(b"run"), num(3), *map(field, argv))
        tools = part(b"tools", num(1), field(prog.encode()), field(sha(prog)))
        c.want(r[2] == recipe, "the recipe's digest is wrong")
        c.want(r[3] == part(b"environment", num(3), *map(field, env)), "the environment's digest is wrong")
        c.want(r[4] == tools, "the tools' digest is wrong")
        c.want(r[5] == file_list([(src.encode(), sha(src))]), "the inputs are wrong")
        c.want(r[6] == file_list([(r[1], sha(r[1].decode()))]), "the outputs are wrong")
    c.want(os.listdir(c.dir / ".npkmake") and not [f for f in os.listdir(c.dir / ".npkmake") if "tmp" in f],
           "a temporary file was left")
    # The known answer: the file without records is 64 bytes.
    empty = seal([])
    c.want(len(empty) == 64 and empty[32:].hex() == EMPTY_SUM, "the known answer moved")
    c.write(".npkmake/state", empty)
    c.run(0, "--explain", jobs=["strip", "upper"], says="NoRecord")
    c.want("STATE-001" not in c.out, "the empty file was refused")


EMPTY_SUM = "5b74d0b44894d54c76315cc12edfe9fd5a05e132c6d2a14c80c68b013f2c9580"


def state_damage(new):
    """A file that can't be used counts as none, whatever is wrong with it."""
    c = new("state_damage").two().run(0)
    good = c.read(".npkmake/state")
    rng = random.Random(1)
    bad = [good[:n] for n in (0, 1, 31, 63, 64, len(good) - 1)] + [good + b"\0", b"\0" * 64]
    for _ in range(40):
        i = rng.randrange(len(good))
        bad.append(good[:i] + bytes([good[i] ^ (1 << rng.randrange(8))]) + good[i + 1:])
    # These have the right digest at the end, so only the reader's own tests stop them.
    d = [b"\1" * 32] * 3
    ok = make_record(b"t", d, [], [(b"t", d[0])])
    cut = lambda b, n: hashlib.sha256(b).digest() if n is None else b[:n]  # noqa: E731
    reseal = lambda b: b + cut(b, None)  # noqa: E731
    bad += [
        seal([ok, ok]), seal([make_record(b"b", d, [], []), make_record(b"a", d, [], [])]),
        seal([make_record(b"", d, [], [])]), seal([make_record(b"t", [b"\1" * 31] + d[1:], [], [])]),
        seal([make_record(b"t", d, [], [], b"\0" * 7)]), seal([make_record(b"t", d, [], [], b"\xff" * 8)]),
        seal([ok[:-13]]), seal([ok + b"\7\0\0\0\0"]), seal([ok + b"\x09\0\0\0\0"]), seal([ok + b"\0"]),
        seal([ok + ok[-13:]]), seal([ok[6:43] + ok[:6] + ok[43:]]),      # a tag twice; tags 1 and 2 exchanged
        seal([ok.replace(struct.pack("<BII", 5, 4, 0), struct.pack("<BIIB", 5, 5, 0, 0))]),   # a byte left over in a list
        # an input list whose field also holds the whole field that follows it
        seal([ok.replace(struct.pack("<BII", 5, 4, 0), struct.pack("<BII", 5, 4 + 5 + len(file_list([(b"t", d[0])])), 0))]),
        seal([b"\1\xff\xff\xff\xff"]), seal([b"\1\0\0\0\x80"]), seal([b""]),
        seal([ok.replace(struct.pack("<BII", 5, 4, 0), struct.pack("<BII", 5, 4, 0xffffffff))]),
        seal([ok.replace(struct.pack("<BII", 5, 4, 0), struct.pack("<BII", 5, 4, 1))]),
        reseal(good[:8] + struct.pack("<I", 2) + good[12:-32]), reseal(good[:12] + b"\1" + good[13:-32]),
        reseal(good[:16] + b"\xff" * 8 + good[24:-32]), reseal(good[:24] + b"\xff" * 8 + good[32:-32]),
        reseal(good[:24] + struct.pack("<Q", 1) + good[32:-32]), reseal(good[:24] + struct.pack("<Q", 3) + good[32:-32]),
        reseal(good[:32] + b"\xff\xff\xff\xff" + good[36:-32]),
    ]
    for i, b in enumerate(bad):
        c.name = f"state_damage, number {i}"
        c.write(".npkmake/state", b)
        c.run(0, jobs=["strip", "upper"], says="NPKMAKE-STATE-001")
        c.want(c.read(".npkmake/state")[:-32].startswith(good[:32]), "no good file was written after it")
    c.run(0, jobs=[])
    return len(bad)


def state_cant_be_written(new):
    c = new("state_blocked").two()
    c.write(".npkmake", "a file where the directory is due")
    c.run(1, jobs=["strip", "upper"], says="NPKMAKE-STATE-002")


def two_builds_at_once(new):
    """Each writes its own record, and neither loses the other's."""
    c = new("two_builds")
    c.write("in", "x")
    c.write("slow", '#!/bin/sh\necho "$1" >> jobs\nsleep 0.5\ncp in "$1"\n', 0o755)
    c.write("Npkfile", "".join(f'rule "{n}" : ["in"] {{ run ["./slow", "{n}"] }}\n' for n in "abcdef"))
    ps = [subprocess.Popen([c.program, n], cwd=c.dir, env=ENV, stdout=subprocess.DEVNULL) for n in "abcdef"]
    c.want([p.wait(timeout=60) for p in ps] == [0] * 6, "one of six builds failed")
    c.want([r[1] for r in read_state(c.read(".npkmake/state"))] == [n.encode() for n in "abcdef"], "a record was lost")
    c.run(0, *"abcdef", jobs=[])


def killed_in_a_recipe(new):
    """SIGKILL to npkmake while a job writes: the job goes too, and the next run isn't fooled."""
    c = new("killed").two().run(0)
    c.write("strip", '#!/bin/sh\necho half > "$2"\necho started >> jobs\nsleep 30\n', 0o755)
    (c.dir / "jobs").unlink()
    p = subprocess.Popen([c.program], cwd=c.dir, env=ENV, stdout=subprocess.DEVNULL)
    for _ in range(500):
        if c.there("jobs"):
            break
        time.sleep(0.01)
    p.send_signal(signal.SIGKILL)
    p.wait()
    c.want(c.read("mid/plain.txt") == b"half\n", "the test didn't stop it half way")
    c.write("strip", STRIP, 0o755)
    c.run(0, "--explain", jobs=["strip"], says="mid/plain.txt: OutputChanged")
    c.want(c.read("mid/plain.txt") == b"hello\n", "half a file was taken for a whole one")


def changed_build_files(new):
    """Damaged Npkfiles: an answer each time, and never exit 3, a signal or a hang.

    The goal is a name that no rule makes, so a changed file can't start anything."""
    c = new("changed_files")
    c.write("in.txt", "x")
    rng = random.Random(2)
    seeds = [TWO.encode()] + [t if isinstance(t, bytes) else t.encode() for _, _, _, t in REFUSED]
    n = 1500
    for i in range(n):
        b = bytearray(rng.choice(seeds))
        for _ in range(rng.randrange(1, 5)):
            at = rng.randrange(len(b) + 1)
            kind = rng.randrange(4)
            if kind == 0 and b:
                b[at % len(b)] = rng.randrange(256)
            elif kind == 1:
                b[at:at] = rng.choice([b'"', b"{", b"}", b"[", b"]", b"\\", b"${", b":=", b"#", b"\n", b"rule ", b"run ", b"\0"])
            elif kind == 2:
                del b[at:at + rng.randrange(1, 20)]
            else:
                b += b[at:at + rng.randrange(1, 40)]
        (c.dir / "Npkfile").write_bytes(b)
        r = subprocess.run([c.program, "no-such-goal"], cwd=c.dir, env=ENV, capture_output=True, timeout=5)
        c.name = f"changed_files, number {i}: {bytes(b)!r}"
        c.want(r.returncode in (1, 2) and b"NPKMAKE-" in r.stderr, f"exit {r.returncode}, {r.stderr!r}")
    return n


def generated_tools(new):
    """A goal brings in its tools even when their rules appear later."""
    c = new("generated_tools")
    c.write("source", '#!/bin/sh\necho run >> ../jobs\ncat ../table > result\n', 0o755)
    c.write("value", "one")
    c.write("Npkfile", '''rule "sub/result" : [] { cwd = "sub" tools = ["table"] run ["./gen"] }
rule "sub/gen" : ["source"] { run ["cp", "source", "sub/gen"] }
rule "table" : ["value"] { run ["cp", "value", "table"] }
''')
    c.write("npkmake.tools", hashlib.sha256(c.read("/usr/bin/cp")).hexdigest() + "  /usr/bin/cp\n")
    c.run(0, "--graph=json", jobs=[])
    graph = json.loads(c.out)
    names = {n["id"]: n["names"][0] for n in graph["nodes"]}
    edges = sorted((names[e["from"]], names[e["to"]], e["kind"]) for e in graph["edges"])
    c.want(edges == [("sub/gen", "source", "Normal"), ("sub/result", "sub/gen", "OrderOnly"),
                     ("sub/result", "table", "OrderOnly"), ("table", "value", "Normal")], "incomplete tool graph")
    c.run(0, "-n", jobs=[], says=["cp source sub/gen", "cp value table", "./gen   # if"])
    c.run(1, "-q", jobs=[])
    c.want(not c.there("sub/gen") and not c.there("table"), "dry run or query made a tool")
    c.run(0, "--strict-tools", "-j4", "sub/result", jobs=["run"])
    c.want(c.read("sub/result") == b"one", "tool read the wrong table")
    c.run(0, "--strict-tools", jobs=[], says="nothing to do")
    c.write("value", "two")
    c.run(0, "-j4", "--explain", jobs=["run"], says="ToolChanged")
    c.want(c.read("sub/result") == b"two", "stale table")
    c.write("sub/gen", "#!/bin/sh\nexit 7\n", 0o755)
    c.run(0, "--strict-tools", jobs=[], says="cp source sub/gen")
    c.want(c.read("sub/gen") == c.read("source"), "damaged tool wasn't restored")
    c.write("Npkfile", 'rule "a" : [] { run ["./b"] }\nrule "b" : [] { tools = ["a"] run ["true"] }\n')
    c.run(2, "-j4", jobs=[], says="a -> b -> a")
    # A bare name found in PATH can match an output outside the requested graph.
    c.write("Npkfile", 'rule "a" : [] { run ["source"] }\nrule "source" : [] { run ["true"] }\n')
    c.run(1, "--strict-tools", jobs=[], env={**ENV, "PATH": ".:/usr/bin"}, says="NPKMAKE-TOOL-001")
    # A phony goal named after a script doesn't produce that script.
    c.write("check", "#!/bin/sh\necho check >> jobs\n", 0o755)
    c.write("Npkfile", 'rule "check" : [] @phony { run ["./check"] }\n')
    c.run(0, jobs=["check"])
    c.run(1, "--strict-tools", jobs=[], says="NPKMAKE-TOOL-001")
    # Under -k the independent goal still runs, but an old executable
    # must never be used when its producer fails.
    c.write("Npkfile", '''rule "consumer" : [] { run ["./check"] }
rule "check" : [] { run ["false"] }
rule "other" : [] @phony { shell "echo other >> jobs" }
''')
    c.run(1, "-j4", "-k", "consumer", "other", jobs=["other"], says="consumer isn't built")
    return 12


def made_in_directories(new):
    """A rule that reads a directory waits for what other rules make there."""
    c = new("made_in_directories")
    c.write("value", "one")
    c.write("gen/deep/table", "old")       # an earlier build's
    # as a tool a directory counts with all that's below it
    c.write("Npkfile", '''rule "result" : [] { tools = ["gen"] shell "echo result >> jobs; cat gen/deep/table > result" }
rule "gen/deep/table" : ["value"] { shell "sleep 0.1; echo table >> jobs; cp value gen/deep/table" }
''')
    c.run(0, "-n", jobs=[], says=["cp value gen/deep/table", "> result   # if"])
    c.run(0, "-j4", jobs=["table", "result"])
    c.want(c.read("result") == b"one", "the directory was read before the file in it was made")
    c.run(0, jobs=[], says="nothing to do")
    c.write("value", "two")
    c.run(0, "-n", jobs=[], says=["cp value gen/deep/table", "> result   # if"])
    c.run(0, "-j4", jobs=["table", "result"])
    c.want(c.read("result") == b"two", "stale content of a directory")
    # as an input it counts by its names. What's made from the list can't come before it.
    c.write("Npkfile", '''rule "list" : ["out"] { shell "echo list >> jobs; ls out > list" }
rule "middle" : ["list"] { shell "echo middle >> jobs; cp list middle" }
rule "out/copy" : ["middle"] { run ["cp", "middle", "out/copy"] }
rule "out/more" : ["middle"] { run ["cp", "middle", "out/more"] }
rule "out/a" : ["value"] { shell "sleep 0.1; echo a >> jobs; cp value out/a" }
default ["out/copy", "out/more"]
''')
    c.run(0, "-j4", jobs=["a", "list", "middle"])
    c.want(c.read("list") == b"a\n", "the directory was listed too early")
    # `npk_binary` reads every .npk file beside its entry, also one that isn't there yet
    c.write("cc", "#!/bin/sh\necho cc >> jobs\ncat src/*.npk > $3\n", 0o755)
    c.write("llc", '#!/bin/sh\nfor a; do last=$a; done; echo object > "$last"\n', 0o755)
    c.write("ld", "#!/bin/sh\nprintf '#!/bin/sh\\necho made > $1\\n' > $3; chmod +x $3\n", 0o755)
    c.write("npkrt.o", "")
    c.write("src/one.npk", "1 ")
    binary = 'npk_binary "bin/%s" { entry = "src/%s.npk" compiler = "./cc" llc = "./llc" linker = "./ld" }\n'
    c.write("Npkfile", binary % ("one", "one") + 'rule "src/two.npk" : ["value"] { run ["cp", "value", "src/two.npk"] }\n')
    c.run(0, "-j4", jobs=["cc"])
    c.want(c.read("bin/one.ll") == b"1 two", "a source that a rule makes wasn't there")
    c.run(0, jobs=[], says="nothing to do")
    # one that's made by the program itself isn't among its sources, also when it lies there
    c.write("Npkfile", binary % ("one", "one") + 'rule "src/own.npk" : [] { run ["bin/one", "src/own.npk"] }\ndefault ["src/own.npk"]\n')
    c.run(0, "-j4", jobs=[], says="bin/one src/own.npk")
    c.run(0, jobs=[], says="nothing to do")
    # a tool may be named from the rule's own directory
    c.write("source", "#!/bin/sh\necho tool >> ../jobs\necho hi > $1\n", 0o755)
    c.write("sub/x", "")
    c.write("Npkfile", '''rule "said" : [] { cwd = "sub" run ["../tools/say", "../said"] }
rule "tools/say" : ["source"] { run ["cp", "source", "tools/say"] }
''')
    c.write("npkmake.tools", hashlib.sha256(c.read("/usr/bin/cp")).hexdigest() + "  /usr/bin/cp\n")
    c.run(0, "-j4", "--strict-tools", jobs=["tool"])
    c.run(0, "--strict-tools", jobs=[], says="nothing to do")
    return 6


def edge_cases(new):
    """Regressions: cwd=".", relative PATH with cwd, CRLF-only shell, absolute -f, RECIPE-006 in --explain-file."""
    c = new("edge_cases")
    c.write("in", "hi\n")
    c.write("Npkfile", 'rule "out" : ["in"] { cwd = "." run ["cp", "in", "out"] }\n')
    c.run(0)
    c.want(c.read("out") == b"hi\n", 'cwd = "." failed')
    c.run(0, says="nothing to do")
    # Relative PATH entry with non-empty cwd resolves against build root
    c.write("tools/mycp", '#!/bin/sh\ncp "$1" "$2"\n', 0o755)
    c.write("sub/src", "rel\n")
    c.write("Npkfile", 'rule "sub/dst" : ["sub/src"] { cwd = "sub" run ["mycp", "src", "dst"] }\n')
    c.run(0, env={**ENV, "PATH": "tools:/usr/bin:/bin"})
    c.want(c.read("sub/dst") == b"rel\n", "relative PATH with cwd failed")
    # CR-only shell command is rejected as empty
    c.write("Npkfile", 'rule "x" : [] { shell "\r" }\n')
    c.run(2, says=["NPKMAKE-PARSE-001", "shell needs a command"])
    # NPKMAKE-RECIPE-006 recorded in --explain-file
    c.write("h", "1\n")
    c.write("w", '#!/bin/sh\ncat h > o\necho 2 > h\necho "o: h" > o.d\n', 0o755)
    c.write("Npkfile", 'rule "o" : ["in"] { depfile = "o.d" run ["./w"] }\n')
    c.run(0, "--explain-file=exp.json", says="NPKMAKE-RECIPE-006")
    exp = json.loads(c.read("exp.json").decode())
    c.want(any(d["code"] == "NPKMAKE-RECIPE-006" and d["severity"] == "Warning" for d in exp["diagnostics"]),
           f"RECIPE-006 missing from explain-file: {exp['diagnostics']}")


CASES = [reasons, old_times_put_back, named_tools, directories, build_file_elsewhere, several_outputs, failures_clean_up, finished_work_is_kept,
         order_and_stop, output_and_words, refusals, deep_graph, file_that_never_rests, state_bytes, state_damage, state_cant_be_written,
         two_builds_at_once, killed_in_a_recipe, generated_tools, made_in_directories, edge_cases, changed_build_files]


def run_all(program, root):
    """The five runs, then the rest. Returns how many cases there were."""
    shutil.rmtree(root, ignore_errors=True)
    new = lambda name: Case(program, root, name)  # noqa: E731
    five_runs(new)
    return sum(case(new) or 1 for case in CASES)

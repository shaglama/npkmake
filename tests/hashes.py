"""AT-12 and AT-13: stamps, the commit, depfiles in an `Npkfile`, and the model.

The model is a second program for doc 02 sections 2 and 3: it says which recipes
run, for which reason, and what every file holds afterwards. It knows nothing of
stamps, because a stamp must never change an answer. What ran is taken from the
jobs' own record.
"""
import concurrent.futures
import ctypes
import hashlib
import os
import random
import shutil
import signal
import struct
import subprocess
import time

from thin_path import ENV, Case, read_state, seal

SETTLE = 2.1     # longer than the 2 seconds in which a stamp isn't trusted

# A small compiler: `#inc FILE` reads another file, a line with `;` is a comment.
# It writes its output from the start, also when it fails, and then its depfile.
CC = r"""#!/bin/sh
# cc OPTION SOURCE OUTPUT DEPFILE [TABLE]
echo "$3" >> jobs
exec awk -v opt="$1" -v src="$2" -v out="$3" -v dep="$4" -v table="$5" '
function inc(f,   line, r) {
    if (f in seen) return
    seen[f] = 1
    list = list " " f
    while ((r = (getline line < f)) > 0) {
        if (line ~ /^#inc /) inc(substr(line, 6))
        else if (line !~ /^;/) print line > out
    }
    close(f)
    if (r < 0) bad = 1
}
BEGIN {
    print opt " " ENVIRON["PASSED"] > out
    if (table != "") { getline line < table; print line > out }
    inc(src)
    if (bad) exit 1
    print out ":" list > dep
}'
"""
GEN = '#!/bin/sh\necho "$2" >> jobs\ngrep -v "^;" "$1" > "$2"\n:\n'
LD = '#!/bin/sh\necho "$1" >> jobs\no=$1\nshift\ncat "$@" > "$o"\n'
TWO = '#!/bin/sh\necho "$2" >> jobs\ngrep -v "^;" "$1" > "$2"\ntr a-z A-Z < "$2" > "$3"\n'
SCRIPTS = {"cc": CC, "gen": GEN, "ld": LD, "two": TWO}


def sha(b):
    return hashlib.sha256(b).digest()


def text_list(names):
    return "[" + ", ".join(f'"{n}"' for n in names) + "]"


# --- the model ------------------------------------------------------------------

class R:
    """A rule: how it's written, and what its recipe does."""

    def __init__(self, tool, outputs, inputs, args, after=(), tools=(), env=(), depfile="", phony=False):
        self.tool, self.outputs, self.inputs, self.args = tool, list(outputs), list(inputs), args
        self.after, self.tools, self.env, self.depfile, self.phony = list(after), list(tools), list(env), depfile, phony

    def text(self):
        out = [f"rule {text_list(self.outputs)} : {text_list(self.inputs)}{' @phony' if self.phony else ''} {{"]
        for name, value in (("order_only", self.after), ("tools", self.tools), ("env", self.env)):
            if value:
                out.append(f"    {name} = {text_list(value)}")
        if self.depfile:
            out.append(f'    depfile = "{self.depfile}"')
        return "\n".join(out + [f"    run {text_list(['./' + self.tool] + self.args())}", "}", ""])


def lines(b):
    return b.decode().splitlines()


class Model:
    def __init__(self, files, rules):
        self.files, self.rules, self.records = files, rules, {}

    def maker(self, name):
        return next((r for r in self.rules if name in r.outputs), None)

    def before(self, r):
        """Every rule that ends before this one starts."""
        met, todo = [], [r]
        while todo:
            for n in todo.pop().inputs + todo_after(r, met):
                m = self.maker(n)
                if m and m not in met:
                    met.append(m)
                    todo.append(m)
        return met

    def order(self, goals):
        done = []

        def walk(r):
            if r in done:
                return
            for n in r.inputs + r.after:
                if self.maker(n):
                    walk(self.maker(n))
            done.append(r)
        for g in goals:
            walk(self.maker(g))
        return done

    def compile(self, r, env):
        opt, src, _, _, *table = r.args()
        out, seen, bad = [f"{opt} {env['PASSED'] if 'PASSED' in r.env else ''}"], [], []
        if table:
            out.append(lines(self.files[table[0]])[0])

        def inc(f):
            if f in seen:
                return
            seen.append(f)
            if f not in self.files:
                bad.append(f)
                return
            for x in lines(self.files[f]):
                if x.startswith("#inc "):
                    inc(x[5:])
                elif not x.startswith(";"):
                    out.append(x)
        inc(src)
        return None if bad else ("".join(x + "\n" for x in out).encode(), seen)

    def recipe(self, r, env):
        """What the recipe writes, and the files that its depfile names; None when it fails."""
        plain = lambda n: b"".join(x + b"\n" for x in self.files[n].splitlines() if x[:1] != b";")  # noqa: E731
        if r.tool == "cc":
            got = self.compile(r, env)
            return got and ({r.outputs[0]: got[0]}, got[1])
        if r.tool == "gen":
            return {r.outputs[0]: plain(r.inputs[0])}, []
        if r.tool == "two":
            return {r.outputs[0]: plain(r.inputs[0]), r.outputs[1]: plain(r.inputs[0]).upper()}, []
        return {} if r.phony else {r.outputs[0]: b"".join(self.files[n] for n in r.args()[1:])}, []

    def undeclared(self, r, names):
        """Files that a rule makes and that this one doesn't wait for."""
        made = [n for n in sorted(names) if self.maker(n) and not self.maker(n).phony and n not in r.after]
        return [n for n in made if self.maker(n) not in self.before(r)] if made else []

    def reason(self, r, key, always):
        now = lambda names: [(n, self.files.get(n)) for n in names]  # noqa: E731
        old = self.records.get(r.outputs[0])
        if always:
            return "AlwaysMakeFlag"
        if r.phony:
            return "PhonyTarget"
        if any(self.maker(n) and self.maker(n).phony for n in r.inputs):
            return "PhonyPrerequisite"
        if not old:
            return "NoRecord"
        if any(n not in self.files for n in r.outputs):
            return "OutputMissing"
        if old["outputs"] != now(r.outputs):
            return "OutputChanged"
        for part, why in (("recipe", "RecipeChanged"), ("env", "EnvironmentChanged"), ("tools", "ToolChanged"), ("inputs", "InputChanged")):
            if old[part] != key[part]:
                return why
        if old["depfile"] != bool(r.depfile) or old["found"] != now([n for n, _ in old["found"]]):
            return "DiscoveredInputChanged"
        if self.undeclared(r, [n for n, _ in old["found"]]):
            return "DiscoveredInputChanged"
        return None

    def run_all_that_can(self, goals, env, always=False):
        """The same with -k: a rule that needs one that failed is left out, and all others end
        as if it weren't there. So the order doesn't matter, and the codes come as a set.
        `unsure` gets the rules that read what they don't wait for: they fail in any
        case, and what they saw before that is chance."""
        jobs, why, codes, failed, self.unsure = [], [], set(), [], []
        for r in self.order(goals):
            if any(self.maker(n) in failed for n in r.inputs + r.after + [r.tool, *r.tools] if self.maker(n)):
                failed.append(r)
                continue
            self.only, self.ran_before = r, {j for j in jobs}
            code, one, reasons, diag = self.run([r.outputs[0]], env, always)
            jobs += one
            why += reasons
            if code:
                failed.append(r)
                codes.add(diag)
                got = self.compile(r, env) if r.tool == "cc" else None
                if diag == "GRAPH-003" or (r.tool == "cc" and not got):
                    self.unsure.append(r)
        self.only = None
        return bool(failed), jobs, why, codes

    only = None

    def run(self, goals, env, always=False):
        """The exit code, the outputs' names in the order of their jobs, the reasons, and a code in the message."""
        if self.only:
            order, before = [self.only], self.ran_before
            return self.run_these(order, env, always, set(before))
        return self.run_these(self.order(goals), env, always, set())

    def run_these(self, order, env, always, ran):
        jobs, why = [], []
        for r in order:
            real = [n for n in r.inputs if not (self.maker(n) and self.maker(n).phony)]
            if any(n not in self.files for n in real):
                return 1, jobs, why, "GRAPH-001"
            key = {"recipe": r.args(), "inputs": [(n, self.files[n]) for n in real],
                   "env": [(n, env[n]) for n in sorted({"HOME", "LANG", "PATH", *r.env}) if n in env],
                   "tools": [(n, self.files[n]) for n in [r.tool] + r.tools]}
            reason = self.reason(r, key, always)
            cut = any(self.maker(n) and self.maker(n).outputs[0] in ran for n in r.inputs)
            why.append((r.outputs[0], reason or ("EarlyCutoffHit" if cut else "UpToDate")))
            if not reason:
                continue
            jobs.append(r.outputs[0])
            got = self.recipe(r, env)
            missed = self.undeclared(r, got[1]) if got else []
            if not got or missed:
                for n in r.outputs:
                    self.files.pop(n, None)      # the compiler wrote it anew before it failed
                if missed and r.depfile:
                    self.files[r.depfile] = dep_text(r, got[1])
                return 1, jobs, why, "GRAPH-003" if missed else "RECIPE-001"
            self.files.update(got[0])
            if r.depfile:
                self.files[r.depfile] = dep_text(r, got[1])
            ran.add(r.outputs[0])
            if not r.phony:
                found = sorted(set(got[1]) - set(r.inputs) - set(r.outputs)) if r.depfile else []
                self.records[r.outputs[0]] = {**key, "outputs": [(n, self.files[n]) for n in r.outputs], "depfile": bool(r.depfile),
                                              "found": [(n, self.files[n]) for n in found]}
        return 0, jobs, why, ""


def todo_after(r, met):
    return [n for x in [r, *met] for n in x.after]


def dep_text(r, seen):
    return f"{r.outputs[0]}: {' '.join(seen)}\n".encode()


# --- a project and its edits ----------------------------------------------------

class World:
    """The same files on the disk and in the model."""

    def __init__(self, new, name, files, rules):
        self.case = new(name)
        self.model = Model({}, rules)
        self.env = dict(ENV, PASSED="p0")
        self.log = []
        for n, t in SCRIPTS.items():
            self.write(n, t.encode(), 0o755)
        for n, t in files.items():
            self.write(n, t.encode())

    def write(self, name, data, mode=None):
        self.case.write(name, data, mode)
        self.model.files[name] = data

    def delete(self, name):
        (self.case.dir / name).unlink()
        del self.model.files[name]

    def build(self, *goals, flags=()):
        c, before = self.case, sum(1 for _ in self.log)
        rules = "".join(r.text() for r in self.model.rules)
        if not c.there("Npkfile") or c.read("Npkfile") != rules.encode():
            c.write("Npkfile", rules)
        self.log.append(f"build {goals} {flags}")
        c.name = f"{c.dir.name}, step {before}: {'; '.join(self.log[-6:])}"
        if "-k" in flags:
            code, jobs, why, diags = self.model.run_all_that_can(goals, self.env, "-B" in flags)
            c.name = f"{c.dir.name}, step {before}: {'; '.join(self.log[-6:])}"
            c.run(code, "--explain", *flags, *goals, env=self.env)
            ran = c.read("jobs").decode().split() if c.there("jobs") else []
            named = [PHONY.get(j, j) for j in jobs]
            c.want(sorted(ran) == sorted(named), f"the jobs were {ran}, and {named} are due, in some order")
            place = {j: i for i, j in enumerate(ran)}
            for r in self.model.order(goals):
                for m in self.model.before(r):
                    a, b = (place.get(PHONY.get(x.outputs[0], x.outputs[0])) for x in (m, r))
                    c.want(a is None or b is None or a < b, f"{r.outputs[0]} began before {m.outputs[0]}: {ran}")
            said = sorted(x.split(": ")[2:] for x in c.out.splitlines() if x.startswith("npkmake: explain: "))
            why = sorted(why)
            for r in self.model.unsure:
                diags -= {"GRAPH-003", "RECIPE-001"}
                if r.depfile:
                    self.model.files.pop(r.depfile, None)
                    if c.there(r.depfile):
                        self.model.files[r.depfile] = c.read(r.depfile)
            for d in diags:
                c.want("NPKMAKE-" + d in c.out, f"{d} isn't said")
        else:
            code, jobs, why, diag = self.model.run(goals, self.env, "-B" in flags)
            c.run(code, "--explain", *flags, *goals, jobs=jobs, env=self.env, says=["NPKMAKE-" + diag] if diag else ())
            said = [x.split(": ")[2:] for x in c.out.splitlines() if x.startswith("npkmake: explain: ")]
        c.want(said == [[a, b] for a, b in why], f"the reasons were {said}, and {why} are due")
        c.want("STATE-001" not in c.out, "a file of npkmake's own was set aside")
        there = {}
        for top, dirs, names in os.walk(c.dir):
            dirs[:] = [d for d in dirs if d != ".npkmake"]
            for n in names:
                p = os.path.relpath(os.path.join(top, n), c.dir)
                if p not in ("jobs", "Npkfile"):
                    there[p] = open(os.path.join(top, n), "rb").read()
        for n in sorted(set(there) | set(self.model.files)):
            c.want(there.get(n) == self.model.files.get(n), f"{n} holds {there.get(n)!r}, and {self.model.files.get(n)!r} is due")
        return self


def project(rng=None, sources=3):
    """Sources with headers, headers that a rule makes, a rule with two outputs, a program and a phony target."""
    some = lambda l, k: rng.sample(l, rng.randrange(k + 1)) if rng else l[:1]  # noqa: E731
    files = {"table": "t0\n", "g0.in": "; made\nint g0\n", "g1.in": "int g1\n", "v.in": "version\n"}
    heads = [f"h/{i}.h" for i in range(4)]
    for i, h in enumerate(heads):
        files[h] = "".join(f"#inc {x}\n" for x in some(heads, 2)) + f"int h{i}\n; a comment\n"
    rules, objects = [], []
    for i in range(sources):
        made = some(["o/g0.h", "o/g1.h", "o/v.h"], 2)
        files[f"s{i}.c"] = "".join(f"#inc {x}\n" for x in some(heads, 2) + made) + f"int s{i}\n"
        rules.append(compiler(i, made, tools=["table"] if i == 0 else [], env=["PASSED"] if i < 2 else []))
        objects.append(f"o/s{i}.o")
    prog = R("ld", ["bin/p"], objects, None)
    prog.args = lambda: ["bin/p"] + objects
    rules.append(prog)
    for i in range(2):
        g = R("gen", [f"o/g{i}.h"], [f"g{i}.in"], lambda i=i: [f"g{i}.in", f"o/g{i}.h"])
        rules.append(g)
    rules.append(R("two", ["o/v.h", "o/V.txt"], ["v.in"], lambda: ["v.in", "o/v.h", "o/V.txt"]))
    rules.append(R("ld", ["check"], ["bin/p"], lambda: ["/dev/null", "bin/p"], phony=True))
    after = R("ld", ["after"], ["check", "v.in"], lambda: ["after", "v.in"])
    rules.append(after)
    return files, rules


def compiler(i, made, tools, env):
    r = R("cc", [f"o/s{i}.o"], [f"s{i}.c"], None, after=made, tools=tools, env=env, depfile=f"d/s{i}.d")
    r.opt = "-O2"
    r.args = lambda: [r.opt, f"s{i}.c", f"o/s{i}.o", f"d/s{i}.d"] + tools
    return r


# The phony rule's job writes its record under this name, and not under the target's.
PHONY = {"check": "/dev/null"}


def edit(w, rng):
    """One change, on the disk and in the model."""
    m, c = w.model, w.case
    mine = [n for n in m.files if n not in SCRIPTS and not m.maker(n) and not n.startswith("d/")]
    code = [n for n in mine if n.endswith((".c", ".h", ".in"))]
    outs = [n for r in m.rules for n in r.outputs if n in m.files]
    kind = rng.randrange(17)
    n = rng.choice(code)
    say = w.log.append
    if kind == 0:
        w.write(n, m.files[n] + b"; more\n"); say(f"comment in {n}")
    elif kind == 1:
        w.write(n, m.files[n] + b"int x%d\n" % rng.randrange(9)); say(f"line in {n}")
    elif kind in (2, 3):
        # the same length, and the old time put back or another inode
        b = bytearray(m.files[n])
        at = [i for i in range(len(b) - 1) if b[i:i + 1].isdigit() and not b[:i].rpartition(b"\n")[2].startswith(b"#")]
        if at:
            i = rng.choice(at)
            b[i] = ord(rng.choice("0123456789"))
            was = (c.dir / n).stat()
            if kind == 2:
                w.write(n, bytes(b))
                os.utime(c.dir / n, ns=(was.st_atime_ns, was.st_mtime_ns))
            else:
                w.write("new", bytes(b))
                (c.dir / "new").rename(c.dir / n)
                del m.files["new"]
                m.files[n] = bytes(b)
            say(f"same length in {n}, {kind}")
    elif kind == 4:
        os.utime(c.dir / n); say(f"touch {n}")
    elif kind == 5:
        r = rng.choice([r for r in m.rules if r.tool == "cc"])
        r.opt = rng.choice(["-O0", "-O2"]); say(f"option of {r.outputs[0]}")
    elif kind == 6:
        t = rng.choice(list(SCRIPTS))
        w.write(t, m.files[t] + b"# more\n", 0o755); say(f"tool {t}")
    elif kind == 7:
        k = rng.choice(["PASSED", "OTHER"])
        w.env[k] = rng.choice("abc"); say(f"{k}={w.env[k]}")
    elif kind == 8 and outs:
        n = rng.choice(outs); w.delete(n); say(f"delete {n}")
    elif kind == 9 and outs:
        n = rng.choice(outs); w.write(n, rng.choice([b"by hand\n", m.files[n]])); say(f"by hand {n}")
    elif kind == 10:
        h = rng.choice([n for n in mine if n.startswith("h/")] or [n])
        n = rng.choice([n for n in code if not n.endswith(".in")])
        w.write(n, b"#inc " + h.encode() + b"\n" + m.files[n]); say(f"{n} reads {h}")
    elif kind == 11:
        n = rng.choice([n for n in code if not n.endswith(".in")])
        w.write(n, b"".join(x for x in m.files[n].splitlines(True) if not x.startswith(b"#"))); say(f"{n} reads nothing")
    elif kind == 12:
        heads = [n for n in mine if n.startswith("h/")]
        if heads:
            h = rng.choice(heads)
            if rng.random() < 0.8:
                for n in code:
                    left = m.files[n].replace(b"#inc " + h.encode() + b"\n", b"")
                    if left != m.files[n]:
                        w.write(n, left)
            w.delete(h); say(f"delete {h}")
    elif kind == 13:
        r = rng.choice([r for r in m.rules if r.tool == "cc"])
        g = rng.choice(["o/g0.h", "o/g1.h", "o/v.h"])
        src = r.inputs[0]
        if g in r.after and rng.random() < 0.5:
            r.after.remove(g); say(f"{src} doesn't wait for {g}")
        else:
            w.write(src, b"#inc " + g.encode() + b"\n" + m.files[src])
            if g not in r.after and rng.random() < 0.8:
                r.after.append(g)
            say(f"{src} reads {g}, waits for {r.after}")
    elif kind == 14:
        w.write(n, w.first[n]); say(f"{n} as at first")
    elif kind == 15:
        (c.dir / ".npkmake/stamps").unlink(missing_ok=True); say("no stamps")
    elif kind == 16:
        w.write("table", rng.choice([b"t0\n", b"t1\n", b"t1\nunused\n"])); say("table")


def one_random(new, seed):
    rng = random.Random(seed)
    files, rules = project(rng)
    w = World(new, f"model_{seed}", files, rules)
    w.first = dict(w.model.files)
    for _ in range(9):
        for _ in range(rng.choice([0, 1, 1, 1, 2, 3])):
            edit(w, rng)
        goals = rng.choice([["bin/p"]] * 4 + [["check"], ["o/s1.o"], ["after"], ["o/V.txt", "bin/p"]])
        flags = rng.choice([[]] * 8 + [["-B"], ["--rehash"]])
        if seed % 2:
            # a second source of chance, so that the projects stay what they were
            flags = flags + random.Random(seed * 100 + _).choice([[], ["-k", "-j8"], ["-k", "-j2"], ["-k", "-j8"], ["-k"]])
        run_phony(w, goals, flags)
        # let the stamps settle now and then, so that later runs trust them
        if rng.random() < 0.35:
            time.sleep(SETTLE)
    shutil.rmtree(w.case.dir)
    return 9


def run_phony(w, goals, flags):
    """The job of the phony rule names what it writes, which is /dev/null."""
    real = w.model.run

    def run(*a):
        code, jobs, why, diag = real(*a)
        return code, [PHONY.get(j, j) for j in jobs], why, diag
    w.model.run = run
    try:
        w.build(*goals, flags=flags)
    finally:
        w.model.run = real


def long_lists(new):
    """A rule whose inputs take 17 MB in the state file: its record is read back like any other."""
    c = new("long_lists")
    deep = "/".join(["d" * 250] * 6)
    (c.dir / deep).mkdir(parents=True)
    for i in range(11200):
        (c.dir / deep / str(i)).write_text("")
    c.write("Npkfile", f'rule "a" : glob("{deep}/*") {{ run ["cp", "/dev/null", "a"] }}\n')
    c.run(0, "--explain", says="a: NoRecord")
    c.want((c.dir / ".npkmake/state").stat().st_size > 17_000_000, "the record is shorter than it was meant to be")
    c.run(0, "--explain", says="a: UpToDate")
    shutil.rmtree(c.dir)
    return 1


def table_at_once(new):
    """The same rows with 8 jobs, which may begin in another order."""
    return table(new, "table_j8", ["-k", "-j8"])


def table(new, name="table", flags=()):
    """Doc 04 section 3, row by row. The jobs are written here by hand, and the model has to say the same."""
    files, rules = project(None)
    files["s1.c"] = "#inc h/1.h\nint s1\n"      # reads no header that a rule makes
    rules[1].after = []
    w = World(new, name, files, rules)
    c, n = w.case, 0
    every = ["o/g0.h", "o/s0.o", "o/s1.o", "o/s2.o", "bin/p"]

    def row(jobs, *goals):
        nonlocal n
        n += 1
        w.build(*(goals or ["bin/p"]), flags=flags)
        ran = c.read("jobs").decode().split() if c.there("jobs") else []
        c.want(ran == jobs or (flags and sorted(ran) == sorted(jobs)), f"the jobs were {ran}, and {jobs} are due")
        time.sleep(SETTLE)       # so the next row meets stamps that are trusted
    f = w.model.files
    row(every)
    row([])
    w.write("s1.c", f["s1.c"] + b"; note\n")
    row(["o/s1.o"])
    w.write("s1.c", f["s1.c"] + b"; again\n")
    w.write("s2.c", f["s2.c"] + b"int more\n")
    row(["o/s1.o", "o/s2.o", "bin/p"])
    for r in rules[:3]:
        r.opt = "-O0"
    row(["o/s0.o", "o/s1.o", "o/s2.o", "bin/p"])
    w.write("cc", f["cc"] + b"# more\n", 0o755)
    row(["o/s0.o", "o/s1.o", "o/s2.o"])
    w.write("table", b"t9\n")
    row(["o/s0.o", "bin/p"])
    w.env["PASSED"] = "p1"
    row(["o/s0.o", "o/s1.o", "bin/p"])
    w.env["OTHER"] = "1"
    row([])
    w.write("o/s1.o", b"by hand\n")
    row(["o/s1.o"])
    was = (c.dir / "h/1.h").stat()
    w.write("h/1.h", f["h/1.h"].replace(b"int h1", b"int H1"))
    os.utime(c.dir / "h/1.h", ns=(was.st_atime_ns, was.st_mtime_ns))
    row(["o/s1.o", "bin/p"])
    w.write("s1.c", f["s1.c"].replace(b"#inc h/1.h\n", b""))
    w.delete("h/1.h")
    row(["o/s1.o", "bin/p"])
    row(["o/g1.h"], "o/g1.h")
    w.write("s2.c", b"#inc o/g1.h\n" + f["s2.c"])
    row(["o/s2.o"])                               # an error, with the edge to add
    c.want('add "o/g1.h" to its inputs' in c.out, "the edge isn't named")
    rules[2].after.append("o/g1.h")
    row(["o/s2.o", "bin/p"])
    row(["o/v.h"], "o/V.txt")
    w.delete("o/V.txt")
    row(["o/v.h"], "o/V.txt")                     # one of two outputs: the recipe, once
    for _ in range(2):                            # a phony prerequisite: the target, each time
        n += 1
        run_phony(w, ["after"], flags)
    return n + a_new_name(new, flags)


def a_new_name(new, flags):
    c = new("glob_j8" if flags else "glob")
    c.write("ld", LD, 0o755)
    c.write("a.x", "a")
    c.write("Npkfile", 'let L := glob("*.x")\nrule "all" : L { run ["./ld", "all"] + L }\n')
    c.run(0, *flags, jobs=["all"])
    c.write("b.x", "b")
    c.run(0, *flags, "--explain", jobs=["all"], says="all: RecipeChanged")
    c.want(c.read("all") == b"ab", "the new file isn't in it")
    return 1


# --- the stamps -----------------------------------------------------------------

FIELDS = ("dev_major", "dev_minor", "ino", "mode", "size", "mtime_sec", "mtime_nsec", "ctime_sec", "ctime_nsec")
STAMP = struct.Struct("<IIQIQqIqI")


def read_stamps(data):
    assert data[:8] == b"NPKST01\n" and sha(data[:-32]) == data[-32:]
    version, zero, size, count = struct.unpack("<IIQQ", data[8:32])
    assert (version, zero, size) == (1, 0, len(data) - 64)
    at, out = 32, {}
    for _ in range(count):
        n, = struct.unpack_from("<I", data, at)
        name = data[at + 4:at + 4 + n]
        at += 4 + n
        out[name.decode()] = (data[at:at + 32], STAMP.unpack_from(data, at + 32))
        at += 32 + STAMP.size
    assert at == len(data) - 32 and list(out) == sorted(out) and len(out) == count
    return out


def stamps_file(table):
    body = b"".join(struct.pack("<I", len(n.encode())) + n.encode() + d + STAMP.pack(*s) for n, (d, s) in sorted(table.items()))
    head = b"NPKST01\n" + struct.pack("<IIQQ", 1, 0, len(body), len(table))
    return head + body + sha(head + body)


def stamp_of(p):
    s = os.stat(p)
    return (os.major(s.st_dev), os.minor(s.st_dev), s.st_ino, s.st_mode, s.st_size,
            *divmod(s.st_mtime_ns, 10**9), *divmod(s.st_ctime_ns, 10**9))


def small(new, name):
    c = new(name)
    c.write("cc", CC, 0o755)
    c.write("a.c", "#inc a.h\nint a\n")
    c.write("a.h", "int h\n")
    c.write("Npkfile", 'rule "a.o" : ["a.c"] { depfile = "a.d" run ["./cc", "-O", "a.c", "a.o", "a.d"] }\n')
    return c


def stamps(new):
    """What's kept, that it's used, and when it isn't."""
    c = small(new, "stamps")
    c.run(0, jobs=["a.o"])
    kept = lambda: read_stamps(c.read(".npkmake/stamps")) if c.there(".npkmake/stamps") else {}  # noqa: E731
    c.want(not kept(), "a stamp of a file that was just written was kept")
    time.sleep(SETTLE)
    c.run(0, jobs=[])
    good = kept()
    c.want(sorted(good) == ["./cc", "a.c", "a.h", "a.o"], f"the stamps are for {sorted(good)}")
    for n, (d, s) in good.items():
        c.want(d == sha(c.read(n)) and s == stamp_of(c.dir / n), f"the stamp of {n} is wrong")
    raw = c.read(".npkmake/stamps")
    c.run(0, jobs=[])
    c.want(c.read(".npkmake/stamps") == raw, "nothing changed, and the stamps did")
    inode = lambda: (c.dir / ".npkmake/stamps").stat().st_ino  # noqa: E731

    # A digest that isn't the file's is believed, so the file wasn't read; and with --rehash it was.
    lie = b"\1" * 32
    for n, why in (("a.c", "InputChanged"), ("a.h", "DiscoveredInputChanged"), ("./cc", "ToolChanged"), ("a.o", "OutputChanged")):
        bad = stamps_file({**good, n: (lie, good[n][1])})
        c.write(".npkmake/stamps", bad)
        c.run(0, "--rehash", "--explain", jobs=[], says="a.o: UpToDate")
        c.want(kept()[n] == good[n], "--rehash left a wrong digest")
        c.write(".npkmake/stamps", bad)
        state = c.read(".npkmake/state")
        c.run(0, "--explain", jobs=["a.o"], says=f"a.o: {why}")
        c.write(".npkmake/state", state)
        (c.dir / ".npkmake/stamps").unlink()
        c.run(0, jobs=[])
        time.sleep(SETTLE)
        c.run(0, jobs=[])
        good = kept()
    # One field that differs, and the file is read.
    for i, f in enumerate(FIELDS):
        s = list(good["a.c"][1])
        s[i] ^= 1
        c.write(".npkmake/stamps", stamps_file({**good, "a.c": (lie, tuple(s))}))
        c.run(0, "--explain", jobs=[], says="a.o: UpToDate")
        c.want(kept() == good, f"the right stamp wasn't put back after a change of {f}")
    # Times that a later write could leave again: never kept.
    os.utime(c.dir / "a.h", (2**32, 2**32))
    time.sleep(SETTLE)
    c.run(0, jobs=[])
    c.want("a.h" not in kept() and "a.c" in kept(), "the stamp of a file from the future was kept")
    # Before 1970 a time is a negative number.
    os.utime(c.dir / "a.h", (-5, -5))
    time.sleep(SETTLE)
    c.run(0, jobs=[])
    c.want(kept()["a.h"][1] == stamp_of(c.dir / "a.h") and kept()["a.h"][1][5] == -5, "a time before 1970 is wrong")
    was = inode()
    c.run(0, jobs=[])
    c.want(inode() == was, "a stamp from before 1970 isn't used, so the file was written again")
    # Another rule's stamps stay, and those of files that are gone don't.
    c.write("b", "x")
    c.write("Npkfile", c.read("Npkfile") + b'rule "b.o" : ["b"] { run ["cp", "b", "b.o"] }\n')
    c.run(0, "b.o")
    time.sleep(SETTLE)
    c.run(0, "b.o", jobs=[])
    c.want({"a.c", "b", "b.o", "/usr/bin/cp"} <= set(kept()), "a stamp was lost")
    (c.dir / "b").unlink()
    c.write("a.c", c.read("a.c") + b"int b\n")
    c.run(0, "a.o", jobs=["a.o"])
    c.want("b" not in kept() and "b.o" in kept(), "the stamp of a file that's gone stayed")
    # Two builds at once: what one adds while the other runs stays.
    c.write("b", "y")
    c.write("Npkfile", c.read("Npkfile") + b'rule "slow" : ["a.c"] { shell "until [ -e go ]; do sleep 0.02; done; echo x > slow" }\n')
    (c.dir / ".npkmake/stamps").unlink()
    time.sleep(SETTLE)
    p = subprocess.Popen([c.program, "slow"], cwd=c.dir, env=ENV, stdout=subprocess.DEVNULL)
    time.sleep(0.3)
    c.run(0, "b.o")
    c.want("b" in kept() and "a.c" not in kept(), "the test's two builds didn't overlap")
    c.write("go", "")
    c.want(p.wait(timeout=60) == 0, "the slow build failed")
    c.want({"a.c", "b"} <= set(kept()), "one build's stamps took away the other's")
    return 30


def writes_in_one_step(new):
    """A rewrite of the same length straight after a build is always seen."""
    c = small(new, "same_step")
    for i in range(60):
        with open(c.dir / "a.h", "r+b") as f:
            f.write(b"int %d" % (i % 10))
        c.run(0, jobs=["a.o"])
        c.want(c.read("a.o").splitlines()[1] == b"int %d" % (i % 10), "the old content was kept")
    return 60


def saved_just_before(new):
    """A header that's written straight before a recipe begins isn't taken for one written
    during it. No rule names it, so nothing but its time speaks for it."""
    c = new("just_before")
    c.write("cc", CC, 0o755)
    c.write("a.c", "#inc a.h\nint a\n")
    # it writes at the start of a step of the kernel's clock, so that the recipe begins in the same step
    c.write("w.py", "import os, time\ndata = open('h', 'rb').read()\nopen('first', 'wb').write(data)\nopen('a.h', 'ab').close()\nos.stat('a.h')\n"
            "t = time.clock_gettime_ns(5)\nwhile time.clock_gettime_ns(5) == t:\n    pass\n"
            "f = os.open('a.h', os.O_WRONLY | os.O_TRUNC)\nos.write(f, data)\nos._exit(0)\n")
    c.write("Npkfile", 'rule "first" : ["h"] { run ["/usr/bin/python3", "-I", "-S", "w.py"] }\n'
            'rule "a.o" : ["a.c"] { order_only = ["first"] depfile = "a.d" run ["./cc", "-O", "a.c", "a.o", "a.d"] }\ndefault ["a.o"]\n')
    for i in range(40):
        c.write("h", f"int {i}\n")
        c.run(0, jobs=["a.o"])
        c.want("was written while" not in c.out, "a header from before the recipe counts as written during it")
    return 40


def stamps_damage(new):
    """Stamps that can't be used are set aside, and only cost a reading."""
    c = small(new, "stamps_damage")
    c.run(0)
    time.sleep(SETTLE)
    c.run(0, jobs=[])
    good = c.read(".npkmake/stamps")
    t = read_stamps(good)
    one = lambda name, body, n=1: name + struct.pack("<IIQQ", 1, 0, len(body), n) + body  # noqa: E731
    fix = lambda b: b + sha(b)  # noqa: E731
    entry = struct.pack("<I", 1) + b"a" + b"\1" * 32 + STAMP.pack(*t["a.c"][1])
    bad = [good[:n] for n in (0, 8, 63, 64, len(good) - 1)] + [good + b"\0", good[:40] + bytes([good[40] ^ 1]) + good[41:]]
    bad += [fix(one(b"NPKMK01\n", entry)), fix(one(b"NPKST01\n", entry[:-1])), fix(one(b"NPKST01\n", entry + b"\0")),
            fix(one(b"NPKST01\n", entry + entry, 2)), fix(one(b"NPKST01\n", entry, 2)), fix(one(b"NPKST01\n", entry, 0)),
            fix(one(b"NPKST01\n", struct.pack("<I", 0) + entry[5:])), fix(one(b"NPKST01\n", b"\xff\xff\xff\xff" + entry[4:])),
            fix(good[:8] + struct.pack("<I", 2) + good[12:-32]), fix(good[:16] + struct.pack("<Q", len(good) - 63) + good[24:-32]), fix(good[:24] + b"\xff" * 8 + good[32:-32])]
    for i, b in enumerate(bad):
        c.name = f"stamps_damage, number {i}"
        c.write(".npkmake/stamps", b)
        c.run(0, jobs=[], says=["NPKMAKE-STATE-001", ".npkmake/stamps"])
        c.want(read_stamps(c.read(".npkmake/stamps")) == t, "no good file was written after it")
    # Where nothing can be written, a build with nothing to do is still good.
    (c.dir / ".npkmake/stamps").unlink()
    (c.dir / ".npkmake/lock").unlink()
    (c.dir / ".npkmake/lock").mkdir()
    c.name = "stamps_damage, no lock"
    c.run(0, jobs=[], says="nothing to do")
    c.write("a.h", "int other\n")
    c.run(1, jobs=["a.o"], says="NPKMAKE-STATE-002")
    return len(bad) + 2


# --- the commit, stopped after each of its steps ----------------------------------

libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


def stop_after(c, steps):
    """Runs npkmake until `steps` of its stops at system calls have passed with the lock held, and kills it there.

    True when it got so far. A system call stops twice, before and after."""
    p = subprocess.Popen([c.program], cwd=c.dir, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         preexec_fn=lambda: libc.ptrace(0, 0, None, None))      # PTRACE_TRACEME
    held, sig = 0, 0
    lock = str(c.dir / ".npkmake/lock")
    while True:
        _, status = os.waitpid(p.pid, 0)
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            p.returncode = 0
            return False
        sig = os.WSTOPSIG(status)
        sig = 0 if sig == signal.SIGTRAP else sig
        if not held:
            fds = f"/proc/{p.pid}/fd"
            held = any(os.path.realpath(f"{fds}/{f}") == lock for f in os.listdir(fds))
        elif held <= steps:
            held += 1
        if held > steps:
            os.kill(p.pid, signal.SIGKILL)
            os.waitpid(p.pid, 0)
            p.returncode = -9
            return True
        if libc.ptrace(24, p.pid, None, sig) != 0:        # PTRACE_SYSCALL
            raise SystemExit("FAILED: AT-12: this machine doesn't allow ptrace, so the commit can't be stopped")


def stopped_commits(new):
    base = small(new, "commit_base")
    base.write("b.c", "int b\n")
    base.write("Npkfile", base.read("Npkfile") + b'rule "b.o" : ["b.c"] { run ["cp", "b.c", "b.o"] }\ndefault ["a.o", "b.o"]\n')
    base.run(0)
    time.sleep(SETTLE)
    base.run(0)
    base.write("a.h", "int changed\n")
    time.sleep(SETTLE)
    seen = set()
    for steps in range(1, 1000):
        c = new(f"commit_{steps}")
        shutil.copytree(base.dir, c.dir, symlinks=True, dirs_exist_ok=True)
        before = c.read(".npkmake/state")
        if not stop_after(c, steps):
            break
        after = c.read(".npkmake/state")
        c.want([r[1] for r in read_state(after)] == [b"a.o", b"b.o"], "the state file isn't whole")
        seen.add((after != before, len([f for f in os.listdir(c.dir / ".npkmake") if ".tmp." in f])))
        c.run(0, jobs=["a.o"] if after == before else [])
        c.want(c.read("a.o") == b"-O \nint changed\nint a\n", "the product is wrong")
        c.run(0, "-B")
        c.want(not [f for f in os.listdir(c.dir / ".npkmake") if ".tmp." in f], "a temporary file stayed for good")
        shutil.rmtree(c.dir)
    base.want(seen >= {(False, 0), (False, 1), (True, 0), (True, 1)}, f"the stops met only {seen}")
    return steps - 1


class Regs(ctypes.Structure):      # struct user_regs_struct of x86-64
    _fields_ = [(n, ctypes.c_ulonglong) for n in "r15 r14 r13 r12 rbp rbx r11 r10 r9 r8 rax rcx rdx rsi rdi orig_rax rip cs eflags rsp ss fs_base gs_base ds es fs gs".split()]


# What a full disk can stop: write, fsync, openat, rename, writev, pwrite64
DISK = {1: "write", 74: "fsync", 257: "openat", 82: "rename", 20: "writev", 18: "pwrite64"}


def fail_at(c, which):
    """Runs a build in which the call number `which` of DISK behind the lock isn't done and
    gives ENOSPC. Its name, the exit code and the errors; no name when there were fewer calls."""
    p = subprocess.Popen([c.program], cwd=c.dir, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                         preexec_fn=lambda: libc.ptrace(0, 0, None, None))
    held, count, name, inside, hit = False, 0, "", False, False
    lock, regs = str(c.dir / ".npkmake/lock"), Regs()
    while True:
        _, status = os.waitpid(p.pid, 0)
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            p.returncode = os.waitstatus_to_exitcode(status)
            err = p.stderr.read()
            p.stderr.close()
            return name, p.returncode, err
        sig = os.WSTOPSIG(status)
        if sig == signal.SIGTRAP:
            sig = 0
            libc.ptrace(12, p.pid, None, ctypes.byref(regs))        # PTRACE_GETREGS
            if hit:                      # behind the call that wasn't done
                hit = False
                regs.rax = (1 << 64) - 28
                libc.ptrace(13, p.pid, None, ctypes.byref(regs))    # PTRACE_SETREGS
            elif not held:
                fds = f"/proc/{p.pid}/fd"
                held = any(os.path.realpath(f"{fds}/{f}") == lock for f in os.listdir(fds)) and regs.rax != (1 << 64) - 38
            elif regs.rax == (1 << 64) - 38 and regs.orig_rax in DISK:      # before a call
                count += 1
                if count == which:
                    name, hit = DISK[regs.orig_rax], True
                    regs.orig_rax = (1 << 64) - 1
                    libc.ptrace(13, p.pid, None, ctypes.byref(regs))
        if libc.ptrace(24, p.pid, None, sig) != 0:
            raise SystemExit("FAILED: AT-22: this machine doesn't allow ptrace, so no call can be made to fail")


def full_disk(new):
    """AT-22: each call of the commit fails once with `no space left`."""
    base = small(new, "full_base")
    base.run(0)
    base.write("a.h", "int changed\n")
    time.sleep(SETTLE)
    met = set()
    for which in range(1, 200):
        c = new(f"full_{which}")
        shutil.copytree(base.dir, c.dir, symlinks=True, dirs_exist_ok=True)
        before = c.read(".npkmake/state")
        name, code, err = fail_at(c, which)
        if not name:
            break
        after = c.read(".npkmake/state")
        met.add((name, after != before))
        c.want([r[1] for r in read_state(after)] == [b"a.o"], f"{name}: the state file isn't whole")
        c.want(code in (0, 1), f"{name}: exit {code}")
        c.want(after != before or (code == 1 and err), f"{name}: the record is lost and nobody says so: {code} {err}")
        c.want(c.read("a.o") == b"-O \nint changed\nint a\n", f"{name}: the product is wrong")
        c.run(0, jobs=["a.o"] if after == before else [])
        c.run(0, "-B")
        c.want(not [f for f in os.listdir(c.dir / ".npkmake") if ".tmp." in f], f"{name}: a temporary file stayed for good")
        shutil.rmtree(c.dir)
    base.want({n for n, _ in met} >= {"write", "fsync", "openat", "rename"}, f"only these calls failed: {met}")
    return which - 1


# --- depfiles -------------------------------------------------------------------

def depfiles_in_rules(new):
    n = 0
    # what's wrong with a depfile
    c = new("depfile_wrong")
    c.write("in", "x")
    c.write("d/x", "x")
    os.mkfifo(c.dir / "pipe")
    c.write("w", '#!/bin/sh\necho o >> jobs\necho x > o\n[ -z "$1" ] || printf "$1" > o.d\n', 0o755)
    for words, text in (("didn't write its depfile", ""), ("o.d:1: a line of a depfile has no colon", "o\\n"), ("speaks of p", "p: in\\n"),
                        ("a depfile without a rule", "\\n"), ("names gone, which isn't there", "o: in gone\\n"),
                        ("pipe can't be read", "o: pipe\\n")):
        c.write("Npkfile", f'rule "o" : ["in"] {{ depfile = "o.d" run ["./w", "{text.replace(chr(92), chr(92) * 2)}"] }}\n')
        c.name = f"depfile_wrong, {words}"
        for _ in range(2):          # and again, since nothing was recorded
            c.run(1, jobs=["o"], says=["NPKMAKE-STATE-005" if "pipe" in words else "NPKMAKE-RECIPE-005", words])
            c.want(not c.there("o"), "the output of a rule that failed stayed")
        n += 1
    c.write("Npkfile", 'rule "o" : ["in"] { depfile = "o.d" run ["./w", "o: in d /dev/null o ./in\\n"] }\n')
    c.run(0, jobs=["o"])
    c.want([r[7] for r in read_state(c.read(".npkmake/state"))] == [struct.pack("<II", 1, 1) + b"d" + names_digest(["x"])],
           "the record isn't the directory alone")
    c.write("d/y", "")
    c.run(0, "--explain", jobs=["o"], says="DiscoveredInputChanged")
    time.sleep(SETTLE)
    # an old depfile isn't this run's answer
    c.write("Npkfile", 'rule "o" : ["in"] { depfile = "o.d" run ["./w", ""] }\n')
    c.run(1, says="didn't write its depfile")
    # a rule that gets a depfile, and one that loses it
    c.write("Npkfile", 'rule "o" : ["in"] { run ["./w", "o: in d\\n"] }\n')
    c.run(0, jobs=["o"])
    c.write("Npkfile", 'rule "o" : ["in"] { depfile = "o.d" run ["./w", "o: in d\\n"] }\n')
    c.run(0, "--explain", jobs=["o"], says="DiscoveredInputChanged")
    c.write("Npkfile", 'rule "o" : ["in"] { run ["./w", "o: in d\\n"] }\n')
    c.run(0, "--explain", jobs=["o"], says="DiscoveredInputChanged")
    c.run(0, jobs=[])
    n += 5

    # `cwd`: the names start from there, and the target may be written both ways
    for target in ("a.o", "sub/a.o"):
        c = new("depfile_cwd_" + target.replace("/", "_"))
        c.write("sub/w", f'#!/bin/sh\necho o >> ../jobs\ncat a.c a.h ../up.h > a.o\necho "{target}: a.c ./a.h ../up.h" > a.d\n', 0o755)
        for f in ("sub/a.c", "sub/a.h", "up.h"):
            c.write(f, f)
        c.write("Npkfile", 'rule "sub/a.o" : ["sub/a.c"] { cwd = "sub" depfile = "sub/a.d" run ["./w"] }\n')
        c.run(0, jobs=["o"])
        c.run(0, jobs=[])
        for f in ("sub/a.h", "up.h"):
            c.write(f, "new")
            c.run(0, "--explain", jobs=["o"], says="DiscoveredInputChanged")
        n += 1

    # a file that a rule makes, under another name for it
    for i, name in enumerate(("gen/g.h", "x/../gen/g.h", "@/gen/g.h", "@/x/../gen/./g.h")):
        c = new(f"depfile_names_{i}")
        c.write("x/y", "")
        c.write("g.in", "1")
        c.write("w", f'#!/bin/sh\necho o >> jobs\ncat gen/g.h > o\necho "o: {name.replace("@", str(c.dir))}" > o.d\n', 0o755)
        text = 'rule "o" : [] { %s depfile = "o.d" run ["./w"] }\nrule "gen/g.h" : ["g.in"] { run ["cp", "g.in", "gen/g.h"] }\n'
        c.write("Npkfile", text % "")
        c.run(0, "gen/g.h")
        c.run(1, jobs=["o"], says=["NPKMAKE-GRAPH-003", 'add "gen/g.h" to its inputs'])
        c.want(not c.there("o"), "what was made without the edge stayed")
        c.write("Npkfile", text % 'order_only = ["gen/g.h"]')
        c.run(0, jobs=["o"])
        c.write("g.in", "2")
        c.run(0, "--explain", jobs=["o"], says="o: DiscoveredInputChanged")
        c.want(c.read("o") == b"2", "the old header is in it")
        # the edge is taken out again: the next run says so, though nothing else changed
        c.write("Npkfile", text % "")
        c.run(1, says="NPKMAKE-GRAPH-003")
        n += 1
    # waited for by way of another rule, which may be phony
    c = new("depfile_far")
    c.write("w", '#!/bin/sh\necho o >> jobs\ncat g > o\necho "o: g" > o.d\n', 0o755)
    c.write("Npkfile", 'rule "o" : [] { order_only = ["all"] depfile = "o.d" run ["./w"] }\nrule "all" : ["mid"] @phony { run ["true"] }\n'
                       'rule "mid" : [] { order_only = ["g"] run ["touch", "mid"] }\nrule "g" : [] { run ["touch", "g"] }\n')
    c.run(0, jobs=["o"])
    n += 1

    # `..` behind a symbolic link leads to another file, and a phony target makes none
    c = new("depfile_link")
    for p in ("far/sub/x", "far/g", "all"):
        c.write(p, "")
    (c.dir / "ln").symlink_to("far/sub")
    c.write("w", '#!/bin/sh\necho o >> jobs\necho x > o\necho "o: ln/../g all" > o.d\n', 0o755)
    c.write("Npkfile", 'rule "o" : [] { depfile = "o.d" run ["./w"] }\nrule "g" : [] { run ["touch", "g"] }\nrule "all" : [] @phony { run ["true"] }\n')
    c.run(0, "g")
    c.run(0, "o", jobs=["o"])
    c.want([len(r[7]) for r in read_state(c.read(".npkmake/state")) if r[1] == b"o"] == [4 + 4 + 3 + 32 + 4 + 7 + 32], "the record is wrong")
    n += 1

    # a header that's written while the recipe runs: what the recipe read isn't known
    c = new("depfile_moved")
    c.write("h", "1")
    c.write("in", "x")
    c.write("w", '#!/bin/sh\necho o >> jobs\ncat h > o\n[ -e still ] || echo 2 > h\necho "o: h" > o.d\n', 0o755)
    c.write("Npkfile", 'rule "o" : ["in"] { depfile = "o.d" run ["./w"] }\n')
    c.run(0, jobs=["o"], says=["NPKMAKE-RECIPE-006", "h was written while"])
    c.write("still", "")
    c.run(0, jobs=["o"])
    c.want(c.read("o") == b"2\n" and "RECIPE-006" not in c.out, "the second run isn't clean")
    c.run(0, jobs=[])
    # one that's written with what it had, and that was looked at before, is no doubt
    c.write("w", '#!/bin/sh\necho o >> jobs\ncat h > o\ntouch h\necho "o: h" > o.d\n', 0o755)
    c.run(0, jobs=["o"])
    c.want("RECIPE-006" not in c.out, "a header with its old content counts as another")
    c.run(0, jobs=[])
    n += 2
    # but one that its own rule had just made is known, however close the times are
    c = new("depfile_close")
    many = 60
    c.write("w", '#!/bin/sh\necho "$1" >> jobs\ncat "g$1" > "o$1"\necho "o$1: g$1" > "d$1"\n', 0o755)
    c.write("Npkfile", "".join(f'rule "o{i}" : [] {{ order_only = ["g{i}"] depfile = "d{i}" run ["./w", "{i}"] }}\n'
                               f'rule "g{i}" : [] {{ run ["touch", "g{i}"] }}\n' for i in range(many)))
    goals = [f"o{i}" for i in range(many)]
    c.run(0, *goals, jobs=[str(i) for i in range(many)])
    c.want("RECIPE-006" not in c.out, "a header that was there before counts as written meanwhile")
    c.run(0, *goals, jobs=[])
    return n + 2


def names_digest(names):
    f = lambda b: struct.pack("<Q", len(b)) + b  # noqa: E731
    return sha(f(b"names") + b"".join(f(n.encode()) for n in names))


def state_tag_7(new):
    """The list of what a depfile named, wrong in ways that only its own test finds."""
    c = small(new, "tag_7")
    c.run(0)
    r = read_state(c.read(".npkmake/state"))[0]
    c.want(r[7] == struct.pack("<II", 1, 3) + b"a.h" + sha(c.read("a.h")), "the record of the header is wrong")
    pack = lambda r: b"".join(struct.pack("<BI", t, len(b)) + b for t, b in sorted(r.items()))  # noqa: E731
    item = lambda s: struct.pack("<I", len(s)) + s + b"\1" * 32  # noqa: E731
    two = struct.pack("<I", 2)
    for i, b in enumerate((two + item(b"b") + item(b"a"), two + item(b"a") + item(b"a"), two + item(b"a"), item(b"a"), b"")):
        c.name = f"tag_7, number {i}"
        c.write(".npkmake/state", seal([pack({**r, 7: b})]))
        c.run(0, jobs=["a.o"], says="NPKMAKE-STATE-001")
    return 6


def strict_tools(new):
    """`--strict-tools`: nothing runs with a tool that npkmake.tools doesn't have as it is."""
    c = new("strict_tools")
    c.write("a", "x")
    c.write("t/x", "1")
    c.write("w", '#!/bin/sh\necho "$2" >> jobs\ncp "$1" "$2"\n', 0o755)
    c.write("Npkfile", 'default ["c", "d"]\nrule "b" : ["a"] { run ["./w", "a", "b"] }\nrule "c" : ["b"] { tools = ["t"] run ["./w", "b", "c"] }\n'
                       'rule "gen" : ["w"] { shell "cp w gen" }\nrule "d" : ["a", "gen"] { run ["./gen", "a", "d"] }\n')
    strict = lambda *a, **k: c.run(*a[:1], "--strict-tools", *a[1:], **k)  # noqa: E731
    strict(2, says=["NPKMAKE-TOOL-002", "isn't there"])
    pins = "# made by sha256sum\n\n" + subprocess.run(["sha256sum", "w", "/bin/sh", "/usr/bin/cp"], cwd=c.dir, capture_output=True, text=True).stdout
    c.write("npkmake.tools", pins.replace("  w", "  ./w"))
    strict(1, "c", jobs=["b"], says=["NPKMAKE-TOOL-001", "t has the digest", "doesn't name it; for c"])
    tree = c.out.split("t has the digest ")[1][:64]
    pins += tree + " *t\n"
    c.write("npkmake.tools", pins)
    strict(0, jobs=["c", "d"])                        # `gen` isn't on the list, and this build made it
    strict(0, jobs=[], says="nothing to do")
    c.write("w", c.read("w") + b"# more\n")
    strict(1, "b", jobs=[], says=["w has the digest " + sha(c.read("w")).hex(), "npkmake.tools has another; for b"])
    c.run(0, "b", jobs=["b"])                         # without the option it's only a reason to run
    c.write("t/x", "2")
    strict(1, "c", jobs=[], says="NPKMAKE-TOOL-001")
    good = "0" * 64
    bad = [good[1:] + "  w", good + " w", good + "  ", good[:-1] + "G  w", good[:-1] + "F  w", "\\" + good + "  w", good + "  w\n" + good + "  ./w", good]
    for i, b in enumerate(bad):
        c.name = f"strict_tools, list {i}"
        c.write("npkmake.tools", "#\n" + b + "\n")
        strict(2, jobs=[], says=["NPKMAKE-TOOL-002", f"npkmake.tools:{3 if i == 6 else 2}: "])
    return 7 + len(bad)


FIXED = [long_lists, strict_tools, stamps, writes_in_one_step, saved_just_before, stamps_damage, stopped_commits, full_disk, depfiles_in_rules, state_tag_7]


def run_all(program, root, many, rows=True):
    """The number of fixtures, rows of the table, stops and failed calls in the commit, and random builds."""
    shutil.rmtree(root, ignore_errors=True)
    new = lambda name: Case(program, root, name)  # noqa: E731
    # most of them wait for stamps to settle, most of the time
    with concurrent.futures.ThreadPoolExecutor(8 * (os.cpu_count() or 1)) as pool:
        jobs = {f.__name__: pool.submit(f, new) for f in [*FIXED, *[table, table_at_once] * rows]}
        mixed = [pool.submit(one_random, new, s) for s in range(many)]
        try:
            got = {k: j.result() for k, j in jobs.items()}
            builds = sum(j.result() for j in mixed)
        except BaseException:
            for j in [*jobs.values(), *mixed]:
                j.cancel()
            raise
    stops, rows = got.pop("stopped_commits") + got.pop("full_disk"), got.pop("table", 0) + got.pop("table_at_once", 0)
    return sum(got.values()), stops, rows, builds

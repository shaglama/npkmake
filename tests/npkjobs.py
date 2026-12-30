"""AT-15 to AT-18 with an Npkfile: several jobs at once, who shares the job server,
whose output stands together, what a signal leaves, and the options that have to do
with it. That the right recipes run with -j8 is checked by the model in hashes.py.
"""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jobs import need, most_at_once
from makejobs import alive


def sh(out, text, needs=(), more=""):
    """A rule whose recipe is one shell line."""
    q = lambda l: "[" + ", ".join(f'"{x}"' for x in l) + "]"  # noqa: E731
    return f'rule "{out}" : {q(needs)} {{ {more} shell "{text}" }}\n'


def job(name, seconds=.05, needs=()):
    return sh(name, f"echo + {name} >> log; sleep {seconds}; echo {name} > {name}; echo - {name} >> log", needs)


def most(text):
    return most_at_once(" ".join(re.findall(r"(?m)^[+-]", text)))


class Bench:
    def __init__(self, program, gnu, root):
        self.root = Path(root).resolve()
        (self.root / "bin").mkdir(parents=True)
        (self.root / "bin/npkmake").symlink_to(Path(program).resolve())
        (self.root / "bin/make").symlink_to(Path(gnu).resolve())
        self.path = {"own": self.root / "bin/npkmake", "gnu": self.root / "bin/make"}

    def place(self, files):
        d = Path(tempfile.mkdtemp(prefix="c.", dir=self.root))
        (d / "w").mkdir()
        (d / "tmp").mkdir()
        for f, t in files.items():
            (d / "w" / f).write_text(t)
        return d

    def env(self, d, **more):
        return {"PATH": f"{self.root}/bin:/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent", "TMPDIR": str(d / "tmp"), **more}

    def run(self, d, *args, which="own", code=0, **env):
        r = subprocess.run([self.path[which], *args], cwd=d / "w", env=self.env(d, **env), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        said = r.stdout.decode()
        need(r.returncode == code, f"{args} gave {r.returncode} and not {code}: {said[-900:]!r}")
        left = [str(x) for x in (d / "tmp").rglob("*")]
        need(not left, f"{args}: temporary files are left: {left}")
        return said


def how_many(b):
    """The number of jobs that run at once, and all of them run."""
    files = {"Npkfile": 'rule "all" : [' + ", ".join(f'"t{i}"' for i in range(40)) + '] @phony { run ["true"] }\n' + "".join(job(f"t{i}") for i in range(40))}
    def one(run):
        args, limit = run
        for _ in range(4):
            d = b.place(files)
            said = b.run(d, "-s", *args)
            text = (d / "w/log").read_text()
            got = most(text)
            need(text.count("+") == 40 and got <= limit, f"{args}: {text.count('+')} jobs, {got} at once")
            need(("JOBS-001" in said) == (args == ["-j200"]), f"{args} said {said!r}")
            if got == limit:
                d_ = b.run(d, *args)
                need("nothing to do" not in d_ and "true" in d_, "a phony goal has to run each time")
                return
        need(False, f"{args}: never more than {got} jobs at once")
    runs = [([], 1), (["-j1"], 1), (["-j2"], 2), (["-j7"], 7), (["-j16"], 16), (["-j"], 16), (["-j200"], 16), (["-j4", "-l", "0.0001"], 1), (["-j4", "-l", "900"], 4)]
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, runs))
    return len(runs)


def shared(b):
    """One job server for GNU Make above, npkmake with an Npkfile, and GNU Make below."""
    low = "all: a b c d\na b c d: ; @echo + >> log; sleep .08; echo - >> log\n"
    mid = ('rule "m" : ["t1", "t2", "t3", "l1", "l2"] @phony { run ["true"] }\n' + "".join(job(f"t{i}", .08) for i in range(1, 4)) +
           "".join(f'rule "l{i}" : [] @phony {{ run ["make", "--no-print-directory", "-f", "low"] }}\n' for i in (1, 2)))
    top = "all: a b n\na b: ; @echo + >> log; sleep .08; echo - >> log\nn: ; +@npkmake -s\n"
    n = 0
    for args, which, jobs, limit in ((["-j4"], "own", 11, 4), (["-j2"], "own", 11, 2), (["-j4", "-f", "top"], "gnu", 13, 4), (["-j3", "-f", "top"], "gnu", 13, 3),
                                    (["-j4", "--jobserver-style=pipe", "-f", "top"], "gnu", 13, 4)):
        for _ in range(4):
            d = b.place({"Npkfile": mid, "low": low, "top": top})
            said = b.run(d, *args, which=which)
            need("warning" not in said and "jobserver" not in said, f"AT-17: {args} said {said!r}")
            text = (d / "w/log").read_text()
            got = most(text)
            need(text.count("+") == jobs and got <= limit, f"AT-17: {args}: {text.count('+')} jobs of {jobs}, {got} at once")
            if got == limit:
                break
        else:
            need(False, f"AT-17: {args}: never more than {got} jobs at once")
        n += 1
    # a line without a + doesn't take part when GNU Make's server is a pipe that a shell closed
    d = b.place({"Npkfile": job("x"), "top": "all: ; @npkmake 7<&- 3<&- 4>&-\n"})
    said = b.run(d, "-j3", "--jobserver-style=pipe", "-f", "top", which="gnu")
    need("can't be used, so there's one job at a time" in said and (d / "w/x").exists(), f"a closed pipe: {said!r}")
    d = b.place({"Npkfile": job("x"), "top": "all: ; +@npkmake -j2\n"})
    said = b.run(d, "-j3", "-f", "top", which="gnu")
    need("isn't used" in said and (d / "w/x").exists(), f"-j below a server: {said!r}")
    # `make -n` starts it, and then it only prints
    d = b.place({"Npkfile": job("x"), "top": "all: ; +@npkmake\n"})
    said = b.run(d, "-n", "-f", "top", which="gnu")
    need("echo + x" in said and not (d / "w/x").exists(), f"below make -n: {said!r}")
    d = b.place({"Npkfile": job("x"), "top": "all: ; +@npkmake\n"})
    b.run(d, "-q", "-f", "top", which="gnu", code=1)
    need(not (d / "w/x").exists(), "below make -q something was made")
    return n + 4


def order(b):
    """Who goes first, and who has to wait."""
    # with two places the long way goes before the short ones, once its times are known
    rules = 'rule "all" : ["s1", "s2", "s3", "long3"] @phony { run ["true"] }\n' + "".join(job(f"s{i}", .02) for i in (1, 2, 3))
    rules += job("long1", .15) + job("long2", .15, ["long1"]) + job("long3", .15, ["long2"])
    d = b.place({"Npkfile": rules})
    b.run(d, "-j2")
    # With -Onone the parent prints each command just before launching it.
    # A short job can finish before the other child gets CPU time to log '+'.
    said = b.run(d, "-j2", "-B", "-Onone")
    launched = re.findall(r"echo \+ (\w+) >> log", said)
    second = (d / "w/log").read_text().splitlines()[12:]
    need("long1" in launched[:2], f"the longest way didn't go first: {launched}")
    expected = ["s1", "s2", "s3", "long1", "long2", "long3"]
    need(sorted(second) == sorted(f"{sign} {name}" for name in expected for sign in "+-"),
         f"missing or extra jobs: {second}")
    # one after the other, in the order of the file
    d = b.place({"Npkfile": rules})
    b.run(d)
    got = [x[2:] for x in (d / "w/log").read_text().splitlines() if x[0] == "+"]
    need(got == ["s1", "s2", "s3", "long1", "long2", "long3"], f"the order with one job was {got}")
    # a program that a rule makes is waited for, as with one job
    d = b.place({"Npkfile": 'rule "all" : ["tool", "x"] @phony { run ["true"] }\n' + sh("tool", "sleep .2; echo '#!/bin/sh' > tool; echo 'echo y > x' >> tool; chmod +x tool") +
                 'rule "x" : [] { run ["./tool"] }\n', "tool": "#!/bin/sh\nexit 7\n"})
    (d / "w/tool").chmod(0o755)
    b.run(d, "-j4")
    # `order_only` too
    d = b.place({"Npkfile": 'rule "x" : [] { order_only = ["y"] shell "cat y > x" }\n' + sh("y", "sleep .2; echo y > y")})
    b.run(d, "-j4")
    need((d / "w/x").read_text() == "y\n", "order_only wasn't waited for")
    return 4


def output(b):
    """What a recipe writes stands in one piece, with its lines before it."""
    rules = 'rule "all" : ["a", "b", "c"] @phony { run ["true"] }\n' + "".join(
        f'rule "{x}" : [] {{ shell "for i in 1 2 3 4 5; do echo {x}$i; echo {x}{x}$i >&2; sleep .02; done" run ["touch", "{x}"] }}\n' for x in "abc")
    for args, whole in ((["-j3"], True), (["-j3", "-Otarget"], True), (["-j3", "-Orecurse"], True), (["-j3", "-Onone"], False), (["-j3", "-Oline"], None)):
        d = b.place({"Npkfile": rules})
        said = b.run(d, *args)
        together = True
        for x in "abc":
            text = "".join(f"{x}{i}\n{x}{x}{i}\n" for i in range(1, 6))
            line = f"for i in 1 2 3 4 5; do echo {x}$i; echo {x}{x}$i >&2; sleep .02; done\n"
            due = line + text + (f"touch {x}\n" if whole else "")
            together = together and due in said
            need(all(said.splitlines().count(y) == 1 for y in text.splitlines()), f"{args}: a line of {x} is missing")
        need(together == (whole is not False), f"{args} gave {said!r}")
    # a failure's message comes after what the recipe wrote
    d = b.place({"Npkfile": sh("x", "echo said; exit 3")})
    said = b.run(d, "-j2", code=1)
    need(said == "echo said; exit 3\nsaid\nnpkmake: NPKMAKE-RECIPE-001: the recipe for x failed: exit code 3\n", f"a failure said {said!r}")
    # 9 MiB of it goes through a file
    d = b.place({"Npkfile": sh("x", "head -c 9437184 /dev/zero | tr '\\\\0' x; echo > x")})
    said = b.run(d, "-j2")
    need(said.count("x") > 9437184, "a long output isn't whole")
    # a job that writes as fast as it's read never leaves its pipe empty
    d = b.place({"Npkfile": sh("x", "head -c 300000000 /dev/zero; echo > x")})
    p = subprocess.Popen([b.path["own"], "-j2"], cwd=d / "w", env=b.env(d), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    _, status, used = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    need(p.returncode == 0 and used.ru_maxrss < 65536, f"300 MB from a job: exit code {p.returncode}, {used.ru_maxrss} KB of memory")
    return 8


def errors(b):
    bad = 'rule "all" : ["a", "b", "c"] @phony { run ["true"] }\n' + sh("a", "sleep .1; echo a > a", ["a1"]) + sh("a1", "sleep .1; exit 1") + job("b", .3) + job("c", .02, ["b"])
    d = b.place({"Npkfile": bad})
    said = b.run(d, "-j3", code=1)
    left = {x.name for x in (d / "w").iterdir()}
    need("waiting for the jobs that still run" in said and "b" in left and "c" not in left, f"without -k: {said!r} {left}")
    d = b.place({"Npkfile": bad})
    for args in (["-j3", "-k"], ["-k"], ["-j3", "-k", "all", "c"]):
        said = b.run(d, *args, code=1)
        left = {x.name for x in (d / "w").iterdir()}
        need("npkmake: all isn't built, because something that it needs failed\n" in said and "c isn't" not in said and {"b", "c"} <= left and "a" not in left, f"{args}: {said!r} {left}")
    # what ended well is remembered
    said = b.run(d, "-j3", "-k", "--explain", code=1)
    need("explain: b: UpToDate" in said and "explain: c: UpToDate" in said, f"-k forgot what was built: {said!r}")
    return 5


def asked(b):
    """-n, -q and -s."""
    rules = job("a", .01) + job("b", .01, ["a"]) + job("c", .01)
    d = b.place({"Npkfile": rules})
    said = b.run(d, "-n", "b", "c")
    need(said.count("# if what it needs changes") == 1 and said.count("echo +") == 3 and not (d / "w/log").exists(), f"-n said {said!r}")
    need(b.run(d, "-q", "b", "c", code=1) == "" and not (d / "w/log").exists(), "-q ran or said something")
    need(not (d / "w/.npkmake/state").exists(), "-n or -q wrote the state")
    need(b.run(d, "-s", "b", "c") == "", "-s said something")
    need(b.run(d, "-s", "b", "c") == "", "-s said something when there's nothing to do")
    need(b.run(d, "-q", "b", "c") == "", "-q says that something is due")
    need(b.run(d, "-n", "b", "c") == "npkmake: nothing to do\n", "-n says that something is due")
    # the number of jobs and the server aren't part of what a recipe is made from
    need(b.run(d, "-j5", "b", "c") == "npkmake: nothing to do\n", "-j5 made something anew")
    d = b.place({"Npkfile": sh("x", "echo $MAKEFLAGS > x")})
    b.run(d)
    need((d / "w/x").read_text() == "\n", "a recipe got MAKEFLAGS with one job")
    b.run(d, "-B", "-j3")
    text = (d / "w/x").read_text()
    need(re.fullmatch(r"-j3 --jobserver-auth=fifo:\S+\n", text), f"a recipe got {text!r}")
    need(b.run(d, "-j3") == "npkmake: nothing to do\n", "the job server made something anew")
    return 10


def group_of(pid):
    """None when the process has ended since it was seen."""
    try:
        return os.getpgid(pid)
    except ProcessLookupError:
        return None


def signals(b):
    """Every process of a job goes, and the files that it changed; what ended before is kept."""
    slow = ('rule "all" : ["done", "a", "b", "kept"] @phony { run ["true"] }\n' + sh("done", "echo d > done") +
            sh("a", "echo half > a; echo > ready.a; sleep 20; sleep 20", ["done"]) + sh("b", "echo half > b; (trap '' INT; echo > ready.b; exec sleep 21) & wait", ["done"]) +
            sh("kept", "echo > ready.k; sleep 20", ["done"]))
    deaf = 'rule "all" : ["a"] @phony { run ["true"] }\n' + sh("a", "trap '' TERM INT HUP; echo half > a; echo > ready.a; sleep 20; sleep 20")
    below = 'rule "all" : ["a"] @phony { run ["make", "-f", "low"] }\n' + sh("a", "echo a > a")
    low = "all: x y\nx y: ; @echo half > $@; echo > ready.$@; exec sleep 20\n"
    runs = [(slow, s, [s], 1.5, "Npkfile done kept") for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)]
    runs += [(deaf, "deaf", [signal.SIGTERM], 4, "Npkfile"), (deaf, "deaf twice", [signal.SIGTERM, signal.SIGINT], 1.5, "Npkfile"), (below, "below", [signal.SIGTERM], 4, "Npkfile a low")]

    def one(run):
        (text, name, sent, limit, left), args = run
        files = {"Npkfile": text}
        if "low" in left:
            files["low"] = low
        if "kept" in left:
            files["kept"] = "old\n"
        d = b.place(files)
        p = subprocess.Popen([b.path["own"], *args], cwd=d / "w", env=b.env(d), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        ready = set(re.findall(r"ready\.[abk]", text)) if "low" not in left else {"ready.x", "ready.y"}
        if not args:
            ready = {"ready.x"} if "low" in left else {"ready.a"}
        until = time.time() + 60      # a build of -O0 hashes slowly, and others run beside it
        while not all((d / "w" / f).exists() for f in ready):
            need(time.time() < until and p.poll() is None, f"AT-18: {name} {args}: the jobs never got ready")
            time.sleep(.01)
        parent_group = os.getpgid(p.pid)
        groups = {group_of(x) for x, line in alive(d) if x != p.pid} - {None}
        t = time.time()
        for s in sent:
            p.send_signal(s)
            time.sleep(.2)
        out, _ = p.communicate(timeout=30)
        took = time.time() - t
        what = f"AT-18: {name} {args}"
        need(p.returncode == -sent[0], f"{what} ended with {p.returncode}: {out!r}")
        need(took < limit + 1, f"{what} took {took:.1f} s")
        need(groups, f"{what}: no job found before sending the signal")
        need(parent_group not in groups, f"{what}: a job is in our own group")
        # a make's own recipes are in the group of that make
        until = time.time() + 1
        while (leftovers := alive(d)) and time.time() < until:
            time.sleep(.02)
        need(not leftovers, f"{what} left {leftovers}")
        got = " ".join(sorted(x.name for x in (d / "w").iterdir() if not x.name.startswith((".", "ready."))))
        need(got == left, f"{what} left the files {got!r} and not {left!r}: {out!r}")
        need(not list((d / "tmp").rglob("*")), f"{what} left temporary files")
        if "done" in left:
            said = b.run(d, "-n", "--explain")
            need("explain: done: UpToDate" in said, f"{what}: what ended before the signal is forgotten: {said!r}")

    todo = [(r, a) for r in runs for a in ([], ["-j4"])]
    with ThreadPoolExecutor(len(todo)) as pool:
        list(pool.map(one, todo))
    return len(todo)


def run_all(program, gnu, root):
    """The number of cases of AT-15, AT-16, AT-17 and AT-18."""
    b = Bench(program, gnu, root)
    with ThreadPoolExecutor(7) as pool:
        got = [pool.submit(f, b) for f in (how_many, order, errors, asked, output, shared, signals)]
        many, o, e, a, out, three, sig = [x.result() for x in got]
    return many + o + e + a, out, three, sig


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        print(run_all(sys.argv[1], sys.argv[2], Path(t) / "n"), "cases passed")

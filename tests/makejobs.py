"""AT-15 to AT-18 with whole builds from Makefiles: several jobs at once, makes
that share a job server over three levels, and signals.

The first part runs each case with GNU Make and with npkmake. Which of two jobs
that begin together writes first is chance, so a case may be run a few times
before both say the same; the exit code and the files that are left have to be
right each time.

How many jobs ran at once is counted by the jobs themselves, as in jobs.py.
"""
import fcntl
import os
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import jobs
import makeruns
from jobs import need, most_at_once


def r(name, seconds, needs=""):
    return f"{name}: {needs} ; @echo $@+; sleep {seconds}; echo $@-\n"


SHOW = "$(info read:$(MAKEFLAGS):)\nall: ; @echo 'run:$(MAKEFLAGS):$(MFLAGS)'\n"
SUB = "all: ; @$(MAKE) -f sub %s\n"
TWO = "all: s t ; @echo all\ns: ; @echo pre; :\n\t@$(MAKE) -f sub x y\n\t@echo post\n" + r("t", .5)
PLUS = "all: a\na: ; @echo one\n\t+echo two\n\techo three\n\t@+echo four\n\techo five\n"

# (arguments, Makefile, further files)
CASES = [
    # circles that no single way down can see: each waits for a job, and then for the other
    (["-j3"], "all: a b ; @echo all\na: x .WAIT b ; @echo a\nb: y .WAIT a ; @echo b\n" + r("x", .1) + r("y", .3), {}),
    (["-j3"], "all: a b ; @echo all\na: x .WAIT b ; @echo a\nb: y .WAIT c ; @echo b\nc: z .WAIT a ; @echo c\n" + r("x", .1) + r("y", .3) + r("z", .5), {}),
    # which one may start, and when
    (["-j3", "a", "b"], ".NOTPARALLEL:\n" + r("a", .2) + r("b", .1), {}),
    (["-j3"], "all: d1 d2 ; @echo all\n" + r("d1", .1, "c1") + r("d2", .2, "c1") + r("c1", .1), {}),
    (["-j3"], "all: a b c d e ; @echo all\n" + r("a", .1) + r("b", .25) + r("c", .4) + r("d", .45) + r("e", .5), {}),
    (["-j2"], "all: a b c d e ; @echo all\n" + r("a", .1) + r("b", .25) + r("c", .4) + r("d", .1) + r("e", .25), {}),
    (["-j3"], "all: a b .WAIT c d ; @echo all $^\n" + r("a", .1) + r("b", .25) + r("c", .1) + r("d", .25), {}),
    (["-j3"], ".NOTPARALLEL: all\nall: a b ; @echo all\n" + r("a", .1) + r("b", .1, "c d") + r("c", .1) + r("d", .25), {}),
    (["-j3"], ".NOTPARALLEL:\nall: a b ; @echo all\n" + r("a", .1) + r("b", .1, "c d") + r("c", .1) + r("d", .05), {}),
    (["-j3"], "all: | a b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3"], "all: x.o y.o ; cat $^ > all\n%.o: %.c ; @sleep .1; cp $< $@; echo $@\nx.c: ; @echo x > $@; echo x.c\ny.c: ; @sleep .25; echo y > $@; echo y.c\n", {}),
    (["-j3"], "all: u v w ; @echo all\nu v &: s ; @echo uv; touch u v\nw: v ; @echo w\ns: ; @echo s; touch s\n", {}),
    (["-j4"], "all: u v w ; @echo all\nu v w &: s t ; @echo uvw; sleep .1; touch u v w\ns t: ; @sleep .1; echo s\n", {}),
    (["-j3"], "all: a.x a.y ; @echo all\n%.x %.y: %.s ; @echo $@ $*; sleep .1; touch $*.x $*.y\na.s: ; @echo s; touch $@\n", {}),
    (["-j3"], "all: d e ; @echo all\nd:: a ; @echo d1; sleep .1\nd:: b ; @echo d2\n" + r("a", .1) + r("b", .3) + r("e", .6), {}),
    (["-j3"], "all: a b ; @echo all\na: c ; @echo a\nb: a c ; @echo b\nc: d b; @echo c\nd: ; @sleep .1; echo d\n", {}),
    (["-j3"], "all: a b ; @echo all\na: x b ; @echo a\nb: y a ; @echo b\nx: ; @sleep .1; echo x\ny: ; @sleep .3; echo y\n", {}),
    (["-j3"], "all: p.c q.c ; @echo all\n%.c: %.b ; @cp $< $@; echo $@\np.b: ; @echo > $@; echo $@\n%.b: %.a ; @cp $< $@; echo $@; sleep .2\n", {"q.a": "q"}),
    (["-j3", "-r", "e.q"], "%.q: %.o ; @echo q\n%.o: %.m ; @echo o\n%.m: %.z ; @touch $@\n%.z: ; -@false\n", {}),
    (["-j3", "a", "b", "a", "f"], r("a", .1) + r("b", .25) + "f: a\n", {}),
    (["-j2", "a", "b", "c", "d"], "a: b\nb: c\nc: ;\nd:\n", {}),
    (["-j3", "a", "b", "c"], "a: x .WAIT y z ; @echo a\nb: y ; @echo b\nc: .WAIT x ; @echo c\n" + r("x", .1) + r("y", .2) + r("z", .05), {}),
    (["-j3"], "all: b\nb: | o ; @echo b\no: p ; @echo o; touch o\np: ; @sleep .1; echo p\n", {"o": "", "b": ""}),
    (["-j3"], "all: a b\na: s ; @sleep .1; echo a; touch a\nb: a s ; @echo b; touch b\n", {"s": "", "b": "", "a": ""}),
    (["-j3"], "all: a b\na: s ; @sleep .1; echo a; touch a\nb: a s ; @echo b; touch b\n$(shell touch s)", {"s": "", "b": "", "a": ""}),
    (["-j3"], ".SECONDEXPANSION:\nall: a b ; @echo all\na: ; @sleep .1; echo a\nb: a $$(shell echo n) ; @echo b $^\nn: ; @echo n\n", {}),
    (["-j3"], "all: a b ; @echo all\na: V = 1\nb: V = 2\na b: ; @sleep .1; echo $@ $(V)\n", {}),
    (["-j15"], "N = $(shell seq 60)\nall: $(N:%=t%) ; @echo all $(words $^)\nt%: ; @:\n", {}),
    (["-j3", "-l", "0.0001"], "all: a b ; @echo all\na: ; @echo a; sleep .1\nb: ; @echo b\n", {}),
    # errors
    (["-j3"], "all: a b c d ; @echo all\n" + r("a", .1) + "b: ; @sleep .2; false\n" + r("c", .4) + r("d", .5), {}),
    (["-j3", "-k"], "all: a b c d ; @echo all\n" + r("a", .1) + "b: ; @sleep .2; false\n" + r("c", .4) + r("d", .5) + "e: b; @echo e\n", {}),
    (["-j3", "-k", "all", "e"], "all: a b c d ; @echo all\n" + r("a", .1) + "b: ; @sleep .2; false\n" + r("c", .4) + r("d", .5) + "e: b; @echo e\n", {}),
    (["-j4", "-k"], "all: a b\na: a1 a2 ; @echo a\na1: ; @sleep .1; false\na2: ; @sleep .2; false\nb: a2 a1 ; @echo b\n", {}),
    (["-j4", "-k", "v", "u", "w"], "u v w &: s ; @echo uvw; sleep .1; false\ns: ; @sleep .1; echo s\n", {}),
    (["-j2"], "all: d e\nd:: ; @echo d1; sleep .1; false\nd:: ; @echo d2\ne: ; @sleep .3; echo e\n", {}),
    (["-j3"], "all: a b ; @echo all\na: ; -@false\n\t@echo a2\nb: ; @sleep .2; echo b\n", {}),
    (["-j2", "-k"], "all: a nope b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3"], "all: a b c ; @echo all\na: ; @sleep .2; echo a\nb: ; $(error boo)\nc: ; @echo c\n", {}),
    (["-j3"], "all: s t ; @echo all\ns: ; @sleep .05; $(MAKE) -f sub x y\n" + r("t", .5), {"sub": "x: ; @sleep .1; false\n" + r("y", .25)}),
    # Makefiles that rules make
    (["-j3"], "include m1 m2\nall: ; @echo $(A)$(B)\nm1: ; @sleep .1; echo A=1 > $@; echo $@\nm2: ; @sleep .25; echo B=2 > $@; echo $@\n", {}),
    (["-j3"], "-include m1 m2\nall: ; @echo $(A)$(B)\nm1: ; @sleep .1; false\nm2: ; @sleep .25; echo B=2 > $@; echo $@\n", {}),
    (["-j3"], SHOW + "Makefile: x ; @echo '#' >> $@; echo made:'$(MAKEFLAGS)'\nx: ; @touch x\n", {}),
    (["-j3", "-O"], SHOW + "Makefile: x ; @echo '#' >> $@; echo made:'$(MAKEFLAGS)'\nx: ; @touch x\n", {}),
    # asked, printed and touched one after the other
    (["-j3", "-q"], "all: a b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3", "-n"], "all: a b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3", "-t"], "all: a b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3", "-n"], "all: ; @echo x\n\t@$(MAKE) -f sub\n", {"sub": "y: ; echo y\n"}),
    (["-j3", "-n", "-O", "-w"], "all: a b; @echo all\na b: ; @echo $@1; echo $@2\n", {}),
    # what a make below is told
    (["-j3"], SUB % "", {"sub": SHOW}),
    (["-j3"], SUB % "-j", {"sub": SHOW}),
    (["-j3"], SUB % "-j1", {"sub": SHOW}),
    (["-j3"], SUB % "-j3", {"sub": SHOW}),
    (["-j3", "-O"], SUB % "-j2", {"sub": SHOW}),
    (["-j3", "-O"], SUB % "-Oline", {"sub": SHOW}),
    (["-j3"], SUB % "-O", {"sub": SHOW}),
    (["-j3", "-l4"], SUB % "-l", {"sub": SHOW}),
    (["-j"], SUB % "", {"sub": SHOW}),
    (["-j"], SUB % "-j2", {"sub": SHOW}),
    (["-j3", "-l", "2.5", "--warn-undefined-variables", "--no-silent", "--no-print-directory", "-O", "-Idir", "A=b", "--eval=X=1"], SHOW, {}),
    (["-j1", "-O"], SHOW, {}),
    (["-j2"], "MAKEFLAGS += -Oline\n" + SHOW, {}),
    (["-j2"], "MAKEFLAGS += -l3\n" + SHOW, {}),
    (["-j3"], "all: ; @MAKEFLAGS=' -j2 -Otarget' $(MAKE) -f sub\n", {"sub": "MAKEFLAGS += -j5 -Oline -l2\nall: ; @echo '$(MAKEFLAGS)'\n"}),
    (["-j3", "-O"], "all: ; @$(MAKE) -f sub\n", {"sub": "MAKEFLAGS += -j5 -Oline -l2\nall: ; @echo '$(MAKEFLAGS)'\n"}),
    (["-j3"], "MAKEFLAGS += -j2\nall: ; @echo '$(MAKEFLAGS)'\n", {}),
    ([], "MAKEFLAGS += -j3\nall: a b ; @echo '$(MAKEFLAGS)'\n" + r("a", .1) + r("b", .25), {}),
    # servers that can't be used
    (["-j3"], "all: ; @MAKEFLAGS=' -j3 --jobserver-auth=fifo:/nope' $(MAKE) -f sub\n", {"sub": SHOW}),
    (["-j3"], "all: ; @MAKEFLAGS=' -j3 --jobserver-auth=foo' $(MAKE) -f sub\n", {"sub": SHOW}),
    (["-j3"], "all: ; @MAKEFLAGS=' -j3 --jobserver-auth=57,58' $(MAKE) -f sub\n", {"sub": SHOW}),
    (["-j3"], "all: ; @MAKEFLAGS=' -j3 --jobserver-auth=-2,-2' $(MAKE) -f sub\n", {"sub": SHOW}),
    (["-j3"], "all: ; @MAKEFLAGS=' -j3' $(MAKE) -f sub\n", {"sub": SHOW}),
    # whose output stands together
    (["-j3", "-O"], "all: a b ; @echo all\n" + r("a", .3) + r("b", .1), {}),
    (["-j3", "-O", "-w"], "$(info reading)\nall: a b ; @echo all\n" + r("a", .3) + r("b", .1), {}),
    (["-j3", "-Oline", "-w"], "all: a b ; @echo all\na: ; @echo a1; sleep .2\n\t@echo a2\nb: ; @echo b1; sleep .1\n\t@sleep .3; echo b2\n", {}),
    (["-j3", "-Orecurse", "-w"], "$(info reading)\nall: a b ; @echo all\n" + r("a", .1) + r("b", .25), {}),
    (["-j3", "-O", "-w"], ".NOTPARALLEL:\nall: a b; @echo all\na b: ; @echo $@1; echo $@\n", {}),
    (["-j3", "-O", "-w"], PLUS, {}),
    (["-j3", "-Oline", "-w"], PLUS, {}),
    (["-j3", "-Orecurse", "-w"], PLUS, {}),
    (["-j3", "-O"], TWO, {"sub": r("x", .1) + r("y", .25)}),
    (["-j3", "-Orecurse"], TWO, {"sub": "$(info reading)\n" + r("x", .1) + r("y", .25)}),
    (["-j3", "-Orecurse"], TWO, {"sub": "x: ; @echo in; :\n\t@$(MAKE) -f sub2\n\t@echo out\n" + r("y", .25), "sub2": "z: z1 z2\n" + r("z1", .1) + r("z2", .2)}),
    (["-j2", "-O"], ".ONESHELL:\nall: a .WAIT b\na b: ; @x=$@\n\techo $$x\n\techo $$x$$x\n", {}),
    (["-j3", "-O", "-w"], "all: a\na: ; @echo a; false\n", {}),
]

# (arguments, Makefile, files, exit code, what it says): meant to differ
OWN = [
    (["-j20"], "a: ; @echo a\n", {}, 0, "npkmake: NPKMAKE-JOBS-001: a warning: this process runs 15 jobs at once and not 20\na\n"),
    (["-j16"], "a: ; @echo a\n", {}, 0, "a\n"),
    # what a failed recipe wrote stands before what's said of its file
    (["-j3", "-O"], ".DELETE_ON_ERROR:\nall: a\na: ; @echo a > a; echo said; false\n", {}, 2,
     "said\nmake: *** [Makefile:3: a] Error 1\nmake: *** Deleting file 'a'\n"),
]


class Bench:
    """Runs a make in a directory of its own, with a place of its own for temporary files."""

    def __init__(self, root, programs):
        self.root, self.n = Path(root).resolve(), 0
        self.root.mkdir(parents=True)
        self.path = {}
        for name, p in programs.items():
            (self.root / f"bin-{name}").mkdir()
            (self.root / f"bin-{name}/make").symlink_to(Path(p).resolve())
            self.path[name] = self.root / f"bin-{name}/make"

    def place(self, name, text, files):
        d = Path(tempfile.mkdtemp(prefix=name + ".", dir=self.root))
        (d / "w").mkdir()
        (d / "tmp").mkdir()
        (d / "w/Makefile").write_text(text)
        for f, t in files.items():
            (d / "w" / f).write_text(t)
            os.utime(d / "w" / f, (1e9, 1e9))      # all equally old: a tick between two of them would make one due
        return d

    def env(self, d, which, **more):
        return {"PATH": f"{self.root}/bin-{which}:/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent", "TMPDIR": str(d / "tmp"), **more}

    def run(self, which, d, args, limit=60):
        p = subprocess.run(["make", *args], executable=self.path[which], cwd=d / "w", env=self.env(d, which), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit)
        left = {x.name: x.read_bytes() for x in sorted((d / "w").iterdir())}
        return p.returncode, self.plain(p.stdout.decode("latin-1"), d, which), left

    def plain(self, s, d, which):
        s = s.replace(str(d / "w"), "HERE").replace(str(self.path[which]), "MAKE")
        s = re.sub(r"(fifo|fnm):/[^\s']*/tmp/[^\s']+", r"\1:NAME", s)
        return re.sub(r"(?m)^rm (.*)$", lambda m: "rm " + " ".join(sorted(m.group(1).split())), s)


def nothing_left(d, what):
    left = [str(x) for x in (d / "tmp").rglob("*")]
    need(not left, f"{what}: temporary files are left: {left}")


def compare(b, case):
    args, text, files = case
    for tries in range(12):
        d, e = b.place("gnu", text, files), b.place("own", text, files)
        due, got = b.run("gnu", d, args), b.run("own", e, args)
        nothing_left(e, case)
        if due == got:
            return None
        if due[0] != got[0] or list(due[2]) != list(got[2]) or Counter(due[1].splitlines()) != Counter(got[1].splitlines()):
            if tries > 1:      # under a great load a job may come too late even for that
                break
    return str(case), due, got


def same(b):
    with ThreadPoolExecutor(6) as pool:
        bad = [x for x in pool.map(lambda c: compare(b, c), CASES) if x]
    for args, text, files, code, says in OWN:
        d = b.place("own", text, files)
        got = b.run("own", d, args)
        nothing_left(d, args)
        if got[:2] != (code, says):
            bad.append((f"{args} {text!r}", (code, says), got))
    return len(CASES) + len(OWN), bad


# --- random builds -----------------------------------------------------------------------------------

def sum_up(g):
    # words and lines may come in another order, since `$^` and `$?` of two files that are made at once may too
    lines = Counter(" ".join(sorted(x.split())) for x in (g["out"] + g["err"]).splitlines() if "Waiting for unfinished" not in x)
    return g["code"], lines, tuple(g["left"])


def random_builds(program, gnu, root, first, many):
    """With -j3 a build ends as with one job, unless its Makefile leaves out what a
    file needs. There GNU Make's own two runs differ as well."""
    root.mkdir(parents=True)
    paths = {gnu: makeruns.called_make(gnu, root / "g"), program: makeruns.called_make(program, root / "o")}

    def one(seed):
        text, files, args, env = next(makeruns.mixed(seed, 1))
        got = []
        for k, (p, more) in enumerate(((program, []), (program, ["-j3"]), (gnu, []), (gnu, ["-j3"]))):
            if k == 2 and got[0] == got[1]:
                return None
            d = root / f"{seed}-{k}"
            makeruns.world(d, text, files)
            got.append(sum_up(makeruns.run(p, d, [*more, *args], env, paths[p])))
        return (f"seed {seed}: {text!r} {args}", got[0], got[1]) if got[2] == got[3] else None

    with ThreadPoolExecutor(8) as pool:
        return [x for x in pool.map(one, range(first, first + many)) if x]


# --- three levels of makes ---------------------------------------------------------------------------

JOB = "echo + >> $(LOG); sleep .08; echo - >> $(LOG)"
LEVELS = {
    "Makefile": f"all: t1 t2 t3 m1 m2\nt%: ; @{JOB}\nm%: ; +@$(MID) --no-print-directory -f mid N=$@\n",
    "mid": f"all: t1 t2 t3 l1 l2\nt%: ; @{JOB}\nl%: ; +@$(LOW) --no-print-directory -f low\n",
    "low": f"all: a b c d\na b c d: ; @{JOB}\n",
}


def levels(b):
    """Every order of the two makes over three levels. All together they have no
    more jobs than the first one was allowed, and they do reach that number."""
    runs = [(top, mid, low, n, style) for top in ("gnu", "own") for mid in ("gnu", "own") for low in ("gnu", "own")
            for n in (2, 4, 16) for style in ([], ["--jobserver-style=pipe"]) if not (style and top == "own")]

    def one(run):
        top, mid, low, n, style = run
        for tries in range(4):
            d = b.place("levels", LEVELS["Makefile"], {k: v for k, v in LEVELS.items() if k != "Makefile"})
            args = [f"-j{n}", *style, f"MID={b.path[mid]}", f"LOW={b.path[low]}", f"LOG={d}/log"]
            code, says, _ = b.run(top, d, args)
            need(code == 0 and says == "", f"AT-17: {run} gave {code} {says[-500:]!r}")
            nothing_left(d, f"AT-17: {run}")
            text = (d / "log").read_text()
            need(text.count("+") == 25, f"AT-17: {run}: {text.count('+')} jobs of 25 ran")
            most = most_at_once(text)
            need(most <= n, f"AT-17: {run}: {most} jobs at once")
            if most == n or (n == 16 and most > 8):
                return
        need(False, f"AT-17: {run}: never more than {most} jobs at once")

    with ThreadPoolExecutor(5) as pool:
        list(pool.map(one, runs))
    return len(runs)


def lost_token(b):
    """A make below that's killed takes its tokens with it, and the first one says so."""
    d = b.place("lost", "all: ; +-@$(MAKE) --no-print-directory -f sub\n", {"sub": "all: a b c\na b: ; @sleep .3\nc: ; @sleep .1; kill -9 $$PPID\n"})
    code, says, _ = b.run("own", d, ["-j3"])
    need(code == 0 and "NPKMAKE-JOBS-002: 2 of the job server's tokens" in says, f"AT-15: a killed sub-make gave {code} {says!r}")
    nothing_left(d, "AT-15: a killed sub-make")


def waits_for_the_lock(b):
    """What's collected isn't written while another make writes: it has the lock on the file of `--sync-mutex`."""
    d = b.place("mutex", "all: ; @echo now\n", {})
    (d / "m").write_text("")
    f = os.open(d / "m", os.O_RDWR)
    fcntl.lockf(f, fcntl.LOCK_EX, 1, 0)
    os.mkfifo(d / "q")
    q = os.open(d / "q", os.O_RDWR | os.O_NONBLOCK)
    os.write(q, b"+")
    env = b.env(d, "own", MAKEFLAGS=f" -j2 -Otarget --jobserver-auth=fifo:{d}/q --sync-mutex=fnm:{d}/m")
    p = subprocess.Popen(["make"], cwd=d / "w", env=env, stdout=subprocess.PIPE)
    ready, _, _ = select.select([p.stdout], [], [], .7)
    need(not ready, "AT-16: a job's output was written while another make had the lock")
    fcntl.lockf(f, fcntl.LOCK_UN, 1, 0)
    need(p.communicate(timeout=20)[0] == b"now\n" and p.returncode == 0, "AT-16: a job's output is lost after the wait for the lock")
    os.close(f)
    os.close(q)


def shells(b):
    """`$(shell)` finds a place in the runtime's table while all other jobs run."""
    d = b.place("shells", "N = $(shell seq 45)\nall: $(N:%=t%)\nt%: ; @sleep .05; echo $(shell echo s$*)\n", {})
    code, says, _ = b.run("own", d, ["-j"])
    need(code == 0 and sorted(says.split()) == sorted(f"s{i}" for i in range(1, 46)), f"AT-15: $(shell) beside 15 jobs gave {code} {says!r}")


# --- signals -------------------------------------------------------------------------------------------

def alive(d):
    """Each build has its own directory, even when -O0 and -O2 run in the same process."""
    # TMPDIR is passed on even to Npkfile jobs with no explicit env list.
    mark = b"TMPDIR=" + os.fsencode(d / "tmp")
    out = []
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                if mark in (p / "environ").read_bytes().split(b"\0"):
                    out.append((int(p.name), (p / "cmdline").read_bytes()))
            except OSError:
                pass
    return out


SLOW = "all: a b c d\na: ; @echo > a; echo > ready.a; exec sleep 20\nb: ; @echo > b; echo > ready.b; exec sleep 20\nc: now d ; @echo > ready.c; exec sleep 20\nd: ; @echo > d\nnow:\n.PRECIOUS: b\n"
STUBBORN = "all: a\na: ; @trap '' TERM INT HUP; echo > a; echo > ready.a; exec sleep 20\n"
BELOW = "all: a s\na: ; @echo > a; echo > ready.a; exec sleep 20\ns: ; +@$(MAKE) --no-print-directory -f sub\n"
DONE = "all: p.a\n%.a: %.m ; @echo > $@; echo > ready.a; exec sleep 20\n%.m: %.y ; @cp $< $@\n"
# (Makefile, further files, the signals, seconds that it may take, files that are left)
SIGNALS = [
    (SLOW, {"c": "old\n"}, [signal.SIGTERM], 2, "Makefile b c d"),
    (SLOW, {"c": "old\n"}, [signal.SIGINT], 2, "Makefile b c d"),
    (SLOW, {"c": "old\n"}, [signal.SIGHUP], 2, "Makefile b c d"),
    (STUBBORN, {}, [signal.SIGTERM], 6, "Makefile"),
    (STUBBORN, {}, [signal.SIGTERM, signal.SIGTERM], 1.5, "Makefile"),
    (BELOW, {"sub": "all: x y\nx: ; @echo > x; echo > ready.x; exec sleep 20\ny: ; @echo > y; echo > ready.y; exec sleep 20\n"}, [signal.SIGTERM], 3, "Makefile sub"),
    (DONE, {"p.y": "y"}, [signal.SIGTERM], 2, "Makefile p.y"),
]


def signals(b):
    """Files that were half made go, no process stays, and whoever started the
    build sees which signal ended it."""
    def one(job):
        (text, files, sent, limit, left), jobs_ = job
        d = b.place("signal", text, files)
        ready = {"ready." + x for x in re.findall(r"ready\.(\w)", text + "".join(files.values()))}
        if jobs_ == "-j1":
            ready = {"ready.a"}
        p = subprocess.Popen(["make", jobs_, "-O"], executable=b.path["own"], cwd=d / "w", env=b.env(d, "own"), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        until = time.time() + 20
        while time.time() < until and not all((d / "w" / f).exists() for f in ready):
            time.sleep(.01)
        need(time.time() < until, f"AT-18: {jobs_} {text!r}: the jobs never got ready")
        time.sleep(.05)
        t = time.time()
        for s in sent:
            # a terminal sends its signal to all; `kill` names one
            os.killpg(p.pid, s) if s == signal.SIGINT else p.send_signal(s)
            time.sleep(.2)
        out, _ = p.communicate(timeout=30)
        took = time.time() - t
        what = f"AT-18: {sent} {jobs_} {text!r}"
        need(p.returncode == -sent[0], f"{what} ended with {p.returncode}: {out!r}")
        need(took < limit + 1, f"{what} took {took:.1f} s")
        leftovers = alive(d)
        need(not leftovers, f"{what} left {leftovers}")
        files_left = " ".join(sorted(x.name for x in (d / "w").iterdir() if not x.name.startswith("ready.")))
        due = left if jobs_ != "-j1" else left.replace(" b c d", " c")
        need(files_left == due, f"{what} left the files {files_left!r} and not {due!r}: {out!r}")
        nothing_left(d, what)

    todo = [(s, j) for s in SIGNALS for j in ("-j4", "-j1")]
    with ThreadPoolExecutor(len(todo)) as pool:
        list(pool.map(one, todo))
    return len(todo)


def run_all(program, gnu, root):
    b = Bench(root, {"gnu": gnu, "own": program})
    with ThreadPoolExecutor(4) as pool:
        cases = pool.submit(same, b)
        three = pool.submit(levels, b)
        sig = pool.submit(signals, b)
        lost_token(b)
        waits_for_the_lock(b)
        shells(b)
        return cases.result(), three.result(), sig.result()


if __name__ == "__main__":
    program, gnu = map(str, (Path(p).resolve() for p in sys.argv[1:3]))
    with tempfile.TemporaryDirectory() as t:
        (n, bad), three, sig = run_all(program, gnu, Path(t) / "j")
        bad += random_builds(program, gnu, Path(t) / "r", 20000, 600)
        for what, due, got in bad[:20]:
            print("=", what, "\n  due:  ", str(due)[:900], "\n  ours: ", str(got)[:900])
        print(f"{n} builds, {three} of three levels, {sig} signals, {len(bad)} differ")

"""AT-15, AT-16 and a part of AT-18: the job server, `-l`, what jobs write, and
signals, each by itself through tests/drive/jobs_.npk.

How many jobs ran at once is counted by the jobs: each appends a line when it
starts and one when it ends, and the greatest number of open ones is worked out.
"""
import fcntl
import os
import re
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"PATH": "/usr/bin:/bin"}


def need(ok, what):
    if not ok:
        raise SystemExit(f"FAILED: {what}")


def most_at_once(text):
    """The greatest number of open jobs in a record of `+` and `-` lines."""
    now = most = 0
    for line in text.split():
        now += 1 if line[0] == "+" else -1
        most = max(most, now)
    need(now == 0, f"a job has no end in the record: {text!r}")
    return most


def record(log, seconds=.05, more=":"):
    return f"echo + >> {log}; sleep {seconds}; {more}; echo - >> {log}"


def tokens(f, back=None):
    """How many bytes a pipe holds, taken out and put back."""
    b = b""
    try:
        while True:
            x = os.read(f, 100)
            if not x:
                break
            b += x
    except BlockingIOError:
        pass
    if b:
        os.write(f if back is None else back, b)
    return b


class Bench:
    def __init__(self, program, root):
        self.program, self.root, self.n = str(Path(program).resolve()), Path(root), 0
        self.lock = threading.Lock()
        self.root.mkdir(parents=True)

    def dir(self):
        with self.lock:
            self.n += 1
            d = self.root / str(self.n)
        d.mkdir()
        return d

    def run(self, *args, **kw):
        kw.setdefault("env", ENV)
        return subprocess.run([self.program, *map(str, args)], capture_output=True, timeout=60, **kw)

    def ran(self, *args, **kw):
        r = self.run(*args, **kw)
        need(r.returncode == 0 and not r.stderr, f"{args} gave {r.returncode} {r.stdout[-300:]!r} {r.stderr[-300:]!r}")
        return r.stdout.decode()


def fifo(d, n, byte=b"+"):
    os.mkfifo(d / "s")
    f = os.open(d / "s", os.O_RDWR | os.O_NONBLOCK)
    os.write(f, byte * n)
    return f


def own_server(b):
    """Doc 03 section 3.1: as the first make."""
    for slots in (1, 2, 3, 16):
        d = b.dir()
        tmp = d / "tmp"
        tmp.mkdir()
        log = d / "log"
        out = b.ran("run", slots, "make", "through", "-", "-", *[record(log)] * (slots * 2 + 1), env={**ENV, "TMPDIR": str(tmp)})
        need(most_at_once(log.read_text()) == slots, f"{slots} slots, and {most_at_once(log.read_text())} jobs at once")
        need(out == "end held 0 running 0\nlost 0\n", f"{slots} slots end with {out!r}")
        need(not list(tmp.iterdir()), "the server's directory is still there")
    # what a job sees of it: a FIFO in a directory for its owner alone, with N - 1 tokens less the ones in use
    d = b.dir()
    look = 'stat -c "%F %a" "$SERVER" "${SERVER%/*}"; dd if="$SERVER" of=t bs=1 count=5 iflag=nonblock 2>/dev/null; wc -c < t; cat t > "$SERVER"'
    out = b.ran("run", 6, "make", "through", "-", "-", look, cwd=d)
    need(out == "fifo 600\ndirectory 700\n5\nend held 0 running 0\nlost 0\n", f"a job sees the server as {out!r}")
    # a job that keeps a token: the first make notices
    out = b.ran("run", 4, "make", "through", "-", "-", 'dd if="$SERVER" of=/dev/null bs=1 count=2 2>/dev/null', cwd=b.dir())
    need(out.endswith("lost 2\n"), f"two tokens are gone, and it says {out!r}")
    r = b.run("run", 4, "make", "through", "-", "-", "true", env={**ENV, "TMPDIR": "/nonexistent"})
    need(r.stdout == b"no server\n", f"no place for the server: {r.stdout!r}")
    return 7


def joined_server(b):
    """Doc 03 section 3.2 and 3.3: a server that another make owns."""
    n = 0
    for have in (0, 1, 2, 5):
        d = b.dir()
        f = fifo(d, have)
        log = d / "log"
        b.ran("run", 6, f"fifo:{d}/s", "through", "-", "-", *[record(log)] * 9)
        need(most_at_once(log.read_text()) == have + 1, f"{have} tokens and {most_at_once(log.read_text())} jobs at once")
        need(tokens(f) == b"+" * have, f"{have} tokens became {tokens(f)}")
        os.close(f)
        n += 1
    # a pipe on two descriptors, which has to stay blocking for everybody else
    r, w = os.pipe()
    os.set_inheritable(r, True)
    os.set_inheritable(w, True)
    os.write(w, b"abc")
    d = b.dir()
    log = d / "log"
    before = [fcntl.fcntl(x, fcntl.F_GETFL) for x in (r, w)]
    during = []
    p = subprocess.Popen([b.program, "run", "6", f"{r},{w}", "through", "-", "-", *[record(log, .1)] * 9], env=ENV, pass_fds=(r, w), stdout=subprocess.PIPE)
    while p.poll() is None:
        during.append([fcntl.fcntl(x, fcntl.F_GETFL) for x in (r, w)])
        time.sleep(.01)
    need(p.returncode == 0 and all(x == before for x in during + [before]), "the shared pipe's flags were changed")
    need(most_at_once(log.read_text()) == 4, f"3 tokens in a pipe, and {most_at_once(log.read_text())} jobs at once")
    os.set_blocking(r, False)
    need(sorted(tokens(r, w)) == sorted(b"abc"), f"other bytes than + came back as {tokens(r, w)}")
    n += 2
    # what can't be used
    for auth, says in (("-2,-2", "not joined: \n"), ("3,-1", "not joined: \n"), ("77,78", "not joined: \n"), ("foo", "not joined: invalid --jobserver-auth string 'foo'\n"),
                       ("fifo:/nonexistent", "not joined: cannot open jobserver /nonexistent: No such file or directory\n"),
                       ("fifo:/etc/passwd", "not joined: cannot open jobserver /etc/passwd\n"), ("1,2", "not joined: \n")):
        with open(d / "out", "w+b") as out:
            subprocess.run([b.program, "run", "3", auth, "through", "-", "-", "echo ran"], env=ENV, stdout=out, stderr=out)
            out.seek(0)
            got = out.read().decode()
        need(got == says, f"--jobserver-auth={auth} gives {got!r}")
        n += 1
    # Four processes each have a slot of their own and race for one token.
    # Hold the first jobs until five have started. Otherwise a process can
    # finish its jobs before the last one gets scheduled. Bound the wait so
    # a lost token still fails the peak count below.
    d = b.dir()
    f = fifo(d, 1)
    log = d / "log"
    wait = f'i=0; while [ "$i" -lt 200 ] && [ "$(wc -l < {log})" -lt 5 ]; do sleep .02; i=$((i+1)); done'
    commands = [record(log, .02, wait)] * 2 + [record(log, .02)] * 10
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: b.ran("run", 6, f"fifo:{d}/s", "through", "-", "-", *commands), range(4)))
    text = log.read_text()
    need(text.count("+") == 48, f"four processes started {text.count('+')} of 48 jobs")
    peak = most_at_once(text)
    need(peak == 5, f"four processes with one token had {peak} jobs at once")
    need(tokens(f) == b"+", "the token didn't come back")
    os.close(f)
    n += 1
    # somebody else was quicker: the server is as good as before
    d = b.dir()
    f = fifo(d, 0)
    p = subprocess.Popen([b.program, "join", "4", f"fifo:{d}/s", "tstpt"], env=ENV, stdout=subprocess.PIPE, text=True)
    got = [p.stdout.readline().strip() for _ in range(3)]
    os.write(f, b"+")
    got += p.communicate(timeout=20)[0].splitlines()
    need(got[2] == "no t held 0 running 1" and got[4] == "yes t held 1 running 1", f"a token that came after one was missed: {got}")
    os.close(f)
    n += 1
    # every step of the counts, with the pipe looked at behind it. At the end a job
    # that still runs keeps its token.
    for have, slots, todo, due, left in (
            (2, 4, "tststse", "yes held 0 running 0|held 0 running 1|yes held 1 running 1|held 1 running 2|yes held 2 running 2|held 2 running 3|held 1 running 2", 1),
            (0, 4, "tste", "yes held 0 running 0|held 0 running 1|no held 0 running 1|held 0 running 0", 0),
            (3, 2, "tstst", "yes held 0 running 0|held 0 running 1|yes held 1 running 1|held 1 running 2|no held 1 running 2", 2),
            (1, 4, "tstf", "yes held 0 running 0|held 0 running 1|yes held 1 running 1|held 0 running 1", 1),
            (1, 4, "tstr", "yes held 0 running 0|held 0 running 1|yes held 1 running 1|held 0 running 1", 1),
            (2, 4, "tstsee", "yes held 0 running 0|held 0 running 1|yes held 1 running 1|held 1 running 2|held 0 running 1|held 0 running 0", 2)):
        d = b.dir()
        f = fifo(d, have)
        got = b.ran("join", slots, f"fifo:{d}/s", todo).splitlines()
        want = [f"{('yes ' if x.startswith('yes') else 'no ' if x.startswith('no') else '')}{t} {x.split(' ', 1)[1] if x[0] in 'yn' else x}" for t, x in zip(todo, due.split("|"))]
        need(got[:-1] == want, f"{todo} with {have} tokens: {got}, and {want} is due")
        need(tokens(f) == b"+" * left, f"after {todo} the pipe has {tokens(f)}")
        os.close(f)
        n += 1
    return n


def load(b):
    d = b.dir()
    for text, due in (("0.52 0.58 0.59 1/389 12345\n", 52), ("12.07 0 0 1/2 3\n", 1207), ("3 1 1\n", 300), ("0.5\n", 50), ("7.999 1\n", 799),
                      ("x\n", -1), ("", -1), ("123456789.5\n", 100000050), ("1x\n", -1)):
        (d / "loadavg").write_text(text)
        need(b.ran("load", d / "loadavg") == f"load {due}\n", f"the load {text!r} is {b.ran('load', d / 'loadavg')!r}")
    need(b.ran("load", d / "none") == "load -1\n", "a load file that isn't there")
    # one job always runs, and beside it none while the machine is busy; with a high limit nothing is held back
    busy = subprocess.Popen(["sh", "-c", "while :; do :; done"])
    try:
        for limit, most in (("0", 1), ("100000", 3)):
            log = d / f"log{limit}"
            b.ran("run", 3, "-", "through", limit, "-", *[record(log)] * 5)
            need(most_at_once(log.read_text()) == most, f"-l {limit}: {most_at_once(log.read_text())} jobs at once")
    finally:
        busy.kill()
        busy.wait()
    return 12


def output(b):
    """AT-16: the text of each job in one piece."""
    d = b.dir()
    # 8 jobs that write a long line in pieces, on both streams
    job = "for i in 1 2 3 4 5 6 7 8 9 10; do printf '%s' {0}{0}{0}{0}; printf '%s' {1}{1} >&2; sleep 0.0{0}; done; echo; echo >&2"
    jobs = [job.format(i, chr(97 + i)) for i in range(1, 9)]
    r = b.run("run", 8, "-", "keep", "-", "-", *jobs)
    need(sorted(r.stdout.decode().splitlines()[:-2]) == [str(i) * 40 for i in range(1, 9)], "8 jobs' output isn't in one piece each")
    need(sorted(r.stderr.decode().splitlines()) == [chr(97 + i) * 20 for i in range(1, 9)], "8 jobs' errors aren't in one piece each")
    # one file for both: the order of a job's lines is kept
    with open(d / "both", "w+b") as f:
        subprocess.run([b.program, "run", "4", "-", "keep", "-", "-", *[f"echo {i}a; echo {i}b >&2; sleep .05; echo {i}c; echo {i}d >&2" for i in range(4)]], stdout=f, stderr=f, env=ENV)
        f.seek(0)
        text = f.read().decode()
    need(all("".join(f"{i}{c}\n" for c in "abcd") in text for i in range(4)), f"one file for both: {text!r}")
    # 100 MiB from one job beside another, whole and in one piece, and little of it in memory
    r = subprocess.Popen([b.program, "run", "2", "-", "keep", "-", "-", "head -c 104857600 /dev/zero | tr '\\0' x; echo", "sleep .1; echo small"], stdout=subprocess.PIPE, env={**ENV, "TMPDIR": str(d)})
    # Its greatest size, while it still has most to write. What `wait4` says counts
    # what this process had when it made the child, too.
    big = r.stdout.read(1 << 20)
    used = int(re.search(r"VmHWM:\s+(\d+) kB", Path(f"/proc/{r.pid}/status").read_text())[1])
    big += r.stdout.read()
    r.wait()
    need(r.returncode == 0 and b"x" * 104857600 + b"\n" in big and big.count(b"small\n") == 1 and len(big) < 104857700, f"100 MiB came as {len(big)} bytes")
    need(1000 < used < 64 * 1024, f"100 MiB of output took {used} KiB of memory")
    need(sorted(x.name for x in d.iterdir()) == ["both"], "the file for long output has a name")
    # where there's no place for such a file, memory has to do
    r = b.run("run", 1, "-", "keep", "-", "-", "head -c 20000000 /dev/zero | tr '\\0' y; echo", env={**ENV, "TMPDIR": "/nonexistent"})
    need(r.stdout.startswith(b"y" * 20000000 + b"\n"), "long output without a directory for files")
    # no newline at the end stays so
    need(b.ran("run", 1, "-", "keep", "-", "-", "printf a", "printf b").startswith("abend"), "text without a newline")
    # what's left in the background doesn't hold us
    t = time.time()
    b.ran("run", 1, "-", "keep", "-", "-", "sleep 5 & echo x")
    need(time.time() - t < 3, "a program in the background held the build")
    return 8


def one_signal(b, sig, groups):
    d = b.dir()
    f = fifo(d, 3)
    # one ends by the signal; one takes no notice of it, with a child of its own
    jobs = [f"echo $$ >> {d}/pids; exec sleep 30", f"trap '' INT TERM HUP QUIT; echo $$ >> {d}/pids; sleep 31 & echo $! >> {d}/deep; wait; sleep 32"]
    p = subprocess.Popen([b.program, "run", "4", f"fifo:{d}/s", "keep", "-", groups, *jobs], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV)
    while not (d / "deep").exists() or len((d / "pids").read_text().split()) < 2 or not (d / "deep").read_text().endswith("\n"):
        time.sleep(.01)
    t = time.time()
    p.send_signal(sig)
    p.communicate(timeout=20) if groups == "groups" else p.wait(timeout=20)
    took = time.time() - t
    need(p.returncode == -sig, f"{sig.name}: ended with {p.returncode}")
    need(1.8 < took < 4, f"{sig.name}: a job that takes no notice ended after {took:.1f} s")
    need(tokens(f) == b"+++", f"{sig.name}: the tokens are {tokens(f)}")
    time.sleep(.05)
    left = [x for x in (d / "pids").read_text().split() if Path(f"/proc/{x}").exists()]
    need(not left, f"{sig.name} {groups}: the jobs {left} are left")
    deep = (d / "deep").read_text().strip()
    there = Path(f"/proc/{deep}/cmdline").exists() and b"sleep\x0031" in Path(f"/proc/{deep}/cmdline").read_bytes()
    # without groups only the job itself is ours to end
    need(there == (groups == "-"), f"{sig.name} {groups}: the job's own child is {'still' if there else 'not'} there")
    if there:
        os.kill(int(deep), signal.SIGKILL)
    os.close(f)


def signals(b):
    """Doc 03 section 4, for the jobs alone: none is left, and the tokens are back."""
    kinds = [(sig, g) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT) for g in ("groups", "-")]
    with ThreadPoolExecutor(len(kinds)) as pool:
        list(pool.map(lambda k: one_signal(b, *k), kinds))
    n = len(kinds)
    # a second signal ends it at once
    d = b.dir()
    p = subprocess.Popen([b.program, "run", "1", "-", "keep", "-", "groups", f"trap '' INT; echo > {d}/there; sleep 30; sleep 30"], stdout=subprocess.PIPE, env=ENV)
    while not (d / "there").exists():
        time.sleep(.01)
    p.send_signal(signal.SIGINT)
    time.sleep(.3)
    t = time.time()
    p.send_signal(signal.SIGINT)
    p.communicate(timeout=20)
    need(p.returncode == -2 and time.time() - t < 1, f"a second signal: {p.returncode} after {time.time() - t:.1f} s")
    return n + 1


def run_all(program, root):
    """Returns the number of cases of AT-15, AT-16 and AT-18."""
    b = Bench(program, root)
    # the parts wait more than they work, and none looks at another's files
    with ThreadPoolExecutor(5) as pool:
        got = [pool.submit(f, b) for f in (own_server, joined_server, load, output, signals)]
        own, join, l, o, s = [x.result() for x in got]
    return own + join + l, o, s

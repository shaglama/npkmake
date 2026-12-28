"""AT-04 and AT-27: the system calls, the digests, and how a job starts and ends.

tests/drive/system.npk does what it's told and prints what came of it. What's
due is written here: by Linux's manual, by NIST's vectors, by Python's hashlib
and by doc 03 section 2.
"""
import fcntl
import hashlib
import os
import random
import resource
import signal
import struct
import subprocess
import time

# FIPS 180-4's examples and the million of `a`, as NIST publishes them.
NIST = [
    (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
    (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
    (b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
     "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"),
    (b"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu",
     "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1"),
    (b"a" * 1_000_000, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"),
]

# Each call of doc 00 section 1, once with a success and once with an error.
CALLS = """poll-empty 0
poll-full 1
poll-closed 32
fd-open yes
fd-closed no
fd-flags 2048
fd-flags-closed yes
mask-before 0
signal-none yes
kill ok
signal 12
mask-was 2560
kill-nobody error
default-15 ok
default-9 error
wait-no-child yes
getpgid yes
getpgid-nobody no
setpgid-nobody error
setpgid ok
mkfifo ok
mkfifo-is yes
mkfifo-mode 384
mkfifo-again yes
mkdirs yes
mkdirs-file no
readlink file
readlink-file yes
rename yes
rename-missing no
fsync yes
fsync-missing no
unlink yes
unlink-missing no
executable yes
executable-file no
lock yes
lock-nowhere no
execve-missing yes
chdir-file no
chdir yes
chdir-there yes
stat-longest-name yes
stat-longer-name yes
stat-longer-name-between yes
stat-longer-path yes
stat-longest-path yes
stat-huge-path yes
statx-whole yes
""" + "statx-without yes\n" * 6


# The same for what several jobs at once need. After `locked` and `unlocked` it
# waits for a byte, so that another process can try for the lock.
MORE = """own-dir yes
own-dir-mode 448
own-dir-again no
rmdir yes
rmdir-missing no
random-name 16
random-name-twice no
tmp-dir /tmp
open-missing yes
put yes
put-nothing yes
put-closed no
open-only-new yes
read-at-end -1
rewind ok
read-byte 104
pour yes
pour-closed no
rewind-nameless ok
read-poured 101
read-closed yes
read-empty yes
write-byte ok
read-high-byte 200
read-no-writer -1
write-closed error
"""


class Driver:
    def __init__(self, program, root):
        self.program, self.root = program, root
        root.mkdir(parents=True)

    def ask(self, *args, code=0, **kw):
        kw.setdefault("cwd", self.root)
        kw.setdefault("env", {"PATH": "/usr/bin:/bin"})
        kw.setdefault("stdin", subprocess.DEVNULL)
        r = subprocess.run([self.program, *args], capture_output=True, timeout=300, **kw)
        need(r.returncode == code, f"{args[:4]}: exit {r.returncode}, and {code} is due\n{r.stdout!r}\n{r.stderr!r}")
        return r.stdout

    def digest(self, what, path):
        word, _, value = self.ask(what, path).decode().rstrip("\n").partition(" ")
        return value if word == "done" else word

    def job(self, how, where, *command, **kw):
        """Its fields. `out` and `err` are the bytes that were collected."""
        out = dict(ln.split(" ", 1) for ln in self.ask("job", how, where, *command, **kw).decode().splitlines())
        for k in ("out", "err"):
            if k in out:
                out[k] = bytes.fromhex(out[k])
        return out


def need(ok, what):
    if not ok:
        raise SystemExit(f"FAILED: system: {what}")


def same(got, due, what):
    need(got == due, f"{what}: {got!r}, and {due!r} is due")


def calls(d):
    w = d.root / "calls"
    w.mkdir()
    (w / "file").write_text("x")
    (w / "old").write_text("x")
    (w / "link").symlink_to("file")
    (w / "program").write_text("#!/bin/sh\n")
    (w / "program").chmod(0o755)
    same(d.ask("calls", cwd=w).decode(), CALLS, "the calls")
    same(d.ask("signalfd"), b"signalfd yes\n", "signalfd")
    few = lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (3, 3))  # noqa: E731
    same(d.ask("signalfd", preexec_fn=few), b"signalfd no\n", "signalfd without a descriptor left")
    return len(CALLS.splitlines()) + 2


def more_calls(d):
    w = d.root / "more"
    w.mkdir()
    p = subprocess.Popen([d.program, "more-calls"], cwd=w, env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    said = b""
    for word, free in ((b"locked \n", False), (b"unlocked \n", True)):
        while not said.endswith(b"\n" + word):
            x = os.read(p.stdout.fileno(), 4096)
            need(x, f"it ended before {word!r}: {said!r}")
            said += x
        with open(w / "new", "r+b") as f:
            try:
                fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                got = True
            except OSError:
                got = False
        same(got, free, f"the lock when it says {word!r}")
        p.stdin.write(b"g")
        p.stdin.flush()
    out, err = p.communicate(timeout=20)
    same((said + out).decode(), MORE + f"locked \nunlocked \npid {p.pid}\non-stdout\n", "what several jobs need")
    same(err, b"on-stderr \naside-kept yes\n", "what's printed once the output is put aside")
    same((w / "new").read_bytes(), b"hello", "the file that was written")
    same(d.ask("more-calls", cwd=w, env={"TMPDIR": "/dev/shm"}).split(b"\n")[7], b"tmp-dir /dev/shm", "TMPDIR")
    for n in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
        ignored = lambda n=n: (signal.signal(n, signal.SIG_IGN), signal.pthread_sigmask(signal.SIG_BLOCK, [n]))  # noqa: E731
        d.ask("die", "x" * n, code=-n, preexec_fn=ignored)
    return len(MORE.splitlines()) + 9


def listing(directory):
    try:
        return os.listdir(directory)
    except OSError:      # the program has ended
        return []


def digests(d, big):
    n = 0
    for data, due in NIST:
        (d.root / "f").write_bytes(data)
        same(d.digest("file", "f"), due, f"NIST's vector of {len(data)} bytes")
        n += 1
    rng = random.Random(1)
    # around the block and the padding, and around the size of one read
    for size in [*range(50, 70), *range(115, 132), 262143, 262144, 262145, 524288 + 63]:
        data = rng.randbytes(size)
        (d.root / "f").write_bytes(data)
        same(d.digest("file", "f"), hashlib.sha256(data).hexdigest(), f"a file of {size} bytes")
        if size < 1000:
            same(d.digest("text", "x" * size), hashlib.sha256(b"x" * size).hexdigest(), f"a text of {size} bytes")
        n += 1
    if big:
        size = (4 << 30) + 77
        with open(d.root / "big", "wb") as f:
            f.write(b"begin")
            f.seek(size - 3)
            f.write(b"end")
        due = subprocess.run(["sha256sum", d.root / "big"], capture_output=True, text=True).stdout.split()[0]
        same(d.digest("file", "big"), due, "a file over 4 GiB")
        (d.root / "big").unlink()
        n += 1
    # A link that's turned to another file while the first is read: what counts is
    # what the name means at the end.
    with open(d.root / "slow", "wb") as f:
        f.truncate(64 << 20)
    (d.root / "quick").write_bytes(b"abc")
    os.symlink("slow", d.root / "link")
    os.symlink("quick", d.root / "link2")
    p = subprocess.Popen([d.program, "file", "link"], cwd=d.root, stdout=subprocess.PIPE)
    held = f"/proc/{p.pid}/fd"
    while p.poll() is None and not any(os.path.realpath(f"{held}/{k}") == str(d.root / "slow") for k in listing(held)):
        time.sleep(0.001)
    os.replace(d.root / "link2", d.root / "link")
    same(p.communicate()[0].decode().split()[-1], NIST[1][1], "a link turned to another file during the read")
    (d.root / "slow").unlink()
    n += 1
    os.mkfifo(d.root / "pipe")
    for path, due in (("nothing", "missing"), ("f/below", "missing"), (".", "directory"), ("pipe", "unreadable")):
        same(d.digest("file", path), due, f"the digest of {path}")
        n += 1
    return n


def fields(*xs):
    h = hashlib.sha256()
    for x in xs:
        x = x.encode() if isinstance(x, str) else x
        h.update(struct.pack("<Q", len(x)) + x)
    return h.hexdigest()


def trees(d):
    """The digest of a directory, worked out here a second time from doc 02, and what changes it."""
    t = d.root / "tool"
    (t / "sub").mkdir(parents=True)
    (t / "a").write_text("one")
    (t / "sub/b").write_text("two")
    (t / "sub/run").write_text("#!/bin/sh\n")
    (t / "sub/run").chmod(0o755)
    (t / "to-a").symlink_to("a")
    (t / "loop").symlink_to(".")
    (t / "gone").symlink_to("not-there")
    sha = lambda s: hashlib.sha256(s.encode()).digest()  # noqa: E731
    due = ["tree", "", "directory", "a", "file", sha("one"), "gone", "link", "not-there", "nothing",
           "loop", "link", ".", "directory", "sub", "directory", "sub/b", "file", sha("two"),
           "sub/run", "program", sha("#!/bin/sh\n"), "to-a", "link", "a", "file", sha("one")]
    first = d.digest("tree", "tool")
    same(first, fields(*due), "the digest of a tree")
    same(d.digest("names", "tool"), fields("names", *sorted(os.listdir(t))), "the digest of a list of names")
    seen = {first}
    edits = [lambda: (t / "a").write_text("two"), lambda: (t / "sub/b").chmod(0o755), lambda: (t / "sub/c").write_text(""),
             lambda: (t / "sub/c").rename(t / "c"), lambda: (t / "gone").unlink(), lambda: (t / "sub/run").unlink()]
    for i, edit in enumerate(edits):
        edit()
        now = d.digest("tree", "tool")
        need(now not in seen, f"edit {i} of a tree isn't seen")
        seen.add(now)
    os.utime(t / "a", (1, 1))
    same(d.digest("tree", "tool"), now, "a tree with another time")
    many = d.root / "many"
    many.mkdir()
    for i in range(3000):
        (many / f"file-{i * 7919 % 3000}").touch()
    same(d.digest("names", "many"), fields("names", *sorted(os.listdir(many))), "3,000 names")
    return len(edits) + 4


def lookup(d):
    b1, b2 = d.root / "b1", d.root / "b2"
    b1.mkdir()
    b2.mkdir()
    for f, mode in ((b1 / "tool", 0o644), (b2 / "tool", 0o755), (d.root / "here", 0o755)):
        f.write_text("#!/bin/sh\n")
        f.chmod(mode)
    (b1 / "dir").mkdir()
    cases = [("tool", "b1:b2", "b2/tool"), ("tool", "b1", ""), ("here", "b1:", "./here"), ("here", ":b1", "./here"),
             ("here", "", "./here"), ("dir", "b1", ""), ("./here", "b1", "./here"), ("b1/tool", "b2", ""), ("", "b2", "")]
    for word, path, due in cases:
        same(d.ask("find", word, path).decode(), f"found {due}\n", f"{word!r} looked up in {path!r}")
    return len(cases)


STATUS = """import os, signal, sys
print("blocked", sorted(signal.pthread_sigmask(signal.SIG_BLOCK, [])))
s = dict(ln.split(":", 1) for ln in open("/proc/self/status"))
print("ignored", int(s["SigIgn"], 16), "caught", int(s["SigCgt"], 16) & ~2)
print("group", os.getpgid(0) == os.getpid())
print("directory", os.getcwd())
print("environment", sorted(k for k in os.environ if k not in ("LC_CTYPE",)))
print("descriptors", sorted(int(f) for f in os.listdir("/proc/self/fd"))[:-1])
print("input", os.readlink("/proc/self/fd/0"))
print("arguments", sys.argv[1:])
"""


def started(d):
    """What a job finds when it starts (AT-27)."""
    (d.root / "status.py").write_text(STATUS)
    (d.root / "in").mkdir()
    py = ["/usr/bin/python3", "python3", "-I"]
    path = str(d.root / "status.py")

    def blocked():   # npkmake itself started with signals blocked and ignored
        signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGINT, signal.SIGTERM, signal.SIGCHLD, signal.SIGUSR1])
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)

    env = {"PATH": "/usr/bin", "B": "", "A": "x y"}
    for how, where in (("g", "in"), ("-", "")):
        j = d.job(how, where, *py, path, "", "a b", "$x", env=env, preexec_fn=blocked)
        # Python ignores SIGPIPE and SIGXFSZ itself
        due = (f"blocked []\nignored {(1 << 12) | (1 << 24)} caught 0\ngroup {how == 'g'}\n"
               f"directory {d.root / where if where else d.root}\nenvironment ['A', 'B', 'PATH']\ndescriptors [0, 1, 2]\n"
               "input /dev/null\narguments ['', 'a b', '$x']\n")
        same((j["start"], j["ended"], j["out"].decode(), j["err"]), ("none", "exit 0", due, b""), "a job's surroundings")
    n = 2

    # Every signal ignored, and a job that isn't Python and so changes none itself.
    def deaf():
        for k in signal.valid_signals() - {signal.SIGKILL, signal.SIGSTOP}:
            signal.signal(k, signal.SIG_IGN)
    j = d.job("-", "", "/bin/cat", "cat", "/proc/self/status", preexec_fn=deaf)
    signals = {ln.split(b":")[0]: int(ln.split()[1], 16) for ln in j["out"].splitlines() if ln[:3] == b"Sig" and ln[:4] != b"SigQ"}
    same(signals, {b"SigPnd": 0, b"SigBlk": 0, b"SigIgn": 0, b"SigCgt": 0}, "the signals of a job when npkmake ignores them all")
    n += 1

    # A pipe that we inherited on 3 and 4 arrives as it was, and still blocks.
    # Any free numbers from 30 on: 30 itself can be another thread's by now.
    low = os.pipe()
    r, w = (fcntl.fcntl(f, fcntl.F_DUPFD_CLOEXEC, 30) for f in low)
    for f in low:
        os.close(f)

    def three_and_four():
        os.dup2(r, 3)
        os.dup2(w, 4)
    code = ("import os; print(sorted(int(f) for f in os.listdir('/proc/self/fd'))[:-1], os.get_blocking(3), "
            "os.get_blocking(4)); os.write(4, os.read(3, 1) + b'!')")
    os.write(w, b"t")
    j = d.job("-", "", *py, "-c", code, preexec_fn=three_and_four, pass_fds=(3, 4, r, w))
    text = j["out"].decode()
    need(text.startswith("[0, 1, 2, 3, 4") and text.endswith("] True True\n"), f"3 and 4 arrived as {j}")
    same(os.read(r, 10), b"t!", "a byte that a job took from the pipe and wrote back")
    os.close(r)
    os.close(w)
    n += 1

    # How it ends.
    sh = ["/bin/sh", "sh", "-c"]
    ends = [
        ("-", "exit 7", "exit 7", b"", b""),
        ("-", "kill -9 $$", "signal 9", b"", b""),
        ("-", "echo a; echo b >&2", "exit 0", b"a\n", b"b\n"),
        ("1", "echo a; echo b >&2; echo c", "exit 0", b"a\nb\nc\n", b""),
        ("-", "exec >&- 2>&-; sleep 0.2; exit 3", "exit 3", b"", b""),
        ("k", "sleep 10", "signal 15", None, None),
        ("kg", "sleep 10; echo not", "signal 15", None, None),
    ]
    for how, text, end, out, err in ends:
        # with `k` the signal comes at once, and finds the launcher with it still blocked
        j = d.job(how, "", *sh, text, preexec_fn=blocked if "k" in how else None)
        same(j["ended"], end, f"the end of {text!r}")
        need(j["used"] == "yes" or "k" in how, f"what {text!r} used isn't there")
        if out is not None:
            same((j["out"], j["err"]), (out, err), f"the output of {text!r}")
    n += len(ends)
    # What a job leaves in the background holds us only when we ask for that.
    for how, due in (("-", b"now\n"), ("z", b"now\nlate\n")):
        t = time.monotonic()
        j = d.job(how, "", *sh, "(sleep 1; echo late) & echo now")
        same(j["out"], due, "output with something left in the background")
        need((time.monotonic() - t > 0.9) == (how == "z"), "the time that the background holds us")
        n += 1
    # More than a pipe holds, on both at once.
    j = d.job("-", "", *py, "-c", "import os\nfor i in range(64): os.write(1, b'o' * 65536); os.write(2, b'e' * 65536)")
    same((len(j["out"]), len(j["err"]), set(j["out"]), set(j["err"])), (1 << 22, 1 << 22, set(b"o"), set(b"e")), "8 MiB of output")
    j = d.job("-", "", *py, "-c", "import time\nwhile time.process_time() < 0.4: pass")
    need(300 <= int(j["cpu-ms"]) <= 3000, f"a job that ran 0.4 seconds used {j['cpu-ms']} ms")
    n += 2

    # Those that can't start.
    (d.root / "text").write_text("no program\n")
    (d.root / "text").chmod(0o755)
    for where, program, words in (("", "./missing", b"no such program: ./missing"), ("nowhere", "/bin/true", b"can't change to the directory nowhere"),
                                  ("", "./text", b"can't be executed: ./text"), ("", "./in", b"can't be executed: ./in")):
        j = d.job("-", where, program, "x")
        same((j["start"], j["ended"], words in j["err"]), ("none", "exit 127", True), f"{program} from {where!r}")
        n += 1
    return n


def limit(d):
    """16 at once, the 17th refused, and the places free again afterwards."""
    t = time.monotonic()
    out = d.ask("many", "-", "17", "/bin/sh", "sh", "-c", "echo $$; sleep 0.5; exit 5").decode().splitlines()
    took = time.monotonic() - t
    same([x for x in out if x.startswith("start")], ["start none"] * 16 + ["start full"], "17 jobs at once")
    same(out.count("ended exit 5"), 17, "the jobs' ends")
    need("again none" in out, "a job after they ended")
    same(len({x for x in out if x.startswith("out ")}), 17, "the jobs' own numbers")
    need(took < 5, f"16 jobs of half a second each took {took:.1f} s, so they didn't run at once")
    return 1


def run_all(program, root, big):
    d = Driver(program, root)
    a = calls(d) + more_calls(d) + digests(d, big) + trees(d) + lookup(d)
    return a, started(d) + limit(d)

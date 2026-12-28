"""AT-03: command lines and `MAKEFLAGS`, each by GNU Make 4.4.1 and by us.

GNU Make reads a Makefile that prints `MAKEFLAGS`, `MFLAGS`, `MAKEOVERRIDES` and
the goals; tests/drive/options.npk prints what npkmake makes of the same words.
Where npkmake is meant to differ, or where GNU Make has nothing to compare with,
what's due is written here.
"""
import os
import random
import subprocess
from concurrent.futures import ThreadPoolExecutor

SHOW = """$(info @@<$(MAKEFLAGS)><$(MFLAGS)><$(MAKEOVERRIDES)><$(MAKECMDGOALS)>)
all:;@:
%:;@:
"""

LINES = [
    "", "-k", "-S", "-k -S", "-S -k", "-B", "-e", "-i", "-n", "-p", "-q", "-r", "-R", "-s", "-t", "-w", "-wtsqpnkieBrR", "-rwB -S",
    "--always-make", "--environment-overrides", "--ignore-errors", "--keep-going", "--just-print", "--dry-run", "--recon", "--print-data-base",
    "--question", "--no-builtin-rules", "--no-builtin-variables", "--silent", "--quiet", "--no-keep-going", "--stop", "--touch", "--print-directory",
    "--no-print-directory", "--warn-undefined-variables", "--no-silent", "-s --no-silent", "--no-silent -s", "-w --no-print-directory", "--no-print-directory -w",
    "--keep", "--dry", "--always", "--no-b", "--no-builtin-r", "--no", "--s", "--si", "--q", "--qui", "--que", "--warn", "--nope", "--", "-z", "-kz", "-", "--keep-going=1", "--silent=",
    "-j", "-j1", "-j3", "-j 3", "-j 3 x", "-j x", "-j0", "-jx", "-j3x", "-j 3x", "-j2 -j5", "-kj3", "-jk", "--jobs", "--jobs=4", "--jobs 4", "--jobs=", "--jobs=x", "-j2 -j", "-j07",
    "-l", "-l2", "-l 2.5", "-l2.50", "-l 10", "-l x", "-lx", "-l0", "-l0.25", "-l2 -l3", "-l2 -l", "--load-average=1.5", "--max-load=3", "--load-average", "-l100",
    "-O", "-Oline", "-Otarget", "-Orecurse", "-Onone", "-Ox", "-O line", "--output-sync", "--output-sync=line", "-Oline -O", "-kOline",
    "-Ix", "-I x", "-I x -Iy -I x", "--include-dir=x", "--include-dir x", "-I", "-kIx", "-I", "-f show.mk", "--file=show.mk", "-o x", "-W x", "--old-file=x", "--what-if=x", "--new-file x",
    "--assume-new=x", "--assume-old=x", "-o", "-W", "--what-if", "-C .", "-C sub -C ..", "--directory=.", "-C", "-E x=1", "--eval=x=1", "--eval=x=1 --eval y:=2", "--eval", "-kE x=1 -s",
    "A=1", "A=1 B=2", "A=1 A=2", "A=1 A=2 B=3 A=4", "A:=1", "A::=1", "A:::=1", "A+=1", "A?=1", "A=1 A+=2", "A:=1 A+=2", "A=", "=1", ":=1", "goal", "a b c", "a A=1 b", "a -k b", "-- -k", "a -- -k A=1",
    "-k -- -s", "-n -k A=1 -s B=2 x", "-j2 -l3 -Oline -Ix --no-print-directory --warn-undefined-variables --eval=x=1 -kn A=1", "-h", "--help", "-kh", "-v", "--version",
]
WORDS = [
    ["A=x y"], ["A=  x  "], ["A=a\\b"], ["A=a\\ b"], ["A=$x"], ["A=$$x"], ["A=$(B)", "B=1"], ["A=a\tb"], ["A='q' \"r\""], ["A =1"], ["A = 1 "], ["A B=1"], ["x$(y)=1"], ["$(x)=1"], ["A=a#b"],
    ["A=a=b"], ["A.b=1"], ["A:=x$$y z"], ["A=\u00e9"], ["A=a,b;c&d|e"], ["a b"], ["", "x"], ["-I", "a b"], ["-Ia\\b"], ["--eval=x=a b"], ["--eval=x=$$y"], ["-I", ""], ["-C", ""], ["-f", ""], ["--eval="], ["--eval", ""], ["-W", ""], ["-o", ""], ["--file="], ["-a", "-"], ["x", "-", "y"], ["--", "-"], ["-k", ""], ["A="], ["A=\\"],
    ["A=x\\\\ y"], ["A!=echo a"], ["-f", "show.mk", "-f", "show.mk"], ["A=1", "A:=2"], ["A:=1", "A=2"],
]
# as the environment's MAKEFLAGS, with a command line behind it
FLAGS = [
    ("k", ""), ("ks", ""), ("-k", ""), ("-k -s", ""), (" k", ""), ("  -k", ""), (" -k -- A=1", ""), ("k -- A=1", ""), ("-- A=1", ""), (" -- A=1", ""), ("A=1", ""), ("k A=1", ""), ("k", "-S"), ("S", "-k"),
    ("n", "-k"), ("-j3", ""), ("j3", ""), ("kj3", ""), ("j3k", ""), ("-j", ""), ("-j3", "-j5"), ("-j3", "-j"), ("-l2", "-l3"), ("-Ix", "-Iy"), ("Ix", ""), ("-I x", ""), ("-Ia\\ b", ""), ("-Oline", "-O"),
    ("--no-print-directory", ""), ("--no-print-directory", "-w"), ("w", "--no-print-directory"), ("w", ""), ("z", ""), ("--nope", ""), ("k z", ""), ("-- A=1 A=2", "A=3"), ("-- A=1", "A=2"),
    ("-- A=1 B=2", "C=3 A=4"), ("-- A=a\\ b", ""), ("-- A=a\\\\b", ""), ("-- A=$$x", ""), ("-- A=$x", ""), ("-- A=$$$$x", ""), ("-- A:=1", ""), ("-- A=\\ x\\ ", ""), ("-- A=", ""), ("h", ""), ("v", ""),
    ("--eval=x=1", ""), ("--eval=x=1", "--eval=y=2"), ("--warn-undefined-variables", ""), ("e", "A=1"), ("rR", ""), ("-Orecurse -k", ""), ("k -j3 -Oline --no-print-directory -- B=x\\ y A=$$z", "D=1 -n"),
    ("s", "--no-silent"), ("-s --no-silent", ""), ("\t-k\t-s ", ""), ("-- ", ""), ("--", ""), ("-", ""), ("-k -", ""),
]
# Meant to differ, or npkmake's own. (MAKEFLAGS, command line, exit code, what has to be in the output)
OURS = [
    ("", "--posix", 2, "no such option"), ("", "-d", 2, "doesn't have GNU Make's option -d"), ("", "-L", 2, "option -L"), ("", "--trace", 2, "option --trace"), ("", "--debug=b", 2, "option --debug"),
    ("", "--shuffle", 2, "option --shuffle"), ("", "--jobserver-style=pipe", 2, "option --jobserver-style"), ("", "-b", 2, "option -b"), ("", "-j-1", 2, "-j needs"), ("", "-j 0", 2, "-j needs"),
    ("", "--hash --explain --rehash --fresh-proofs --strict-tools -k", 0, "@@<k><-k><><>"), ("", "--graph=dot --trace-file=x --explain-file y -s", 0, "@@<s>"), ("", "--graph=png", 2, "dot or json"),
    ("", "--npkfile=a --makefile=b -f c --npkfile d", 0, "files <a> <b> <c> <d>"), ("", "-C a -C b", 0, "dirs <a> <b>"), ("", "-o a -ob -W c --new-file=d", 0, "old <a> <b>\nnew <c> <d>"),
    ("", "-f", 2, "needs a word"), ("", "--ex", 2, "more than one"), ("", "--expl", 2, "more than one"), ("", "--npk x", 0, "files <x>"),
    # the job server: the last one counts, by either name
    ("-j3 --jobserver-auth=fifo:/a/b", "", 0, "server fifo </a/b>"), (" -j3 --jobserver-auth=3,4", "", 0, "server pipe 3 4"), (" -j --jobserver-fds=5,6", "", 0, "server pipe 5 6"),
    ("k --jobserver-auth=3,4 --jobserver-auth=fifo:/x", "", 0, "server fifo </x>"), ("--jobserver-auth=fifo:/x --jobserver-fds=7,8", "", 0, "server pipe 7 8"),
    ("--jobserver-auth=-2,-2", "", 0, "server closed"), ("--jobserver-auth=3,-4", "", 0, "server closed"), ("--jobserver-auth=-3,4", "", 0, "server closed"),
    ("--jobserver-auth=3,4 --jobserver-auth=-2,-2", "", 0, "server closed"), ("--jobserver-auth=x", "", 0, "server unknown"), ("--jobserver-auth=3,", "", 0, "server unknown"),
    ("--jobserver-auth=,4", "", 0, "server unknown"), ("--jobserver-auth=fifo:", "", 0, "server unknown"), ("--jobserver-auth=3,4x", "", 0, "server unknown"), ("--jobserver-auth=99999999999,4", "", 0, "server unknown"),
    ("--jobserver-auth=fifo:/a\\ b", "", 0, "server fifo </a b>"), ("--jobserver-auth=3,4 --sync-mutex=fnm:/t", "", 0, "@@< --jobserver-auth=3,4 --sync-mutex=fnm:/t><--jobserver-auth=3,4 --sync-mutex=fnm:/t><><>"),
]


class Both:
    def __init__(self, program, gnu, root):
        self.program, self.gnu, self.root = program, gnu, root
        (root / "sub").mkdir(parents=True)
        (root / "show.mk").write_text(SHOW)

    def run(self, command, flags):
        env = {"PATH": "/usr/bin:/bin"} | ({"MAKEFLAGS": flags} if flags is not None else {})
        r = subprocess.run(command, cwd=self.root, env=env, capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")

    def line(self, r):
        """The line that's compared, or how it ended without one."""
        got = [ln for ln in r[1].split("\n") if ln.startswith("@@")]
        if got:
            return got[0]
        return "refused" if r[0] == 2 else "help or version" if r[0] == 0 else f"exit {r[0]}"

    def compare(self, case):
        flags, words = case
        gnu = self.run([self.gnu, "-f", "show.mk", *words], flags)
        ours = self.run([self.program, *words], flags)
        return case, self.line(gnu), self.line(ours)


def mixed(rng, n):
    """Options and variables in any order."""
    some = ["-k", "-S", "-s", "-n", "-w", "--no-print-directory", "-B", "-rs", "-j2", "-j 3", "-j", "-l 2", "-l1.5", "-Oline", "-O", "-I a", "-Ib", "-Ia", "--keep-going", "-e", "A=1", "A=2", "B=x\\ y", "B:=2",
            "C=$$x", "A+=3", "C?=1", "g", "h", "--eval=x=1", "-q", "-t", "--warn-undefined-variables", "-Rk"]
    for _ in range(n):
        words = [w for s in rng.sample(some, rng.randrange(1, 8)) for w in s.split(" ")]
        env = [s for s in rng.sample(some, rng.randrange(0, 5)) if s not in "gh"] if rng.random() < 0.6 else None
        yield (" ".join(env) if env else None), words


def run_all(program, gnu, root):
    both = Both(program, gnu, root)
    cases = [(None, ln.split()) for ln in LINES] + [(None, w) for w in WORDS] + [(f, ln.split()) for f, ln in FLAGS]
    cases += mixed(random.Random(3), 400)
    bad = []
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for case, a, b in pool.map(both.compare, cases):
            if a != b:
                bad.append((case, a, b))
    for flags, words, code, due in OURS:
        r = both.run([program, *words.split()], flags or None)
        if r[0] != code or due not in r[1] + r[2]:
            bad.append(((flags, words), (code, due), r))
    return len(cases) + len(OURS), bad

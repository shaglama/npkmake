"""The model for a Makefile with --hash (AT-13): whatever is edited, removed or given an old
time between two builds, the files end as a build from nothing would leave them, with one job
and with several, and the build after that runs nothing.

    tests/hashmakes.py PROGRAM [SEED COUNT]
"""
import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}


class Project:
    """Layers of targets. Each recipe writes the target's name and what it read, so what a
    file has to hold follows from the sources alone."""

    def __init__(self, r):
        self.src = {f"s{i}": f"{i}\n" for i in range(r.randint(2, 5))}
        self.rules, self.lines, self.text = {}, [], {}
        have = list(self.src)
        for i in range(r.randint(2, 4)):       # c{i}.z from c{i}.y from c{i}.x: files between
            self.src[f"c{i}.x"] = f"chain {i}\n"
            self.text[f"c{i}.y"] = [f"c{i}.x"]
            # what the file between waits for besides, and that a rule makes
            self.more = r.sample(["made", "s0"], r.randint(0, 1))
            self.text[f"c{i}.z"] = [f"c{i}.y"]
            have.append(f"c{i}.z")
        self.wait = r.choice(["", " made", " | made", " | made late"])
        self.text["made"], self.text["late"] = ["s0"], ["s1"]
        self.names = r.choice(["$^", "$^", "$?", "$+"])
        self.dir = r.random() < .5             # some targets lie in a directory that a rule makes
        for i in range(r.randint(2, 7)):
            t = f"{'out/' if self.dir and r.random() < .6 else ''}t{i}"
            self.rules[t] = r.sample(have, r.randint(1, min(4, len(have))))
            self.text[t] = list(self.rules[t])
            have.append(t)
        self.twins = r.random() < .4
        if self.twins:
            self.text["u"] = self.text["v"] = ["s0"]
            self.rules["t9"] = self.text["t9"] = ["v", "u"]
        self.top = [t for t in self.rules if r.random() < .6] or [t]
        self.keep = r.choice(["", "", ".SECONDARY:\n", ".PRECIOUS: %.y\n"])
        self.shuffle = r.random()

    def makefile(self):
        slow = "sleep 0.0$$(( $$(echo $@ | cksum | cut -c1-2) % 5 )); "
        say = lambda names: f"\t@{slow}echo $@ >> jobs; {{ echo '<$@'; cat {names}; echo '>'; }} > $@\n"
        rules = [f"{t}: {' '.join(needs)}{' | out' if t.startswith('out/') else ''}\n" + say(self.names) for t, needs in self.rules.items()]
        # what the pattern rule waits for isn't in what it writes when it's behind the `|`
        rules.append(f"%.y: %.x{self.wait}\n" + say("$(filter %.x,$^)"))
        rules.append("%.z: %.y\n" + say("$^"))
        rules.append("made: s0\n" + say("$^") + "late: s1\n" + say("$^"))
        if self.dir:
            rules.append("out:\n\t@mkdir -p out\n")
        if self.twins:
            rules.append(f"u v &: s0\n\t@{slow}echo u >> jobs; for t in u v; do {{ echo \"<$$t\"; cat s0; echo '>'; }} > $$t; done\n")
        random.Random(self.shuffle).shuffle(rules)
        return f"all: {' '.join(self.top)}\n{self.keep}" + "".join(rules) + ".PHONY: all\n"

    def due(self, name):
        if name in self.src:
            return self.src[name]
        needs = self.text[name]
        if self.names != "$+":
            needs = list(dict.fromkeys(needs))
        return f"<{name}\n" + "".join(self.due(x) for x in needs) + ">\n"


def one(program, root, seed, steps=5):
    r = random.Random(seed)
    p = Project(r)
    d = root / str(seed)
    d.mkdir(parents=True)

    def write(name):
        (d / name).write_text(p.src[name])
        if r.random() < .5:                    # as if it came out of an archive
            os.utime(d / name, (r.randint(1, 10**9),) * 2)

    def build(*args):
        (d / "jobs").unlink(missing_ok=True)
        x = subprocess.run([program, "--hash", *args], cwd=d, env=ENV, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        return x.returncode, x.stdout + x.stderr, (d / "jobs").read_text().split() if (d / "jobs").exists() else []

    for s in p.src:
        write(s)
    (d / "Makefile").write_text(p.makefile())
    log = []
    for step in range(steps):
        many = r.choice(["-j1", "-j3", "-j8"])
        code, said, ran = build(many)
        bad = "" if code == 0 else f"exit code {code}"
        for t in p.top:
            got = (d / t).read_text() if (d / t).exists() else None
            if not bad and got != p.due(t):
                bad = f"{t} holds {got!r}, and {p.due(t)!r} is due"
        if not bad and len(ran) != len(set(ran)):
            bad = f"a recipe ran twice: {ran}"
        # `out` among the names of a directory has changed by what was made there, and nothing else has
        code, more, ran = build(many) if not bad else (0, "", [])
        if ran or code:
            bad = f"the build after that gave {code} and ran {ran}"
        if bad:
            return f"seed {seed}, step {step} with {many} after {log}: {bad}\n{p.makefile()}{said}{more}"
        what = r.choice(["edit", "edit", "edit", "remove", "spoil", "touch", "nothing"])
        there = sorted(str(f.relative_to(d)) for f in d.rglob("*") if f.is_file() and str(f.relative_to(d)) in p.text)
        if what == "edit":
            for s in r.sample(sorted(p.src), r.randint(1, 2)):
                p.src[s] = f"{r.randint(0, 99)}\n"
                write(s)
                log.append(f"edit {s}")
        elif there and what != "nothing":
            t = r.choice(there)
            log.append(f"{what} {t}")
            if what == "remove":
                (d / t).unlink()
            elif what == "spoil":
                (d / t).write_text("spoilt\n")
            else:
                os.utime(d / t)
    return None


def run_all(program, root, count, first=1):
    """Returns how many projects were built, and what went wrong."""
    with ThreadPoolExecutor(2 * (os.cpu_count() or 2)) as pool:
        return count, [x for x in pool.map(lambda s: one(Path(program).resolve(), Path(root), s), range(first, first + count)) if x]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        first, count = map(int, sys.argv[2:4] or (1, 300))
        n, bad = run_all(sys.argv[1], Path(t), count, first)
        for b in bad[:3]:
            print(b, "\n")
        raise SystemExit(f"{len(bad)} of {n} projects went wrong" if bad else 0)

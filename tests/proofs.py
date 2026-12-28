"""AT-20: the statements of doc 04 section 1 that a solver decides.

They're the contracts of src/contracts/dag_spec.npk (the job server's counts, and
when a target may start), and the bounds of src/base/text.npk's `byte_or` (no
byte beside a text is read). The pinned compiler writes down for each function what has to hold, and
the pinned Z3 looks for numbers for which it doesn't: `unsat` says that there are
none. Overflow counts too.

Then each statement is changed, and the code is, one at a time. A proof that
still went through would prove nothing.
"""
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC, TEXT = "src/contracts/dag_spec.npk", "src/base/text.npk"
# For each function how many statements of each kind there are at least: its own
# at every place where it ends, and the ones of what it calls. One that's assumed
# at its entry isn't proved there, but at every call.
DUE = {
    "dag_spec.token_read": {"ensures": 2}, "dag_spec.token_missed": {"ensures": 1}, "dag_spec.job_started": {"ensures": 2},
    "dag_spec.start_failed": {"ensures": 2}, "dag_spec.job_ended": {"ensures": 3}, "dag_spec.token_stop": {"ensures": 2},
    "dag_spec.tokens_step": {"requires": 7}, "dag_spec.one_done": {"ensures": 1}, "text.byte_or": {"bounds": 1},
}
# Which files read what somebody else wrote. None of them may index a text itself.
READERS = ("src/parse/depfile.npk", "src/cache/serialize.npk")

STEPS = ("token_read", "token_missed", "job_started", "start_failed", "job_ended", "token_stop")
RUNNING = "(result.t.running == t.running)"
# (file, function, text in it, what's put there)
CHANGES = [(SPEC, f, a, b) for f in STEPS for a, b in (
    ("(result.t.slots == t.slots)", "(result.t.slots == (t.slots - 1i64))"),
    ("(result.t.held < t.slots)", "(result.t.held < (t.slots - 1i64))"),
    ("(result.t.running <= (result.t.held + 1i64))", "(result.t.running <= result.t.held)"),
    ("- result.give_back)", "- (result.give_back + 1i64))"),
    ("(result.t.held <= result.t.running)", "(result.t.held < (result.t.running - 1i64))"),
    ("requires ((t.slots >= 1i64) && (t.held >= 0i64)", "requires ((t.slots >= 1i64) && (t.held >= (0i64 - 1i64))"),
    ("((t.running - 1i64) <= t.held)", "((t.running - 2i64) <= t.held)"))
    # for these the statements would hold all the same
    if not (f == "token_stop" and ("(t.running - 1i64) <= " in a or "(result.t.held < t" in a or "t.held >= 0i64)" in a)) and not (f == "token_read" and "t.held >= 0i64)" in a)]
CHANGES += [(SPEC, f, RUNNING, "(result.t.running == (t.running + 1i64))") for f in STEPS if f != "job_ended"] + [
    (SPEC, "job_ended", "(result.t.running == (t.running - 1i64))", RUNNING),
    (SPEC, "token_stop", "(result.t.held == (t.running - 1i64))", "(result.t.held == t.running)"),
    (SPEC, "one_done", "(result.left == (left - 1i64))", "(result.left == left)"),
    (SPEC, "one_done", "(result.ready == (result.left == 0i64))", "(result.ready == (result.left == 1i64))"),
    (SPEC, "one_done", "(result.ready == (left == 0i64))", "(result.ready == (left == 1i64))"),
    # and the code
    (SPEC, "token_read", "((t.held + 1i64) < t.slots)", "(t.held < t.slots)"),
    (SPEC, "token_read", "give_back: 1i64", "give_back: 0i64"),
    (SPEC, "job_started", "if (t.running <= t.held)", "if (t.running <= (t.held + 1i64))"),
    (SPEC, "start_failed", "give_back: 1i64", "give_back: 0i64"),
    (SPEC, "start_failed", "&& (t.held >= t.running)) {", "&& (t.held >= (t.running - 1i64))) {"),
    (SPEC, "job_ended", "if (t.held > 0i64)", "if (t.held > 1i64)"),
    (SPEC, "job_ended", "give_back: 1i64", "give_back: 2i64"),
    (SPEC, "token_stop", "give_back: t.held }", "give_back: 0i64 }"),
    (SPEC, "one_done", "now = left - 1i64", "now = left - 2i64"),
    (SPEC, "one_done", "ready: (now == 0i64)", "ready: (now <= 1i64)"),
    (TEXT, "byte_or", "(i >= s.len)", "(i > s.len)"),
    (TEXT, "byte_or", "(i < 0i64) || ", ""),
]

TRAPS = ("Unreachable HeapOom HeapBadRequest WildLeak StackExhausted MachineFault IntOverflow OutOfBounds LimitViolated DecreasesViolated "
         "EnsuresViolated RequiresViolated DivByZero DivOverflow ShiftRange BadPath").split()
SMALL = ('mod:small;\nuse "./dag_spec.npk".*;\nuse "./text.npk".*;\nfunc:main = int32(cstring[]:_~argv) { exit 0i32; };\n'
         "func:failsafe = int32(Error:e) {\n    pick (e) {\n" + "".join(f"        ({t}) {{ exit 3i32; }},\n" for t in TRAPS) + "        (*) { exit 3i32; }\n    }\n    exit 3i32;\n};\n")


def need(ok, what):
    if not ok:
        raise SystemExit(f"FAILED: AT-20: {what}")


def decide(root, out, z3, wanted):
    """What the solver says of each statement of the functions: {function: [(kind, line, is it assumed, answer)]}."""
    options = tomllib.loads((ROOT / ".nitpick/nitpick.toml").read_text())["verify"]["z3-options"] + ["-smt2"]
    r = subprocess.run([ROOT / ".nitpick/build/npkc", root, "-o", out / "x.ll", "--obligations", out / "o", "--extra-picky=no-wildx"], capture_output=True, text=True)
    need(r.returncode == 0, f"npkc ended with {r.returncode}: {r.stderr[-900:]}")
    files = {}
    for line in (out / "o/index.txt").read_text().splitlines():
        number, name = line.split("\t")[:2]
        name = name.strip('@"').removeprefix("npk.").removesuffix(".body")
        if name in wanted:
            files[name] = out / "o" / f"{number}.smt2"
    rows = {}
    for line in (out / "o/rows.txt").read_text().splitlines():
        x = line.split("\t")
        rows[x[0], int(x[1])] = x
    said = {}
    for name, f in files.items():
        text = f.read_text()
        # `; o3 ensures DIGEST 12:5`, and one answer for each that isn't the compiler's own to decide
        asked = [(int(n), kind, place) for n, kind, place, more in re.findall(r"(?m)^; o(\d+) (\S+) \S+ (\S+)(.*)$", text) if "checker" not in more]
        r = subprocess.run([z3, *options, f], capture_output=True, text=True, env={}, timeout=100)
        answers = r.stdout.split()
        need(r.returncode == 0 and len(answers) == len(asked) == text.count("(check-sat)"), f"{name}: {len(asked)} questions, and Z3 said {r.stdout[:300]!r}")
        said[name] = [(kind, place, kind == "requires" and rows[f.stem, n][7] == "guard", a) for (n, kind, place), a in zip(asked, answers)]
    return said


def held(said):
    """What isn't proved, and which statements are missing."""
    bad = [f"{name} {kind} at {place}: {a}" for name, rows in said.items() for kind, place, assumed, a in rows if a != "unsat" and not assumed]
    for name, due in DUE.items():
        for kind, n in due.items():
            got = sum(k == kind and not assumed for k, _, assumed, _ in said.get(name, []))
            if got < n:
                bad.append(f"{name} has {got} statements `{kind}`, and {n} are due")
    return bad


def changed(work, z3, changes):
    """Each function with one change has to be refused, by an example and not for want of time."""
    d = Path(tempfile.mkdtemp(dir=work))
    texts = {f: (ROOT / f).read_text() for f in (SPEC, TEXT)}
    for path, name, a, b in changes:
        text = texts[path]
        start = text.index(f"func:{name} = ")
        end = text.index("\n};\n", start)
        part = text[start:end]
        need(a in part, f"the change {a!r} has no place in {name}")
        texts[path] = text[:start] + part.replace(a, b) + text[end:]
    for f, text in texts.items():
        (d / Path(f).name).write_text(text)
    (d / "small.npk").write_text(SMALL)
    said = decide(d / "small.npk", d, z3, DUE)
    wrong = {x.split()[0] for x in held(said) if x.endswith(": sat")}
    whose = lambda path, name: Path(path).stem + "." + name  # noqa: E731
    return [f"{name}: {a!r} as {b!r} is still proved: {said.get(whose(path, name))}" for path, name, a, b in changes if whose(path, name) not in wrong]


def run_all(root, z3):
    """The number of statements that are proved, and of changes that are refused."""
    root = Path(root)
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    for f in READERS:
        own = [i for i, line in enumerate((ROOT / f).read_text().splitlines(), 1) if ".ptr[" in line or "#ptr_add" in line]
        need(not own, f"{f} indexes a text itself in the lines {own}")
    with ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 2)) as pool:
        whole = pool.submit(decide, ROOT / "src/npkmake.npk", root, z3, DUE)      # as the program has them
        # each function is decided by itself, so one compile can hold one change of each
        of, turns = {}, {}
        for c in CHANGES:
            of[c[1]] = of.get(c[1], -1) + 1
            turns.setdefault(of[c[1]], []).append(c)
        bad = sum(pool.map(lambda t: changed(root, z3, t), turns.values()), [])
        said = whole.result()
    need(not held(said), f"not proved: {held(said)}")
    need(not bad, f"{len(bad)} changes: {bad[:4]}")
    return sum(not assumed for rows in said.values() for _, _, assumed, _ in rows), len(CHANGES)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        print(run_all(Path(t) / "p", os.environ["Z3"]), "proved and refused")

"""AT-19: what --explain-file, --trace-file and --graph write.

A random project is written down twice, as an Npkfile and as a Makefile, so the
test knows what needs what and which recipe fails. Its recipes keep a record of
their own of when they began and ended, and the reports have to say the same.
Every report of the whole test is given to a validator that isn't ours, with the
schema of the plan.
"""
import json
import os
import random
import re
import signal
import subprocess
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jobs import need, most_at_once

SCHEMA = Path(__file__).resolve().parent.parent / "roadmap/plan/npkmake-contracts.schema.json"
# Each line of its input: a report's name in the schema, a tab, the report. It says which are wrong.
VALIDATE = """
import json, sys
from jsonschema import Draft202012Validator
schema = json.load(open(sys.argv[1]))
Draft202012Validator.check_schema(schema)
by = {n: Draft202012Validator({"$ref": "#/$defs/" + n, "$defs": schema["$defs"]}) for n in ("ExplainReportV1", "GraphReportV1", "ChromeTraceV1")}
for i, line in enumerate(sys.stdin):
    name, text = line.split("\\t", 1)
    for e in list(by[name].iter_errors(json.loads(text)))[:1]:
        print(i, name, e.json_path, e.message[:200])
"""
RECIPE = "echo + {name} >> log; sleep {sleep}; {make}echo - {name} >> log; exit {code}"


class Bench:
    def __init__(self, program, root):
        self.program = Path(program).resolve()
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True)
        self.seen = []      # all reports, for the validator

    def place(self, files):
        d = Path(tempfile.mkdtemp(prefix="c.", dir=self.root))
        for f, t in files.items():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            (d / f).write_bytes(t if isinstance(t, bytes) else t.encode())
        return d

    def start(self, d, args):
        return subprocess.Popen([self.program, *args], cwd=d, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def run(self, d, *args, code=0):
        p = self.start(d, args)
        out, err = p.communicate(timeout=60)
        need(p.returncode == code, f"AT-19: {args} gave {p.returncode} and not {code}: {(out + err)[-900:]!r}")
        return p.pid, out, err

    def read(self, name, data):
        """A report, which is JSON in UTF-8 and is kept for the validator."""
        got = json.loads(data.decode("utf-8"))
        self.seen.append((name, json.dumps(got)))
        return got

    def reports(self, d, *args, code=0):
        for f in ("e.json", "t.json"):
            (d / f).unlink(missing_ok=True)
        pid, out, err = self.run(d, *args, "--explain", "--explain-file=e.json", "--trace-file=t.json", code=code)
        e = self.read("ExplainReportV1", (d / "e.json").read_bytes())
        t = self.read("ChromeTraceV1", (d / "t.json").read_bytes())
        need(e["exitCode"] == code, f"AT-19: {args} ended with {code}, and the report says {e['exitCode']}")
        need(all(x["pid"] == pid for x in t), f"AT-19: {args}: another process than {pid}: {t}")
        return e, t, out, err

    def graph(self, d, *args):
        return self.read("GraphReportV1", self.run(d, "--graph=json", *args)[1])

    def valid(self, python):
        """What an independent validator says of them all."""
        # one that's wrong in one place each, so that it's known to look
        good = [json.loads(next(t for n, t in self.seen if n == name and len(t) > 600)) for name in ("ExplainReportV1", "GraphReportV1", "ChromeTraceV1")]
        good[0]["decisions"][0]["reason"] = "Because"
        good[1]["edges"][0]["more"] = 1
        good[2][0]["dur"] = -1
        lines = [("ExplainReportV1", good[0]), ("GraphReportV1", good[1]), ("ChromeTraceV1", good[2])]
        text = "".join(f"{n}\t{t}\n" for n, t in [(n, json.dumps(t)) for n, t in lines] + self.seen)
        r = subprocess.run([python, "-c", VALIDATE, SCHEMA], input=text, capture_output=True, text=True, timeout=100)
        need(r.returncode == 0, f"AT-19: the validator failed: {r.stderr[-900:]}")
        said = r.stdout.splitlines()
        need([x.split()[0] for x in said[:3]] == ["0", "1", "2"], f"AT-19: the validator didn't see the planted mistakes: {said[:3]}")
        need(len(said) == 3, f"AT-19: reports that don't hold to the schema: {said[3:8]}")
        return len(self.seen)


# --- random projects -------------------------------------------------------------------

class Project:
    """Rules r0, r1 ...: each needs some of the ones after it, and some files."""

    def __init__(self, rng):
        n = rng.randrange(4, 12)
        self.rules = []
        for i in range(n):
            later = [f"r{k}" for k in range(i + 1, n)]
            needs = rng.sample(later, min(len(later), rng.randrange(0, 4))) + rng.sample(["f0", "f1", "f2"], rng.randrange(0, 3))
            after = [x for x in rng.sample(later, min(len(later), rng.randrange(0, 2))) if x not in needs]
            self.rules.append((f"r{i}", needs, after, rng.choice((0, 0, .02, .05))))
        self.bad = {f"r{i}" for i in range(n) if rng.random() < .12} if rng.random() < .5 else set()

    def files(self):
        npk = make = ""
        for name, needs, after, sleep in self.rules:
            line = RECIPE.format(name=name, sleep=sleep, code=3 * (name in self.bad), make="" if name in self.bad else f"echo {name} > {name}; ")
            q = lambda l: "[" + ", ".join(f'"{x}"' for x in l) + "]"  # noqa: E731
            npk += f'rule "{name}" : {q(needs)} {{ order_only = {q(after)} shell "{line}" }}\n'
            make += f"{name}: {' '.join(needs)} | {' '.join(after)}\n\t@{line}\n"
        return {"Npkfile": npk, "Makefile": make, "f0": "0", "f1": "1", "f2": "2"}

    def edges(self, goals):
        """The nodes and edges that the goals lead to."""
        by = {name: (needs, after) for name, needs, after, _ in self.rules}
        todo, nodes, edges = list(goals), set(), set()
        while todo:
            n = todo.pop()
            if n in nodes:
                continue
            nodes.add(n)
            for kind, l in zip(("Normal", "OrderOnly"), by.get(n, ((), ()))):
                edges |= {(n, x, kind) for x in l}
                todo += l
        return nodes, edges


def by_name(g):
    """A graph as sets of names, with each edge once."""
    names = {n["id"]: n["names"][0] for n in g["nodes"]}
    need([n["id"] for n in g["nodes"]] == list(range(len(g["nodes"]))), f"AT-19: the numbers of the nodes are {list(names)}")
    edges = [(names[e["from"]], names[e["to"]], e["kind"]) for e in g["edges"]]
    need(len(set(names.values())) == len(names) and len(set(edges)) == len(edges), "AT-19: a node or an edge stands twice")
    return set(names.values()), set(edges)


def dot_too(b, d, args, g):
    """--graph=dot shows the same as --graph=json."""
    text = b.run(d, "--graph=dot", *args)[1].decode()
    nodes = re.findall(r'(?m)^  n(\d+) \[label="([^"]*)"(.*)\];$', text)
    edges = re.findall(r"(?m)^  n(\d+) -> n(\d+)( \[style=\w+\])?;$", text)
    need([(int(i), l) for i, l, _ in nodes] == [(n["id"], "\\n".join(n["names"])) for n in g["nodes"]], f"AT-19: the nodes in dot are {nodes}")
    how = {"Normal": "", "OrderOnly": " [style=dashed]", "Discovered": " [style=dotted]"}
    need([(int(a), int(z), s) for a, z, s in edges] == [(e["to"], e["from"], how[e["kind"]]) for e in g["edges"]], f"AT-19: the edges in dot are {edges}")
    need(len(text.splitlines()) == len(nodes) + len(edges) + 4, f"AT-19: more lines in dot: {text!r}")


def against_record(p, e, t, record, what, jobs, said):
    """The reports of one build, and the record of its jobs."""
    sleeps = {name: s for name, _, _, s in p.rules}
    ran = [x[2:] for x in record if x[0] == "+"]
    done = [x for x in e["decisions"] if x["executed"]]
    need(Counter(x["target"] for x in done) == Counter(ran), f"{what}: these ran: {ran}, and the report has {[x['target'] for x in done]}")
    for x in e["decisions"]:
        need(x["outputs"] == [x["target"]], f"{what}: outputs {x}")
        if x["executed"]:
            need(x["exitCode"] == 3 * (x["target"] in p.bad), f"{what}: the exit code of {x}")
            need(sleeps[x["target"]] * 1e6 <= x["durationUs"] < 2e7, f"{what}: the duration of {x}")
            need(x["reason"] not in ("UpToDate", "EarlyCutoffHit"), f"{what}: the reason of {x}")
        else:
            need(x["reason"] in ("UpToDate", "EarlyCutoffHit") and x["durationUs"] == 0 and "exitCode" not in x, f"{what}: one that didn't run: {x}")
    lines = re.findall(r"(?m)^npkmake: explain: (\S+): (\w+)(?: \(.*\))?$", said)
    need(lines == [(x["target"], x["reason"]) for x in e["decisions"]], f"{what}: --explain said {lines}")
    failed = {x for x in ran if x in p.bad}
    need({x["target"] for x in e["diagnostics"] if x["code"] == "NPKMAKE-RECIPE-001"} == failed, f"{what}: the diagnostics are {e['diagnostics']}")
    need((e["exitCode"] != 0) == bool(failed), f"{what}: exit code {e['exitCode']} with {failed}")
    # the trace has those that ran, with the same words
    need(Counter((x["name"], x["dur"], x["args"]["reason"], x["args"]["exitCode"]) for x in t) ==
         Counter((x["target"], x["durationUs"], x["reason"], x["exitCode"]) for x in done), f"{what}: the trace has {t}")
    need(all(1 <= x["tid"] <= jobs and x["cat"] == "recipe" and x["args"]["maxRssKb"] > 0 for x in t), f"{what}: the trace has {t}")
    span = {x["name"]: (x["ts"], x["ts"] + x["dur"]) for x in t}
    for i, x in enumerate(t):
        for y in t[:i]:
            if x["tid"] == y["tid"]:
                a, z = span[x["name"]], span[y["name"]]
                need(a[1] <= z[0] or z[1] <= a[0], f"{what}: {x['name']} and {y['name']} were at one place at once")
    # what ended before another began in the record did so in the trace, and the jobs' own span lies in the reported one
    where = {(x[0], x[2:]): i for i, x in enumerate(record)}
    for name, needs, after, _ in p.rules:
        for x in needs + after:
            if name in span and x in span:
                need(span[x][1] <= span[name][0], f"{what}: {name} began before {x} ended")
                need(where["-", x] < where["+", name], f"{what}: the record has {name} before {x}")
    need(most_at_once(" ".join(x[0] for x in record)) <= jobs, f"{what}: too many at once")


def random_project(b, seed):
    """Four builds and four graphs."""
    rng = random.Random(seed)
    p = Project(rng)
    n = 0
    for kind in ("Npkfile", "Makefile"):
        files = p.files()
        d = b.place({f: t for f, t in files.items() if f not in ("Npkfile", "Makefile") or f == kind})
        goals = ["r0"] if rng.random() < .6 else rng.sample([x[0] for x in p.rules], 2)
        what = f"AT-19: seed {seed} {kind} {goals}"
        nodes, edges = p.edges(goals)
        g = b.graph(d, *goals)
        need(by_name(g) == (nodes, edges), f"{what}: the graph is {by_name(g)} and not {(nodes, edges)}")
        need(g["goals"] == goals and g["buildFile"] == kind, f"{what}: the graph is of {g['goals']} in {g['buildFile']}")
        lines = files[kind].splitlines()
        rules = {x[0] for x in p.rules}
        for x in g["nodes"]:
            mine = x["names"][0] in rules
            need(x["kind"] == "File" and x["hasRecipe"] == mine and ("place" in x) == mine, f"{what}: the node {x}")
            if mine:
                need(x["place"]["file"] == kind and x["names"][0] in lines[x["place"]["line"] - 1], f"{what}: the place in {x}")
        dot_too(b, d, goals, g)
        need(not (d / "log").exists() and not (d / ".npkmake").exists(), f"{what}: --graph built something or left something")
        for again in range(2):
            jobs = rng.choice((1, 1, 3, 8))
            args = [*goals, f"-j{jobs}"] + (["-k"] if rng.random() < .7 else [])
            (d / "log").write_text("")
            fails = bool(nodes & p.bad)
            code = (1 if kind == "Npkfile" else 2) if fails else 0
            e, t, out, _ = b.reports(d, *args, code=code)
            need((e["buildFile"], e["buildFileKind"], e["evalMode"]) == (kind, kind, {"Npkfile": "Hash", "Makefile": "Gnu"}[kind]), f"{what}: {e['buildFile']} {e['evalMode']}")
            against_record(p, e, t, (d / "log").read_text().splitlines(), f"{what} {args}", jobs, out.decode())
            if again == 0:
                time.sleep(.02)
                (d / "f1").write_text("other")
            n += 1
    return n


# --- cases of their own --------------------------------------------------------------------

def odd_names(b):
    """What JSON can't hold as it is."""
    bad = b"a\xffb"
    d = b.place({"Makefile": b'all: q"x b\\y ' + bad + " é\n\t@echo '\"\t\\'\n".encode() + b'q"x b\\y ' + bad + " é: ; @touch '$@'\n".encode()})
    e, t, _, _ = b.reports(d)
    due = ['q"x', "b\\y", "a�b", "é", "all"]
    need([x["target"] for x in e["decisions"]] == due and [x["name"] for x in t] == due, f"AT-19: the names are {[x['target'] for x in e['decisions']]}")
    g = b.graph(d)
    need([x["names"] for x in g["nodes"]] == [[x] for x in ["all", *due[:4]]], f"AT-19: the graph has {g['nodes']}")
    text = b.run(d, "--graph=dot")[1]
    need(b'label="q\\"x"' in text and b'label="b\\\\y"' in text, f"AT-19: dot has {text!r}")


def before_a_build(b):
    """The report of a build that never began."""
    d = b.place({"Npkfile": 'rule "x" : [] {\n  shell 5\n}\n'})
    e, t, _, err = b.reports(d, code=2)
    need(e["decisions"] == [] and t == [] and [x["code"] for x in e["diagnostics"]] == ["NPKMAKE-PARSE-001"] and e["diagnostics"][0]["message"].encode() in err, f"AT-19: {e}")
    d = b.place({"Npkfile": 'rule "x" : ["y"] { shell "cat y > x" }\n'})
    e, t, _, _ = b.reports(d, "z", code=1)
    need(t == [] and [x["code"] for x in e["diagnostics"]] == ["NPKMAKE-GRAPH-001"], f"AT-19: {e}")
    d = b.place({"Npkfile": 'rule "x" : ["y"] { shell "cat y > x" }\nrule "y" : ["x"] { shell "cat x > y" }\n'})
    e, _, _, _ = b.reports(d, code=2)
    need([x["code"] for x in e["diagnostics"]] == ["NPKMAKE-DAG-001"], f"AT-19: {e}")
    d = b.place({"Makefile": "all: ; @echo\n$(error stop here)\n"})
    e, _, _, _ = b.reports(d, code=2)
    need([(x["code"], x["message"]) for x in e["diagnostics"]] == [("NPKMAKE-PARSE-001", "stop here")], f"AT-19: {e}")
    d = b.place({"Makefile": "all: y | z ; @echo\nz: all\ny: ; @:\n"})
    e, _, _, _ = b.reports(d)
    need([(x["code"], x["severity"], x["target"]) for x in e["diagnostics"]] == [("NPKMAKE-DAG-001", "Warning", "z")], f"AT-19: {e}")
    d = b.place({"Makefile": "all: nope ; @echo\n"})
    e, t, _, _ = b.reports(d, code=2)
    need(t == [] and [(x["code"], x["target"]) for x in e["diagnostics"]] == [("NPKMAKE-GRAPH-001", "nope")], f"AT-19: {e}")
    e, _, _, _ = b.reports(b.place({}), "x", code=2)
    need(e["buildFile"] == "(none)", f"AT-19: without a build file it's {e['buildFile']!r}")
    # -n runs nothing, and the reports don't say that it did
    for files in ({"Makefile": "x: ; echo x > x\n"}, {"Npkfile": 'rule "x" : [] { shell "echo x > x" }\n'}):
        e, t, _, _ = b.reports(b.place(files), "-n")
        need(t == [] and [(x["target"], x["executed"]) for x in e["decisions"]] == [("x", False)], f"AT-19: -n reported {e} {t}")
        e, t, _, _ = b.reports(b.place(files), "-q", code=1)
        need(t == [] and [(x["target"], x["executed"]) for x in e["decisions"]] == [("x", False)], f"AT-19: -q reported {e} {t}")


def paths(b):
    """Where the files go, and what happens when they can't."""
    files = {"s/Npkfile": 'rule "x" : [] { shell "echo x > x" }\n', "s/Makefile": "x: ; echo x > x\n"}
    d = b.place(files)
    b.run(d, "-f", "s/Npkfile", "--explain-file=here.json", "--trace-file=trace.json")
    need((d / "trace.json").exists(), "AT-19: -f s/Npkfile put its trace elsewhere")
    need(json.loads((d / "here.json").read_text())["buildFile"] == "s/Npkfile" and (d / "s/x").exists(), "AT-19: -f s/Npkfile put its report elsewhere")
    b.run(d, "-C", "s", "-f", "Makefile", "-B", "--trace-file=there.json", "--explain-file=" + str(d / "abs.json"))
    need((d / "s/there.json").exists() and (d / "abs.json").exists(), "AT-19: -C s put its reports elsewhere")
    for f in ("s/Npkfile", "s/Makefile"):
        for option in ("--explain-file", "--trace-file"):
            _, _, err = b.run(d, "-B", "-f", f, f"{option}=no/such/dir/r.json", code=1)
            need(b"NPKMAKE-REPORT-001: " in err and (d / "s/x").exists(), f"AT-19: a report that can't be written: {err!r}")
    need(b"NPKMAKE-CLI-001" in b.run(d, "--graph=png", code=2)[2], "AT-19: --graph=png was taken")
    r = subprocess.run(f"'{b.program}' --graph=json -f s/Npkfile > /dev/full", shell=True, cwd=d, capture_output=True)
    need(r.returncode == 1 and b"NPKMAKE-REPORT-001: " in r.stderr, f"AT-19: a graph on a full device: {r}")


def graphs(b):
    """What a graph has from each kind of rule."""
    d = b.place({"Makefile": "$(info reading)\nall: a.o lib | dir ; @echo $^\ninclude gen.mk\n%.o: %.c ; @cp $< $@\na.o: a.h\nu v &: w ; @touch u v\nlib:: u ; @touch lib\nlib:: a.c ; @touch lib\n"
                             "dir: ; @mkdir dir\n.PHONY: all\ngen.mk: ; @echo making; echo 'a.h: b.h' > gen.mk\n.DEFAULT: ; @touch $@\n.SECONDEXPANSION:\nw: $$(patsubst %,%.s,$$@)\n", "a.c": "", "a.h": "", "b.h": ""})
    _, out, err = b.run(d, "--graph=json")
    g = b.read("GraphReportV1", out)
    need(b"reading" in err and b"making" in err, f"AT-19: what the Makefile says went to {err!r}")
    nodes, edges = by_name(g)
    due = {("all", "a.o", "Normal"), ("all", "lib", "Normal"), ("all", "dir", "OrderOnly"), ("a.o", "a.c", "Normal"), ("a.o", "a.h", "Normal"), ("a.h", "b.h", "Normal"),
           ("lib", "u", "Normal"), ("lib", "a.c", "Normal"), ("u", "w", "Normal"), ("w", "w.s", "Normal")}
    need(edges == due, f"AT-19: the edges are off by {edges ^ due}")
    kinds = {n["names"][0]: (n["kind"], n["hasRecipe"]) for n in g["nodes"]}
    due = {"all": ("Phony", True), "a.o": ("File", True), "lib": ("File", True), "dir": ("File", True), "a.c": ("File", False), "a.h": ("File", False), "b.h": ("File", False),
           "u": ("File", True), "w": ("File", False), "w.s": ("File", True)}
    need(kinds == due, f"AT-19: the nodes are {kinds}")
    need({x.name for x in d.iterdir()} == {"Makefile", "a.c", "a.h", "b.h", "gen.mk"}, "AT-19: --graph built something")
    # a circle is shown, and so is a file that nothing makes
    g = b.graph(b.place({"Makefile": "a: b nope\nb: a\n"}))
    need(by_name(g)[1] == {("a", "b", "Normal"), ("a", "nope", "Normal"), ("b", "a", "Normal")}, f"AT-19: a circle gave {g['edges']}")
    # what a depfile named is in the graph after the build
    d = b.place({"Npkfile": 'rule ["o", "p"] : ["c"] { depfile = "o.d" shell "cat c h > o; cat h > p; echo \'o: c h\' > o.d" }\nrule "all" : ["o", "p"] @phony { order_only = ["h"] run ["true"] }\ndefault ["all"]\n', "c": "", "h": ""})
    first = b.graph(d)
    b.run(d)
    g = b.graph(d)
    need([n["names"] for n in g["nodes"]] == [["o", "p"], ["all"], ["c"], ["h"]] and g["nodes"][1]["kind"] == "Phony", f"AT-19: the nodes are {g['nodes']}")
    more = [x for x in g["edges"] if x not in first["edges"]]
    need({"from": 0, "to": 3, "kind": "Discovered"} in more and not any(x["kind"] == "Discovered" for x in first["edges"]), f"AT-19: the depfile added {more}")


def stopped(b):
    """A signal: the report is there, and has the job that was stopped."""
    for files, goal in (({"Makefile": "x: ; @touch ready; exec sleep 20\n"}, "Makefile"), ({"Npkfile": 'rule "x" : [] { shell "touch ready; exec sleep 20" }\n'}, "Npkfile")):
        d = b.place(files)
        p = b.start(d, ["--explain-file=e.json", "--trace-file=t.json"])
        until = time.time() + 10
        while not (d / "ready").exists():
            need(time.time() < until and p.poll() is None, "AT-19: the job never got ready")
            time.sleep(.01)
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=20)
        need(p.returncode == -signal.SIGTERM, f"AT-19: a signal ended it with {p.returncode}")
        e, t = b.read("ExplainReportV1", (d / "e.json").read_bytes()), b.read("ChromeTraceV1", (d / "t.json").read_bytes())
        need(e["exitCode"] in (1, 2) and [(x["target"], x["exitCode"]) for x in e["decisions"]] == [("x", 128 + 15)] and len(t) == 1, f"AT-19: {goal}: a signal gave {e} {t}")


def hash_makefile(b):
    """`--hash` on a Makefile validates as buildFileKind=Makefile, evalMode=Hash."""
    d = b.place({"Makefile": "out: in\n\t@cp in out\n", "in": "hello\n"})
    e, t, _, _ = b.reports(d, "--hash")
    need((e["buildFileKind"], e["evalMode"]) == ("Makefile", "Hash"), f"AT-19: --hash Makefile gave {e}")
    need(len(t) == 1 and t[0]["name"] == "out", f"AT-19: --hash trace gave {t}")
    e2, t2, _, _ = b.reports(d, "--hash")
    need(t2 == [] and [(x["target"], x["reason"], x["executed"]) for x in e2["decisions"]] == [("out", "UpToDate", False)], f"AT-19: --hash idle gave {e2} {t2}")


def run_all(program, root, python, seeds=30):
    """The number of builds that were compared with their record, and of reports that were validated."""
    b = Bench(program, root)
    with ThreadPoolExecutor(max(2, (os.cpu_count() or 2) // 4)) as pool:
        own = [pool.submit(f, b) for f in (odd_names, before_a_build, paths, graphs, stopped, hash_makefile)]
        n = sum(pool.map(lambda s: random_project(b, s), range(seeds)))
        for x in own:
            x.result()
    return n, b.valid(python)


if __name__ == "__main__":
    import sys
    with tempfile.TemporaryDirectory() as t:
        print(run_all(sys.argv[1], Path(t) / "r", sys.argv[2], int((sys.argv[3:] or ["30"])[0])), "passed")

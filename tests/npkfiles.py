"""AT-07: the whole grammar of the Npkfile (doc 01 section 1).

GOOD holds texts with the rules that they mean, written here by hand from the
plan. BAD holds texts with the code, the line and a part of the message. Each
good one is read again with other white space and comments between its tokens,
and must mean the same. RUNS are builds, with what the jobs themselves say.
"""
import json
import os
import re
import shutil
import subprocess

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C", "WORD": "said here", "EMPTY": ""}

TREE = ["src/a.npk", "src/b.npk", "src/deep/c.npk", "src/deep/er/d.npk", "src/.hidden.npk", "src/.git/e.npk", "src/x.txt", "lib/l.npk",
        "we[i]rd", "one", "two", "three", "in", "a b"]


def rule(outputs, inputs=(), *steps, **more):
    r = {"outputs": [outputs] if isinstance(outputs, str) else list(outputs), "inputs": list(inputs), "order_only": [], "tools": [], "env": [],
         "phony": False, "precious": False, "outside": False, "depfile": "", "cwd": "", "steps": [[k, list(w)] for k, w in steps]}
    r.update(more)
    return r


def run(*words):
    return "run", words


def shell(text):
    return "shell", [text]


T = 'run ["true"]'          # a step that's always the same
TRUE = run("true")


def text_is(expr, value):
    """The value of an expression, seen as a program's argument."""
    return f'rule "o" : [] {{ run ["p", {expr}] }}', [rule("o", [], run("p", value))], []


def list_is(expr, *values):
    return f'rule "o" : {expr} {{ {T} }}', [rule("o", values, TRUE)], []


GOOD = [
    # strings
    text_is(r'"a\"b\\c\nd\te\$f"', 'a"b\\c\nd\te$f'),
    text_is('"$ $x $$ $(y) 5$"', "$ $x $$ $(y) 5$"),
    text_is(r'"\${HOME}"', "${HOME}"),
    text_is('"# no comment"', "# no comment"),
    text_is('"two\nlines"', "two\nlines"),
    text_is('""', ""),
    text_is('"\u00fc\u4e2d"', "\u00fc\u4e2d"),
    text_is('"a" + "b" + "" + "c"', "abc"),
    # let
    ('let A := "x" let B_2 := "${A}y${A}" let _c := A + B_2 rule "${_c}.o" : ["${A}"] { run [A, "${B_2}"] }',
     [rule("xxyx.o", ["x"], run("x", "xyx"))], []),
    ('let L := ["a", "b"] let M := L + ["c"] rule M : L { run M }', [rule(["a", "b", "c"], ["a", "b"], run("a", "b", "c"))], []),
    ('let F := true rule "/o" : [] { outside = F ' + T + ' }', [rule("/o", [], TRUE, outside=True)], []),
    ('let rule := "r" let run := "s" let default := "d" rule rule : [run, default] { ' + T + ' }', [rule("r", ["s", "d"], TRUE)], []),
    # lists
    list_is("[]"),
    list_is('["a"]', "a"),
    list_is('["a",]', "a"),
    list_is('["a", "b" + "c",]', "a", "bc"),
    list_is('["a"] + [] + ["b", "a"]', "a", "b", "a"),
    list_is('["a", ["b", ["c"]], []]', "a", "b", "c"),
    list_is('["./a", "b//c", "d/./e", "../f", "/g", "h/../i"]', "a", "b/c", "d/e", "../f", "/g", "h/../i"),
    # glob
    list_is('glob("src/*.npk")', "src/a.npk", "src/b.npk"),
    list_is('[glob("src/?.npk"), "z"]', "src/a.npk", "src/b.npk", "z"),
    list_is('glob("src/[!a]*")', "src/b.npk", "src/deep", "src/round", "src/x.txt"),
    list_is('glob("src/.*.npk")', "src/.hidden.npk"),
    list_is('glob("**/*.npk")', "lib/l.npk", "src/a.npk", "src/b.npk", "src/deep/c.npk", "src/deep/er/d.npk"),
    list_is('glob("src/**/d*")', "src/deep", "src/deep/er/d.npk"),
    list_is('glob("src/**/**/*.npk")', "src/a.npk", "src/b.npk", "src/deep/c.npk", "src/deep/er/d.npk"),
    list_is('glob("src/deep/**")', "src/deep/c.npk", "src/deep/er/d.npk"),
    list_is('glob("*/deep/*/d.npk")', "src/deep/er/d.npk"),
    list_is('glob("**/round")', "round", "src/round"),       # links to directories, that nothing goes through
    list_is('glob("one")', "one"),
    list_is('glob("none")'),
    list_is('glob("none/*")'),
    list_is('glob("[tw]*")', "three", "two", "we[i]rd"),
    list_is(r'glob("we\\[i\\]rd")', "we[i]rd"),
    # env
    text_is('env("WORD")', "said here"),
    text_is('"<" + env("EMPTY") + env("NOT_THERE") + ">"', "<>"),
    # rules
    ('rule "a" : ["b"] { ' + T + ' run ["x", "y"] shell "z | w" }', [rule("a", ["b"], TRUE, run("x", "y"), shell("z | w"))], []),
    ('rule ["a", "b"] : ["c"] { ' + T + ' }', [rule(["a", "b"], ["c"], TRUE)], []),
    ('rule "a" : [] @phony { }', [rule("a", phony=True)], []),
    ('rule "a" : [] @precious { ' + T + ' }', [rule("a", [], TRUE, precious=True)], []),
    ('rule "a" : [] @precious @phony { ' + T + ' }', [rule("a", [], TRUE, precious=True, phony=True)], []),
    ('rule "a" : [] { tools = ["t/", "/u"] env = ["A", "B"] depfile = "./a.d" order_only = ["d//e"] cwd = "src/" outside = false ' + T + ' }',
     [rule("a", [], TRUE, tools=["t", "/u"], env=["A", "B"], depfile="a.d", order_only=["d/e"], cwd="src")], []),
    ('rule "a" : [] { ' + T + ' tools = glob("lib/*") }', [rule("a", [], TRUE, tools=["lib/l.npk"])], []),
    ('rule "../a" : ["/b"] { outside = true ' + T + ' }', [rule("../a", ["/b"], TRUE, outside=True)], []),
    ('rule "a" : [] { shell "echo \\"x\\"\n  echo y" }', [rule("a", [], shell('echo "x"\n  echo y'))], []),
    # default
    ('default ["b"] rule "a" : [] { ' + T + ' } rule "b" : [] { ' + T + ' }', [rule("a", [], TRUE), rule("b", [], TRUE)], ["b"]),
    ('let G := ["a"] rule "a" : [] { ' + T + ' } default G + ["./a"]', [rule("a", [], TRUE)], ["a", "a"]),
    ("", [], []),
    ("# only a comment", [], []),
    # npk_binary
    (r'npk_binary "b\nh" { entry = "s/a\nb.npk" compiler = "bin/c\nc" runtime = "r\nt.o" }',
     [rule("b\nh", ["b\nh.o", "r\nt.o"], run("ld.lld", "-static", "-o", "b\nh", "b\nh.o", "r\nt.o")),
      rule("b\nh.o", ["b\nh.ll"], run("llc", "-O0", "-filetype=obj", "-relocation-model=static", "b\nh.ll", "-o", "b\nh.o")),
      rule("b\nh.ll", ["s/a\nb.npk"], run("bin/c\nc", "s/a\nb.npk", "-o", "b\nh.ll"))], []),
    ('npk_binary "b/h" { entry = "src/a.npk" compiler = "t/npkc" }',
     [rule("b/h", ["b/h.o", "t/npkrt.o"], run("ld.lld", "-static", "-o", "b/h", "b/h.o", "t/npkrt.o")),
      rule("b/h.o", ["b/h.ll"], run("llc", "-O0", "-filetype=obj", "-relocation-model=static", "b/h.ll", "-o", "b/h.o")),
      rule("b/h.ll", ["src/a.npk", "src/b.npk", "src/deep/c.npk", "src/deep/er/d.npk"], run("t/npkc", "src/a.npk", "-o", "b/h.ll"))], []),
    ('npk_binary "h" { entry = "src/deep/c.npk" compiler = "npkc" optimizer = "L/opt" llc = "L/llc" linker = "L/ld" runtime = "r.o" opt = "-O2" tools = ["lib", "src"] elide = false }',
     [rule("h", ["h.o", "r.o"], run("L/ld", "-static", "-o", "h", "h.o", "r.o")),
      rule(["h.o", "h.opt.ll"], ["h.ll"], run("L/opt", "-O2", "-S", "h.ll", "-o", "h.opt.ll"),
           run("L/llc", "-O2", "-filetype=obj", "-relocation-model=static", "h.opt.ll", "-o", "h.o")),
      rule("h.ll", ["src/deep/c.npk", "src/deep/er/d.npk", "lib/l.npk", "src/a.npk", "src/b.npk"], run("npkc", "src/deep/c.npk", "-o", "h.ll"), tools=["lib", "src"])], []),
]

R = 'rule "a" : [] {\n '
# (text, code, line, a part of the message)
BAD = [
    ('let A := "x', "PARSE-001", 1, "no closing quote"),
    ('\n\nlet A := "a\\q"', "PARSE-001", 3, "a backslash"),
    ('let A := "${1}"\nlet B := "${}"', "PARSE-003", 1, "to 1"),
    ('let A := "a"\nlet B := "${}"', "PARSE-001", 2, "${ needs"),
    ('let A := ["a"]\n\nlet B := "${A}"', "PARSE-001", 3, "isn't a string"),
    ('let A := "a"\nlet A := "b"', "PARSE-003", 2, "second value for A"),
    ('let glob := "a"', "PARSE-003", 1, "glob means something"),
    ('let true := "a"', "PARSE-003", 1, "true means something"),
    ('let A = "a"', "PARSE-001", 1, ":= is due"),
    ('let A :=\n"a" + ["b"]', "PARSE-001", 2, "+ joins"),
    ("let A := true + true", "PARSE-001", 1, "+ joins"),
    ("let A := B", "PARSE-003", 1, "to B"),
    ("let A := glob", "PARSE-001", 1, "( is due"),
    ('let A := glob(["a"])', "PARSE-001", 1, "glob takes one string"),
    ('let A := glob("")', "PARSE-001", 1, "isn't empty"),
    ('let A := env("X"', "PARSE-001", 1, ") is due"),
    ("let A := [true]", "PARSE-001", 1, "a list holds strings"),
    ('let A := ["a" "b"]', "PARSE-001", 1, "] is due"),
    ('let A := [,]', "PARSE-001", 1, "is due"),
    ('rule "a" : "b" { ' + T + " }", "PARSE-001", 1, "what a rule needs is a list"),
    ('rule true : [] { ' + T + " }", "PARSE-001", 1, "a string or a list"),
    ('rule "a" : []\n@fast { ' + T + " }", "PARSE-001", 2, "@phony or @precious"),
    ('rule "a" : [] @phony @phony { }', "PARSE-001", 1, "same mark twice"),
    ('rule "a" : [] { }', "PARSE-001", 1, "needs a step"),
    ('rule "" : [] { ' + T + " }", "PARSE-001", 1, "output is empty"),
    ('rule "../a" : [] { outside = false ' + T + " }", "PARSE-001", 1, "below the Npkfile"),
    (R + 'shell ["a"] }', "PARSE-001", 2, "what shell runs is a string"),
    (R + 'shell " \\n" }', "PARSE-001", 2, "shell needs a command"),
    (R + 'run "a" }', "PARSE-001", 2, "what run starts is a list"),
    (R + "run [] }", "PARSE-001", 2, "run needs a program"),
    (R + T + '\n speed = "high" }', "PARSE-001", 3, "no attribute speed"),
    (R + 'cwd = "a"\n cwd = "b" ' + T + " }", "PARSE-001", 3, "a second cwd in one rule"),
    (R + "cwd = [] " + T + " }", "PARSE-001", 2, "cwd is a string"),
    (R + 'cwd = "" ' + T + " }", "PARSE-001", 2, "cwd is empty"),
    (R + 'depfile = true ' + T + " }", "PARSE-001", 2, "depfile is a string"),
    (R + 'tools = "a" ' + T + " }", "PARSE-001", 2, "tools is a list"),
    (R + 'env = "A" ' + T + " }", "PARSE-001", 2, "env is a list"),
    (R + 'env = ["A=1"] ' + T + " }", "PARSE-001", 1, "without a value"),
    (R + 'order_only = "a" ' + T + " }", "PARSE-001", 2, "order_only is a list"),
    (R + 'outside = "true" ' + T + " }", "PARSE-001", 2, "outside is true or false"),
    (R + "tools [] " + T + " }", "PARSE-001", 2, "= is due"),
    (R + T, "PARSE-001", 2, "is due"),
    ('rule ["a", "./a"] : [] { ' + T + " }", "GRAPH-002", 1, "a is made"),
    ('rule "h.o" : [] { ' + T + ' }\nnpk_binary "h" { entry = "e" compiler = "t/c" }', "GRAPH-002", 2, "h.o is made by the rule on line 1"),
    ('rule "a" : [] { ' + T + ' }\nrule "b" : [] { ' + T + ' }\nrule "b" : [] { ' + T + ' }', "GRAPH-002", 3, "b is made by the rule on line 2"),
    ('default ["a"]\ndefault ["b"]', "PARSE-001", 2, "a second default"),
    ('default "a"', "PARSE-001", 1, "default is a list"),
    ('"a"', "PARSE-001", 1, "let, rule, npk_binary or default"),
    ("let A := \"a\"\n;", "PARSE-001", 2, "means nothing"),
    ('npk_binary "h" { compiler = "t/c" }', "PARSE-001", 1, "needs an entry"),
    ('npk_binary "h" { entry = "e" }', "PARSE-001", 1, "needs a runtime"),
    ('npk_binary "h" {\n entry = "e" opt = "-O3" }', "PARSE-001", 2, "opt is"),
    ('rule "a" :\n' + "[" * 101 + "]" * 101 + ' { }', "PARSE-001", 2, "more than 100 deep"),
    ('rule "a" :\n' + "[" * 100000, "PARSE-001", 2, "more than 100 deep"),
    ('npk_binary "h" {\n entry = "e"\n elide = true }', "PARSE-002", 3, "a manifest"),
    ('npk_binary "h" { entry = "e" compiler = "t/c" tools = ["."] }', "PARSE-001", 1, "the name of a tool is empty"),
    ('npk_binary "h" { speed = "x" }', "PARSE-001", 1, "no attribute speed"),
    ('npk_binary "/h" { entry = "e" compiler = "t/c" }', "PARSE-001", 1, "below the Npkfile"),
    ('npk_binary "h" { entry = "e" entry = "f" }', "PARSE-001", 1, "a second entry"),
]

TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\n]*|[A-Za-z_][A-Za-z_0-9]*|:=|[^\s\w]', re.S)


def spread(text, k):
    """The same tokens with other white space, and comments, between them."""
    between = ["\n", " # a \" quote\n\t", "\r\n", "\t \n\n"]
    parts = [t for t in TOKEN.findall(text) if not t.startswith("#")]
    out = "# first\n"
    for i, t in enumerate(parts):
        out += t + between[(i * 7 + k) % 4]
    return out


def squeeze(text):
    """The same tokens with as little between them as can be."""
    out, last = "", ""
    for t in (t for t in TOKEN.findall(text) if not t.startswith("#")):
        if re.match(r"\w", t) and re.match(r"\w", last[-1:]) and last[:1] != '"':
            out += " "
        out += t
        last = t
    return out


def place(root):
    root.mkdir(parents=True)
    for f in TREE:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).touch()
    (root / "src/round").symlink_to("..")
    (root / "round").symlink_to(".")


def read(program, root, text):
    (root / "Npkfile").write_text(text, newline="")
    r = subprocess.run([program, "Npkfile"], cwd=root, env=ENV, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    return r.returncode, r.stdout.decode(), r.stderr.decode()


def grammar(program, root):
    """How many texts were read, and those that came out wrong."""
    place(root)
    n, bad = 0, []
    for text, rules, goals in GOOD:
        for form in [text, squeeze(text), *(spread(text, k) for k in range(4))]:
            n += 1
            code, out, err = read(program, root, form)
            try:
                got = json.loads(out)
            except ValueError:
                got = {"rules": [], "default": out}
            for r in got["rules"]:
                r.pop("line")
            if (code, got, err) != (0, {"default": goals, "rules": rules}, ""):
                bad.append((form, {"default": goals, "rules": rules}, (code, got, err)))
                break
    for text, diag, line, part in BAD:
        n += 1
        code, out, err = read(program, root, text)
        if code != 1 or not out.startswith(f"NPKMAKE-{diag} {line} ") or part not in out or err:
            bad.append((text, (diag, line, part), (code, out, err)))
    return n, bad


# --- builds ----------------------------------------------------------------------

class Build:
    """A directory with an Npkfile. Its jobs add their names to `jobs`."""

    def __init__(self, program, root, name, text):
        self.program, self.dir, self.name = program, root / name, name
        self.dir.mkdir(parents=True)
        (self.dir / "Npkfile").write_text(text)

    def make(self, *args, env=None):
        (self.dir / "jobs").write_text("")
        r = subprocess.run([self.program, "--explain", *args], cwd=self.dir, env=ENV | (env or {}), capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        why = dict(re.findall(r"^npkmake: explain: (.*?): (.*)$", r.stdout, re.M))
        return r.returncode, (self.dir / "jobs").read_text().split(), why, r

    def write(self, name, text):
        (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
        (self.dir / name).write_text(text)

    def text(self, name):
        p = self.dir / name
        return p.read_text() if p.exists() else None


def builds(program, root):
    """Rules that use the whole grammar are built. Returns the number of checks."""
    n = 0

    def same(got, due, what):
        nonlocal n
        n += 1
        if got != due:
            raise SystemExit(f"AT-07: {what}: {got!r}, and {due!r} was due")

    # shell: one text for /bin/sh -e -c, `$` and all; -e ends it
    b = Build(program, root, "shell", 'rule "o" : ["i"] {\n shell "echo one >> jobs; X=5; echo \\"$X ${H}\\" > o"\n}\n'.replace("${H}", "\\${HOME}"))
    b.write("i", "1")
    code, jobs, why, r = b.make()
    same((code, jobs, why), (0, ["one"], {"o": "NoRecord (tools: partly known)"}), "a shell step")
    same(b.text("o"), "5 /nonexistent\n", "what a shell step wrote")
    same(b.make()[:3], (0, [], {"o": "UpToDate (tools: partly known)"}), "a shell step again")
    b.write("Npkfile", 'rule "o" : ["i"] {\n shell "echo two >> jobs; false; echo > o"\n}\n')
    code, jobs, why, r = b.make()
    same((code, jobs, why), (1, ["two"], {"o": "RecipeChanged (tools: partly known)"}), "a shell step that fails in the middle")

    # the first word of a shell's text counts as a tool
    b = Build(program, root, "first", 'rule "o" : [] { shell "./tool > o; echo x >> jobs" }\n')
    b.write("tool", "#!/bin/sh\necho 1\n")
    (b.dir / "tool").chmod(0o755)
    same(b.make()[:2], (0, ["x"]), "a tool of the shell")
    same(b.make()[1], [], "the tool as it was")
    b.write("tool", "#!/bin/sh\necho 2\n")
    code, jobs, why, r = b.make()
    same((jobs, why, b.text("o")), (["x"], {"o": "ToolChanged (tools: partly known)"}, "2\n"), "the tool changed")

    # a phony rule runs each time, and so does what needs it; there's no file and no record of it
    b = Build(program, root, "phony", 'rule "all" : ["o"] @phony { shell "echo all >> jobs" }\n'
              'rule "o" : ["i", "flag"] { shell "echo o >> jobs; cp i o" }\nrule "flag" : [] @phony { }\n')
    b.write("i", "1")
    for turn in ("NoRecord", "again"):
        code, jobs, why, r = b.make()
        same((code, jobs), (0, ["o", "all"]), f"phony rules, {turn}")
        same(why["all"], "PhonyTarget (tools: partly known)", "a phony target's reason")
        same(why["o"], "PhonyPrerequisite (tools: partly known)", "the reason of what needs one")
    same(b"all" in (b.dir / ".npkmake/state").read_bytes(), False, "a phony target in the state file")
    b.write("flag", "a file of that name")
    same(b.make()[1], ["o", "all"], "a file with a phony target's name")

    # order_only comes first and doesn't count
    b = Build(program, root, "order", 'rule "o" : ["i"] { order_only = ["d/x", "given"] shell "echo o >> jobs; cp d/x o" }\n'
              'rule "d/x" : ["y"] { shell "echo x >> jobs; cp y d/x" }\n')
    for f in ("i", "y", "given"):
        b.write(f, "1")
    same(b.make()[:2], (0, ["x", "o"]), "order_only comes first")
    b.write("y", "2")
    b.write("given", "2")
    code, jobs, why, r = b.make()
    same((jobs, why["o"]), (["x"], "UpToDate (tools: partly known)"), "order_only changed")
    (b.dir / "given").unlink()
    code, jobs, why, r = b.make()
    same((code, "no rule makes given" in r.stderr), (1, True), "order_only that's gone")

    # cwd: the steps run there, a program's path starts there, and the names of files don't
    b = Build(program, root, "cwd", 'rule "s/o" : ["i"] { cwd = "s" run ["./tool", "o"] run ["pwd"] shell "pwd > p" }\n')
    b.write("i", "1")
    b.write("s/tool", "#!/bin/sh\necho t >> ../jobs; echo made > $1\n")
    (b.dir / "s/tool").chmod(0o755)
    code, jobs, why, r = b.make()
    same((code, jobs, b.text("s/o"), b.text("s/p")), (0, ["t"], "made\n", f"{b.dir}/s\n"), "cwd")
    same(b.make()[1], [], "cwd again")
    b.write("s/tool", "#!/bin/sh\necho t2 >> ../jobs; echo made > $1\n")
    code, jobs, why, r = b.make()
    same((jobs, why["s/o"][:11]), (["t2"], "ToolChanged"), "a tool below cwd changed")
    (b.dir / "s2").mkdir()
    (b.dir / "s/tool").rename(b.dir / "s2/tool")
    b.write("Npkfile", b.text("Npkfile").replace('cwd = "s"', 'cwd = "s2"').replace('"o"]', '"../s/o"]'))
    same(b.make()[2]["s/o"][:13], "RecipeChanged", "another cwd")

    b = Build(program, root, "cwd2", 'rule "o" : [] { cwd = "s" shell "echo x > ../o" }\n')
    for d in ("s", "s2"):
        (b.dir / d).mkdir()
    same(b.make()[2]["o"][:8], "NoRecord", "a shell in cwd")
    b.write("Npkfile", b.text("Npkfile").replace('"s"', '"s2"'))
    same(b.make()[2]["o"][:13], "RecipeChanged", "the same words in another directory")

    b = Build(program, root, "kind", 'rule "o" : [] { run ["touch o"] shell "touch o" }\n')
    b.write("bin/touch o", "#!/bin/sh\ntouch o\n")
    (b.dir / "bin/touch o").chmod(0o755)
    path = {"PATH": f"{b.dir}/bin:/usr/bin:/bin"}
    same(b.make(env=path)[0], 0, "a program with a space in its name")
    b.write("Npkfile", 'rule "o" : [] { shell "touch o" shell "touch o" }\n')
    same(b.make(env=path)[2]["o"][:13], "RecipeChanged", "run that becomes shell")

    # env: a name passed on, and a value read into the file
    b = Build(program, root, "env", 'let W := env("W") rule "o" : [] { env = ["K", "HOME", "K"] shell "echo r >> jobs; echo ${W} $K $L > o" }\n')
    e = {"W": "w1", "K": "k1", "L": "l1"}
    same((b.make(env=e)[1], b.text("o")), (["r"], "w1 k1\n"), "env")
    same(b.make(env=e | {"L": "l2"})[1], [], "a variable that isn't passed on")
    code, jobs, why, r = b.make(env=e | {"K": "k2"})
    same((jobs, why["o"][:18], b.text("o")), (["r"], "EnvironmentChanged", "w1 k2\n"), "one that is")
    code, jobs, why, r = b.make(env=e | {"K": "k2", "W": "w2"})
    same((jobs, why["o"][:13], b.text("o")), (["r"], "RecipeChanged", "w2 k2\n"), "one that the file read")

    # a glob: a new file is a new input
    b = Build(program, root, "glob", 'rule "o" : glob("s/*.c") { shell "echo r >> jobs; cat s/*.c > o" }\n')
    b.write("s/a.c", "a")
    same((b.make()[1], b.make()[1]), (["r"], []), "a glob")
    b.write("s/b.c", "b")
    code, jobs, why, r = b.make()
    same((jobs, why["o"][:12], b.text("o")), (["r"], "InputChanged", "ab"), "a glob with a new file")

    # what a failed recipe wrote goes, unless the rule is @precious; an output outside
    for mark, left in (("", None), ("@precious", "half\n")):
        b = Build(program, root, "failed" + mark, f'rule "o" : [] {mark} {{ shell "echo half > o; exit 3" }}\n')
        code, jobs, why, r = b.make()
        same((code, b.text("o"), "exit code 3" in r.stderr), (1, left, True), f"a failed recipe {mark}")
    b = Build(program, root, "outside", 'rule "../beside" : [] { outside = true shell "echo x > ../beside" }\n')
    same((b.make()[0], (root / "beside").read_text()), (0, "x\n"), "an output outside")

    # npk_binary with small stand-ins for the compiler and LLVM
    b = Build(program, root, "binary", 'npk_binary "b/h" { entry = "src/m.npk" compiler = "t/npkc" optimizer = "t/opt" llc = "t/llc" linker = "t/ld" opt = "-O2" tools = ["lib"] }\n')
    for name, body in (("npkc", 'cat src/*.npk lib/*.npk > "$3"'), ("opt", 'cat "$3" > "$5"'), ("llc", 'cat "$4" > "$6"'), ("ld", 'cat "$4" "$5" > "$3"')):
        b.write(f"t/{name}", f"#!/bin/sh\necho {name} >> jobs\n{body}\n")
        (b.dir / "t" / name).chmod(0o755)
    b.write("t/npkrt.o", "rt;")
    b.write("src/m.npk", "m;")
    b.write("src/n.npk", "n;")
    b.write("lib/l.npk", "l;")
    code, jobs, why, r = b.make()
    same((code, jobs, b.text("b/h")), (0, ["npkc", "opt", "llc", "ld"], "m;n;l;rt;"), "npk_binary")
    same(b.make()[1], [], "npk_binary again")
    b.write("t/npkrt.o", "rt2;")
    same(b.make()[1], ["ld"], "npk_binary with another runtime")
    b.write("src/n.npk", "n2;")
    same((b.make()[1], b.text("b/h")), (["npkc", "opt", "llc", "ld"], "m;n2;l;rt2;"), "npk_binary with another source")
    return n


def run_all(reader, program, root):
    n, bad = grammar(reader, root / "read")
    return n, bad, builds(os.path.abspath(program), root / "build") if not bad else 0


def real(program, repo, llvm, root):
    """The seed, built by npk_binary with the pinned compiler and the real LLVM. Returns its exit code and output."""
    b = Build(os.path.abspath(program), root, "real", f"""let L := "{llvm}/"
npk_binary "build/seed" {{
    entry     = "tests/seed/npkmake_seed.npk"
    compiler  = ".nitpick/build/npkc"
    optimizer = L + "opt"
    llc       = L + "llc"
    linker    = L + "ld.lld"
    opt       = "-O2"
    tools     = [".nitpick/lib", "src"]
}}
""")
    shutil.copytree(repo / "src", b.dir / "src")
    shutil.copytree(repo / "tests/seed", b.dir / "tests/seed")
    (b.dir / ".nitpick").symlink_to(repo / ".nitpick")
    first, again = b.make(), b.make()
    if first[0] or set(again[2].values()) != {"UpToDate"} or len(again[2]) != 3:
        raise SystemExit(f"AT-07: npk_binary with the real compiler: {first[3].stdout}{first[3].stderr}{again[2]}")
    r = subprocess.run([b.dir / "build/seed"], capture_output=True, timeout=60)
    return r.returncode, r.stdout

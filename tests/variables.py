"""AT-05 and AT-06: variables and functions, each case by GNU Make 4.4.1 and by us.

A case is a piece of a Makefile that prints with `$(info)`. GNU Make reads it
with a second file that has a rule in it; we read it with tests/drive/eval.npk.
Compared are the exit code, the whole output, and what's said about the file.
Where a case has to fail it says so here, before either program runs.
"""
import itertools
import os
import random
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/usr/lib", "LC_ALL": "C", "EV": "of env", "EW": "$(X)w", "SHELL": "/bin/false"}
OPS = ["=", ":=", "::=", ":::=", "?=", "+=", "!="]


class Need(Exception):
    pass


def files(root):
    """What the functions that look at files find."""
    d = root / "files"
    for p in ("a.c", "b.c", "ab", ".hidden.c", "sub/x.c", "sub/y.h", "sub-2/x.c", "sub.d/z.c", "deep/one/f.c", "deep/two/f.c",
              "deep/two/g.c", "we[i]rd", "q?", "star*", "back\\slash", "UPPER.C", "_u", "1.c", "2.c", "10.c", "-dash"):
        f = d / p
        f.parent.mkdir(parents=True, exist_ok=True)
        f.touch()
    (d / "empty").mkdir()
    (d / "to-sub").symlink_to("sub")
    (d / "to-a").symlink_to("sub/../a.c")
    (d / "dangling").symlink_to("not-there")
    (d / "round").symlink_to("round")
    (d / "abs").symlink_to("/usr/bin")
    return d


# --- AT-05 -----------------------------------------------------------------------

# (text, exit code, arguments, options for both)
def assignments():
    show = lambda *vs: "".join(f"$(info {v}=[$({v})][$(value {v})][$(flavor {v})][$(origin {v})])\n" for v in vs)  # noqa: E731
    # Each operator on a variable that each origin and each flavor left there.
    before = {
        "nothing": "", "recursive": "V = old$(Y)\n", "simple": "V := old$(Y)\n", "empty": "V =\n", "empty simple": "V :=\n",
        "immediate": "V :::= old$(Y)$$Y\n", "override": "override V = old$(Y)\n", "override simple": "override V := old$(Y)\n",
        "undefined again": "V = old\nundefine V\n", "shell": "V != echo old\n",
    }
    for (_, text), op, word in itertools.product(before.items(), OPS, ("", "override ", "export ")):
        value = "echo $(X)$$HOME" if op == "!=" else "new$(X)$$(X)"
        yield f"X = 1\nY = 2\n{text}X = 3\n{word}V {op} {value}\nX = 4\nY = 5\n{show('V')}", 0, (), ()
    for op, word, opt in itertools.product(OPS, ("", "override "), ((), ("-e",))):
        value = "echo n" if op == "!=" else "n$(X)"
        yield f"X = 1\n{word}EV {op} {value}\nX = 2\n{show('EV', 'EW')}", 0, (), opt          # from the environment
        for given in ("V=c$(X)", "V:=c$(X)", "V+=c", "V?=c", "V::=c", "V:::=c$$x", "V!=echo c", "V="):
            yield f"X = 1\n{word}V {op} {value}\nX = 2\n{show('V')}", 0, (given,), opt       # from the command line
        yield f"X = 1\n{word}CC {op} {value}\nX = 2\n{show('CC')}", 0, (), opt               # one of make's own
        yield f"X = 1\ndefine V {op}\n{value}\nendef\nX = 2\n{show('V')}", 0, (), opt
    yield show("CC", "CXX", "AR", "ARFLAGS", "RM", "COMPILE.c", "LINK.o", "LINK.cc", "OUTPUT_OPTION", "MAKE_VERSION", "SHELL", ".SHELLFLAGS",
               "MAKELEVEL", "CURDIR", "CFLAGS", "nope", "SUFFIXES", "MAKEFILE_LIST"), 0, (), ()
    yield show("CC", "RM", "SUFFIXES", "SHELL", "MAKELEVEL"), 0, (), ("-R",)
    # MAKE is the running program, and anybody may say otherwise.
    yield "$(info [$(origin MAKE)][$(flavor MAKE)][$(value MAKE)])\nMAKE = foo\n" + show("MAKE"), 0, (), ()
    yield show("MAKE"), 0, ("MAKE=foo",), ()
    yield "MAKELEVEL = 7\nCURDIR = x\nSHELL = /bin/bash\n$(info $(MAKELEVEL) $(CURDIR) $(SHELL) $(shell echo $$0))\n", 0, (), ()
    # -- and names
    for text in (
        "A = $(A)\n$(info $(A))\n", "A = $(B)\n\nB = x$(A)\n\n$(info $(A))\n", "A = $(A)\n$(info before)\nX := $(A)\n",
        "= a\n", "$(nope) = a\n", ":= a\n", "define\nendef\n", "undefine\n", "undefine $(nope)\n",
        "a b\n", "a$(info x)\n", "define A\nx\n", "endef\n", "$(info $(A)\n", "$(info ${A)\n", "$(info ${A)})\n$(info $(subst a,b,c\n",
        "X = $(subst a,b\n$(info $(X))\n", "X = $(A\n$(info $(X))\n", "X := ${subst a,b,c\n", "A = $(error in A)\n\n$(info $(A))\n",
        "define D\n$(error in D)\nendef\n$(D)\n", "$(eval $(error in eval))\n", "$(eval a b)\n", "\n\n$(eval X = $$(error late))\n\n$(X)\n",
    ):
        yield text, 2, (), ()
    texts = [
        "a b = c\n$(info [$(a b)])\n", " A := 1 \n$(info [$(A)])\n", "A := x# c\nB = \\#x \\\\# c\nC = a#\n$(info [$(A)][$(B)][$(C)])\n",
        "A = $(subst #,x,a#b) # c\n$(info [$(A)][$(value A)])\nB := ${subst #,y,a#b}#c\n$(info [$(B)])\n",
        "v := a\\\\\\\n  b\\\n   c\n$(info [$(v)])\n", "v := a \\\n\t \\\n  b\n$(info [$(v)])\n", "v := a\\\\\nw=1\n$(info [$(v)][$(w)])\n",
        "v = a \\\n\n$(info [$(v)])\n", "v = a # c \\\nw = 1\n$(info [$(v)][$(w)])\n", "$(info a\\\n  b)\n", "$(info a \\\\ b \\c)\n",
        "X := 1\ndefine D\nx \\\n y\n\ttab # c\n$(X)\nendef\n$(info [$(D)][$(value D)])\n",
        "define A\ndefine B\nx\nendef\nendef\n$(info [$(value A)])\n", "define A x\nhm\nendef\n$(info [$(A)][$(A x)])\n",
        "define A = x\ny\nendef x\n$(info $(A))\n", "define A\n\nb\n\nendef # c\n$(info [$(A)])\n", "define A\nendef\n$(info [$(A)][$(origin A)])\n",
        "define A\n\tendef\n endef\n$(info [$(A)])\n", "override define A :=\nx$(X)\nendef\nA = 2\n$(info [$(A)][$(origin A)])\n",
        "export define A\nx\nendef\n$(info [$(A)])\n", "define A B\nx\nendef\n$(info [$(A B)])\n", "N = V\ndefine $(N)2 +=\nx\nendef\n$(info [$(V2)])\n",
        "A.b-c/d = 1\nA%=2\n@x=3\n$(info [$(A.b-c/d)][$(A%)][$(@x)])\n", "A+B = 1\nA+=2\nx!y=3\nz? = 4\n$(info [$(A+B)][$(A)][$(x!y)][$(z?)])\n",
        "N := V\n$(N)_x = 1\n$(N)$(N) += 2\n${N}{ := 3\n$(info [$(V_x)][$(VV)][$(V{)])\n",
        "export = 1\noverride = 2\ndefine = 3\nundefine := 4\nunexport = 5\nprivate = 6\n$(info $(export)$(override)$(define)$(undefine)$(unexport)$(private))\n",
        "private A = 1\nexport override B = 2\noverride export C = 3\n$(info $(A) $(B) $(C) $(origin B) $(origin C))\n",
        "unexport A = 1\nunexport override B = 2\noverride unexport C = 3\nunexport define D\nx\nendef\n$(info $(A) $(B) $(C) $(D) $(origin B) $(origin C))\n",
        "A != printf 'a\\r\\nb\\r\\n\\r\\n'\n$(info [$(A)][$(shell printf 'x\\r\\ny\\r\\n\\r\\n')])\n",
        "A = 1\nundefine A\n$(info [$(A)][$(origin A)][$(flavor A)])\noverride A = 2\nundefine A\n$(info [$(A)])\noverride undefine A\n$(info [$(origin A)])\n",
        "A = a$\nB := b$\n$(info [$(A)][$(value A)][$(B)])\n", "$(info [$ ][$][$\tx][$$][$$$$x][$(])])\n", "P = (p)\n$(info [$(P)][$(a(b))][$(a$(P)b)])\n",
        "a = 1\nb = a\nc = b\n$(info $($(b)) $($($(c))) $(${c}) ${$(b)} $a$b$(c))\n", "x_1_y = z\nn = 1\n$(info $(x_$(n)_y) $(x_$n_y))\n",
        "o = a.c b.c c.h\n$(info [$(o:.c=.o)][$(o:%.c=x%)][${o:c=}][$(o:.c=)][$(o:%=<%>)][$(o:a.c=$(o))][$(o:x)][$(nope:.c=.o)])\n",
        "o =  a.c   b.c \n$(info [$(o:.c=.o)][$(o:.x=.y)][$(o:a%c=%)][$(o:=x)][$(o:c = d)])\n",
        "f = $(1)-$(2)-$(0)\nEV += x\nEV += $(f)\n$(info [$(EV)])\n", "$(info $(filter EV CC A,$(sort $(.VARIABLES))))\nA=1\n",
        "A = 1\n$(info $(filter A B,$(.VARIABLES)))\nundefine A\nB:=\n$(info $(filter A B,$(.VARIABLES)))\n",
        "A := $(info read)\nB = $(info late)\nC ?= $(info cond)\n$(info [$(B)$(C)])\n", "\t\n   \n # c\n\t# c\n$(info x)\n",
        "A = x\nA += \nA += y\nB := x\nB += \n$(info [$(A)][$(B)])\n", "A =   x  y  \nB :=   $(A)  \n$(info [$(A)][$(B)])\n",
        "e :=\ns := $(e) $(e)\nt := $(e)\t$(e)\nA = $(s)x\n$(info [$(s)][$(t)][$(A)])\n",
        "SHELL = /bin/echo\n.SHELLFLAGS = a b\n$(info $(shell c d))\nSHELL = /bin/sh\n.SHELLFLAGS = -c\n", "A = 1\nB := $(A)$(eval A = 2)$(A)\n$(info $(B) $(A))\n",
        ".SHELLFLAGS = -e -c\nX != false; echo x\n$(info [$(X)][$(.SHELLSTATUS)])\n", "A != printf 'a\\nb\\n\\n'; exit 3\n$(info [$(A)][$(.SHELLSTATUS)])\n",
    ]
    for t in texts:
        yield t, 2 if t.startswith("a b =") else 0, (), ()


def exports():
    """What a recipe gets. (text, arguments, options)"""
    for t in ("", "A = 1\n", "export A B\nA=1\nB:=2\nunexport EV\nexport C:=3\nD=4\nPATH:=$(PATH):x\n", "export\nA = 1\nB = $(A)\na.b = 2\n",
              "export\nunexport\nA=1\n", "export\nunexport A\nA=1\nB=2\n", "export a.b = 2\n", "EV = new\n", "EV := $(EV)$(EV)\nundefine EW\n",
              "export SHELL\n", "export CC\n", "SHELL = /bin/bash\n", "X = 1\nexport V = $(X)\nX = 2\n", "export A = $(shell echo hi)\n",
              "export EV = $(shell echo $$EV)x\n", "export A = 1\nunexport A\n", "N = A B\nA=1\nB=2\nexport $(N)\n", "MAKELEVEL = 5\n",
              "export A\nA ?= x\n$(info $(origin A)$(flavor A))\n", "unexport A\nA ?= x\n$(info $(origin A)$(flavor A))\n",
              "export define A\none\ntwo\nendef\n", "override export A = 1\n", "export A\n", "unexport A\nexport\nA = 1\n",
              "export\nunexport A = 1\n", "unexport EV = 2\n", "override unexport EV = 3\n"):
        for args, opt in (((), ()), (("A=cmd", "c.d=2"), ()), ((), ("-e",))):
            yield t, args, opt


# --- AT-06 -----------------------------------------------------------------------

LISTS = ["", "a", " a  b\tc ", "a.c b.c c.h", "a/b.c /x/y.d ./z ../w. .q a.b/c d/ // /", "%a a% b%c %%", "b a b  a c", "x\\ y \\%z z"]

FUNCTIONS = {
    "subst": ["ee,EE,feet on the street", ",x,abc", "a,,banana", "a b,c,a b a  b", "aa,b,aaaaa", "x,$,axb", ",,a", "a,b", " a ,b, a c", "a,b,c,d,a", "(a),b,x(a)", ",,"],
    "patsubst": ["%.c,%.o,{l}", "a%b,x%y%,a1b a%b ab", "\\%a,z%,%a a", "%,<%>,{l}", "a,b,a ab a", "%c,%,abc c cc", "a%,b,abc a", "%.c,,x.c y",
                 "a\\\\%b,%,a\\xb a\\\\xb", "%.c,\\%%,x.c", "%x%,%y%,ax% axb", ",x,a b", "% ,b,a", "%,%", "a b,c,a b", "%.c,%.o %.d,{l}", "%\\%,%,a% a", "a,x, a  b  a ", "b,x,ab b bc", "a,, a  b  a "],
    "strip": ["{l}", "a,b , c", "  ", "$(E)"],
    "findstring": ["a,a b c", "d,a b c", ",abc", "a b,x a b", "a,", ",", "a", "a, b,a", "$$,a$$b"],
    "filter": ["%.c %.h,{l}", "a%,{l}", "%,{l}", ",{l}", "a b,{l}", "\\%a,{l}", "a", "%b%,a%b% ab%", "a a,a b a", "ab%bc,abc abbc abxbc ab bc"],
    "filter-out": ["%.c %.h,{l}", "a%,{l}", "%,{l}", ",{l}", "a b,{l}", "\\%a,{l}", "a", "%b%,a%b% ab%", "ab%bc,abc abbc abxbc ab bc"],
    "sort": ["{l}", "c a b a", "B a A b _ 1 10 2", "a,b a", "a-b a_b a.b ab a/b"],
    "word": ["1,{l}", "2,a b c", "9,a b", "0,a", "-1,a", "a,b", ",b", " 2 ,a b", "02,a b", "99999999999999999999,a", "+1,a b", "1x,a", "1 2,a b", "1"],
    "wordlist": ["1,2,a  b   c", "2,3, a b\tc d ", "2,9,a b c", "3,2,a b c", "1,0,a b", "0,1,a", "1,x,a", "1,-1,a", "x,1,a", ",1,a", "1,,a", "2,2", "1,1,", "5,6,a"],
    "words": ["{l}", "a,b c", ""],
    "firstword": ["{l}", "a,b c"],
    "lastword": ["{l}", "a,b c "],
    "dir": ["{l}", "a,b/c"],
    "notdir": ["{l}", "a,b/c"],
    "suffix": ["{l}", "a..b x.tar.gz a.b/c.d."],
    "basename": ["{l}", "a..b x.tar.gz a.b/c.d. .x/.y"],
    "addsuffix": [".c,{l}", ",{l}", " .c ,a b", "a b,c d", "x"],
    "addprefix": ["src/,{l}", ",{l}", " x,a b", "a b,c d", "x"],
    "join": ["a b,.c .o", "a b c,1", "a,1 2 3", ",1 2", "a b,", ",", "a  b , 1  2", "a"],
    "wildcard": ["*", "*.c a*", "*.c", "nope*", "nope", "a.c nope b.c", "sub/*", "*/x.c", "sub*/*.c", "*/*/f.c", "?.c", "[ab].c", "[!a].c", "[^a].c", "[a-b]*",
                 "[[:digit:]].c", "[[:digit:]]*.c", ".*.c", ".h*", "sub/", "sub", "sub/.", "*/", "s*/", "./*.c", "sub//x.c", "sub//*.c", "s*//x.c", "/usr/bi[n]", "dangling",
                 "dangl*", "to-sub/*", "to-*/x.c", "we[i]rd", "we\\[i\\]rd", "we\\[*", "q\\?", "q?", "star\\*", "star[*]", "back\\\\slash", "[A-Z]*", "[]a].c", "[a", "a.[ch]",
                 "round", "round*", "deep/*", "deep/*/*.c", "deep/two/../*/g.c", "a.c/x", "a.c/*", "*.c *.c", "", "~", "~/no", "empty/*", "-*", "*[!c]", "sub-*/x.c sub/x.c", "a.c b.c, x"],
    "realpath": [".", "..", "a.c", "nope", "to-sub", "to-sub/x.c", "to-a", "dangling", "round", "abs", "abs/env", "sub/..", "to-sub/..", "a.c/", "a.c/.", "a.c/..", "sub/", "./sub//x.c",
                 "/", "//", "/usr/../usr/bin", "a.c sub nope b.c", "", "/../..", "sub/nope", "nope/.."],
    "abspath": [".", "..", "a", "nope/../x", "/", "//", "/a/../../b", "a//b/./c/", "../../../../../../../../..", "a b", "", "/a/b/../..", "...", ".x/..y"],
    "if": [",a,b", "x,a,b", " ,a,b", "$(E),a,b", "$(E) ,a", "x,a", "a", "x, a , b ", "$(S),a,b", "x,a,b,c", ",a,b,c", "$(info c)x,$(info t),$(info e)", ",$(info t)", "$(E)x,$(X)"],
    "or": ["", "a", ",b", " , ,c", "$(E),$(S),d", "a,$(info no)", "$(info yes),b", ",,", " a b , c"],
    "and": ["a", "a,b", "a,,b", ",$(info no)", "a, b ", "$(info yes)x,c", "$(S),b", "a,b,"],
    "foreach": ["x,a b c,<$(x)>", "x,,<$(x)>", "x, a  b ,$x$x", " x ,a,$(x)", "$(E)x,a,$(x)", "x,a b,$(foreach y,1 2,$x$y)", "x,a b,$(foreach x,1 2,$x)$x", "x,a b,$(origin x)$(flavor x)",
                "x,a b,", "X,a b,$(R)", "x,a", "x,1 2,$(eval G$x = $x)$(G1)", "x,1 2,$(eval x = 9)$x", "x,$$ $$$$,$x", "x,a b,a,$x", "x,a b,$(if $(filter a,$x),$x)", "x y,a,$(x y)"],
    "call": ["f,a,b,c", "f", "f,", "nope,a", "X", "X,1", "g,1,2,3", "r,a b c", "subst,a,b,cac", "if,x,y,z", "words,a b", " f ,a, b ", "f,$(X),$$x", "$(E)", ",a", "f,a,b", "S3,a", "or,,b", "rev,a b c",
             "subst,a", "info,x", "origin,f", "f,(a,b),{c", "map,f,1 2 3", "$(E) f x,1", " g y ,1"],
    "value": ["X", "R", "nope", "", "f", "$(X)", " X", "EV", "D"],
    "eval": ["Z = $(X)", "Z := $$(X)", "$(D2)", "", "Z = 1$(NL)Y2 = 2", "# x", "Z = a # b", "define Z$(NL)a$(NL)endef", "$$(info $$(X))", "Z ?= 1", "override Z = 3", "$(info x)"],
    "origin": ["X", "nope", "EV", "CC", "MAKE", "", "f", "1", "SHELL", "MAKELEVEL", "CURDIR", "MAKEFILE_LIST", "MAKE_VERSION", ".VARIABLES", "OV", " X"],
    "flavor": ["X", "R", "nope", "EV", "CC", "MAKE", "", "MAKE_VERSION", "CURDIR", "MAKELEVEL", ".VARIABLES", ".SHELLSTATUS"],
    "shell": ["echo a", "printf 'a\\nb\\n\\n\\n'", "printf '\\n\\na'", "echo $$0 $(X)", "echo '(a' ')b'", "exit 3", "echo a,b", "", "echo   a   b", "printf 'a  b\\t'", "false; echo x", "kill -9 $$$$",
              "echo $$EV $$MAKELEVEL", "pwd", "nope-nope 2>/dev/null", "echo \"a b\"", "ls sub", "cat; echo end", "echo '#' # c", "printf 'a\\\\\\nb'", "echo hi >&2"],
    "error": ["x", "", "a, b", "$(X)"],
    "warning": ["x", "", "a, b", "$(X)$(R)"],
    "info": ["x", "", "a, b", "  a  b ", "$(NL)", "$(X)$(R)"],
    "let": ["a b,1 2 3,$b-$a", "a b c,1,[$a][$b][$c]", "a,,[$a]", "a, 1  2 ,[$a]", ",1,x", "a a,1 2,$a", "a,1,$(origin a)$(flavor a)", "a b,1  2   3 ,[$a][$b]", "a b,1", "X,5,$(R)",
            "a b,1 2,$(let a,$b,$a$b)$a", "a,1,2,3", "a,$$,$a", "$(E),1,x", "a b,x y z,$(call f,$b,$a)"],
    "intcmp": ["1,2,a,b,c", "2,2,a,b,c", "3,2,a,b,c", "2,2", "1,2", "3,2", "1,2,a", "2,2,a", "3,2,a", "1,2,a,b", "2,2,a,b", "3,2,a,b", "-1,1,a,b,c", "-2,-1,a,b,c", "02,2", " 1 , 2 ,a,b,c", "+1,1,a,b",
               "a,1", "1,b", ",1", "1,", "1", "99999999999999999999999,1,a,b,c", "99999999999999999999999,99999999999999999999998,a,b,c", "-0,0,a,b,c", "1,2,$(info l),$(info e),$(info g)", "0x1,1", "1 2,1",
               "1,2, a ,b", "007,7", "-5,-5", "1,2,a,b,c,d", "3,2,a,b,c,d", "-99999999999999999999999,1,a,b,c", "1.5,1", "--1,1", "$(X),1,a,b", "-10,-9,a,b,c", "-9,-10,a,b,c", "-10,9,a,b,c"],
}
SETUP = """E :=
S := $(E) $(E)
X := 1
R = r$(X)
define NL


endef
define D2
Z = 1
Z += 2
endef
f = [$(0)|$(1)|$(2)|$(3)]
g = $(call f,$(1)x)/$(2)$(3)
r = $(if $(1),$(1)$(call r,$(wordlist 2,99,$(1))))
rev = $(if $(1),$(call rev,$(wordlist 2,99,$(1))) $(firstword $(1)))
map = $(foreach i,$(2),$(call $(1),$(i)))
S3 := $(1)$$(1)
override OV = 1
D = $(info in D)$(X)
"""


def function_cases():
    for name, args in FUNCTIONS.items():
        for a in args:
            for text in ([a.replace("{l}", x) for x in LISTS] if "{l}" in a else [a]):
                yield name, f"{SETUP}$(info [$({name} {text})])\n$(info $(Z)$(.SHELLSTATUS))\n"
        # with braces, with a computed name, and by itself in a line
        a = args[0].replace("{l}", LISTS[3])
        yield name, f"{SETUP}$(info [${{{name}  {a}}}][$({name}\t{a})][$({name})][${name} ])\n"
        yield name, f"{SETUP}V = $({name} {a})\nV2 := ${{{name} {a}}}\n$(info [$(V)][$(V2)])\n"
        yield name, f"{SETUP}\n$({name}\n"


def mixed(rng, n):
    """Functions in each other, from a fixed seed."""
    words = ["a.c", "b.c", "sub/x.c", "a", "%", "x%y", "1", "2", "10", "$(X)", "$(R)", "$(E)", "$(S)", "$$", "{q}", "a/b.c.d", "\\%", "%.c", "$(EV)", "../z", "$(o:.c=.o)"]
    count = {"subst": 3, "patsubst": 3, "strip": 1, "findstring": 2, "filter": 2, "filter-out": 2, "sort": 1, "words": 1, "firstword": 1, "lastword": 1, "dir": 1, "notdir": 1,
             "suffix": 1, "basename": 1, "addsuffix": 2, "addprefix": 2, "join": 2, "if": 3, "or": 3, "and": 2, "call": 3, "value": 1, "wildcard": 1, "word": 2, "wordlist": 3, "foreach": 3, "let": 3}

    def text(depth):
        out = []
        for _ in range(rng.randrange(0, 4)):
            out.append(call(depth - 1) if depth and rng.random() < 0.45 else rng.choice(words))
        return rng.choice([" ", " ", "", "  "]).join(out)

    def call(depth):
        f = rng.choice(sorted(count))
        args = [text(depth) for _ in range(count[f])]
        if f in ("word", "wordlist"):
            args[0] = str(rng.randrange(1, 4))
        if f == "wordlist":
            args[1] = str(rng.randrange(0, 5))
        if f == "call":
            args[0] = rng.choice(["f", "g", "r", "map", "nope", "X"])
        if f in ("foreach", "let"):
            args[0] = rng.choice(["i", "i j", "X"])
            args[2] += rng.choice(["$(i)", "$(j)$(i)", "$(X)"])
        if f == "value":
            args[0] = rng.choice(["X", "R", "f", "D2", "nope"])
        a, b = rng.choice(["()", "{}"])
        return f"${a}{f} {','.join(args)}{b}"
    for _ in range(n):
        yield f"{SETUP}o = a.c b.c x\n$(info [{call(3)}])\n$(info [{text(3)}])\n"


# What npkmake does by its own rule: (text, exit code, what's due in the output)
DEEP = "".join(f"A{i} = x$(A{i + 1})\n" for i in range(300))
OURS = [
    ("A = $(call A)\n$(info $(A))\n", 2, "more than 256 deep"),          # GNU Make 4.4.1 ends with a signal here
    (DEEP + "$(info $(A60))\n", 0, "x" * 240), (DEEP + "$(info $(A0))\n", 2, "more than 256 deep"),
    ("$(info " + "$(strip " * 200 + "x" + ")" * 201 + "\n", 0, "x\n"), ("$(info " + "$(strip " * 300 + "x" + ")" * 301 + "\n", 2, "more than 256 deep"),
    ("$(info [" + "$(" * 200 + "x" + ")" * 200 + "])\n", 0, "[]\n"), ("$(info " + "$(" * 300 + "x" + ")" * 301 + "\n", 2, "more than 256 deep"),
    ("$(info " + "$(if x,$(foreach i,1,$(or $(call f,x)," * 100 + "x" + ")))" * 100 + ")\n", 2, "more than 256 deep"),
    ("$(guile 1)\n", 2, "doesn't have the function 'guile'"),
    # two names with one 64-bit hash are two names
    ("8yn0iYCKYHlIj4-BwPqk = 1\nGReLUrM4wMqfg9yzV3KQ = 2\n$(info $(8yn0iYCKYHlIj4-BwPqk)$(GReLUrM4wMqfg9yzV3KQ)$(origin gMPflVXtwGDXbIhP73TX))\n"
     "gMPflVXtwGDXbIhP73TX = 3\n$(info $(gMPflVXtwGDXbIhP73TX)[$(LtHf1prlU1bCeYZEdqWf)])\n", 0, "12undefined\n3[]\n"),
    ("".join(f"v{i} = {i}\n" for i in range(5000)) + "$(info $(v0) $(v63) $(v64) $(v2047) $(v4999) $(words $(filter v%,$(.VARIABLES))))\n", 0, "0 63 64 2047 4999 5000\n"),
    ("A = 1\\\n\\\n\\\n2\nB = $(word\\\n x,y)\n\n$(B)\n", 2, "case.mk:5: *** invalid first argument"),
]


# --- running them ------------------------------------------------------------------

class Both:
    def __init__(self, program, gnu, root):
        self.program, self.gnu = program, gnu
        root.mkdir(parents=True)
        self.where = files(root)
        self.root = root
        (root / "rule.mk").write_text("all:;@:\n")
        (root / "env.mk").write_text("all:;@/usr/bin/env\n")
        self.n = 0

    def run(self, command):
        # GNU Make runs `V!=...` of a command line with the environment's SHELL
        env = ENV | {"SHELL": "/bin/sh"} if any(isinstance(a, str) and a.startswith("V!=") for a in command) else ENV
        r = subprocess.run(command, cwd=self.where, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        # what's said about the file, without the file's name
        return r.returncode, r.stdout, [ln.partition(b"case.mk:")[2] or ln for ln in r.stderr.split(b"\n") if b"case.mk:" in ln or ln == b"hi"]

    def compare(self, case):
        what, text, code, args, opt, env = case
        f = self.root / f"c{next(self.ids)}"
        f.mkdir()
        (f / "case.mk").write_text(text)
        name = f"../{f.name}/case.mk"
        gnu = self.run([self.gnu, *opt, "-f", name, "-f", self.root / ("env.mk" if env else "rule.mk"), *args])
        ours = self.run([self.program, *opt, *(["--env"] if env else []), name, *args])
        return case, gnu, ours

    ids = itertools.count()


def tidy(both, r, env):
    code, out, err = r
    out = out.replace(str(both.root).encode() + b"/", b"").replace(both.gnu.encode() if isinstance(both.gnu, str) else str(both.gnu).encode(), b"make")
    if env:
        drop = (b"MAKEFLAGS=", b"MFLAGS=", b"PWD=", b"_=", b"MAKE_TERM", b"MAKEFILE_LIST=", b"MAKEOVERRIDES=", b"GNUMAKEFLAGS=", b"SHLVL=")
        out = b"\n".join(sorted(ln for ln in out.split(b"\n") if not ln.startswith(drop)))
    return code, out, err


def run_all(program, gnu, root, quick=False, seed=6):
    both = Both(program, gnu, root)
    cases = [("assignment", t, c, a, o, False) for t, c, a, o in assignments()]
    cases += [("export", t, 0, a, o, True) for t, a, o in exports()]
    at5 = len(cases)
    cases += [(name, t, None, (), (), False) for name, t in function_cases()]
    cases += [("mixed", t, None, (), (), False) for t in mixed(random.Random(seed), 300 if quick else 3000)]
    bad, crashed = [], 0
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for case, a, b in pool.map(both.compare, cases):
            a, b = tidy(both, a, case[5]), tidy(both, b, case[5])
            if a[0] < 0 and b[0] in (0, 2):     # GNU Make itself fell over a signal, so it's no judge
                crashed += 1
            elif case[2] is not None and a[0] != case[2]:
                bad.append((case, a, f"exit {case[2]} is due from GNU Make itself"))
            elif a != b:
                bad.append((case, a, b))
    twice = 0
    if not quick:      # `wildcard` again on another file system, which may list names in another order
        base = [d for d in ("/dev/shm", "/var/tmp", "/tmp") if os.access(d, os.W_OK) and os.stat(d).st_dev != os.stat(root).st_dev]
        if not base:
            raise SystemExit("FAILED: AT-06: there's no second file system at /dev/shm, /var/tmp or /tmp")
        with tempfile.TemporaryDirectory(prefix="npkmake-tests-", dir=base[0]) as t:
            there = Both(program, gnu, Path(t) / "w")
            for case in [c for c in cases if c[0] == "wildcard"]:
                case, a, b = there.compare(case)
                twice += 1
                if tidy(there, a, False) != tidy(there, b, False):
                    bad.append((case, a, b))
    for i, (text, code, due) in enumerate(OURS):
        (root / "case.mk").write_text(text)
        r = subprocess.run([program, "../case.mk"], cwd=both.where, env=ENV, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode != code or due.encode() not in r.stdout + r.stderr:
            bad.append((("ours", text[-300:], code, (), (), False), due, (r.returncode, r.stdout[-300:], r.stderr[-300:])))
    return at5 + len(OURS), len(cases) - at5 - crashed + twice, crashed, bad

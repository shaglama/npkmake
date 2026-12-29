"""AT-08 and AT-09: Makefiles, each read by GNU Make 4.4.1 and by us.

GNU Make's `-p` prints what it read: variables with their places, pattern rules,
targets with their names, recipes and variables, and the search paths.
tests/drive/makefile_.npk prints ours in the same shape. Both prints go through
the same reader here and have to be equal, with the exit code, what `$(info)`
printed and every message about a line of the file.
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/usr/lib", "LC_ALL": "C", "EV": "of env"}
FILES = {"f1.c": "i1: j\n\tr\n", "f2.c": "$(info 2 $(MAKEFILE_LIST))\n", "inc/deep.mk": "D = $(MAKEFILE_LIST)\ninclude inc/more.mk\nd2: x\n\tr\n", "inc/more.mk": "m: n\n",
         "sub/a b.c": "", "sub/x.h": ""}

CASES = [
    # what stands in a branch that isn't read is counted, and not looked at
    'ifdef NO\nifeq (a\nendif\nifdef $(info seen)\nendif\nendif\nX = 1\n',
    'all: later\nall: a b\n\tr\nall: x | y\n',
    'a: X = 1\na: X += 2\na: Y += 3\na: Z ?= 4\na: W := $(X)\na: V != echo hi\na: override X = 5\na: export E = 1\na: private P = 2\na: define Q\nb\n',
    'a b: X = 1\na: X ::= 2\na: X :::= $$x\n%: X = 9\n%.o: X := 1\n%.o %.c: private X += 1\n',
    'a:b;c;d\n\te\n',
    'a: ; \n',
    'S = ;x\na: b $(S)\n',
    'C = :\na $(C) b\n\tr\n',
    'C = a: b\n$(C)\n',
    'C = X = 1\na: $(C)\n',
    'E = =\na: X $(E) 1\n',
    'a: b #c ; d\n\tr # not comment\n',
    'a\\:b: c\\:d\n\tr\n',
    'a\\ b: c\\ d e\\#f\n\tr\n',
    'a: b: c\n',
    '%.o: a.c %.o: b\n',
    'a.o: %.o: %.c: d\n',
    'a.o b.x: %.o: %.c\n',
    '%.o a: b\n',
    'a.o: x: y\n',
    'a.o: %.o:\n\tr\n',
    'a: b\n\tr1\na: c\n\tr2\n',
    'a:: b\n\tr1\na: c\n\tr2\n',
    'a: b\na:: c\n',
    'a a: b\n\tr\n',
    'a: b b c b | b c d d\n\tr\n',
    'a: b\n\nX = 1\n\tr\n',
    'a: b\n\n\n\t\n\tr\n\n# c\n\tr2\n',
    '\tfoo\n',
    '\tX = 1\na: $(X)\n',
    'X = 1\n\tY = 2\na: $(X)$(Y)\n',
    'X=1\n\tfoo\n',
    '        foo\n',
    '    foo bar\n',
    'foo bar\n',
    'a: b\n        foo\n',
    'a: b\n    foo = 1\n',
    ': b\n',
    ': b\n\tr\na: c\n',
    '$(E): b\n\tr\n',
    'a : : b\n',
    'a:::b\n',
    'a &: b\n',
    'a & : b\n\tr\n',
    'a b&: c\n\tr\n',
    'a b &:: c\n\tr\na &:: d\n\tr2\n',
    '&: a\n',
    'a b &: c;r\na: d\nb: e\n',
    '%.a %.b &: c\n\tr\n',
    'a: b |\n',
    'a: | b\n',
    'a: b | c | d\n',
    'a:|b\n',
    'a: b|c\n',
    'a|b: c\n',
    'a: b & c\n',
    '%: X = 9\n%.o: X := 1\n%.o %.c: private X += 1\n%.o: override Y ?= 3\na%: export Z=1\n%.o: Q !=echo a\n',
    '%.o : a.c\n%.o: b.c\n\tr\n%.o: b.c\n\tr2\n%.o: b.c\n%.x: ; r\n%.y:\n',
    '.c.o:\n\tr\n.c.o: x\n\tr\n.q.r:\n\tr\n.c:\n\tr\n.SUFFIXES: .c .o\n',
    '.SUFFIXES: .c .o\n.c.o:\n.c.o: x\n\tr\n',
    'ifdef A\nx\nelse\na: b\nendif\nifeq (a,a)\nc: d\nendif\n',
    'ifeq \'a\' "a" # c\nc: d\nelse ifeq (a, a)\nx: y\nelse\nz: z\nendif\n',
    'ifeq (a, a)\nc: d\nendif\nifeq (a , a)\nc2: d\nendif\nifeq ( a,a)\nc3: d\nendif\nifeq (a,a )\nc4: d\nendif\nifeq ($(if a,b),b)\nc5: d\nendif\nifeq ((,),(,))\nc6:\nendif\n',
    'ifeq (a,a\nendif\n',
    'ifeq a a\nendif\n',
    "ifeq 'a' 'a' b\nc:d\nendif\n",
    'ifeq (a,a) b\nc:d\nendif\n',
    'ifeq\nendif\n',
    'ifeq (a)\nendif\n',
    'ifdef\nendif\n',
    'ifdef A B\nendif\n',
    'ifdef $(X)\nendif\n',
    'else\n',
    'endif\n',
    'ifdef A\n',
    'ifdef A\nelse\nelse\nendif\n',
    'ifdef A\nelse x\nendif\n',
    'ifdef A\nendif x\n',
    'ifdef A\nelse ifdef B\nelse ifdef C\nelse\na:b\nendif\n',
    'a: b\nifdef A\n\tr1\nelse\n\tr2\nendif\n\tr3\n',
    'a: b\n\tr0\n\tifdef A\n\tr1\n\tendif\n',
    'a: b\n\tr0\n  ifdef A\n\tr1\n  endif\n\tr2\n',
    'ifdef A\n\tfoo\nifdef B\nelse\nendif\nbad line\ndefine X\nendif\nendef\nendif\na:b\n',
    'ifeq (a,b)\noverride define X\nendif\nendef\nexport define Y\nendif\nendef\nunexport define Z\nendif\nendef\ndefine = 1\nendif\na:b\n',
    'a: unexport X = 1\n%.o: unexport Y = 2\n',
    'ifndef A\na: b\nendif\nA =\nifdef A\nc: d\nendif\nB = $(A)\nifdef B\ne: f\nendif\n',
    'N = A\nA = 1\nifdef $(N)\ne: f\nendif\n',
    'define R\na: b\n\tr\nendef\n$(eval $(R))\nc: d\n\tr2\n',
    'a: b\n$(eval X=1)\n\tr\n',
    'a: b\n\tr\n$(info hi)\n\tr2\n',
    '$(eval a: b)\n\tr\n',
    'define R\na: b\nc: d\nendef\n$(R)\n',
    '.RECIPEPREFIX = >\na: b\n>r\n> r2 \\\n>x\\\n x\n.RECIPEPREFIX =\nc: d\n\tr\n',
    'a: b \\\n  c \\\n  | d\n\tr \\\n\tx \\\n   y\\\\\n\tz\n',
    'a: b;r \\\n\t c \\\nd\n\te\n',
    './a: ./b .//c ././d ../e .\n',
    'a: ~ ~/x *.zz [a] \n',
    'a: f*.c nope*.c\n*.c: q\n',
    'f1.c f2.c: x\n',
    '.PHONY: a\n.PHONY: b c\na: b\n\tr\n.PHONY:: d\n',
    '.PHONY:\n\tr\n',
    'a: .WAIT b .WAIT c\n.WAIT: x\n',
    'vpath %.c a:b  c\nvpath %.c d\nvpath %.h x\nvpath foo.c z\nvpath %.h\nVPATH = p:q r\n',
    'vpath\n',
    'vpath %.c x\nvpath\n',
    'X = 1\nexport X\nexport\nunexport Y\nexport A B = 2\n',
    'unexport X Y\nexport Z:=1\n',
    'undefine X\noverride undefine Y\n',
    'a: b\nundefine X\n\tr\n',
    '-include nofile\na: b\n',
    'include nofile\na: b\n',
    'include\na:b\n',
    'include f1.c nofile2 *.c\n',
    'a: export X\n',
    'a: export\n',
    'a: private\n',
    'a: override X\n',
    'a: X\n',
    'a: undefine X\n',
    'a: X = 1 # c\na: Y = a\\\n  b\n',
    'a: X = $(\\\n x)\n',
    '$(X) = 1\na: b\n',
    'a:b=c\n',
    'a: b=c;d\n',
    'a: b;c=d\n',
    'a=b:c\n',
    'a =b: c\n',
    'a: = b\n',
    'a:= b\n',
    'a b := c\n',
    'a: b := c\n',
    'a: b := c;d\n',
    'G := g\nH = h\na: Y += 3\na: Y += 4\na: G += $(H)\na: H += $(G)\na: H += x\na: K ?= 1\na: K += 2\na: L := 1\na: L += $(H)\na: M := $(L) $(G) $(H)\n',
    'a: X = 1\na: X ?= 2\na: override X += 3\na: X = 4\n',
    'X = g\na: X ?= 2\na: Y := $(X)\nb a: Y += q\n',
    'a: X=1\n\tr\n',
    'a: X=1\na: b\n\tr\n',
    '%.o: %.c | %.h\n\tr\n%.o: %.c | %.h\n\tr2\n%.p: a\n\tr\n%.o: %.d\n\tr\n%.o: %.c | %.h\n\tr3\n%.p: a\n',
    '%.a:: b\n\tr\n%.a:: b\n\tr2\n%.a: b\n\tr3\n',
    '%.a %.b: c\n\tr\n%.b %.a: c\n\tr2\n%.a: c\n\tr3\n',
    'x%y/z%: b\n\tr\n',
    'a.%: d%/%q\n\tr\n',
    '%: %.o\n\tr\n%:\n\tr\n',
    '\\%.o: x\n\tr\n',
    'a\\%%b: x\n\tr\n',
    'lib/a.o lib/b.o: lib/%.o: %.c inc/%/%.h k | %.d\n\tr\n',
    'x.c.o: %.o: %.x %\n',
    'a.o: %.o : ; r\n',
    'a.o: %.o: b |c;r\n',
    'a: b\n\tr\na b: c\na: d\n\na: e | f\n',
    'a: b | c\na: c | b\n',
    'a: b | b\n',
    'a b c: x\n\tr\nb: y\n\tr2\n',
    'all: $(patsubst %,x%,1 2)\n\t$(info in recipe)r\n',
    'X = a\n$(X)b: $(X) $$(X) $$x\n',
    '.SECONDEXPANSION:\na: $$(X) b$$@\n\tr\nc: b\n%.o: $$(X)\n\tr\n',
    'a: $$(X)\n.SECONDEXPANSION:\nb: $$$$(X)\nb2: x$$y\n',
    'define V :=\n a\n b\nendef\nX: $(V)\n',
    'a: b # c \\\n d\nc: d\n',
    'a: b\n\tr\n\\\nc: d\n',
    'a: b\n\tr1;\\\n\n\tr2\n',
    'a: b\n\t\n',
    'a: b;\n',
    'a: b\n\t@\n\t  \n',
    'a: b\n\tr\na:: c\n',
    'a:: b\na:: c\n',
    'a:: b\n\tr\na::\n\tr2\n',
    'a &: b c;r\na &: d;r2\n',
    'a b &: c;r\nb: q;r3\n',
    'a b &:c;r\nb c &: d;r2\n',
    '.DEFAULT:\n\tr\n',
    '.DEFAULT: x\n',
    '.SUFFIXES: .a .b\n.SUFFIXES:\n.SUFFIXES: .c .d\n.c.d: ;r\n.a.b: ;r\n',
    '.SUFFIXES: .c\n.c: ;r\n.c.c: ;q\n.SUFFIXES: .d\n',
    '.ONESHELL:\na:;\\\n x\n.POSIX:\n.NOTPARALLEL: zz yy\n.INTERMEDIATE: q\n.SECONDARY:\n.PRECIOUS: %.o\n.IGNORE: z\n.SILENT:\n.EXPORT_ALL_VARIABLES:\n.LOW_RESOLUTION_TIME: q\n',
    '$(info $(MAKEFILE_LIST))\ninclude f1.c\n$(info $(MAKEFILE_LIST))\n$(info [$(.DEFAULT_GOAL)])\n.x: ;\n%y: ;\na b: c\n$(info [$(.DEFAULT_GOAL)])\nc:\n$(info [$(.DEFAULT_GOAL)])\n',
    './x/../y: ;\n$(info [$(.DEFAULT_GOAL)])\n',
    '.PHONY: a\na/b: ;\n$(info [$(.DEFAULT_GOAL)])\n',
    './.z: ;\n.a/b: ;\n$(info [$(.DEFAULT_GOAL)])\n',
    'a: X = 1\n$(info [$(.DEFAULT_GOAL)])\nb:\n$(info [$(.DEFAULT_GOAL)])\n',
    '.DEFAULT_GOAL = q\na:\n$(info [$(.DEFAULT_GOAL)])\n',
    '.DEFAULT_GOAL =\na:\n$(info [$(.DEFAULT_GOAL)])\n',
    '%.x a.y &: ;r\n',
    'a: ;r\n.DEFAULT_GOAL :=\nb: ;r\n$(info [$(.DEFAULT_GOAL)])\n',
    'a: b\n\tr\nifdef X\nendif\n\tr2\n',
    'a: b\ninclude f1.c\n\tr\n',
    'a: b\nvpath\n\tr\n',
    'a: b\nexport X\n\tr\n',
    'a: X=1\n\n\tr\n',
    '\n\t# c\n\t\na:\n',
    'a: b\n   \n # x\n\tr\n',
    'a\tb :c\td\n',
    'a: b\\\nc: d\n',
    'a: b\\\\\n\tr\n',
    'a: \'b c\' "d"\n',
    'a: \\b \\\\c b\\\\ d\n',
    'a\\\\: b\n',
    'a\\\\\\:b: c\n',
    'a\\#b: c\\\\#d\n',
    'a\\%b: c\\%\n',
    'a\\$$b: $$\n',
    'a: b\\;c;d\n',
    'a\\ : b\n',
    'a: b\\|c\n',
    'a\\=b: c\n',
    'a: X\\=1\n',
    'a: x=$(info hi)$$(info ho)\n',
    'a: b $(eval c: d)e\n\tr\n',
    'a: b:=c\n',
    'c:a: b\n',
    'a b\n: c\n',
    'a: b\n\tr\n.PHONY: a\n\tq\n',
    'a:\n\tr\n\n\n\tr2\nb:;\n',
    '-include f1.c f9\nsinclude f8\n include f2.c\n',
    'a: \\\n\tr\n',
    'a: ;\\\n\tr\n',
    'G := g\nH = h\nI = $(H)\na: Y += 3\na: Y += 4\na: G += $(H)\na: H += $(G)\na: K ?= 1\na: K += 2\na: L := 1\na: L += $(H)\na: M := $(L) $(G)\na: I += $(Y)\na: I += z\nb: I ?= 5\nb: G ?= 6\nb: Q := $(G)\nb: G := $(G)1\n',
    'a: X = 1\na: X ?= 2\na: override X += 3\na: X = 4\na: X += 5\n',
    'a: X=1\n$(X)=2\n',
    'a: private X = 1\na: X = 2\na: export X\na: export Y=3\na: unexport Y=3\na: private export override ZZ ?= 4\n',
    'a: X = 1 # c\na: Y = a\\\n  b\na: Z =   q  r  \n',
    'a\\=b: c\na: X\\=1\n',
    'a: x=$(info hi)$$(info ho)\nb: b:=c\n',
    'a:b=c:d\n',
    'a: X : = 1\n',
    'a: X Y = 1\n',
    'a: X = 1 | Y = 2\n',
    'a: | X = 1\n',
    'a b*: X = 1\nf*.c: X = 2\n',
    'a: define X\nq\nendef\n',
    'a: $(info x)X = 1\n',
    'a:: X = 1\na: Y = 1\n',
    'a &: X = 1\n',
    'a: SHELL = x\na: MAKEFLAGS = k\na: .RECIPEPREFIX = >\nb: c\n\tr\n',
    'CC = c\na: X = $(CC)$@\na: X := $@-$(CC)\n',
    '%.o a: X = 1\n',
    '%.o: X = 1\n%.o: X += 2\n%.o: Y := $(X)$(Z)\nZ=1\n',
    'a: X != echo $(Y) 1\na: X :::= $$y\na: X += $$z\n',
    'X = 1\nX := 2\n override X = 3\nX = 4\nexport E = 1\ndefine D\na\n\tb\nendef\nY ?= $(X)\nY += 1\nMAKEFLAGS = k\nunexport E\n',
    '.WAIT: x\n',
    '.WAIT: x\n.WAIT: x\n',
    'a: .WAIT b\n.WAIT: x\n',
    'a: b .WAIT c\nb: d\n.WAIT: x\nc: e\n',
    'ifdef =\nx\n',
    'ifdef = 1\nendif\n',
    'ifdef=\nx\n',
    'ifeq =\nx\n',
    'else =\nx\n',
    'endif =\nx\n',
    'include =\nx\n',
    'define =\nx\n',
    'a:: b\na:: c\n.PHONY: a\n',
    '.PHONY: a\na:: b\na:: c\n',
    'ifdef NO\nendif = 1\nX=1\nendif\nY=1\n',
    'ifdef NO\nelse = 1\nX=1\nendif\nY=1\n',
    'ifdef NO\nifdef = 1\nendif\nX=1\nendif\nY=1\n',
    'ifdef += 1\n',
    'ifdef ?= 1\n',
    'ifdef:=1\nX=1\n',
    'ifdef := 1\n',
    'ifdef a= 1\nendif\n',
    'ifeq != echo\n',
    'endif : x\n',
    'else: x\n',
    'ifdef: x\n',
    'ifdef : x\nY=1\nendif\n',
    'endif ::= x\n',
    'ifdef A = 1\nendif\n',
    '.PHONY: a\na:: b\n\tr\na:: c\n\tr\n',
    '$((nfo [$(X)])\na: b\n',
    '$((nfo [X])\na: b\n',
    'Y := $((nfo [$(X)])\na: b\n',
    'Y = $((nfo [$(X)])\na: b\n$(Y)\n',
    '$(info [$((nfo [$(X)])])\na: b\n',
    '$(info $(a\na: b\n',
    '$((a\na: b\n',
    '$(a(b $(X))\na: b\n',
    '$(a(b $X)\na: b\n',
    '${a{b $(X)}\na: b\n',
    '${a{b ${X}}\na: b\n',
    '$(info (a $(X))\na: b\n',
    '$(foo (a $(X))\na: b\n',
    '$((b $(X)c)\na: b\n',
    '$(info <$((b$(X)c)>)\na: b\n',
    'X = 1\n(b1c = 5\n$(info <$((b$(X)c)>)\na: b\n',
    ': =b\nc: d\n',
    ': = b\nc: d\n',
    ': := g\nc: d\n',
    ':= g\nc: d\n',
    '= g\nc: d\n',
    ': X = g\nc: d\n',
    ': b\nc: d\n',
    'a: =b\nc: d\n',
    'a: = b\nc: d\n',
    'a: := b\nc: d\n',
    'a:= b\nc: d\n',
    'a: $(E) = b\nc: d\n',
    'a:$(E)=b\nc: d\n',
    '$(E): =b\nc: d\n',
    '$(E): X=b\nc: d\n',
    '$(E): b\n\tr\nc: d\n',
    ':: = b\nc: d\n',
    ': : = b\nc: d\n',
    'a: += b\n',
    'a: ?= b\n',
    'a: != b\n',
    'a: override = b\n',
    'a: export = b\n',
    'a: export =\n',
    'E1 = \n$(E1) = 5\n',
    'a: b;c = d\n',
    '.POSIX:\n.SUFFIXES: .c .o\n.c.o: x\n\tr\n',
    '.SUFFIXES: .c .o\n.c.o: x\n\tr\n.POSIX:\n',
    '.SUFFIXES: .c .o\n.c.o:\n\tr\n.POSIX:\n',
    '.POSIX:\n.SUFFIXES: .c .o\n.c: x\n\tr\n',
    '.SUFFIXES: .c .o\n.c: x\n\tr\n',
    '.POSIX:\n.SUFFIXES: .c .o\n.c:\n\tr\n.c.o: |x\n\tr\n',
    '.SUFFIXES: .c .o\n.c.o: | x\n\tr\n',
    '.SILENT:\n',
    'ifndef VERBOSE\n.SILENT:\nendif\n',
    'a:\n.SILENT:\nb:;x\n',
    '.SILENT:\na: b\n',
    '.SILENT: a\na: b\n',
    'a:;x\n.SILENT:\n',
    'define X\n.PHONY: $(1)\nendef\n$(eval $(call X,a))\n.SILENT:\n',
    'vpath %.S .\n',
    'vpath %.c ./\n',
    'vpath %.c .:.\nvpath %.c x\n',
]


def mixed(rng, count):
    """Pieces of the cases above in new orders, with lines and marks changed."""
    pieces = [c for c in CASES if "\n%:\n" not in c]     # a rule for every file is one for the Makefiles
    marks = ":;#\\ \t$%|&=+?!(),\n"
    for _ in range(count):
        lines = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 4))).split("\n")
        for _ in range(rng.randint(0, 4)):
            i, j = rng.randrange(len(lines)), rng.randrange(len(lines))
            match rng.randrange(6):
                case 0: del lines[i]
                case 1: lines.insert(i, lines[j])
                case 2: lines[i], lines[j] = lines[j], lines[i]
                case 3: lines[i] = rng.choice(["\t", " ", "  "]) + lines[i]
                case _:
                    k = rng.randint(0, len(lines[i]))
                    lines[i] = lines[i][:k] + rng.choice(marks) + lines[i][k + rng.randint(0, 1):]
            if not lines:
                lines = [""]
        yield "\n".join(lines) + "\n"


# --- reading the prints --------------------------------------------------------------

NOISE = re.compile(r"\.RECIPEPREFIX = |#  (Implicit rule search|Modif|File |Last mod|Command line|Success|Failed|Automatic)|# (No |\d+ |variable set|Load=|automatic|@ :=|% :=|\* :=|\+ :=|\| :=|< :=|\^ :=|\? :=)")
HEAD = re.compile(r"# (makefile|'override' directive|default|environment|command line|automatic)\b")
SKIP_VARS = {"MAKEFILE_LIST", "MAKEFLAGS", "MFLAGS", "CURDIR", "SHELL", "GNUMAKEFLAGS", ".SHELLSTATUS", "MAKE_TERMOUT", "MAKE_TERMERR", ".VARIABLES", ".LOADED", "MAKE_COMMAND"}


def part(lines, start, end):
    """The lines between the one that starts with `start` and the next that fits `end`."""
    i = next((k for k, ln in enumerate(lines) if ln.startswith(start)), None)
    if i is None:
        return []
    j = next((k for k in range(i + 1, len(lines)) if re.match(end, lines[k])), len(lines))
    return lines[i + 1:j]


def variables(lines):
    out, head, body = {}, None, []
    for ln in [*lines, "# default"]:
        if HEAD.match(ln):
            if head and re.match("# (makefile|'override')", head):
                text = "\n".join(body).rstrip("\n")
                name = text.split("\n")[0].removeprefix("define ").split(" ")[0]
                if name not in SKIP_VARS:
                    out[name] = (head, text)
            head, body = ln, []
        else:
            body.append(ln)
    return out


def block_of(block):
    lines = [ln for ln in block.split("\n") if not NOISE.match(ln)]
    out, k = [], 0
    while k < len(lines):
        ln = lines[k]
        if ln.startswith("#  Also makes:"):
            ln = "#  Also makes: " + " ".join(sorted(ln.split()[3:]))
        if HEAD.match(ln) and k + 1 < len(lines) and re.match(r".*: \.SHELLSTATUS := ", lines[k + 1]):
            k += 2
            continue
        out.append(ln)
        k += 1
    return out


def targets(lines):
    out = []
    for block in "\n".join(lines).split("\n\n"):
        b = [ln for ln in block_of(block) if ln]
        if not b or b == [":"]:
            continue
        if "# Not a target:" in b:
            i = b.index("# Not a target:")
            if i == 0:
                continue
            b = b[:i]          # only its variables count
        name = next((ln for ln in b if not ln.startswith("#")), "").split(":")[0]
        if name in ("npk-none", "case.mk", "end.mk"):
            continue
        if name in FILES and any(ln == f"#  Implicit/static pattern stem: '{name}'" for ln in b):
            continue           # GNU Make looks for a rule to make it again
        n = next((k for k, ln in enumerate(b) if not HEAD.match(ln) and (k == 0 or not HEAD.match(b[k - 1]))), len(b))
        pairs = sorted(zip(b[0:n:2], b[1:n:2]))
        out.append((pairs, b[n:]))
    return sorted(out, key=repr)


def patterns(lines):
    out = []
    for block in "\n".join(lines).split("\n\n"):
        b = [ln for ln in block_of(block) if ln]
        if b and not (len(b) == 1 and re.fullmatch(r"%\S*:", b[0])):     # GNU Make has one such for each suffix
            out.append(b)
    return out


def pattern_vars(lines):
    out, name = [], None
    for ln in lines:
        if ln.endswith(" :"):
            name = ln
        elif ln and not re.match(r"# (No|\d+) pattern", ln):
            out.append((name, ln))
    return out


def canon(text):
    said, _, data = text.partition("# Variables\n")
    lines = data.split("\n")
    at = next((k for k, ln in enumerate(lines) if ln == "# Pattern-specific Variable Values"), None)
    pv = part(lines, "# Pattern-specific Variable Values", r"# (No|\d+) pattern-specific") if at is not None else []
    return {
        "variables": variables(part(["# V", *lines], "# V", r"# (variable set hash|Pattern-specific|Implicit Rules)")),
        "pattern variables": pattern_vars(pv),
        "patterns": patterns(part(lines, "# Implicit Rules", r"# Files$")),
        "targets": targets(part(lines, "# Files", r"# files hash-table")),
        "vpath": [ln for ln in part(lines, "# VPATH Search Paths", r"# (No general|General|strcache)") if ln.startswith("vpath")],
    }


class Both:
    def __init__(self, program, gnu, root):
        self.program, self.gnu, self.root = program, str(gnu), root
        root.mkdir(parents=True)

    def place(self, name, text):
        d = self.root / name
        d.mkdir()
        for f, t in FILES.items():
            (d / f).parent.mkdir(exist_ok=True)
            (d / f).write_text(t)
        (d / "case.mk").write_text(text)
        (d / "end.mk").write_text("npk-none:;@:\n")
        return d

    def result(self, command, d, env=ENV):
        r = subprocess.run(command, cwd=d, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        out, err = r.stdout.decode("utf-8", "surrogateescape"), r.stderr.decode("utf-8", "surrogateescape")
        said = re.split(r"(?m)^# GNU Make 4\.4\.1$|^# Variables$", out, maxsplit=1)[0]
        c = canon(out)
        c["exit"] = r.returncode
        if r.returncode:         # GNU Make marks the phony ones after the last file
            c["targets"] = [(p, [ln for ln in b if not ln.startswith("#  Phony")]) for p, b in c["targets"]]
            c["targets"] = [(p, [] if len(b) == 1 and re.fullmatch(r"\S+:", b[0]) else b) for p, b in c["targets"]]
            c["targets"] = [t for t in c["targets"] if t != ([], [])]
            c["pattern variables"] = []
            c["vpath"].sort()
        c["said"] = said.rstrip("\n").removesuffix("\n:").rstrip("\n") if said.strip() != ":" else ""
        c["messages"] = [ln for ln in err.split("\n") if re.match(r"[\w./-]+:\d+: ", ln)]
        return c

    def compare(self, job):
        n, text = job
        d = self.place(f"c{n}", text)
        gnu = self.result([self.gnu, "-pnrR", "-I", "inc", "-f", "case.mk", "-f", "end.mk", "npk-none"], d)
        ours = self.result([self.program, "-I", "inc", "case.mk", "end.mk"], d)
        return text, {k: (gnu[k], ours[k]) for k in gnu if gnu[k] != ours[k]}, gnu["exit"]


# The shell of the runs over the seven projects: it says one word and does
# nothing, so none of their commands is ever run.
STUB = """#!/bin/sh
[ -z "$STUB_SAYS" ] || echo "$STUB_SAYS"
"""


def real(program, gnu, root, cache):
    """Both programs read the Makefiles of the projects in tests/corpus/cache/.
    Returns how many readings there were, and those that differ."""
    pins = tomllib.loads((Path(__file__).parent / "corpus" / "pins.toml").read_text())
    both = Both(program, gnu, root)
    (root / "stub").write_text(STUB)
    (root / "stub").chmod(0o755)
    (root / "end.mk").write_text("npk-none:;@:\n")
    shell, end = f"SHELL={root}/stub", str(root / "end.mk")
    n, bad = 0, []
    for name, pin in pins.items():
        shutil.copytree(cache / name, root / name, ignore=shutil.ignore_patterns(".git"))
        for f in pin["files"]:
            at = (root / name / f)
            for says in ("", "1", "Linux", "4 5"):
                env = {**ENV, "STUB_SAYS": says}
                a = both.result([both.gnu, "-pnrR", "-f", at.name, "-f", end, "npk-none", shell], at.parent, env)
                b = both.result([both.program, at.name, end, "--", shell], at.parent, env)
                n += 1
                diff = {k: (a[k], b[k]) for k in a if a[k] != b[k]}
                if diff:
                    bad.append((f"{name}/{f} with a shell that says {says!r}", diff))
    return n, bad


def run_all(program, gnu, root, cases):
    both = Both(program, gnu, root)
    bad = []
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for text, diff, code in pool.map(both.compare, enumerate(cases)):
            if diff:
                bad.append((text, diff))
    return len(cases), bad


# What's meant to differ from GNU Make: (text, exit code, what the errors end with)
OWN = [
    ("ifndef A\n" * 10000 + "X = in\n" + "endif\n" * 10000 + "$(error $(X))\n", 2, "case.mk:20002: *** in.  Stop.\n"),
    ("ifdef A\n" * 10000 + "X = in\n" + "endif\n" * 10000 + "$(error [$(X)])\n", 2, "case.mk:20002: *** [].  Stop.\n"),
    ("ifndef A\n" * 10001 + "endif\n" * 10001, 2, "case.mk:10001: *** conditionals stand in each other more than 10000 deep.  Stop.\n"),
    ("include case.mk\n", 2, "case.mk:1: *** files are included in each other more than 100 deep.  Stop.\n"),
    ("N += x\nifneq ($(words $(N)),100)\ninclude case.mk\nendif\n", 0, ""),
    ("N += x\nifneq ($(words $(N)),101)\ninclude case.mk\nendif\n", 2, "case.mk:3: *** files are included in each other more than 100 deep.  Stop.\n"),
    ("a: lib.a(x.o)\n", 2, "case.mk:1: *** npkmake doesn't have archive members: lib.a(x.o).  Stop.\n"),
    ("lib.a(x.o): x.o\n", 2, "case.mk:1: *** npkmake doesn't have archive members: lib.a(x.o).  Stop.\n"),
    ("a: b\nload x.so\n", 2, "case.mk:2: *** npkmake doesn't have 'load'.  Stop.\n"),
    ("-load x.so\n", 2, "case.mk:1: *** npkmake doesn't have 'load'.  Stop.\n"),
    ("$(guile 1)\n", 2, "case.mk:1: *** npkmake doesn't have the function 'guile'.  Stop.\n"),
    # spaces where a TAB belongs, at the line that has them
    ("a: b\n\tr\nb:\n        echo x\n", 2, "case.mk:4: *** missing separator (did you mean TAB instead of 8 spaces?).  Stop.\n"),
    ("a: b\n    r\n", 2, "case.mk:2: *** missing separator.  Stop.\n"),
    ("ifdef A\nelse ifdef B x y\nendif\n", 2, "case.mk:2: *** invalid syntax in conditional.  Stop.\n"),
]


def own(program, root):
    """Runs OWN; returns how many there were and those that failed."""
    both, bad = Both(program, "", root), []
    for i, (text, code, end) in enumerate(OWN):
        d = both.place(f"o{i}", text)
        r = subprocess.run([program, "-q", "case.mk"], cwd=d, env=ENV, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        if r.returncode != code or not r.stderr.endswith(end.encode()):
            bad.append((text[:60], (code, end), (r.returncode, r.stderr[-300:])))
    return len(OWN), bad


def never_breaks(program, root, cases):
    """What's read may be nonsense, but the program ends by itself and says so. Returns the texts where it doesn't."""
    both = Both(program, "", root)

    def one(job):
        r = subprocess.run([program, "-q", "case.mk"], cwd=both.place(f"b{job[0]}", job[1]), env=ENV, capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        return job[1], r.returncode, r.stderr[-200:]

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return [x for x in pool.map(one, enumerate(cases)) if x[1] not in (0, 2)]


if __name__ == "__main__":
    # Looks for differences in random mixtures: makefiles.py PROGRAM GNU_MAKE SEED COUNT
    with tempfile.TemporaryDirectory() as t:
        n, bad = run_all(sys.argv[1], sys.argv[2], Path(t) / "r", list(mixed(random.Random(int(sys.argv[3])), int(sys.argv[4]))))
    for text, diff in bad[:20]:
        print(repr(text), *(f"\n   {k}: {str(a)[:200]}\n   ours: {str(b)[:200]}" for k, (a, b) in diff.items()))
    print(f"{len(bad)} of {n} differ")

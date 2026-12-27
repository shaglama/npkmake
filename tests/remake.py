"""Makefiles that a rule makes (AT-08), and the function $(file).

Each text runs under GNU Make and under npkmake, in directories of the same
kind, and what they print, what they leave and how they end must agree. LIMIT
holds the ones that never settle: GNU Make runs those for ever, and npkmake
gives them up after 100 readings. OURS holds what's meant to differ.
"""
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C"}

CASES = [
    """all:;@echo done $(X) $(MAKE_RESTARTS)
include x.mk
x.mk: ; echo X=1 > $@
""",
    """all:;@echo done $(X)
-include x.mk
x.mk: ; false
""",
    """all:;@echo done $(X)
include x.mk
x.mk: ; false
""",
    """all:;@echo done $(X)
include x.mk y.mk
-include z.mk
x.mk y.mk z.mk: src; @echo making $@; echo X+=$@ > $@
src: ; @echo src; touch src
""",
    """all:;@echo done $(X)
include x.mk
x.mk: missing; echo X=1 > $@
""",
    """all:;@echo done $(X)
-include x.mk
x.mk: missing; echo X=1 > $@
""",
    """all:;@echo done $(X)
include x.mk
x.mk: ; @echo nothing
""",
    """all:;@echo done $(X)
-include x.mk
x.mk: ; @echo nothing
""",
    """all:;@echo done $(X)
include x.mk
x.mk:: ; @echo X=1 > $@; echo hi
""",
    """all:;@echo done $(X)
include old.mk
old.mk: new; @echo remake $^ $? $<; echo X=2 > $@
""",
    """all:;@echo done $(X)
include old.mk
old.mk: new older; @echo remake $^ $? $< $+; echo X=2 > $@
new: ; @echo no
""",
    """all:;@echo done $(X)
include old.mk
old.mk: new;
""",
    """all:;@echo done $(X)
case.mk: new; @echo remake self; touch $@
""",
    """all:;@echo done
include x.mk
x.mk: ; @echo '-include y.mk' > $@; echo 'y.mk: ; @echo Y=1 >y.mk;echo y' >> $@
""",
    """include nofile
""",
    """all:;@echo done $(X)
include nofile x.mk
x.mk: ; echo X=1 > $@
""",
    """all:;@echo done $(X)
include x.mk
.PHONY: x.mk
x.mk: ; @echo phony; echo X=1 > $@
""",
    """all:;@echo done $(X)
include x.mk
x.mk: X = own
x.mk: Y = $(X)$@
x.mk: ; @echo $(X) $(Y); echo X=1 > $@
""",
    """all:;@echo done $(X)
include x.mk
x.mk: ; $(info i)
	$(Z)
	echo X=1 > $@; exit 3
""",
    """include x.mk nofile y.mk
x.mk: ; @echo x; false
y.mk: ; @echo y; echo Y=1 > $@
""",
    """include x.mk y.mk
x.mk: ; @echo x; echo X=1 > $@
y.mk: ; @echo y; false
""",
    """include x.mk y.mk
x.mk: ; @echo x; false
y.mk: ; @echo y; false
""",
    """include x.mk y.mk
x.mk: ; @echo x
y.mk: ; @echo y; false
""",
    """include x.mk y.mk
x.mk: ; -@echo x; false
y.mk: ; @echo y; echo Y=1 > $@
""",
    """include y.mk nofile
y.mk: ; @echo y; echo Y=1 > $@
""",
    """include y.mk nofile
-include z.mk
y.mk:
z.mk: ; @echo z; echo Z=1 > $@
""",
    """-include z.mk
include nofile
z.mk: ; @echo z; echo Z=1 > $@
""",
    """-include nofile
include nofile
""",
    """include nofile
-include nofile
""",
    """include x.mk
x.mk: a a b | c; @echo '$@ $< $^ $+ $? $| $* $(@D) $(@F) $(^F) $(<D) $%'; echo > $@
a b c: ; @echo $@; touch $@
""",
    """include old.mk
old.mk: | new; @echo no
""",
    """include x.mk y.mk
x.mk y.mk &: new; @echo $@ $^; touch x.mk y.mk
""",
    """include x.1.mk
x.1.mk x.2.mk: x.%.mk: a.%; @echo $@ $* $^ $*; touch $@
a.1 a.2: a.%: ; @echo $@ $*; touch $@
""",
    """.SECONDEXPANSION:
include x.mk
x.mk: $$@.in $$(info s $$@); @echo $@ $^; touch $@
x.mk.in: ; @echo $@; touch $@
""",
    """.ONESHELL:
include x.mk
x.mk:
	@echo a
	@echo $$$$ > /dev/null
	cd /
	pwd
	touch $(CURDIR)/$@
""",
    """.SILENT:
include x.mk
x.mk:
	echo a
	touch $@
""",
    """.IGNORE:
include x.mk
x.mk:
	touch $@
	false
""",
    """include x.mk
x.mk: a
	touch $@
a: x.mk
	touch $@
""",
    """export E = $@
F = 2
export F
include x.mk
x.mk: G = 3
x.mk: export H = 4
x.mk: ; @echo "$$E $$F $$G $$H $$MAKELEVEL $$MAKE_RESTARTS"; touch $@
""",
    """include x.mk
define two
@echo one
echo two
endef
x.mk: ; $(two)
	touch $@
""",
    """include x.mk
x.mk: ; kill -9 $$$$
""",
    """SHELL = /bin/nosuch
include x.mk
x.mk: ; @nosuchcommand
""",
    """include x.mk
x.mk:: new; @echo a; touch $@
x.mk:: older; @echo b; touch $@
""",
    """include old.mk
old.mk:: new; @echo a; touch $@
old.mk:: older; @echo b; touch $@
old.mk:: ; @echo c; touch $@
""",
    """include x.mk
x.mk: new
	@echo $(MAKE_RESTARTS) $(origin MAKE_RESTARTS) $(flavor MAKE_RESTARTS)
	@touch $@
$(info $(MAKE_RESTARTS) $(origin MAKE_RESTARTS) $(flavor MAKE_RESTARTS))
""",
    """include x.mk
x.mk: nodir/a; touch $@
nodir/a: ; touch $@
""",
    """export
include x.mk
x.mk: ; @echo 'include y.mk' > $@
y.mk: ; @echo "<$$MAKE_RESTARTS> $(MAKE_RESTARTS)"; touch $@
""",
    """export MAKE_RESTARTS
include x.mk
x.mk: ; @echo 'include y.mk' > $@
y.mk: ; @echo "<$$MAKE_RESTARTS> $(MAKE_RESTARTS)"; touch $@
""",
    """-include x.mk y.mk
x.mk y.mk: bad; touch $@
bad: ; @echo bad; false
""",
]

LIMIT = [
    """all:;@echo done $(X)
include x.mk
x.mk: FORCE; @echo again; echo X=1 > $@
FORCE:
""",
    """include d/x.mk
d/x.mk: ../a d; @echo '$@ $< $^ $+ $? $| $* $(@D) $(@F) $(^F) $(<D) $%'; echo > $@
d: ; mkdir $@
../a: ; @echo $@
""",
    """include old.mk
old.mk: a
	@echo $@ $?
	@touch $@
a: b
b: new
	@echo $@
""",
    """include old.mk
old.mk: ghost; @echo made $?; touch $@
ghost:
""",
]

# (text, exit code, what our errors end with)
OURS = [
    # the shell finds out that there's no such command, since it always gets the line
    ("""include x.mk
x.mk: ; @nosuchcommand
""", 2, "/bin/sh: 1: nosuchcommand: not found\ncase.mk:1: x.mk: No such file or directory\nmake: *** [case.mk:2: x.mk] Error 127\n"),
    # the line that failed is named, and GNU Make counts a line that goes on as one
    ("""X=q
all:;@echo done $(X)
include x.mk
x.mk: ; @echo a $(X)\\
	 b; \\
	echo X=1 > $@
	-false
	@+echo c
	@echo $$$$ | wc -w
""", 0, "make: [case.mk:7: x.mk] Error 1 (ignored)\n"),
    # the search for pattern rules comes with WP-16
    ("""all:;@echo done $(X)
include x.mk
x.mk: a.mk b.mk; cat $^ > $@
%.mk: ; echo 'X += $*' > $@
""", 2, "npkmake: pattern rules aren't searched yet, and only one could make 'a.mk'\n"),
]

FILE = [
    '$(file >o1,x)',
    '$(file > o1,x)',
    '$(file >o1)',
    '$(file >o1,)',
    '$(file >>o1,x)',
    '$(file >> o1)',
    '$(file >>o1,)',
    '$(file >o1,x$(N))',
    '$(file >o1,x$(N)$(N))',
    '$(file >o1, x, y )',
    '$(file >  o1  ,x)',
    '$(file >,x)',
    '$(file > ,x)',
    '$(file)',
    '$(file o1)',
    '$(file o1,x)',
    '$(file <in1)',
    '$(file < in2)',
    '$(file <in3)',
    '$(file <in4)',
    '$(file <in5)',
    '$(file <nofile)',
    '$(file <in1,x)',
    '$(file <in1,)',
    '$(file <)',
    '$(file < )',
    '$(file >dir/no/x,x)',
    '$(file >dir,x)',
    '$(file <dir)',
    '$(file >a b,x)',
    '$(file >$(O),x)',
    '$(file $(OP) o1,x)',
    '$(file  >o1,x)',
    '$(file >>>o1,x)',
    '$(file <<in1)',
    '$(file ><in1)',
    '$(file >& o1,x)',
    '$(file >o1,$(file <in1))',
    '$(file >o1,$$x)',
    "$(file >a1 b1,x)$(file >>a1 b2,y)",
]


def place(d):
    d.mkdir(parents=True)
    (d / "end.mk").write_text("npk-none:;@:\n")
    (d / "old.mk").write_text("X=1\n")
    (d / "dir").mkdir()
    for name, text in (("new", b""), ("older", b""), ("in1", b"a\nb\n\n"), ("in2", b"a\nb"), ("in3", b""), ("in4", b"a\r\n"), ("in5", b"a\nb\n"), ("o1", b"old")):
        (d / name).write_bytes(text)
    now = time.time()
    for name, age in (("case.mk", 250), ("old.mk", 200), ("new", 100), ("older", 300)):
        if (d / name).exists():
            os.utime(d / name, (now - age, now - age))


def run(command, d, text):
    place(d)
    (d / "case.mk").write_text(text)
    os.utime(d / "case.mk", (time.time() - 250,) * 2)
    r = subprocess.run(command, cwd=d, env=ENV, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    out, err = (x.replace(str(d).encode(), b"HERE") for x in (r.stdout, r.stderr))
    left = {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*") if p.is_file()}
    return r.returncode, out, err, left


def run_all(program, gnu, root):
    """How many cases there were, and those that differ."""
    theirs = [gnu, "-rR", "-f", "case.mk", "-f", "end.mk", "npk-none"]
    ours = [program, "-q", "case.mk", "end.mk"]
    calls = [f"define N\n\n\nendef\nO = o1\nOP = >\nR := {t}\n$(info [$(R)])\n" for t in FILE]
    both = CASES + calls

    def compare(job):
        i, text = job
        return text, run(theirs, root / f"g{i}", text), run(ours, root / f"n{i}", text)

    bad = []
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        bad += [r for r in pool.map(compare, enumerate(both)) if r[1] != r[2]]
    due = [(t, 2, "npkmake: the Makefiles changed on each of 100 readings, so they're given up\n") for t in LIMIT] + OURS
    for i, (text, code, end) in enumerate(due):
        got = run(ours, root / f"o{i}", text)
        if got[0] != code or not got[2].endswith(end.encode()):
            bad.append((text, (code, end), got[:3]))
    return len(both) + len(due), bad

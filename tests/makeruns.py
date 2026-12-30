"""AT-11 and the runs behind it: npkmake builds from Makefiles as GNU Make 4.4.1 does.

Each case is a Makefile, files with their ages in seconds, and a command line.
Both programs get the same directory, and what's compared is all that they do:
the exit code, both outputs, and every file that's left.

    python3 tests/makeruns.py PROGRAM GNU_MAKE        says where they differ
"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENV = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LC_ALL": "C"}

# (Makefile or None, {file: age, (age, text) or None for a directory}, arguments, more environment)
CASES = [
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100}, [], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 50}, [], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 50}, ['a.c', 'a.o'], {}),
    ('all: a.o\na.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 50}, [], {}),
    ('all: a.o\na.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {}, [], {}),
    ('all: a.o\na.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {}, ['-k'], {}),
    ('all: x y\nx:\n\tfalse\ny:\n\techo y\n', {}, [], {}),
    ('all: x y\nx:\n\tfalse\ny:\n\techo y\n', {}, ['-k'], {}),
    ('all: x y\n\techo all\nx:\n\tfalse\ny:\n\techo y\n', {}, ['-i'], {}),
    ('all: x\n\techo all\n\ttouch all\nx: n\n\techo x\n', {'x': 100, 'n': 50, 'all': 20}, [], {}),
    ('all: x\n\techo all\nx: n\n', {'x': 100, 'n': 50, 'all': 20}, [], {}),
    ('all: x\n\techo all\nx: n\n', {'n': 50, 'all': 20}, [], {}),
    ('%.o: %.c\n\techo cc $< $* $@ $^\n\ttouch $@\n', {'d/a.c': 100}, ['d/a.o'], {}),
    ('%.o: %.c x.h %.q\n\techo cc $< $* $@ $^ $(@D) $(*F)\n\ttouch $@\n', {'d/a.c': 100, 'x.h': 1, 'd/a.q': 1, 'd/x.h': 1}, ['d/a.o'], {}),
    ('lib%.a: s%.c\n\techo cc $< $* $@ $^\n', {'d/sa.c': 100}, ['d/liba.a'], {}),
    ('d/%.o: s/%.c\n\techo cc $< $* $@ $^\n', {'d': None, 's/a.c': 100}, ['d/a.o'], {}),
    ('%.o: %.x\n\techo 1 $<\nf%.o: %.y\n\techo 2 $<\n%.y: %.z\n\techo 3 $<\n', {'foo.x': 1, 'oo.z': 1}, ['foo.o'], {}),
    ('%.o: %.x\n\techo 1 $<\nf%.o: %.y\n\techo 2 $<\n', {'foo.x': 1, 'oo.y': 1}, ['foo.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n', {'a.z': 100}, ['a.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n', {'a.z': 100, 'a.o': 50}, ['a.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n', {'a.z': 100, 'a.o': 150}, ['a.o', 'b.o', '-k'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n.SECONDARY:\n', {'a.z': 100}, ['a.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n.PRECIOUS: %.m\n', {'a.z': 100}, ['a.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\nq: a.m\n', {'a.z': 100}, ['a.o'], {}),
    ('%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\techo 2 $<;cp $< $@\n.NOTINTERMEDIATE: %.m\n', {'a.z': 100}, ['a.o'], {}),
    ('all: a.o b.o\n%.o: %.m\n\techo 1 $<;cp $< $@\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 100, 'b.z': 1}, [], {}),
    ('%.a %.b: %.c\n\techo $@ $*; touch $*.a $*.b\n', {'x.c': 1}, ['x.a', 'x.b'], {}),
    ('all: x.a x.b\n%.a %.b: %.c\n\techo $@ $*; touch $*.a\n', {'x.c': 1}, [], {}),
    ('%.o: %.c\n\techo 1\n%.o: %.c\n', {'x.c': 1}, ['x.o'], {}),
    ('.DEFAULT:\n\techo def $@ $<\nall: q\n\techo all\n', {}, [], {}),
    ('%:\n\techo any $@ $*\nall: q\n\techo all\n', {}, [], {}),
    ('%:: %.x\n\techo any $@ $*\nall: q.c\n\techo all\n', {'q.c.x': 1}, [], {}),
    ('%: %.x\n\techo any $@ $*\n%.c: %.nope\n\techo c\nall: q.c\n\techo all\n', {'q.c.x': 1}, [], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100}, ['-n'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100}, ['-q'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 5}, ['-q'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100}, ['-t'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 5}, ['-t'], {}),
    ('all: x\n\t+echo plus\n\techo $(MAKE) m\n\t${MAKE} -v >/dev/null; echo $(MAKELEVEL)\nx:\n\techo x\n.PHONY: all\n', {}, ['-n'], {}),
    ('all: x\n\t+echo plus\n\techo $(MAKE) m\nx:\n\techo x\n.PHONY: all\n', {}, ['-t'], {}),
    ('all: x\n\t+echo plus\n\techo $(MAKE) m\nx:\n\techo x\n.PHONY: all\n', {}, ['-q'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 5}, ['-B'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 5}, ['-W', 'a.c'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 5, 'a.o': 100}, ['-o', 'a.c'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 5, 'a.o': 100}, ['-o', 'a.o'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100, 'a.o': 5}, ['-n', '-W', 'a.c'], {}),
    ('a.o: a.c\n\techo cc $< $*\n\tcp a.c a.o\n', {'a.c': 100}, ['-s'], {}),
    ('a: b\n\techo a\nb: a\n\techo b\n', {}, [], {}),
    ('a: a\n\techo a\n', {}, [], {}),
    ('a: b\nb: c\nc: a\n', {}, [], {}),
    ('.DELETE_ON_ERROR:\nx:\n\techo 1 > x; false\n', {}, [], {}),
    ('x:\n\techo 1 > x; false\n', {}, [], {}),
    ('.DELETE_ON_ERROR:\n.PRECIOUS: x\nx:\n\techo 1 > x; false\n', {}, [], {}),
    ('x:\n\t-false\n\tfalse\n', {}, [], {}),
    ('x:\n\texit 3\n', {}, ['-i'], {}),
    ('x:\n\tkill -TERM $$$$\n', {}, [], {}),
    ('x:\n', {}, [], {}),
    ('x: ;\n', {}, [], {}),
    ('x:\n', {}, ['x', 'x'], {}),
    ('', {}, [], {}),
    ('', {}, ['q'], {}),
    (None, {}, [], {}),
    (None, {'q': 1}, ['q'], {}),
    (None, {}, ['q'], {}),
    ('X=1\n', {}, [], {}),
    ('.PHONY: x\nx:\n', {'x': 1}, [], {}),
    ('.PHONY: x\nx: y\ny:\n', {'y': 1}, [], {}),
    ('x: y\n\ty:\n', {}, [], {}),
    ('all: mid z\n\techo all\nmid: bad\n\techo mid\nbad:\n\tfalse\nz:\n\techo z\n', {}, ['-k'], {}),
    ('all: mid\nmid: bad\n\techo mid\nbad: gone\n', {}, ['-k'], {}),
    ('a: x\n\techo a\nb:\n\techo b\nx:\n\tfalse\n', {}, ['-k', 'a', 'b', 'x'], {}),
    ('a:\n\t$(info hi)\n', {}, [], {}),
    ('a:\n\t@:\n', {}, [], {}),
    ('a:\n\t@echo\n', {}, ['-n'], {}),
    ('a:\n\t$(E)\n', {}, [], {}),
    ('a:\n\t\n', {}, [], {}),
    ('a: b\n\techo $? $<\nb::\n\techo b1\nb:: c\n\techo b2 $?\nc:\n', {'b': 1}, [], {}),
    ('a: b\nb: ;\n', {}, [], {}),
    ('VPATH = s\na.o: a.c h.h\n\techo $< $^ $? $@\n', {'s/a.c': 10, 'h.h': 10}, [], {}),
    ('vpath %.c s:t\na.o: a.c\n\techo $<; touch $@\nb: a.o\n\techo $^\n', {'t/a.c': 10}, ['b'], {}),
    ('VPATH = s\nb: a.o\n\techo b $^\na.o: a.c\n\techo $<; touch $@\n', {'s/a.c': 100, 's/a.o': 50}, ['b'], {}),
    ('VPATH = s\nb: a.o\n\techo b $^\na.o: a.c\n\techo $<; touch $@\n', {'s/a.c': 50, 's/a.o': 100}, ['b'], {}),
    ('VPATH = s\nGPATH = s\nb: a.o\n\techo b $^\na.o: a.c\n\techo $< $@; touch $@\n', {'s/a.c': 50, 's/a.o': 100}, ['b'], {}),
    ('VPATH = s\n%.o: %.c\n\techo $< $* $@\n', {'s/a.c': 10}, ['a.o'], {}),
    ('VPATH = s\n%.o: %.c\n\techo $< $* $@\n', {'s/d/a.c': 10, 'd': None}, ['d/a.o'], {}),
    (None, {'d/Makefile': (1, 'x:\n\techo $(MAKELEVEL) $(CURDIR) $(MAKEFLAGS)\n')}, ['-C', 'd'], {}),
    (None, {'d/Makefile': (1, 'x:\n\techo x\n')}, ['-C', 'd', '--no-print-directory'], {}),
    (None, {'d/Makefile': (1, 'x:\n\techo x\n')}, ['-s', '-C', 'd'], {}),
    (None, {'d/Makefile': (1, 'x:\n')}, ['-C', 'd'], {}),
    (None, {'d/Makefile': (1, 'x:\n\tfalse\n')}, ['-C', 'd'], {}),
    ('x:\n\t$(MAKE) -C d y\n\t@$(MAKE) -C d y V=2\n', {'d/Makefile': (1, 'y:\n\techo $(MAKELEVEL) \'$(MAKEFLAGS)\' $(V)\n\t@echo "$$MAKEFLAGS" $$MAKELEVEL $$V\n')}, [], {}),
    ('x:\n\t$(MAKE) -C d y\n', {'d/Makefile': (1, 'y:\n\techo $(MAKELEVEL) \'$(MAKEFLAGS)\' $(V)\n\t@echo "$$MAKEFLAGS" $$MAKELEVEL $$V\n\tfalse\n')}, ['-k', 'V=1'], {}),
    ('x:\n\t$(MAKE) -C d y\n', {'d/Makefile': (1, 'y:\n\techo y\n')}, ['-n'], {}),
    ('x:\n\t@$(MAKE) y\ny:\n\t@echo y\n', {}, [], {}),
    ("x:\n\techo '$(MAKEFLAGS)|$(MFLAGS)|$(MAKEOVERRIDES)'\n", {}, ['-ki', 'A=1 2', 'B:=$$x'], {}),
    ("MAKEFLAGS += -s\nx:\n\techo '$(MAKEFLAGS)'\n", {}, [], {}),
    ("MAKEFLAGS += -k\nx: a b\na:\n\tfalse\nb:\n\techo '$(MAKEFLAGS)'\n", {}, [], {}),
    ('MAKEFLAGS += --no-print-directory\nx:\n\t$(MAKE) -C d\n', {'d/Makefile': (1, 'y:\n\t@echo y\n')}, [], {}),
    ('MAKEFLAGS += -rR\nx: a.o\n', {'a.c': 1}, [], {}),
    ('MAKEFLAGS += r\nx: a.o\n', {'a.c': 1}, [], {}),
    ('MAKEOVERRIDES=\nx:\n\t@echo "$$MAKEFLAGS"; $(MAKE) -C d\n', {'d/Makefile': (1, 'y:\n\t@echo y$(V)\n')}, ['V=1'], {}),
    ('unexport MAKEFLAGS\nx:\n\t@echo "$$MAKEFLAGS"\n', {}, ['V=1'], {}),
    ("x:\n\t@echo '$(MAKE) $(MAKE_COMMAND)' $(MAKECMDGOALS)\n", {}, ['x', 'x'], {}),
    ('$(info $(MAKECMDGOALS) $(origin MAKECMDGOALS))\nx:;@:\n', {}, [], {}),
    ('', {'a.c': (1, 'int main(){return 0;}\n')}, ['a.o'], {}),
    ('', {'a.c': (1, 'int main(){return 0;}\n')}, ['a'], {}),
    ('CC=true\nCFLAGS=-O2\nCPPFLAGS=-DX\nLDFLAGS=-L.\nLDLIBS=-lm\n', {'a.c': 1, 'b.c': 2}, ['a', 'b.o'], {}),
    ('prog: a.o b.o\n', {'a.c': (1, 'int main(){return 0;}\n'), 'b.c': (1, 'int b;\n')}, ['CC=true', 'prog'], {}),
    ('prog: a.o b.o\n', {'prog.c': 1, 'a.c': 1, 'b.c': 1}, ['CC=true', 'prog'], {}),
    ('', {'a.s': 1}, ['AS=true', 'a.o'], {}),
    ('', {'a.S': 1}, ['CC=true', 'a.o'], {}),
    ('', {'a.cc': 1}, ['CXX=true', 'a.o'], {}),
    ('', {'a.cpp': 1}, ['CXX=true', 'a'], {}),
    ('', {'a.sh': 1}, ['a'], {}),
    ('', {'a.c': 1, 'a.o': 2}, ['CC=true', 'a'], {}),
    ('.SUFFIXES:\n', {'a.c': 1}, ['a.o'], {}),
    ('.SUFFIXES: .q .r\n.q.r:\n\techo $< $* $@\n', {'a.q': 1}, ['a.r'], {}),
    ('.c.o:\n\techo mine $<\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c\n', {'a.c': 1}, ['a.o'], {}),
    ('', {'a.c': 1}, ['-r', 'a.o'], {}),
    ('a.o: x.h\n', {'a.c': 1, 'x.h': 1}, ['CC=true', 'a.o'], {}),
    ('a.o: x.h\n\n', {'a.c': 100, 'x.h': 1, 'a.o': 50}, ['CC=true', 'a.o'], {}),
    ('.IGNORE: x\nx:\n\tfalse\n', {}, [], {}),
    ('.SILENT: x\nx: y\n\techo x\ny:\n\techo y\n', {}, [], {}),
    ('.POSIX:\nx:\n\tfalse; echo x\n', {}, [], {}),
    ('x: y\n\techo x\ny: z\nz: ;\n', {'x': 1}, [], {}),
    ("x: | y\n\techo x '$|' '$^'\ny:\n\techo y\n", {}, [], {}),
    ('x: | y\n\techo x\n', {'x': 10, 'y': 1}, [], {}),
    ("x: y y z y\n\techo '$^' '$+' '$?'\n", {'y': 1, 'z': 1}, [], {}),
    ("x: ./y y\n\techo '$^'\n", {'y': 1}, [], {}),
    ('%.o: %.c %.h\n\techo 1 $^\n%.o: %.c\n\techo 2 $^\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\n%.o: %.c\n\techo 2 $^\na.h:\n\techo h\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\n%.o: %.c\n\techo 2 $^\nq: a.h\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\n%.o: %.c\n\techo 2 $^\n%.h: %.g\n\techo h $^\n', {'a.c': 1, 'a.g': 1}, ['a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\n%.h: %.g\n\techo h $^\n', {'a.c': 1, 'a.g': 1}, ['a.o'], {}),
    ('%.o: %.c | %.h\n\techo 1 $^ : $|\n%.h: %.g\n\techo h $^\n', {'a.c': 1, 'a.g': 1}, ['a.o'], {}),
    ('%.a: %.b\n\techo a\n%.b: %.c\n\techo b\n%.c: %.d\n\techo c\n%.d: %.e\n\techo d\n', {'x.e': 1}, ['x.a'], {}),
    ('%.a: %.b\n\ttouch $@\n%.b: %.c\n\ttouch $@\n%.c: %.d\n\ttouch $@\n%.d: %.e\n\ttouch $@\n', {'x.e': 1}, ['x.a'], {}),
    ('%.a: %.b\n\ttouch $@\n%.b: %.c\n\ttouch $@\n%.c: %.d\n\ttouch $@\n%.d: %.e\n\ttouch $@\n', {'x.e': 100, 'x.a': 50, 'x.c': 20}, ['x.a'], {}),
    ('%.a: %.b\n\ttouch $@\n%.b: %.c\n\ttouch $@\n%.c: %.d\n\ttouch $@\n%.d: %.e\n\ttouch $@\n', {'x.e': 100, 'x.a': 50, 'x.c': 70}, ['x.a'], {}),
    ('%.a: %.a.b\n\techo a\n%.a.b: %.a\n\techo b\n', {}, ['x.a'], {}),
    ('%: %.x\n\techo any $@\n', {'a.x.x': 1}, ['a'], {}),
    ('%:: %.x\n\techo any $@\n%.c: %.y\n\techo c\n', {'a.c.x': 1}, ['a.c'], {}),
    ('%.o: %.c\n\techo $@ $(@D) $(@F) $(*D) $(*F) $(<D) $(<F)\n', {'d/e/a.c': 1}, ['d/e/a.o'], {}),
    ("a.o: b.c\n%.o: %.c\n\techo '$<' '$^'\n", {'a.c': 1, 'b.c': 1}, ['a.o'], {}),
    ("a.o: b.c\na.o: q | z\nz:\nq:\n%.o: %.c\n\techo '$<' '$^' '$|' '$?'\n", {'a.c': 1, 'b.c': 1}, ['a.o'], {}),
    ("a.o b.o: %.o: %.c\n\techo '$<' '$*'\n", {'a.c': 1, 'b.c': 1}, ['b.o', 'a.o'], {}),
    ("x.tar.gz:\n\techo '$*'\nx.c: y\n\techo '$*' '$<'\ny:\n", {}, ['x.tar.gz', 'x.c'], {}),
    (".SUFFIXES: .tar .gz .tar.gz\nx.tar.gz:\n\techo '$*'\nd/x.gz:\n\techo '$*' '$(*F)'\n", {}, ['x.tar.gz', 'd/x.gz'], {}),
    ('%.o: %.c\n\techo $<\nall: a.o\n', {'a.o': 10}, [], {}),
    ('%.o: %.c\n\techo $<\nall: a.o\n\techo all\n', {'a.o': 10, 'a.c': 5}, [], {}),
    ('a.o:\n%.o: %.c\n\techo $<\n', {'a.c': 5}, [], {}),
    ('a.o: ;\n%.o: %.c\n\techo $<\n', {'a.c': 5}, [], {}),
    ('.PHONY: a.o\na.o:\n%.o: %.c\n\techo $<\n', {'a.c': 5}, [], {}),
    ('.PHONY: a.o\n%.o: %.c\n\techo $<\n', {'a.c': 5}, ['a.o'], {}),
    ('.DEFAULT:\n\techo def $@\nx: y\n', {'y': 1}, ['x'], {}),
    ('.DEFAULT:\n\techo def $@\nx: y\ny: z\nz: ;\n', {}, ['x'], {}),
    ('x: y\n.DEFAULT: ;\n', {}, ['x'], {}),
    (".DEFAULT:\n\techo '$@' '$<' '$^' '$*'\n", {}, ['q', 'r'], {}),
    ('x: FORCE\n\techo x\nFORCE:\n', {'x': 1}, [], {}),
    ("x: y\n\techo x '$?'\ny: FORCE\n\t@:\nFORCE:\n", {'x': 1, 'y': 1}, [], {}),
    ("x: y\n\techo x '$?'\ny: FORCE\nFORCE:\n", {'x': 1, 'y': 3}, [], {}),
    ("x: y\n\techo x '$?'\ny: FORCE\nFORCE:\n", {'x': 10, 'y': 3}, [], {}),
    ("a b &: c\n\techo '$@'; touch a b\nc:\n", {}, ['a', 'b'], {}),
    ("all: b a\na b &: c\n\techo '$@' '$?'; touch a b\nc:\n", {'a': 3, 'b': 5, 'c': 4}, [], {}),
    ('a b &:\n\ttouch a\n', {}, ['a', 'b'], {}),
    (".SECONDEXPANSION:\nV=c\nx: $$(V) $$@.y | $$(<)\n\techo '$^' '$|'\nc x.y:\nV=d\nd:\n\techo d\n", {}, [], {}),
    # a second expansion in a pattern rule: with whose variables, how often, and what counts as a file between
    ('all: a.x\n%.x: src.q ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: src.q ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(info q)src.q ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: %.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$*.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(info $$*)%.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\na.x: V=1\nV=g\n%.x: $$(info p $$@)b.y ; echo x $@\n%.y: $$(info n $$@ $$* $$(V))c.z; echo $@ $(V)\nc.z:;\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nn=0\nall: a.x\n%.x: $$(eval n=$$(n)1)src.$$(n) ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(eval n=5)src.$$(n) ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nn=5\nall: a.x\n%.x: $$(eval m=5)src.$$(n) ; echo x $@\nsrc.%: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\na.x: V=1\nV=g\n%.x: $$(info x $$@ $$(V))%.y ; echo x $@\n%.y: $$(info y $$@ $$(V))%.z ; echo $@\n%.z: $$(info z $$@ $$(V))c ; echo $@\nc:;\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\na.x: V=1\na.y: V=2\nV=g\n%.x: $$(info x $$@ $$(V))%.y ; echo x $@\n%.y: $$(info y $$@ $$(V))%.z ; echo $@\n%.z: $$(info z $$@ $$(V))c ; echo $@\nc:;\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.y: V=3\n%.z: V=4\nV=g\n%.x: $$(info x $$@ $$(V))%.y ; echo x $@\n%.y: $$(info y $$@ $$(V))%.z ; echo $@\n%.z: $$(info z $$@ $$(V))c ; echo $@\nc:;\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(info 1)no ; echo x $@\n%.x: $$(info 2)%.y ; echo x $@\n%.y: $$(info 3)no ; echo y $@\n%.x: $$(info 4)said ; echo x $@\nsaid:\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(info 1)no ; echo x $@\n%.x: $$(info 2)more ; echo x $@\nq: more\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(addprefix d/,%.y) ; echo x $@\nd/%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(addprefix d/,b.y %.y) ; echo x $@\nd/%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(addsuffix .y,a b)%.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(addsuffix .y,a b) %.y c.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: b.y %.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: $$(subst b,b,b.y) %.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\n%.x: b.y | %.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\nP = %.y\n%.x: $$(P) ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nall: a.x\nP = %.y\n%.x: $(P) ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('all: a.x b.y\n%.x: b.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('all: a.x\n%.x: %.y ; echo x $@\n%.y: q.z ; echo $@\n%.z: ; echo $@\n', {}, ['-r'], {}),
    ('all: a.x\n%.x: q.z ; echo x $@\n%.y: ; echo $@\n%.z: %.y ; echo $@\n', {}, ['-r'], {}),
    ('all: a.x\n.INTERMEDIATE: b.y\n%.x: b.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDARY:\nall: a.x\n%.x: b.y ; echo x $@\n%.y: ; echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\n%.x: $$(info x $$* $$@ $$(V))%.y ; @echo $@ $< $(V)\n%.y: $$(info y $$* $$@ $$(V))src ; @echo $@ $< $(V)\nsrc: ; @:\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\n%.x: $$(info x $$* $$@ $$(V))%.y ; @echo $@ $< $(V); touch $@\n%.y: $$(info y $$* $$@ $$(V))%.z ; @echo $@ $< $(V)\n%.z: $$(info z $$* $$@ $$(V))src ; @echo $@ $< $(V)\nsrc: ; @:\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\n%.x: $$(info n $$* $$(V))none.$$(V) ; @echo no\n%.x: $$(info m $$* $$(V))src.$$(V) ; @echo $@ $< $(V)\nsrc.va src.vb: ; @echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\n%.x: $$(info n $$* $$(V))said.$$(V) ; @echo $@ $<\nq: said.va said.vb\nsaid.%: ; @echo made $@ $(V)\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\nf = $(or $(M_$1),$(eval M_$1 := $(V))$(M_$1))\n%.x: d.$$(call f,$$*) ; @echo $@ $<\nd.%: e.$$(call f,$$*) ; @echo $@ $<\ne.%: ; @echo $@ $(V)\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = glob\nall: a.x b.x ; @echo all\na.x: V = va\nb.x: V = vb\n%.x: $$(info n $$* $$(V))nothing ; @echo $@\n', {}, ['-r'], {}),
    ('.SECONDEXPANSION:\nV = global\nW := x\nonce = $(or $(M_$(1)),$(eval M_$(1) := $(V)-$(W))$(info once $(1) in $@ $(V) $(W))$(M_$(1)))\nall: lib bib\n.PHONY: lib bib\nlib: V = libv\nlib: W += libw\nlib: .l/lib ; @echo $@ $(V) $(W)\nbib: V = bibv\nbib: .l/bib\n.l/%: $$(info s $$* V=$$(V) W=$$(W))$$(call once,$$*) ; @echo making $@ $(V) $(W)\nlibv-x bibv-x global-x libw: ; @echo $@ $(V)\n', {}, ['-r'], {}),
    ('all: a.x\n%.x: b.y ; echo x $@; touch $@\n%.y: ; echo $@; touch $@\n', {'a.x': 50}, ['-r'], {}),
    ('all: a.x\n%.x: %.y ; echo x $@; touch $@\n%.y: ; echo $@; touch $@\n', {'a.x': 50}, ['-r'], {}),
    ('all: a.x\n%.x: b.y ; echo x $@; touch $@\n%.y: ; echo $@; touch $@\n', {}, ['-r'], {}),
    (".SECONDEXPANSION:\n%.o: $$*.c $$(addsuffix /q,$$(@D))\n\techo '$^'\n", {'d/a.c': 1, 'd/q': 1}, ['d/a.o'], {}),
    (".SECONDEXPANSION:\n%.o: %.c $$(<) $$(wildcard $$*.h)\n\techo '$^'\n", {'d/a.c': 1, 'd/a.h': 1}, ['d/a.o'], {}),
    ('x: V=1\nx: y\n\techo $(V)\ny:\n\techo y$(V)\n', {}, [], {}),
    ('x: private V=1\nx: y\n\techo $(V)\ny:\n\techo y$(V)\n', {}, [], {}),
    ('x: export V=1\nx:\n\techo $$V\n', {}, [], {}),
    ('%.o: V=pat\n%.o: %.c\n\techo $(V)\n', {'a.c': 1}, ['a.o'], {}),
    ('a%: V=1\nab%: V+=2\nabc: V+=3\nabc:\n\techo $(V)\n', {}, [], {}),
    ('x: y z\ny: V=1\ny: s\nz: V=2\nz: s\ns:\n\techo $(V)\n', {}, [], {}),
    ('x:\n\techo a \\\n\t  b\n\t@echo c; \\\n\techo d\n', {}, [], {}),
    ('define R\necho 1\n@echo 2\nendef\nx:\n\t$(R)\n\t@$(R)\n', {}, [], {}),
    ('.ONESHELL:\nx:\n\t@a=1\n\t@echo $$a\n\t-echo b\n', {}, [], {}),
    ('.ONESHELL:\nx:\n\techo a\n\tfalse\n\techo $$0\n', {}, [], {}),
    ('.ONESHELL:\nSHELL=/bin/bash\n.SHELLFLAGS=-e -c\nx:\n\techo a\n\tfalse\n\techo b\n', {}, [], {}),
    ("x: ; echo '#no'  # yes\n", {}, [], {}),
    ('x:\n\t# comment\n\techo y\n', {}, [], {}),
    ('SHELL=/nope\nx:\n\techo y\n', {}, [], {}),
    ('SHELL=/nope\nx:\n\t-echo y\n\techo z\n', {}, [], {}),
    ('x:\n\tnosuchcmd\n', {}, [], {}),
    ('x:\n\t./nosuchcmd\n', {}, [], {}),
    ('x:\n\tnosuchcmd; true\n', {}, [], {}),
    ('x:\n\t$(error bad)\n', {}, [], {}),
    ('x: y\n\techo x\ny:\n\techo a\n\t$(error bad $@)\n', {}, ['-k'], {}),
    ('x:\n\t$(info i)$(warning w)\n\t@:\n', {}, ['-n'], {}),
    ("x: a b\n\techo '$?'\na b:\n", {'x': 1, 'a': 5, 'b': 5}, ['-W', 'b'], {}),
    ('x: a\n\techo x\na: b\n\techo a\nb:\n', {'x': 1, 'a': 2, 'b': 3}, ['-o', 'a', '-W', 'b'], {}),
    ('.PHONY: x\nx: y\n\techo x\ny:\n\techo y\n', {}, ['-t'], {}),
    ('x: y\ny: z\n\techo\nz:\n', {}, ['-t'], {}),
    ('x:\n\t@echo\n', {}, ['-ts'], {}),
    ('x: y\n\techo x\ny:\n\techo y\n', {'x': 1}, ['-q'], {}),
    ('x: y\n', {}, ['-q'], {}),
    ('x: y\n', {}, ['-qk'], {}),
    ('x:\n\t$(MAKE) y\ny:\n\techo\n', {}, ['-q'], {}),
    ('x:\n', {}, ['-q'], {}),
    ('.IGNORE:\nx: y\n\techo x\ny:\n\tfalse\n', {}, [], {}),
    ('x: y\n\techo x\ny:\n\t-false\n', {}, [], {}),
    ('.SILENT:\nx: y\n\techo x\ny:\n\techo y\n', {}, [], {}),
    ('.SILENT:\nx:\n\techo x\n', {}, ['--no-silent'], {}),
    ("x: .WAIT y .WAIT\n\techo '$^'\ny: ;\n", {}, [], {}),
    ('x: y\n\techo x\ny: | x\n\techo y\n', {}, [], {}),
    ('.x:\n\techo .x\n./y:\n\techo y\n', {}, [], {}),
    ('%.o:\n\techo p\nb:\n\techo b\n', {}, [], {}),
    ('.DEFAULT_GOAL := b\na:\n\techo a\nb:\n\techo b\n', {}, [], {}),
    ('.DEFAULT_GOAL := b c\na:\n\techo a\nb:\n\techo b\n', {}, [], {}),
    ('.DEFAULT_GOAL :=\na:\n\techo a\nb:\n\techo b\n', {}, [], {}),
    ('a:\n\techo a\n', {}, ['./a'], {}),
    ('a: b/../c\n\techo a\nc:\n\techo c\n', {}, [], {}),
    ('d/x: ;\n', {}, ['d//x'], {}),
    ('a/:\n\techo $@\n', {}, [], {}),
    ("x:\n\t@+echo '$(MAKE)'\n\t@$(MAKE) --version >/dev/null && echo ok\n", {}, ['-n'], {}),
    ("x: a.o a.o\n\techo '$^'\n%.o: %.c ; touch $@\n", {'a.c': 1}, [], {}),
    ('x: *.c\n\techo $^\n', {'b.c': 1, 'a.c': 1}, [], {}),
    ('x: *.q\n\techo $^\n', {}, [], {}),
    ("x: y\n\techo '$?'\ny: z\n\techo y\nz:\n", {'x': 1, 'y': 5, 'z': 2}, [], {}),
    ('%.o: %.c %.h\n\techo 1 $^\nq: a.h\n', {'a.c': 1}, ['-r', 'a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\nq: a.h\n', {'a.c': 1}, ['-rk', 'a.o'], {}),
    ('%.o: %.c %.h\n\techo 1 $^\na.o: a.h\n', {'a.c': 1}, ['-r', 'a.o'], {}),
    ('%.o: %.c\n\techo 1 $^\nq: a.c\n', {}, ['-r', 'a.o'], {}),
    ('%.o: %.m\n\techo 1 $^\n%.m: %.z\n\techo 2 $^\nq: a.z\n', {}, ['-r', 'a.o'], {}),
    ('.SUFFIXES:\n%: %.x\n\techo any $@\n', {'a.c.x': 1}, ['a.c'], {}),
    ('%: %.x\n\techo any $@\n', {'a.c.x': 1}, ['-r', 'a.c'], {}),
    ('%: %.x\n\techo any $@\n', {'a.zz.x': 1}, ['a.zz'], {}),
    ('%: %.x\n\techo any $@\n%.zz: %.no\n\techo\n', {'a.zz.x': 1}, ['a.zz'], {}),
    ('.SUFFIXES: .zz\n%: %.x\n\techo any $@\n', {'a.zz.x': 1}, ['a.zz'], {}),
    ('.c.o:\n\techo suf\n%.o: %.c\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c\n.c.o:\n\techo suf\n', {'a.c': 1}, ['a.o'], {}),
    ('%.o: %.c\n\techo pat\n.c.o:\n\techo suf\n', {'a.c': 1}, ['a.o'], {}),
    ('.c.o:\n\techo suf\n%.o: %.c\n\techo pat\n', {'a.c': 1}, ['a.o'], {}),
    ('.c.o:\n', {'a.c': 1}, ['CC=true', 'a.o'], {}),
    ('', {'a.c': 1, 'a.cc': 1, 'a.s': 1}, ['CC=true', 'CXX=true', 'a.o'], {}),
    ('', {'a.y': 1}, ['YACC=true', 'a.c'], {}),
    ('', {'a.l': 1}, ['LEX=true', 'a.c'], {}),
    ('', {'a.y': 1}, ['YACC=true', 'CC=true', 'a.o'], {}),
    ('%.o: %.m\n\tfalse\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1}, ['a.o'], {}),
    ('%.o: %.m\n\tfalse\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1}, ['-k', 'a.o'], {}),
    ('%.o: %.m\n\ttouch $@\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1}, ['-n', 'a.o'], {}),
    ('%.o: %.m\n\ttouch $@\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1}, ['-s', 'a.o'], {}),
    ('%.o: %.m\n\ttouch $@\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1, 'a.m': 4}, ['a.o'], {}),
    ("x: m o\n\techo x '$?'\nm: z\n\ttouch m\n.INTERMEDIATE: m\no:\n", {'x': 5, 'z': 10, 'o': 1}, [], {}),
    ("x: m o\n\techo x '$?'\nm: z\n\ttouch m\n.SECONDARY: m\no:\n", {'x': 5, 'z': 10, 'o': 1}, [], {}),
    ("x: m o\n\techo x '$?'\nm: z\n\ttouch m\n.INTERMEDIATE: m\no:\n", {'x': 5, 'z': 10, 'o': 10}, [], {}),
    ("x: m\n\techo x '$?'\nm: z\n\ttouch m\n.SECONDARY:\n", {'x': 5, 'z': 10}, [], {}),
    ("x: m\n\techo x '$?'\nm: z\n\ttouch m\n.SECONDARY:\n", {'x': 5, 'z': 1}, [], {}),
    ('all: x y\nx: m\n\ttouch x\ny: m\n\ttouch y\nm: z\n\ttouch m\n.INTERMEDIATE: m\n', {'x': 5, 'z': 10, 'y': 20}, [], {}),
    ('x: m\n\techo x\nm:\n\ttouch m\n.INTERMEDIATE: m\n', {'x': 5}, [], {}),
    ('.INTERMEDIATE: m\nm: z\n\ttouch m\n', {'z': 1}, ['m'], {}),
    ('%.o: %.m\n\ttouch $@\n%.m: %.z\n\t@cp $< $@\n', {'a.z': 1}, ['a.m', 'a.o'], {}),
    ("x: a b\n\techo '$?'\n", {'x': 1, 'a': 2, 'b': 3}, ['-B'], {}),
    ("x: a b\n\techo '$?'\na:\n\techo a\n", {'x': 1, 'a': 2, 'b': 3}, ['-B'], {}),
    ("x: y\n\techo x '$?'\n.PHONY: y\ny:\n\techo y\n", {'x': 1, 'y': 5}, [], {}),
    ("x: y\n\techo x '$?'\n.PHONY: y\n", {'x': 1, 'y': 5}, [], {}),
    ("x: | y\n\techo x '$?'\n.PHONY: y\ny:\n\techo y\n", {'x': 1, 'y': 5}, [], {}),
    ("x: y\n\techo x '$?'\n.PHONY: y\ny:\n", {}, ['-n'], {}),
    ("x: y\n\techo x '$?'\ny: z\n\t$(E)\nz:\n", {'x': 1, 'y': 5, 'z': 2}, [], {}),
    ("x: y\n\techo x '$?'\ny: z\n\t@touch y\nz:\n", {'x': 1, 'y': 5, 'z': 2}, [], {}),
    ("x: y\n\techo x '$?'\ny: z\n\ttouch y\nz:\n", {'x': 1, 'y': 5, 'z': 2}, ['-n'], {}),
    ("x: y\n\techo x '$?'\ny: z\n\t$(E)\nz:\n", {'x': 1, 'y': 5, 'z': 2}, ['-n'], {}),
    ('x: z\n\t+echo p\n', {'z': 1}, ['-t'], {}),
    ('x: z\n', {'z': 1}, ['-t'], {}),
    ('x: z ;\n', {'z': 1}, ['-t'], {}),
    ('x: z\n\t$(E)\n', {'z': 1}, ['-t'], {}),
    ("a b &: c\n\techo '$@' '$?'; touch a b\nc:\n", {'a': 3, 'b': 5, 'c': 4}, ['a'], {}),
    ("a b &: c\n\techo '$@' '$?'; touch a b\nc:\n", {'a': 3, 'c': 4}, ['a'], {}),
    ("%.a %.b: %.c\n\techo '$@' '$?'; touch $*.a $*.b\n", {'x.a': 3, 'x.b': 5, 'x.c': 4}, ['x.a'], {}),
    ("%.a %.b: %.c\n\techo '$@' '$?'; touch $*.a $*.b\n", {'x.a': 3, 'x.c': 4}, ['x.a'], {}),
    ("all: x.a x.b\n%.a %.b: %.c\n\techo '$@' '$?'; touch $*.a $*.b\n", {'x.a': 3, 'x.c': 4}, [], {}),
    ("%.a %.b: %.c\n\techo '$@'\n", {'x.c': 4}, ['x.a', 'x.b'], {}),
    (None, {'d/Makefile': (1, '$(info I)\nx:\n\techo x\n')}, ['-w', '-s', '-C', 'd'], {}),
    (None, {'Makefile': (1, '$(info I)\nx:\n\techo $(MAKEFLAGS)\n')}, ['-w'], {}),
    (None, {'d/Makefile': (1, '$(info I)\n$(error e)\n')}, ['-C', 'd'], {}),
    (None, {'d/Makefile': (1, 'x:\n\t@echo "$$MAKEFLAGS"\n')}, ['-C', 'd'], {}),
    (None, {'d/e/Makefile': (1, 'x:;@pwd\n')}, ['-C', 'd', '-C', 'e'], {}),
    (None, {'a.mk': (1, 'x:;@echo $(MAKEFILE_LIST)\n'), 'b.mk': (1, 'y:;@echo\n')}, ['-f', 'a.mk', '-f', 'b.mk'], {}),
    (None, {}, ['-f', 'no.mk'], {}),
    (None, {'d/Makefile': (1, 'x:\n')}, ['-C', 'd', 'q'], {}),
    ("a.o: a.c\n\techo '$*'\n", {'a.c': 1}, ['-r'], {}),
    ("x: -lzz\n\techo '$^'\n", {'libzz.a': 1}, [], {}),
    ("x: -lzz\n\techo '$^'\n", {}, [], {}),
    ("VPATH=q\nx: -lzz\n\techo '$^'\n", {'q/libzz.so': 1}, [], {}),
    ('x: a b\na:\n\t-false\nb: nope\n', {}, ['-k'], {}),
    ('all: a b\n\techo all\na: nope\n\techo a\nb: nope\n\techo b\n', {}, ['-k'], {}),
    ('x: y\n\techo x\ny: x\n\techo y\nz: y\n\techo z\n', {}, ['z'], {}),
    ('a: b c\nb: c\n\techo b\nc: b\n\techo c\n', {}, [], {}),
    ('.DELETE_ON_ERROR:\nx:\n\tfalse\n', {'x': 100}, ['-B'], {}),
    ('.DELETE_ON_ERROR:\nx y &:\n\ttouch x y; false\n', {}, [], {}),
    ('export V=1\nx:\n\t@echo $$V $(V)\n', {}, ['V=2'], {}),
    ('x: V=3\nx:\n\t@echo $$V $(V)\n', {}, ['V=2'], {}),
    ('x: override V=3\nx:\n\t@echo $$V $(V)\n', {}, ['V=2'], {}),
    ('x:\n\techo $(V)\n', {}, ['-e'], {'V': 'env'}),
    ('V=f\nx:\n\techo $(V)\n', {}, ['-e'], {'V': 'env'}),
    ('x:\n\techo \'a  b\' "c d" e\\ f\n\techo a;echo b\n\ttrue\n\tcd /; pwd\n\texit 0\n\t: a\n\tset -x\n\ttest -f no\n', {}, [], {}),
    ('x:\n\tA=1 env | grep ^A=\n\t[ -f Makefile ]\n\tfalse || echo x\n\t! true\n', {}, [], {}),
    ('.PHONY: x\nx: ;\n', {}, [], {}),
    ('.PHONY: x\nx:\n\t$(E)\n', {}, [], {}),
    ('.PHONY: x\nx: y\n\t$(E)\ny: ; echo y\n', {}, ['x', 'x'], {}),
    ('x:\n\techo x\n', {}, ['-sn'], {}),
    ('x: y\ny:\n\techo y\n', {}, ['-n', 'x', 'y'], {}),
    ('x: y\n\techo x\ny:\n\techo y\n', {'x': 1, 'y': 2}, ['-W', 'y'], {}),
    ('x: y\n\techo x\ny:\n\techo y\n', {'x': 1, 'y': 2}, ['-n', '-W', 'y'], {}),
    ('x: y\n\techo x\ny:\n\techo y\n', {'x': 1}, ['-o', 'y'], {}),
    ("x: y z\n\techo '$?'\n", {'x': 10, 'y': 2, 'z': 1}, ['-o', 'y'], {}),
    ('all: a b\na: c\n\techo a\nb: c\n\techo b\nc:\n\tfalse\n', {}, ['-k'], {}),
    ('a b:\n\tfalse\n', {}, ['-k', 'a', 'b'], {}),
    ('a b:\n\tfalse\n', {}, ['a', 'b'], {}),
    ('a: b\nb:\n\tfalse\n', {}, ['-S', 'a'], {}),
    ('a b: ; echo $@\n', {}, ['b', 'a', 'b'], {}),
    ('b:: c\n\techo 1; touch b\nb:: d\n\techo 2\n', {'b': 10, 'c': 5, 'd': 4}, [], {}),
    ('b:: c\n\techo 1; touch b\nb:: d\n\techo 2\n', {'b': 10, 'c': 5, 'd': 40}, [], {}),
    ('b:: c\n\techo 1\nb:: d\n\techo 2\n', {'b': 10, 'c': 15, 'd': 4}, [], {}),
    ('b::\n\techo 1\nb::\n\tfalse\nb::\n\techo 3\n', {}, [], {}),
    ('b:: c\n\techo 1; touch b\nb:: d\n\techo 2 $?\n', {'c': 5, 'd': 4}, [], {}),
    ('b:: c\n\techo 1; touch b\nb:: d e\n\techo 2 $?\nb:: c\n\techo 3 $?\ne:\n\techo e\n', {'c': 5, 'd': 4}, ['-j2'], {}),
    ('b:: c\n\ttouch b\nb:: d\n\techo 2 $?\n', {'c': 5, 'd': 4}, ['-n'], {}),
    ('x: b\n\techo x\nb::\nb:: y\n\techo b\n', {'b': 4, 'y': 10, 'x': 1}, [], {}),
    ('b:: ; echo 1\nb:: ; echo 2\n', {}, ['-q'], {}),
    ("x: V:=1\nx: y z\ny: V+=2\ny z: ; echo '$@ $(V)'\nV=0\n", {}, [], {}),
    ('x: V?=1\nx: ; echo $(V)\n', {}, [], {'V': 'e'}),
    ('%.o: V:=$(shell echo s)\na.o: ; echo $(V)\n', {}, [], {}),
    ('%.o: V?=p\na.o: V=t\na.o: ; echo $(V)\n', {}, [], {}),
    ('x: CFLAGS+=-g\nCFLAGS=-O\nx: a.o ; echo $(CFLAGS)\na.o: ; echo $(CFLAGS)\n', {}, ['CFLAGS=-W'], {}),
    ('x: override CFLAGS+=-g\nCFLAGS=-O\nx: a.o ; echo $(CFLAGS)\na.o: ; echo $(CFLAGS)\n', {}, ['CFLAGS=-W'], {}),
    ('x: A=$(B)\nx: B=b\nx: ; echo $(A)\n', {}, [], {}),
    ('export A\nx: A=1\nx: y ; echo $$A\ny: ; echo $$A\n', {}, [], {}),
    ('x: SHELL=/bin/bash\nx: ; echo $${BASH_VERSION:+b}\n', {}, [], {}),
    ("a%: V=1\nb: ab ; echo '$(V)'\nab: c ; echo '$(V)'\nc: ; echo '$(V)'\n", {}, [], {}),
    ('x:\n\t@\n\t-\n\t+\n', {}, [], {}),
    ('x:\n\t@echo a\n\n\t@echo b\n# c\n\t@echo d\n', {}, [], {}),
    ('x: ; @echo a \\\n  b\n', {}, [], {}),
    ("x:\n\t@echo 'a\\\n\tb'\n", {}, [], {}),
    ('x:\n\t@-false\n\t-@false\n\t-exit 7\n', {}, [], {}),
    ('x:\n\t-@+echo hi\n', {}, ['-n'], {}),
    ('x:\n\t@echo $(@F) $@ $(notdir $@)\n', {}, ['MAKEFLAGS=', 'x'], {}),
    ("vpath %.h i\nvpath %.c s\na.o: a.c a.h ; echo '$^'\n", {'i/a.h': 1, 's/a.c': 2}, [], {}),
    ("VPATH=s:t\nx: a b ; echo '$^' '$(^D)' '$(^F)'\n", {'s/a': 1, 't/b': 2, 't/a': 3}, [], {}),
    ('VPATH=s\nall: a.o\n%.o: %.c ; echo $< $@; touch $@\n', {'s/a.c': 10, 's/a.o': 5}, [], {}),
    ('VPATH=s\nall: a.o\n%.o: %.c ; echo $< $@; touch $@\n', {'s/a.c': 1, 's/a.o': 5}, [], {}),
    ("VPATH=s\nx: a ; echo '$<'\na: ; echo mk\n", {'s/a': 1}, [], {}),
    (".PHONY: a\nVPATH=s\nx: a ; echo '$<'\na: ; echo mk\n", {'s/a': 1}, [], {}),
    ('%.a: %.b ; cp $< $@\n%.b: %.c ; cp $< $@\nall: x.a y.a\n', {'x.c': 1, 'y.c': 1, 'y.b': 1}, [], {}),
    ('%.a: %.b ; cp $< $@\n%.b: %.c ; cp $< $@\nall: x.a\n', {'x.c': 1, 'x.a': 5, 'x.b': 3}, [], {}),
    ('%.a: %.b q ; cp $< $@\n%.b: %.c ; cp $< $@\nall: x.a\nq:\n', {'x.c': 9, 'x.a': 5, 'q': 3}, [], {}),
    ('%.a: %.b\n\tfalse\n%.b: %.c ; cp $< $@\nall: x.a z\nz: ; echo z\n', {'x.c': 9}, ['-k'], {}),
    ('%.a: %.b ; cp $< $@\n%.b: ; echo b > $@\nall: x.a\n', {}, [], {}),
    ('%.a: %.b ; cp $< $@\n%.b:: ; echo b > $@\nall: x.a\n', {}, [], {}),
    ('%.a:: %.b ; cp $< $@\n%.b: %.c ; cp $< $@\nall: x.a\n', {'x.c': 1}, [], {}),
    ("%.o: %.c %.d\n\techo '$^'\n%.d: %.c\n\techo d\na.o:\n", {'a.c': 1}, ['a.o'], {}),
    ("d/%.o: %.c ; echo '$<' '$*' '$@'\n", {'a.c': 1}, ['d/a.o'], {}),
    ("%.o: s/%.c ; echo '$<' '$*' '$@'\n", {'d/s/a.c': 1, 's/d/a.c': 2, 's/a.c': 1}, ['d/a.o', 'a.o'], {}),
    ("%/x.o: %/x.c ; echo '$<' '$*' '$@'\n", {'d/e/x.c': 1}, ['d/e/x.o'], {}),
    ("lib%.so: %.o ; echo '$<' '$*' '$(*D)' '$(@D)'\n", {'d/a.o': 1}, ['d/liba.so'], {}),
    ("%.x %.y: %.z ; echo '$@'; touch $*.x $*.y\nall: a.x a.y b.y\n", {'a.z': 1, 'b.z': 1}, [], {}),
    ("%.x %.y: %.z ; echo '$@'; touch $*.x\nall: a.x\n", {'a.z': 1, 'b.z': 1}, [], {}),
    ('.DELETE_ON_ERROR:\nall: x y\nx: ; echo 1 > x; exit 2\ny: ; echo y\n', {}, ['-k'], {}),
    ('.DELETE_ON_ERROR:\nx: ; echo 1 > x; kill -9 $$$$\n', {}, [], {}),
    ('.DELETE_ON_ERROR:\n%.a %.b: ; touch $*.a $*.b; false\n', {}, ['q.a'], {}),
    ('.PRECIOUS: x\n.DELETE_ON_ERROR:\nx: ; echo 1 > x; exit 2\n', {}, [], {}),
    ('.DELETE_ON_ERROR:\nx: ; -echo 1 > x; exit 2\n', {}, [], {}),
    ('include g.mk\nall: ; echo $(V)\ng.mk: ; echo V=1 > g.mk\n', {}, [], {}),
    ('-include g.mk\nall: ; echo $(V)\n', {}, [], {}),
    ('include g.mk\nall: ; echo $(V)\n%.mk: %.in ; cp $< $@\n', {'g.in': (1, 'V=7\n')}, [], {}),
    ('include g.mk\nall: ; echo $(V)\n%.mk: %.in ; cp $< $@\n', {'g.in': (1, 'V=7\n')}, ['-n'], {}),
    ('include g.mk\nall: ; echo $(V)\n', {}, [], {}),
    ("-include a.d\na.o: a.c ; echo cc; touch a.o\na.d: a.c ; echo 'a.o: h' > a.d; echo d\n", {'a.c': 4, 'h': 1, 'a.o': 2}, [], {}),
    ('all: ; @echo $(MAKE_RESTARTS)\ninclude x\nx: ; touch x\n', {}, [], {}),
    ('all: ; @echo $(MAKE_RESTARTS)\ninclude x\nx: ; touch x\n', {'x': (10, '')}, ['-B'], {}),
    ('define P\n$(1): ; @echo $(1) $$@ $(2)\nendef\n$(foreach t,a b,$(eval $(call P,$t,q)))\nall: a b\n', {}, ['all'], {}),
    ('a: ; $(eval X=5) echo $(X)\nb: ; echo $(X)\nall: a b\n', {}, ['all'], {}),
    ('x: ; echo "a$$b" \'c  d\' `echo e` $$(echo f) *.q\n', {'z.q': 1}, [], {}),
    ("x: ; @printf '%s\\n' a b\n", {}, [], {}),
    ('x: ; ls -1 no 2>/dev/null || echo no\n', {}, [], {}),
    ("x:\n\tfoo=1; echo $$foo\n\tX=2 env | grep '^X'\n", {}, [], {}),
    ('x: ; echo a=b c%d e:f g,h +i @j -k\n', {}, [], {}),
    ('x: ; echo ~ | wc -l\n', {}, [], {}),
    ('x: ; :\n', {}, [], {}),
    ('x:\n\t/bin/echo hi\n\ttest a = a\n\ttest a = b\n', {}, [], {}),
    ('x: ; true &\n', {}, [], {}),
    ('x: ; echo -n a; echo\n', {}, [], {}),
    ("x: ; echo -e 'a'\n", {}, [], {}),
    ('x: ; echo a\\b\n', {}, [], {}),
    ('x: ; $(MAKE) -f b.mk $(MAKECMDGOALS)\n', {'b.mk': (1, "x: ; @echo $(MAKELEVEL) $(origin V) $(V) '$(MAKEFLAGS)' '$(MAKEOVERRIDES)'\n")}, ['x', 'V=a b', '-s'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; exit 3\n')}, [], {}),
    ('x: ; +$(MAKE) -f b.mk\ny: ; echo y\nall: x y\n', {'b.mk': (1, 'y: ; exit 3\n')}, ['-k', 'all'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; echo y\n')}, ['-s'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; echo y\n')}, ['-w'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; echo y\n')}, ['-t'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; echo y\n'), 'y': 1}, ['-q'], {}),
    ('x: ; $(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; echo y\n')}, ['-B'], {}),
    ('x: ; @$(MAKE) -f b.mk\n', {'b.mk': (1, 'y: ; @echo $${MAKEFLAGS}; echo $(MFLAGS)\n')}, ['-k', '--no-print-directory'], {}),
    ("x: ; @echo '$(MAKEFLAGS)'\n", {}, ['-krB', '--no-print-directory'], {}),
    ("x: ; @echo '$(MAKEFLAGS)'\n", {}, ['-I', 'q', '--warn-undefined-variables'], {}),
    ('x: ; @echo $(V)$(W)\n', {}, ['--eval', 'V=1', '--eval=W=2'], {}),
    ('x: ; @echo $(NOPE)\n', {}, ['--warn-undefined-variables'], {}),
    ('x: y\ny: ; @echo $(V)\n', {}, ['V+=1', 'V=2', 'V+=3'], {}),
    ("a: a b\n\techo '$^'\nb:\n", {}, [], {}),
    ("a: b\nb: c d\nc: a\nd: b ; echo '$^'\n", {}, [], {}),
    ('a: | a\n\techo a\n', {}, [], {}),
    ('%.x: %.x\n\techo $@\n', {}, ['q.x'], {}),
    ("%.x %.y: %.z ; echo '$@'; touch $*.x\nall: a.x\n", {'a.z': 1, 'a.y': 5}, [], {}),
    ("%.x %.y: %.z ; echo '$@'; touch $*.x\nall: a.x\n", {'a.z': 3, 'a.x': 7, 'a.y': 1}, [], {}),
    ("%.x %.y: %.z ; echo '$@'; touch $*.x\nall: a.x\n", {'a.z': 3, 'a.x': 7, 'a.y': 10}, [], {}),
    ("%.x %.y: %.z ; echo '$@'\nall: a.x\n", {'a.z': 3, 'a.x': 7, 'a.y': 10}, [], {}),
    ("%.x %.y: %.z ; echo '$@'\nall: a.x\n", {'a.z': 3, 'a.x': 7}, [], {}),
    ("x: ; echo '\\n'\n", {}, [], {}),
    ('x: ; echo \'a\\b\' "c"d\n', {}, [], {}),
    ('x: ; echo "a\\b"\n', {}, [], {}),
    ('x: ; echo -e a\\\\tb\n', {}, [], {}),
    ('x: ; echo \'\' "" a\n', {}, [], {}),
    ("x: ; 'echo' -e a\n", {}, [], {}),
    ('x: ; echo -e a#b\n', {}, [], {}),
    ('x: ; echo -e #b\n', {}, [], {}),
    ('x: ; echo -e a!b\n', {}, [], {}),
    ('x: ; echo -e a~b ~\n', {}, [], {}),
    ('x: ; echo -e ~ \n', {}, [], {}),
    ('x: ; echo -e a^b\n', {}, [], {}),
    ('x: ; echo -e a=b\n', {}, [], {}),
    ('x: ; echo -e {a,b}\n', {}, [], {}),
    ('x: ; echo -e a[b]\n', {}, [], {}),
    ('x: ; echo -e a?b\n', {}, [], {}),
    ('x: ; echo\t-e a\n', {}, [], {}),
    ("x: ; echo -e '$$a'\n", {}, [], {}),
    ('x: ; echo -e "$$a"\n', {}, [], {}),
    ('x: ; echo -e \'a"b\' "a\'b"\n', {}, [], {}),
    ('x: ; echo -e "a!"\n', {}, [], {}),
    ('x: ; V=1 echo -e a\n', {}, [], {}),
    ('x: ; echo -e a%b @c\n', {}, [], {}),
    ('x: ; echo -e Ã©\n', {}, [], {}),
    ('x: ; echo -e a \\\n b\n', {}, [], {}),
    ("x: ; echo -e 'a \\\n b'\n", {}, [], {}),
    ('x: ; echo -e a\'b\'c"d"\n', {}, [], {}),
    ('x: ; exec echo -e a\n', {}, [], {}),
    ('x: ; echo -e a b=c\n', {}, [], {}),
    ('x: ; command echo a\n', {}, [], {}),
    ("a b&: c\n\techo '$@' '$^' '$+' '$?'\nb: d\na: e\n", {'c': 1, 'd': 1, 'e': 1}, [], {}),
    ("a b&: c\n\techo '$@' '$^' '$+' '$?'\nb: d\na: e\n", {'c': 1, 'd': 1, 'e': 1}, ['b'], {}),
    ("a b&: c\n\techo '$@' '$^' '$+' '$?'\nb: d\na: e\n", {'c': 10, 'd': 1, 'e': 10, 'a': 5, 'b': 5}, [], {}),
    ("a b&: c\n\techo '$@' '$^' '$+' '$?'\nb: d\na: e\nd: ; echo d\ne: ; echo e\nc: ; echo c\n", {}, [], {}),
    # what the others need is taken from the last to the first, and in groups of patterns too
    ("all: b\na b c d &: x y ; @echo '$@' '$^'\na: z\nb: w\nc: v\nd: u\nx y z w v u: ; @echo '$@'\n", {}, [], {}),
    ("all: b\na b c a &: x y ; @echo '$@' '$^'\nc: w\na: v\nx y z w v u: ; @echo '$@'\n", {}, [], {}),
    ("all: q.k2\n%.k1 %.k2 %.k3 %.k4: x y ; @echo '$@' '$^'\nq.k1: z\nq.k2: w\nq.k3: v\nq.k4: u\n"
     "x y z w v u: ; @echo '$@'\n", {}, [], {}),
    ("all: q.k2\n%.k1 %.k2: %.x ; @echo '$@' '$^'\n%.x: ; @echo '$@'\nq.k1: q.z | q.y\nq.z q.y: ; @echo '$@'\n",
     {}, [], {}),
    ("all: q.k2\n%.k1 %.k2: x ; @echo '$@' '$^'\nq.k1: nothere\nx: ; @echo '$@'\n", {}, [], {}),
    ('.DELETE_ON_ERROR:\nall: b\na b c d &:\n\ttouch a b c d; false\n', {}, [], {}),
    # where the names begin that only have to be there first, also when a variable has the mark
    (".SECONDEXPANSION:\nall: a.x\n%.x: $$(info p)%.yy | b.yy ; @echo $@ '$^' '$|'\n%.yy: ; @echo $@\n", {}, [], {}),
    (".SECONDEXPANSION:\nB=|\nall: a.x\n%.x: $$(info p)%.yy $$B b.yy ; @echo $@ '$^' '$|'\n%.yy: ; @echo $@\n", {}, [], {}),
    (".SECONDEXPANSION:\nall: a.x\n%.x: $$(info p)%.yy| b.yy c.yy ; @echo $@ '$^' '$|'\n%.yy: ; @echo $@\n", {}, [], {}),
    (".SECONDEXPANSION:\nB=c.yy | d.yy\nall: a.x\n%.x: $$(info p)%.yy $$B b.yy ; @echo $@ '$^' '$|'\n%.yy: ; @echo $@\n", {}, [], {}),
    # search paths that name a directory often, and one that a recipe changes
    ("$(shell mkdir -p d1 d2; echo > d1/f.q; echo > d2/f.q; echo > d2/g.q; echo > d2/h.w)\nvpath %.q d1:d1:d2:d1\nvpath %.w d2\n"
     "all: f.q g.q h.w ; @echo $^\n", {}, [], {}),
    ("$(shell mkdir -p d1 d2; echo > d1/f.q; echo > d2/g.q)\nvpath %.q d1\nall: one two ; @echo $@\n"
     "one: f.q ; @echo $@ $^ $(eval vpath)$(eval vpath %.q d2)\ntwo: g.q ; @echo $@ $^\n", {}, [], {}),
    ("$(shell mkdir -p d1 d2; echo > d1/f.q; echo > d2/g.q)\nVPATH = d1 d1 : d1:d2 d2\nall: f.q g.q ; @echo $@ $^\n", {}, [], {}),
    ("$(shell mkdir -p d1 d2; echo > d1/f.q; echo > d2/f.q; echo > d2/g.q)\nvpath g% d1\nvpath f% d2\nvpath % d1\nvpath % d2\n"
     "all: f.q g.q ; @echo $@ $^\n", {}, [], {}),
    # the targets of one rule share its prerequisites until one of them gets more
    ("all: a b\na b: x y ; @echo '$@' '$^'\na: z\nb: w\nx y z w: ; @echo '$@'\n", {}, [], {}),
    ("all: a b\na: z\nb: w\na b: x y ; @echo '$@' '$^'\na b: v\na: u\nx y z w v u: ; @echo '$@'\n", {}, [], {}),
    ("all: a b\na a b: x y ; @echo '$@' '$^'\na: z\nx y z: ; @echo '$@'\n", {}, [], {}),
    ("all: a b\na b:: x ; @echo one '$@' '$^'\na:: y ; @echo two '$@' '$^'\nb:: z ; @echo three '$@' '$^'\n"
     "x y z: ; @echo '$@'\n", {}, [], {}),
    ("all: a b\n%.x: %.y | %.z\n\techo '$^' '$|'\n%.y: ; echo y\n%.z: ; echo z\nq.x: r s | t\nr s t: ; echo $@\nall: q.x\na b:\n", {}, [], {}),
    ('.SILENT: x\nx: ; -false\n', {}, [], {}),
    ('x: ; @-false\n', {}, ['-s'], {}),
    ('x: y ; echo\ny: ; -false\n', {}, ['-s'], {}),
    ('a: b c ; echo a\nb: ; echo b > c\nc: ; echo c\n', {'c': 5}, [], {}),
    ("a: b c ; echo a '$?'\nb: ; echo b > c\nc:\n", {'c': 5, 'a': 3}, [], {}),
    ('x: ; @:\n', {}, ['-w'], {}),
    ('x: ; @true\n', {}, ['-w'], {}),
    ('$(warning w)\nx: ; @:\n', {}, ['-w'], {}),
    ('x: ; @: a\n', {}, ['-w'], {}),
    ('x: ;\n', {}, ['-w'], {}),
    ('x: y\n', {}, ['-w'], {}),
    ('x: ; $(MAKE) y\ny: ; @:\n', {}, [], {}),
    (".POSIX:\nx: ; @echo '$(CC) $(CFLAGS) $(FC) $(FFLAGS) $(AR) $(ARFLAGS) $(.SHELLFLAGS) $(LDFLAGS) $(YACC) $(LEX) $(LFLAGS) $(CXX) $(SHELL)'\n", {}, [], {}),
    (".POSIX:\nCC=z\nx: ; @echo '$(CC) $(CFLAGS)'\n", {}, [], {}),
    ("CC=z\nCFLAGS=1\n.POSIX:\nx: ; @echo '$(CC) $(CFLAGS)'\n", {}, [], {}),
    (".POSIX:\nx: ; @echo '$(CC) $(origin CC)'\n", {}, [], {'CC': 'e'}),
    (None, {'d/Makefile': (1, 'x: ; @:\n')}, ['-C', 'd'], {}),
    ('x: ; @$(MAKE) -C d\n', {'d/Makefile': (1, 'x:\n')}, [], {}),
    ('.SECONDARY:\nall: x\nx: nope ; echo x\n', {'x': 3}, [], {}),
    ('.SECONDARY:\nall: x\nx: nope ; echo x\n', {}, [], {}),
    ('.SECONDARY: nope\nall: x\nx: nope ; echo x\n', {'x': 3}, [], {}),
    ('.INTERMEDIATE: nope\nall: x\nx: nope ; echo x\n', {'x': 3}, [], {}),
    ('a.o: a.c gone.h ; touch a.o\ngone.h:\n', {'a.c': 9, 'a.o': 5}, [], {}),
    ('a.o: a.c gone.h ; touch a.o\n', {'a.c': 9, 'a.o': 5}, [], {}),
    ('-include a.d\na.o: a.c ; touch a.o\n', {'a.c': 9, 'a.o': 5, 'a.d': (4, 'a.o: a.c gone.h h.h\ngone.h:\nh.h:\n'), 'h.h': 8}, [], {}),
    ("%.o: %.c ; echo '$@' '$*'\n", {'.c': 1}, ['-r', '.o'], {}),
    ('%.a: %.b ; cp $< $@\n%: %.x ; cp $< $@\n', {'a.b.x': 1}, ['-r', 'a.a'], {}),
    ('%.a: %.b ; cp $< $@\n%:: %.x ; cp $< $@\n', {'a.b.x': 1}, ['-r', 'a.a'], {}),
    ('%.a: %.a.a ; echo $@\n', {'x.a.a.a': 1}, ['-r', 'x.a'], {}),
    ('.INTERMEDIATE: a.h\na.o: a.h\n%.o: %.h ; echo 1\n%.o: %.c ; echo 2\n', {'a.c': 1, 'a.o': 5}, ['-r', 'a.o'], {}),
    ('a.o: a.h\n%.o: %.h ; echo 1\n%.o: %.c ; echo 2\n', {'a.c': 1, 'a.o': 5}, ['-rk', 'a.o'], {}),
    ('%.zz: %.no\n%: %.x ; echo any $@\n', {'a.zz.x': 1}, ['-r', 'a.zz'], {}),
    ("VPATH = s\nx: a ; echo '$<'\n", {'a': 9, 's/a': 1}, [], {}),
    ('%.o: %.m ; cp $< $@\n%.m: %.z ; cp $< $@\n', {'a.z': 1}, ['a.o', 'a.m'], {}),
    ('x: m ; echo x\nm: ; echo m\n.PHONY: m\n.INTERMEDIATE: m\n', {'x': 5}, [], {}),
    ('x: m ; echo x\nm: z ; touch m\n.INTERMEDIATE: m\n', {'x': 10, 'm': 5, 'z': 1}, [], {}),
    ('a: ; echo\n', {}, ['-q', 'a', 'b'], {}),
    ('a: ; echo\nb: ; @echo\n', {}, ['-q', 'b', 'a'], {}),
    ('B = $(shell echo 1)\nexport A = $(B)\nx: ; echo $$A $(B)\n', {}, [], {}),
    ('B = $(shell echo 1$$A)\nexport A = $(B)\nx: ; echo $$A $(B)\n', {}, [], {'A': 'e'}),
    ('A = $(shell echo $$A.)\nexport A\nx: ; echo $$A\n', {}, [], {'A': 'e'}),
    ('MAKEFLAGS += -k\nx: a b\na: ; false\nb: ; echo b\n', {}, ['-S'], {}),
    ('a: b ; echo a\nb: F ; $(MAKE) c\nc: ; echo c\nF:\n', {'a': 1, 'b': 5, 'c': 5}, ['-q'], {}),
    ('a: b ; echo a\nb: F ; $(MAKE) c\nc: ; echo c\nF:\n', {'a': 1, 'b': 5, 'c': 5}, ['-n'], {}),
    ('a: b ; echo a\nb: F ; $(MAKE) c\nc: ; echo c\nF:\n', {'a': 1, 'b': 5, 'c': 5}, [], {}),
    ("x: ; @$(MAKE) y z; echo $$?\ny: ; @echo $(MAKELEVEL) '$(MAKEFLAGS)' '$(MFLAGS)'\nz: ; false\n", {}, [], {}),
    ('x: ; @$(MAKE) y\ny: ; @$(MAKE) z\nz: ; @echo $(MAKELEVEL)\n', {}, ['-s'], {}),
    ('x: ; @$(MAKE) y\ny: ; @$(MAKE) z\nz: ; @echo $(MAKELEVEL)\n', {}, ['--no-print-directory', 'V=1'], {}),
    ("x: ; +@$(MAKE) y V=3 W=$$HOME\ny: ; @echo '$(V) $(W) $(MAKEOVERRIDES)' '$(MAKEFLAGS)'\n", {}, ['V=1 2', 'U=$$(X)'], {}),
    ("x: ; $(MAKE) y\ny: a.o\n\techo '$?'\na.o: ; echo o\n", {}, ['-n'], {}),
    ("x: ; $(MAKE) y\ny: a.o\n\techo '$?'\na.o: ; echo o\n", {'y': 1, 'a.o': 5}, ['-W', 'a.o'], {}),
    ('x: ; $(MAKE) -C d; $(MAKE) -C d\n', {'d/Makefile': (1, 'f: ; touch f\n')}, [], {}),
    ('x: ; -$(MAKE) nope\n\t@echo after\n', {}, [], {}),
    ('x: ; $(MAKE) -k y\ny: a b\na: ; false\nb: ; echo b\n', {}, [], {}),
    ('export V = 1\nx: ; @$(MAKE) y\ny: ; @echo $(V) $(origin V)\n', {}, [], {}),
    ('x: ; @$(MAKE) y\ny: ; @echo $(V) $(origin V)\n', {}, ['-e'], {'V': 'out'}),
    ('MAKEFLAGS += -k\nx: ; @$(MAKE) y\ny: a b\na: ; false\nb: ; echo b\n', {}, [], {}),
    ("MAKEFLAGS += -rR\nx: ; @$(MAKE) y\ny: ; @echo '$(MAKEFLAGS)' $(origin CC)\n", {}, [], {}),
    # regressions: global private, target unexport, != side effect once, multi-rule SECONDEXPANSION,
    # MAKEFLAGS --no-print-directory / -r / -R, --eval diagnostics, Permission denied
    ("private P = secret\nX = $(P)\nall: ; @echo '[$(P)][$(X)]'\n", {}, [], {}),
    ("private P = 1\nall: P += 2\nall: ; @echo '[$(P)]'\n", {}, [], {}),
    ("export\nprivate P = 1\nall: ; @echo \"[$$P]\"\n", {}, [], {}),
    ("export X = 1\nall: unexport X = 2\nall: ; @echo \"[$(X)][$$X]\"\n", {}, [], {}),
    ("export X = 1\n%.t: unexport X = 2\na.t: ; @echo \"[$(X)][$$X]\"\n", {}, [], {}),
    ("%.o: X != echo run >> log; echo ok\na.o: ; @echo $(X) && cat log\n", {}, [], {}),
    (".SECONDEXPANSION:\na: $$(<) ; @echo '$^'\na: b\nb: ; @:\n", {}, [], {}),
    ("MAKEFLAGS += --no-print-directory\nall: ; @echo ok\n", {}, ["-C", "."], {}),
    ("MAKEFLAGS += -r\nall: ; @echo '[$(SUFFIXES)]'\n", {}, [], {}),
    ("MAKEFLAGS += -R\nall: ; @echo '[$(origin CC)]'\n", {}, [], {}),
    ("all: ; @echo ok\n", {}, ["--eval=$(info hi)", "--eval=$(warning w)"], {}),
    ("all: ; @echo ok\n", {}, ["--eval=$(error boom)"], {}),
    ("all: ; ./notexec\n", {"notexec": (5, "echo x\n")}, [], {}),
    ("all: ; ./adir\n", {"adir": None}, [], {}),
]

# What's meant to differ: (Makefile, files, arguments, exit code, both outputs)
OWN = [
    # these wait for their stages, or require --hash, and are refused by name
    ("x: ; @echo x\n", {}, ["--fresh-proofs"], 2, "npkmake: NPKMAKE-CLI-001: --fresh-proofs has no effect in this version yet\n"),
    ("x: ; @echo x\n", {}, ["--rehash"], 2, "npkmake: NPKMAKE-CLI-001: --rehash has no effect in this version yet\n"),
    ("x: ; @echo x\n", {}, ["--strict-tools"], 2, "npkmake: NPKMAKE-CLI-001: --strict-tools has no effect in this version yet\n"),
    ("x: ; @echo x\n", {}, ["--hash", "-t"], 2, "npkmake: NPKMAKE-CLI-001: -t cannot be used with --hash\n"),
    ("x: ; @echo x\n", {}, ["-C", "nodir"], 2, "npkmake: NPKMAKE-CLI-001: -C: no such directory: nodir\n"),
]


def world(d, text, files):
    d.mkdir(parents=True)
    now = time.time()
    for name, val in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if val is None:
            p.mkdir(exist_ok=True)
            continue
        age, body = val if isinstance(val, tuple) else (val, name + "\n")
        p.write_text(body)
        os.utime(p, (now - age, now - age))
    if text is not None:
        (d / "Makefile").write_text(text)
        os.utime(d / "Makefile", (now - 5000,) * 2)


def called_make(program, root):
    """A directory where `make` is this program, so that sub-makes are too."""
    d = Path(root) / ("bin-" + Path(program).name)
    if not d.exists():
        d.mkdir(parents=True)
        (d / "make").symlink_to(Path(program).resolve())
    return f"{d}:/usr/bin:/bin"


def run(program, d, args, env, path=ENV["PATH"]):
    r = subprocess.run(["make", *args], executable=program, cwd=d, env={**ENV, "PATH": path, **env}, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    left = {str(p.relative_to(d)): p.read_bytes() if p.is_file() else None for p in sorted(d.rglob("*"))}
    # GNU Make deletes the files between in the order of its hash table
    order = lambda m: "rm " + " ".join(sorted(m.group(1).split()))
    says = lambda b: re.sub(r"(?m)^rm (.*)$", order, b.decode("latin-1").replace(str(d), "HERE"))
    return {"code": r.returncode, "out": says(r.stdout), "err": says(r.stderr), "left": left}


def both(program, gnu, d, case, paths):
    text, files, args, env = case
    got = []
    for name, p in (("gnu", gnu), ("own", program)):
        world(d / name / "w", text, files)
        got.append(run(p, d / name / "w", args, env, paths[name]))
    shutil.rmtree(d)
    return {k: (got[0][k], got[1][k]) for k in got[0] if got[0][k] != got[1][k]}


def run_all(program, gnu, root, cases):
    """Returns the cases that end otherwise than with GNU Make."""
    paths = {"gnu": called_make(gnu, root / "gnu"), "own": called_make(program, root / "own")}
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        found = pool.map(lambda x: (x[1], both(program, gnu, root / str(x[0]), x[1], paths)), enumerate(cases))
        return [(str(case), {k: a for k, (a, _) in d.items()}, {k: b for k, (_, b) in d.items()}) for case, d in found if d]


def own(program, root):
    bad = []
    for i, (text, files, args, code, says) in enumerate(OWN):
        world(root / str(i), text, files)
        got = run(program, root / str(i), args, {})
        if (got["code"], got["out"] + got["err"]) != (code, says):
            bad.append((f"{text!r} {args}", (code, says), (got["code"], got["out"] + got["err"])))
    return len(OWN), bad


def hash_and_p(program, root):
    """Tests `-f -` (stdin), `-p` (database dump), and `--hash` mode for Makefiles."""
    bad = []
    n = 0

    def chk(name, ok, detail=""):
        nonlocal n
        n += 1
        if not ok:
            bad.append((name, "ok", detail))

    def go(d, args, env=None, stdin_text=None):
        e = {**ENV, **(env or {})}
        r = subprocess.run([str(program), *args], cwd=d, env=e, capture_output=True, text=True,
                           input=stdin_text, stdin=None if stdin_text is not None else subprocess.DEVNULL, timeout=60)
        return r.returncode, r.stdout, r.stderr

    # 1. `-f -` reading Makefile from stdin
    d = root / "stdin"
    d.mkdir(parents=True)
    rc, out, err = go(d, ["-f", "-", "A=7"], stdin_text="all:\n\t@echo hi $(A)\n")
    chk("-f - basic", (rc, out, err) == (0, "hi 7\n", ""), (rc, out, err))
    rc, out, err = go(d, ["-f", "-", "-rR"], stdin_text="MAKEFLAGS += -s\nall:\n\techo silent\n")
    chk("-f - MAKEFLAGS", (rc, out, err) == (0, "silent\n", ""), (rc, out, err))

    # 2. `-p` database dump
    dp = root / "db"
    dp.mkdir()
    (dp / "Makefile").write_text("A = 1\nB := 2$$x\noverride C = 3\nprivate D = 4\nvpath %.c src\nVPATH = lib\n%.o: X = pat\nfoo: Y := targ\nfoo:\n\t@echo ran\n")
    rc, out, err = go(dp, ["-p", "-rR", "CMD=7"])
    chk("-p full", rc == 0 and "ran\n" in out and "# Make data base" in out and "# Finished Make data base" in out
        and "# makefile (from 'Makefile', line 1)\nA = 1\n" in out and "B := 2$$x\n" in out
        and "# 'override' directive (from 'Makefile', line 3)\nC = 3\n" in out
        and "# makefile private (from 'Makefile', line 4)\nD = 4\n" in out
        and "# command line\nCMD = 7\n" in out and "vpath %.c src\n" in out
        and "# General ('VPATH' variable) search path:\n# lib\n" in out, (rc, out[:400], err))
    dp0 = root / "db0"
    dp0.mkdir()
    rc, out, err = go(dp0, ["-p", "-rR"])
    chk("-p empty dir", rc == 2 and "No targets specified" in err and "# Make data base" in out, (rc, out[:200], err))
    rc, out, err = go(root, ["-C", str(dp), "-p", "-rR"])
    prog_base = Path(program).name
    chk("-p -C comments dir lines", rc == 0 and f"# {prog_base}: Entering directory" in out and f"# {prog_base}: Leaving directory" in out, (rc, out[:200], err))
    dp2 = root / "db2"
    dp2.mkdir()
    (dp2 / "Makefile").write_text("MAKEFLAGS += -p\nX = hello\nall:\n\t@echo ok\n")
    rc, out, err = go(dp2, ["-rR"])
    chk("MAKEFLAGS += -p", rc == 0 and "# Make data base" in out and "X = hello\n" in out, (rc, out[:200], err))

    # 3. `--hash` mode: content hashes, touch no-op, early cutoff, recipe/env/tool/output change, -j4, --rehash, -q, -n
    dh = root / "hash"
    dh.mkdir()
    (dh / "src.txt").write_text("hello\n; comment\n")
    (dh / "filter").write_text('#!/bin/sh\necho "$2" >> jobs\ngrep -v "^;" "$1" > "$2"\n')
    (dh / "filter").chmod(0o755)
    mk_tpl = "OPT = {opt}\nfinal: mid\n\t@echo final >> jobs\n\t@cat mid > final\n\t@echo $(OPT) >> final\nmid: src.txt\n\t@./filter src.txt mid\n"
    (dh / "Makefile").write_text(mk_tpl.format(opt="-v1"))

    rc, out, err = go(dh, ["--hash", "--explain"])
    chk("--hash build 1", rc == 0 and (dh / "jobs").read_text().splitlines() == ["mid", "final"]
        and "mid: NoRecord" in out and "final: NoRecord" in out, (rc, out, err))
    (dh / "jobs").write_text("")
    rc, out, err = go(dh, ["--hash", "--explain"])
    chk("--hash idle", rc == 0 and (dh / "jobs").read_text() == "" and "mid: UpToDate" in out and "final: UpToDate" in out, (rc, out, err))
    # touch newer mtime without changing bytes -> STILL UpToDate
    os.utime(dh / "src.txt", (time.time() + 100, time.time() + 100))
    rc, out, err = go(dh, ["--hash", "--explain"])
    chk("--hash touch no-op", rc == 0 and (dh / "jobs").read_text() == "" and "mid: UpToDate" in out, (rc, out, err))
    # -q -> 0, -n -> prints nothing
    rc, out, err = go(dh, ["--hash", "-q"])
    chk("--hash -q clean", rc == 0, (rc, out, err))
    rc, out, err = go(dh, ["--hash", "-n"])
    chk("--hash -n clean", rc == 0 and "cat mid" not in out, (rc, out, err))
    # comment-only edit -> mid runs, final EarlyCutoffHit
    (dh / "src.txt").write_text("hello\n; comment 2\n")
    rc, out, err = go(dh, ["--hash", "--explain"])
    chk("--hash early cutoff", rc == 0 and (dh / "jobs").read_text().splitlines() == ["mid"]
        and "mid: InputChanged (src.txt)" in out and "final: EarlyCutoffHit" in out, (rc, out, err))
    # recipe change -> final runs, mid UpToDate
    (dh / "jobs").write_text("")
    (dh / "Makefile").write_text(mk_tpl.format(opt="-v2"))
    rc, out, err = go(dh, ["--hash", "--explain"])
    chk("--hash recipe changed", rc == 0 and (dh / "jobs").read_text().splitlines() == ["final"]
        and "mid: UpToDate" in out and "final: RecipeChanged" in out, (rc, out, err))
    # env change -> EnvironmentChanged
    (dh / "jobs").write_text("")
    rc, out, err = go(dh, ["--hash", "--explain"], env={"EXTRA_V": "1"})
    chk("--hash env changed", rc == 0 and (dh / "jobs").read_text().splitlines() == ["mid", "final"]
        and "mid: EnvironmentChanged" in out, (rc, out, err))
    # tool change -> ToolChanged + EarlyCutoffHit
    (dh / "jobs").write_text("")
    (dh / "filter").write_text('#!/bin/sh\n# v2\necho "$2" >> jobs\ngrep -v "^;" "$1" > "$2"\n')
    rc, out, err = go(dh, ["--hash", "--explain"], env={"EXTRA_V": "1"})
    chk("--hash tool changed", rc == 0 and (dh / "jobs").read_text().splitlines() == ["mid"]
        and "mid: ToolChanged" in out and "final: EarlyCutoffHit" in out, (rc, out, err))
    # tampered output -> OutputChanged
    (dh / "jobs").write_text("")
    (dh / "final").write_text("tampered\n")
    rc, out, err = go(dh, ["--hash", "--explain"], env={"EXTRA_V": "1"})
    chk("--hash output changed", rc == 0 and (dh / "jobs").read_text().splitlines() == ["final"]
        and "final: OutputChanged (final)" in out, (rc, out, err))
    # -j4 and --rehash do not cause spurious rebuilds
    (dh / "jobs").write_text("")
    rc, out, err = go(dh, ["--hash", "-j4", "--rehash", "--explain"], env={"EXTRA_V": "1"})
    chk("--hash -j4 --rehash idle", rc == 0 and (dh / "jobs").read_text() == "" and "final: UpToDate" in out, (rc, out, err))
    # -q dirty -> exit 1 without running
    (dh / "src.txt").write_text("changed\n")
    rc, out, err = go(dh, ["--hash", "-q"], env={"EXTRA_V": "1"})
    chk("--hash -q dirty", rc == 1 and (dh / "jobs").read_text() == "", (rc, out, err))

    # 4. `--hash`: cycle -> exit 2 before any recipe runs (even independent ones before the cycle)
    dc = root / "hash_cycle"
    dc.mkdir()
    (dc / "Makefile").write_text("all: ok a\nok:\n\t@echo ran > ran\na: b\n\t@echo a > ran\nb: a\n\t@echo b > ran\n")
    rc, out, err = go(dc, ["--hash"])
    chk("--hash cycle exit 2", rc == 2 and "NPKMAKE-DAG-001" in err and not (dc / "ran").exists(), (rc, out, err))

    # 5. `--hash`: failure deletes output unless .PRECIOUS; missing output fails with NPKMAKE-RECIPE-002
    df = root / "hash_fail"
    df.mkdir()
    (df / "Makefile").write_text("bad:\n\t@echo half > bad; exit 1\n.PRECIOUS: keep\nkeep:\n\t@echo half > keep; exit 1\nnoop:\n\t@true\n")
    rc, out, err = go(df, ["--hash", "bad"])
    chk("--hash delete on error", rc == 1 and not (df / "bad").exists(), (rc, out, err))
    rc, out, err = go(df, ["--hash", "keep"])
    chk("--hash precious kept", rc == 1 and (df / "keep").exists(), (rc, out, err))
    rc, out, err = go(df, ["--hash", "noop"])
    chk("--hash missing output", rc == 1 and "NPKMAKE-RECIPE-002" in err, (rc, out, err))

    # 6. `--hash --strict-tools`
    ds = root / "hash_tools"
    ds.mkdir()
    (ds / "in").write_text("x\n")
    (ds / "Makefile").write_text("out: in\n\tcp in out\n")
    rc, out, err = go(ds, ["--hash", "--strict-tools"])
    chk("--hash strict missing list", rc == 2 and "NPKMAKE-TOOL-002" in err, (rc, out, err))
    pins = subprocess.run(["sha256sum", "/bin/sh", "/usr/bin/cp"], capture_output=True, text=True, check=True).stdout
    (ds / "npkmake.tools").write_text(pins)
    rc, out, err = go(ds, ["--hash", "--strict-tools"])
    chk("--hash strict ok", rc == 0 and (ds / "out").read_text() == "x\n", (rc, out, err))
    (ds / "npkmake.tools").write_text(pins.replace(pins[0], "f" if pins[0] != "f" else "0", 1))
    rc, out, err = go(ds, ["--hash", "--strict-tools"])
    chk("--hash strict mismatch", rc == 1 and "NPKMAKE-TOOL-001" in err, (rc, out, err))

    # 7. `--hash`: grouped targets `&:`, FORCE idiom, and parallel -j4 diamond
    dg = root / "hash_group"
    dg.mkdir()
    (dg / "in").write_text("hi\n")
    (dg / "Makefile").write_text("a b &: in\n\t@echo ran >> jobs\n\t@cp in a && cp in b\nforced: FORCE\n\t@echo f >> fjobs\n\t@touch forced\nFORCE:\n")
    rc, _, _ = go(dg, ["--hash", "a"])
    rc2, _, _ = go(dg, ["--hash", "b"])
    chk("--hash group canonical", rc == 0 and rc2 == 0 and (dg / "jobs").read_text().splitlines() == ["ran"], (rc, rc2))
    (dg / "b").unlink()
    rc, out, err = go(dg, ["--hash", "--explain", "a"])
    chk("--hash group missing peer", rc == 0 and "OutputMissing (b)" in out and len((dg / "jobs").read_text().splitlines()) == 2, (rc, out, err))
    rc, out, err = go(dg, ["--hash", "forced"])
    rc2, out2, err2 = go(dg, ["--hash", "--explain", "forced"])
    chk("--hash FORCE idiom", rc == 0 and rc2 == 0 and "PhonyPrerequisite" in out2 and len((dg / "fjobs").read_text().splitlines()) == 2, (rc, rc2, out2))

    dj = root / "hash_par"
    dj.mkdir()
    (dj / "src").write_text("1\n")
    (dj / "Makefile").write_text("top: a b c d\n\t@cat a b c d > top\na b c d: src\n\t@cp src $@\n")
    rc, out, err = go(dj, ["--hash", "-j4"])
    rc2, out2, err2 = go(dj, ["--hash", "-j4", "--explain"])
    chk("--hash parallel -j4", rc == 0 and rc2 == 0 and (dj / "top").read_text() == "1\n1\n1\n1\n" and "top: UpToDate" in out2, (rc, rc2, out2, err2))

    # 8. `--hash`: the file that's there in the end is right, and the next build has nothing to do
    def twice(name, makefile, files, target, holds, args=("--hash",)):
        right = lambda d: (d / target).exists() and (d / target).read_text() == holds
        d = root / ("hash_" + name)
        d.mkdir()
        (d / "Makefile").write_text(makefile)
        for f, text in files.items():
            (d / f).write_text(text)
        rc, out, err = go(d, args)
        chk(f"{args} {name}", rc == 0 and right(d), (rc, out, err))
        rc, out, err = go(d, [*args, "-q"])
        chk(f"{args} {name}, again", rc == 0, (rc, out, err))
        rc, out, err = go(d, args)
        chk(f"{args} {name}, idle", rc == 0 and right(d), (rc, out, err))
        return d

    # each target has its own environment, also when the one before had almost the same
    own = "all: a b c\na b c:\n\techo $$X > $@\nexport X = 1\nb: X = 2\n"
    d = twice("environment", own, {}, "b", "2\n")
    (d / "Makefile").write_text(own.replace("X = 2", "X = 3"))
    rc, out, err = go(d, ["--hash"])
    chk("--hash environment, one changed", (rc, out) == (0, "echo $X > b\n") and (d / "b").read_text() == "3\n", (rc, out, err))
    # a new terminal is no reason to build, and one of its variables that's set for the recipe is
    show = "x:\n\techo $$TERM $$SHLVL $$ABC > $@\n"
    d = root / "hash_terminal"
    d.mkdir()
    (d / "Makefile").write_text(show)
    names = "_ SHLVL OLDPWD TERM COLORTERM TERM_PROGRAM TERM_PROGRAM_VERSION TERM_SESSION_ID WINDOWID COLUMNS LINES SSH_CLIENT SSH_CONNECTION SSH_TTY SSH_AUTH_SOCK TMUX TMUX_PANE STY GPG_TTY XDG_SESSION_ID".split()
    one = {k: "1" for k in names}
    rc, out, err = go(d, ["--hash"], env=one)
    chk("--hash terminal", rc == 0 and (d / "x").read_text() == "1 1\n", (rc, out, err))
    for k in names:
        rc, out, err = go(d, ["--hash", "-q"], env={**one, k: "2"})
        chk(f"--hash terminal, another {k}", rc == 0, (rc, out, err))
    chk("--hash terminal, none of them", go(d, ["--hash", "-q"])[0] == 0, "due")
    chk("--hash terminal, another variable", go(d, ["--hash", "-q"], env={**one, "ABC": "2"})[0] == 1, "not due")
    chk("--hash terminal, on the command line", go(d, ["--hash", "-q", "TERM=2"], env=one)[0] == 1, "not due")
    (d / "Makefile").write_text("export TERM = 2\n" + show)
    chk("--hash terminal, in the Makefile", go(d, ["--hash"], env=one)[0] == 0 and (d / "x").read_text() == "2 1\n", "not built")
    chk("--hash terminal, in the Makefile, idle", go(d, ["--hash", "-q"], env={**one, "SHLVL": "2"})[0] == 0, "due")
    # `$?` has no times to go by. It names all, also one that changed and got an old time.
    d = twice("newer", "lib: a b\n\tcat $? > lib\n", {"a": "1\n", "b": "2\n"}, target="lib", holds="1\n2\n")
    (d / "a").write_text("3\n")
    os.utime(d / "a", (1000, 1000))
    rc, out, err = go(d, ["--hash"])
    chk("--hash newer, an old time", rc == 0 and (d / "lib").read_text() == "3\n2\n", (rc, out, err))
    # files between that wait for something else are there before they're used, by times too
    chain = "all: prog\nprog: a.o b.o\n\tcat $^ > $@\n%.o: %.c h\n\tcp $< $@\nh:\n\ttouch h\n.INTERMEDIATE: a.o b.o\n"
    d = twice("between", chain, {"a.c": "1\n", "b.c": "2\n"}, "prog", "1\n2\n", ("--hash", "-j3"))
    chk("--hash between, gone", not (d / "a.o").exists() and not (d / "b.o").exists(), "a file between is left")
    twice("between, by times", chain, {"a.c": "1\n", "b.c": "2\n"}, "prog", "1\n2\n", ("-j3",))
    # one that's gone isn't made again for nothing, and is when it would be another
    (d / "a.c").write_text("3\n")
    rc, out, err = go(d, ["--hash", "-j3", "--explain"])
    chk("--hash between, changed", rc == 0 and (d / "prog").read_text() == "3\n2\n" and "prog: InputChanged (a.o)" in out, (rc, out, err))
    twice("secondary", "all: x\nx: s\n\tcp s x\n.PHONY: all\n.SECONDARY:\n", {"s": "1\n"}, target="x", holds="1\n")
    # a directory that a rule makes is done when it's there
    d = twice("directory", "all: out/a\nout/%: % | out\n\tcp $< $@\nout:\n\tmkdir out\n", {"a": "1\n"}, target="out/a", holds="1\n")
    (d / "a").write_text("2\n")
    rc, out, err = go(d, ["--hash", "--explain"])
    chk("--hash directory, changed", rc == 0 and (d / "out/a").read_text() == "2\n" and "out: UpToDate" in out, (rc, out, err))
    # a file that some recipe writes besides is seen by the search for a rule
    twice("besides", "all: gen x.o\ngen:\n\techo 1 > x.c; touch gen\n%.o: %.c\n\tcp $< $@\n", {}, target="x.o", holds="1\n")
    # whichever file of a group is asked for first
    d = twice("group order", "all: b a\na b &: s\n\techo $@ >> jobs; cp s a; cp s b\n", {"s": "1\n"}, target="jobs", holds="a\n")
    rc, out, err = go(d, ["--hash", "b"])
    chk("--hash group order, the other", rc == 0 and (d / "jobs").read_text() == "a\n", (rc, out, err))

    return n, bad


# --- circles and long lines ---------------------------------------------------------------------

def ring(n):
    return "".join(f"c{i}: c{(i + 1) % n}\n\t@echo {i}\n" for i in range(n))


def npk_ring(n):
    return "".join(f'rule "c{i}" : ["c{(i + 1) % n}"] @phony {{ run ["true"] }}\n' for i in range(n))


LINE = 100000


def graphs(program, root):
    """Circles in an Npkfile are refused, and all in them are named. A line of
    100,000 targets is walked in both kinds of file; GNU Make's stack ends there."""
    bad = []
    for n in (1, 2, 50):
        d = root / f"ring{n}"
        d.mkdir(parents=True)
        (d / "Npkfile").write_text(npk_ring(n))
        got = run(program, d, [], {})
        path = " -> ".join([f"c{i}" for i in range(n)] + ["c0"])
        if got["code"] != 2 or path not in got["err"] or got["out"]:
            bad.append((f"a circle of {n} in an Npkfile", path, got))
    d = root / "line"
    d.mkdir()
    (d / "Makefile").write_text("all: t0\n" + "".join(f"t{i}: t{i + 1}\n" for i in range(LINE)) + f"t{LINE}: ; @echo bottom\n")
    got = run(program, d, ["-r"], {})
    if (got["code"], got["out"], got["err"]) != (0, "bottom\n", ""):
        bad.append((f"{LINE} targets in a line", "bottom", (got["code"], got["out"][:200], got["err"][:200])))
    d = root / "npkline"
    d.mkdir()
    # the last one needs the first but one, so all is walked and nothing is run
    (d / "Npkfile").write_text("".join(f'rule "t{i}" : ["t{i + 1}"] @phony {{ run ["true"] }}\n' for i in range(LINE)) + f'rule "t{LINE}" : ["t{LINE - 1}"] @phony {{ run ["true"] }}\n')
    got = run(program, d, [], {})
    if got["code"] != 2 or f"t{LINE - 1} -> t{LINE} -> t{LINE - 1}" not in got["err"]:
        bad.append((f"{LINE} rules in a line, and a circle at the end", "", (got["code"], got["out"][:200], got["err"][:200])))
    return bad


# --- the seven projects ----------------------------------------------------------------------------

STUB = "#!/bin/sh\nexit 0\n"
GOALS = ([], ["clean"], ["test"], ["install"], ["-k", "all"])


def real(program, gnu, root, cache):
    """What the projects' Makefiles would run, and in which order. The shell is
    one that does nothing, so no command of theirs runs."""
    pins = tomllib.loads((Path(__file__).parent / "corpus" / "pins.toml").read_text())
    root.mkdir(parents=True)
    (root / "stub").write_text(STUB)
    (root / "stub").chmod(0o755)
    jobs = []
    for name, pin in pins.items():
        shutil.copytree(cache / name, root / name, ignore=shutil.ignore_patterns(".git"))
        for f in pin["files"]:
            for how in (["-n"], ["-B"]):
                for goals in GOALS:
                    jobs.append((name, root / name / f, [*how, *goals]))
    def one(job):
        name, at, args = job
        got = []
        for p in (gnu, program):
            r = subprocess.run(["make", "-f", at.name, f"SHELL={root}/stub", *args], executable=p, cwd=at.parent, env=ENV, capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=60)
            out = r.stdout.decode("latin-1")
            if name == "lz4":       # its Makefile asks for jobs, and which of GNU Make's comes first is chance
                out = sorted(out.splitlines())
            got.append((r.returncode, out, r.stderr.decode("latin-1")))
        return (f"{name}/{at.name} {args}", *got) if got[0] != got[1] else None
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return len(jobs), [x for x in pool.map(one, jobs) if x]


# --- random builds --------------------------------------------------------------------------------------

N = ["a", "b", "c", "d", "e", "p.o", "q.o", "r.o", "p.c", "q.c", "r.c", "p.m", "q.m", "p.z", "q.z", "s/u.o", "s/u.c"]
OPT = ["", "", "", "", "-k", "-n", "-i", "-s", "-B", "-t", "-q", "-W a", "-W p.c", "-o b", "-o q.m", "-kn", "-w", "-Bn", "-ks", "V=1", "-S", "-r"]
SPEC = [".PHONY: {}", ".PRECIOUS: {}", ".SECONDARY: {}", ".INTERMEDIATE: {}", ".IGNORE: {}", ".SILENT: {}", ".DELETE_ON_ERROR:", ".SECONDARY:", ".NOTINTERMEDIATE: {}", ".ONESHELL:", ".NOTPARALLEL:", ".DEFAULT:\n\t@echo def $@", ".SECONDEXPANSION:", ".POSIX:", ".PRECIOUS: %.m", "VPATH = s", "vpath %.c s"]


def recipe(R, one):
    r = R.random()
    lines = []
    for _ in range(R.choice([1, 1, 2])):
        lines.append(R.choice(["echo '$@' '$<' '$^' '$?' '$*' '$|'", "@echo '$@: $+'", "touch $@", "touch $@", "@touch $@", "echo $(V)", "-false", "false", "@:", "$(NOPE)", "echo x > $@; exit 1" if R.random() < .4 else "@echo $(@D) $(<F)"]))
    if r < .1 and one:
        return " ; " + lines[0] + "\n"
    return "\n" + "".join("\t" + l + "\n" for l in lines)


def make(R):
    out, files = [], {}
    if R.random() < .1:
        out.append("MAKEFLAGS += " + R.choice(["-r", "-k", "-s", "--no-print-directory"]) + "\n")
    targets = R.sample(N[:14] + ["s/u.o"], R.randint(2, 7))
    for t in targets:
        for _ in range(1 if R.random() < .85 else 2):
            deps = R.sample(N, R.choice([0, 1, 1, 2, 2, 3]))
            bar = R.random() < .15 and len(deps) > 1
            d = " ".join(deps[:-1]) + " | " + deps[-1] if bar else " ".join(deps)
            if R.random() < .06:
                d += " .WAIT"
            colon = "::" if R.random() < .06 else ":"
            body = "\n" if R.random() < .35 else recipe(R, True)
            ts = t
            if R.random() < .06:
                ts, colon = t + " " + R.choice(N[:5]), "&:"
                body = recipe(R, True)
            out.append(f"{ts}{colon} {d}{body}")
    pats = [("%.o", "%.c"), ("%.o", "%.m"), ("%.c", "%.m"), ("%.m", "%.z"), ("%.c", "%.z"), ("%.o", "%.c %.m"), ("s/%.o", "%.c"), ("%.o", "s/%.c"), ("%", "%.z"), ("%.m %.z", "%.c"), ("%.z", "")]
    for t, d in R.sample(pats, R.choice([0, 1, 1, 2, 3, 4])):
        out.append(f"{t}{'::' if R.random() < .08 else ':'} {d}" + (recipe(R, True) if R.random() < .93 else "\n"))
    if R.random() < .25:
        out.append(f"{R.choice(targets + ['%.o', '%.m'])}: {R.choice(['', '', 'private ', 'override ', 'export '])}V {R.choice(['=', '+=', ':=', '?='])} {R.choice(['t', '$@', 'u'])}\n")
    if R.random() < .4:
        out.append(R.choice(SPEC).format(R.choice(N)) + "\n")
    R.shuffle(out)
    if R.random() < .7:
        out.insert(0, "all: " + " ".join(R.sample(targets, min(len(targets), R.choice([1, 2, 3])))) + R.choice(["\n", "\n\t@echo all '$?'\n"]))
    ages = list(range(10, 400, 7))
    R.shuffle(ages)
    for f in N:
        if R.random() < (.75 if f.endswith((".c", ".z")) else .4):
            files[f] = (ages.pop(), "")
    files["s/keep"] = (1, "")
    args = R.choice(OPT).split() + (R.sample(N[:10], R.choice([1, 2])) if R.random() < .3 else [])
    if "-r" not in args and R.random() < .7:
        args.insert(0, "-r")
    return "".join(out), files, args

MAY_DIFFER = 6      # of 100: nearly all of them have a circle


def mixed(first, n):
    """Random builds for the seeds from `first` on."""
    for seed in range(first, first + n):
        yield (*make(random.Random(seed)), {"CC": "true"})


if __name__ == "__main__":
    program, gnu = map(str, (Path(p).resolve() for p in sys.argv[1:3]))
    with tempfile.TemporaryDirectory() as t:
        bad = run_all(program, gnu, Path(t) / "c", CASES)
        bad += own(program, Path(t) / "o")[1] + graphs(program, Path(t) / "g")
        n, more = real(program, gnu, Path(t) / "r", Path(__file__).parent / "corpus" / "cache")
        bad += more
        for what, want, got in bad[:20]:
            print("=", what, "\n  ", str(want)[:700], "\n  ", str(got)[:700])
        print(f"{len(CASES)} cases, {n} runs of the projects' Makefiles, {len(bad)} differ")

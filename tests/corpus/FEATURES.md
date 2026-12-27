# What the seven projects' Makefiles use

Written by `count.py` from the files that `pins.toml` names. It counts the text, and a branch that's never taken counts too.

| | lua | lz4 | xxhash | qoi | zlib | libtommath | chibicc | all |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| automatic `$(@D)` |  |  |  |  |  |  | 1 | 1 |
| automatic `$*` |  | 2 |  |  |  |  | 8 | 10 |
| automatic `$<` |  | 9 | 6 |  |  | 1 |  | 16 |
| automatic `$?` | 1 |  |  |  |  |  |  | 1 |
| automatic `$@` | 3 | 45 | 10 |  | 54 | 4 | 4 | 120 |
| automatic `$^` |  | 8 | 5 |  |  | 1 | 4 | 18 |
| directive `define` |  | 6 | 10 |  |  | 1 |  | 17 |
| directive `else` |  | 30 | 13 |  |  | 7 |  | 50 |
| directive `else if...` |  | 1 | 2 |  |  |  |  | 3 |
| directive `endef` |  | 6 | 10 |  |  | 1 |  | 17 |
| directive `endif` |  | 63 | 26 |  |  | 26 |  | 115 |
| directive `export` |  | 2 |  |  |  |  |  | 2 |
| directive `ifdef` |  | 1 |  |  |  | 5 |  | 6 |
| directive `ifeq` |  | 42 | 16 |  |  | 7 |  | 65 |
| directive `ifndef` |  |  |  |  |  | 5 |  | 5 |
| directive `ifneq` |  | 20 | 10 |  |  | 9 |  | 39 |
| directive `include` |  | 9 | 3 |  |  | 1 |  | 13 |
| directive `override` |  | 1 | 1 |  |  |  |  | 2 |
| directive `unexport` |  | 2 |  |  |  |  |  | 2 |
| directive `vpath` |  | 4 | 4 |  |  |  |  | 8 |
| function `abspath` |  | 2 |  |  |  |  |  | 2 |
| function `addprefix` |  | 2 |  |  |  |  |  | 2 |
| function `addsuffix` |  |  | 1 |  |  |  |  | 1 |
| function `basename` |  | 1 |  |  |  |  |  | 1 |
| function `call` |  | 60 | 18 |  |  | 1 |  | 79 |
| function `dir` |  | 5 |  |  |  |  |  | 5 |
| function `error` |  | 2 | 2 |  |  |  |  | 4 |
| function `eval` |  | 26 | 17 |  |  | 1 |  | 44 |
| function `file` |  | 1 |  |  |  |  |  | 1 |
| function `filter` |  | 44 | 10 |  |  | 1 |  | 55 |
| function `filter-out` |  | 6 |  |  |  |  |  | 6 |
| function `findstring` |  | 1 | 1 |  |  | 5 |  | 7 |
| function `firstword` |  | 5 | 4 |  |  |  |  | 9 |
| function `foreach` |  | 16 | 8 |  |  | 1 |  | 25 |
| function `if` |  | 16 | 4 |  |  |  |  | 20 |
| function `info` |  | 1 | 2 |  |  |  |  | 3 |
| function `lastword` |  | 1 |  |  |  |  |  | 1 |
| function `notdir` |  |  | 5 |  |  |  |  | 5 |
| function `or` |  | 5 |  |  |  |  |  | 5 |
| function `origin` |  | 3 |  |  |  | 1 |  | 4 |
| function `patsubst` |  | 15 | 5 |  |  |  |  | 20 |
| function `shell` |  | 29 | 16 |  |  | 5 |  | 50 |
| function `sort` |  | 7 |  |  |  |  |  | 7 |
| function `strip` |  | 2 | 2 |  |  | 1 |  | 5 |
| function `subst` |  | 11 |  |  |  | 2 |  | 13 |
| function `suffix` |  | 1 |  |  |  |  |  | 1 |
| function `value` |  | 1 |  |  |  |  |  | 1 |
| function `warning` |  | 1 |  |  |  |  |  | 1 |
| function `wildcard` |  | 9 | 10 |  |  |  | 2 | 21 |
| function `word` |  | 4 |  |  |  |  |  | 4 |
| operator `+=` |  | 24 | 13 |  |  | 22 |  | 59 |
| operator `:=` |  | 114 | 14 |  |  | 7 |  | 135 |
| operator `=` | 26 | 105 | 38 |  | 43 | 23 | 5 | 240 |
| operator `?=` |  | 69 | 64 | 7 |  | 6 |  | 146 |
| recipe calls $(MAKE) |  | 65 | 26 |  | 2 | 11 |  | 104 |
| recipe line with - |  | 2 |  |  | 44 | 1 |  | 47 |
| recipe line with @ | 10 | 88 | 55 |  | 52 | 17 |  | 222 |
| recipe lines | 21 | 357 | 375 | 3 | 132 | 80 | 15 | 983 |
| reference `$($(X))` |  | 6 | 1 |  |  | 1 |  | 8 |
| reference `$(X:a=b)` |  | 7 | 7 |  |  | 2 | 4 | 20 |
| rule with a pattern |  | 8 | 6 |  |  | 1 | 3 | 18 |
| rule with a static pattern |  | 1 | 1 |  |  |  |  | 2 |
| rule with a variable |  | 66 | 36 |  |  | 4 |  | 106 |
| rule with its recipe after ; |  | 1 |  |  |  |  |  | 1 |
| rule with order-only prerequisites |  | 6 | 20 |  |  |  |  | 26 |
| rule with suffixes |  |  |  |  |  | 2 |  | 2 |
| rule, explicit | 49 | 167 | 101 | 6 | 94 | 29 | 7 | 453 |
| target `.PHONY` |  | 89 | 78 | 1 |  | 2 | 1 | 171 |
| target `.PRECIOUS` |  | 7 | 4 |  |  |  |  | 11 |
| target `.SECONDEXPANSION` |  | 1 |  |  |  |  |  | 1 |
| target `.SILENT` |  | 1 |  |  |  |  |  | 1 |
| variable `.DEFAULT_GOAL` |  | 1 |  |  |  |  |  | 1 |
| variable `SHELL or .SHELLFLAGS` |  |  |  |  | 1 |  |  | 1 |

**Functions that none of them uses:** `wordlist`, `words`, `join`, `realpath`, `and`, `flavor`, `let`, `intcmp`, `guile`.

**Used, and refused by npkmake's first release:** function file.

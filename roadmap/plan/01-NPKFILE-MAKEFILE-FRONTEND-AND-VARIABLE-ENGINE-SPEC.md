# 01 — `Npkfile` Native DSL, `Makefile` Compatibility Frontend & Variable Engine

## 1. The `Npkfile`

### 1.1 Example

```hcl
let NPKC   := ".nitpick/build/npkc"
let LINKER := "ld.lld"

npk_binary "build/hello" {
    entry    = "src/hello.npk"
    compiler = NPKC
    opt      = "-O2"
    linker   = LINKER
    tools    = [".nitpick/lib/"]
}

rule "gen/table.h" : ["tools/gen.py", "data/table.txt"] {
    tools = ["/usr/bin/python3"]
    run ["python3", "-I", "tools/gen.py", "data/table.txt", "gen/table.h"]
}

rule "test" : ["build/hello"] @phony {
    shell "./build/hello | cmp - tests/hello.expected"
}

default ["build/hello"]
```

### 1.2 Grammar

```
file     = { let | rule | binary | default } ;
let      = "let" NAME ":=" expr ;
default  = "default" expr ;                 (* a list *)
rule     = "rule" expr ":" expr { "@phony" | "@precious" } "{" { attr | step } "}" ;   (* a string or a list, then a list *)
binary   = "npk_binary" STRING "{" { attr } "}" ;
attr     = NAME "=" expr ;
step     = "run" expr | "shell" expr ;       (* a list; a string *)
expr     = term { "+" term } ;           (* joins two strings, or two lists *)
term     = STRING | NAME | strlist | "glob" "(" STRING ")" | "env" "(" STRING ")" | "true" | "false" ;
strlist  = "[" [ expr { "," expr } [ "," ] ] "]" ;
STRING   = '"' { char | '\"' | '\\' | '\n' | '\t' | '\$' | "${" NAME "}" } '"' ;
```

- **A list in a list** gives its members to it: `run [CC, FLAGS, "-c", "a.c"]` with `let FLAGS := ["-O2", "-g"]` has five words. Where a list is due, any expression that gives one will do, so `rule "a" : glob("*.c")` needs no brackets.
- `true`, `false`, `glob` and `env` can't be names of a `let`. Each attribute and each mark stands once in a rule.
- White space and `#` comments may stand between any two tokens. A newline has no meaning.
- In a string `${NAME}` is the value of a `let`. `\$` is a plain `$`, so `"echo \${HOME}"` hands `${HOME}` to the shell. A `$` that isn't before `{` is itself. A backslash before any other character is an error.
- `default` names the goals when the command line names none, and may stand once. Without it the first `rule` or `npk_binary` in the file is the goal.
- An output that two rules name is an error (`NPKMAKE-GRAPH-002`).
- A name is given a value once, before it's used. There's no recursion, so nothing can loop.
- `run` starts the program with exactly these arguments and no shell. A program's name with a `/` in it is a path from the rule's directory; one without is looked up in the `PATH` that the recipe gets. `shell` gives the text to `/bin/sh -e -c`. Steps of a rule run in order and stop at the first failure.
- Attributes of a rule: `tools`, `env` (names passed on), `depfile`, `order_only`, `cwd`, `outside` (`true` or `false`). An unknown attribute is an error, and so is a value of the wrong kind.
- `glob` takes `*`, `?` and `[...]` within one path part, and `**` for any number of them. Its result is sorted as bytes, and each name occurs once. Names that start with `.` need the pattern to say so. `**` doesn't go through links to directories, so it always ends, and as the last part it stands for files.
- `env("X")` reads a variable while the file is read, and one that isn't set is an empty string. The value goes into the words of the rules that use it, so they change with it.
- A rule without steps is allowed when it's `@phony`: it names other targets. A phony target has no file and no record, and whatever needs one runs each time (doc 02 §3). With `@precious` a recipe that fails leaves what it wrote.
- With `cwd` the steps run there. Names of inputs, outputs, tools and the depfile still start from the `Npkfile`'s directory; the program of a `run` starts from `cwd`.
- The directory that an output lies in is made before the recipe runs, as the example needs in a fresh clone.
- A path is relative to the `Npkfile`'s directory. A path outside it is allowed as an input or a tool, and an error as an output unless the rule has `outside = true`.

### 1.3 `npk_binary`

It becomes three ordinary nodes: `npkc entry -o X.ll`, `llc` to `X.o`, and the link with `npkrt.o`. Their command lines are those in Nitpick's build reference for the pinned release: with `opt = "-O2"` the second node runs LLVM's `opt` before `llc`, and with `"-O0"`, the default, only `llc`. `compiler`, `optimizer`, `llc` and `linker` name the programs, `npkc`, `opt`, `llc` and `ld.lld` if they're left out, and `runtime` names `npkrt.o`, which else lies beside the compiler. **Which source files count** is a question the compiler must answer, because an `.npk` file names others. The pinned `npkc` can't write a depfile, and nothing here is built as if it could. So the inputs are every `*.npk` file below the entry's directory and below the directories in `tools`. A program whose sources lie elsewhere too names those directories in `tools`. That's more than needed and never too little for them; early cutoff keeps the cost to one compile.

With `elide = true` the nodes of doc 02 §5 stand before the first one. Until `npkg` can write a manifest for a program outside Nitpick's tree, `elide = true` is an error that says so.

## 2. The `Makefile` frontend

**The reference is GNU Make 4.4.1** as a pinned program, and POSIX 2024 where the Makefile has `.POSIX`. "Compatible" means the subset in this section, and what's outside is **refused by name** with the line, and never skipped.

Which features the pinned corpus (doc 04 §5) uses is counted in [`tests/corpus/FEATURES.md`](../../tests/corpus/FEATURES.md). All but one were in the lists here: `lz4` writes a response file with `$(file >NAME,TEXT)`, so `file` was added (§2.2).

### 2.1 Variables

A variable has two separate properties. The reviewed plan mixed them in one list.

| Property | Values |
| :--- | :--- |
| **Flavor**: when is the value expanded? | recursive, simple |
| **Origin**: who set it, and so who wins? | from weak to strong: default, environment, file, environment with `-e`, command line, override; and automatic |

The operators set both:

| Assignment | What it does |
| :--- | :--- |
| `=` | Recursive. Expanded at each use. |
| `:=`, `::=` | Simple. Expanded now. |
| `:::=` | Expanded now, `$` doubled, stored as recursive. |
| `?=` | If the variable isn't defined, the same as `=`. So its flavor is recursive. |
| `+=` | Adds a space and the text. Recursive stays recursive and the text isn't expanded; simple stays simple and the text is expanded now; undefined acts as `=`. |
| `!=` | Runs the shell now, turns newlines into spaces, and stores the result as a **recursive** variable. GNU Make's `$(flavor V)` says `recursive`: tried. |
| `define` … `endef` | A value with newlines, with any of the operators above. |

- A stronger origin isn't replaced by a weaker one, except with `override`. `undefine` follows the same rule.
- Values that belong to a target or a pattern (`prog: CFLAGS = -g`) hold for the target and its prerequisites, unless `private`.
- `export`, `unexport` and `.EXPORT_ALL_VARIABLES` say what recipes get. A variable from the environment is passed on with the file's new value.
- **`MAKE`** has the running program's path as its default, and a user may override it like any other variable: `make MAKE=foo` gives `foo`, tried. `MAKELEVEL`, `MAKEFLAGS`, `MAKECMDGOALS`, `CURDIR`, `SHELL` and `.SHELLFLAGS` have GNU's rules, and `SHELL` from the environment isn't used.
- A variable that names itself is an error with the chain of names (`Recursive variable ... references itself`). The depth of expansion, with functions in functions counted, is limited to 256 besides, and that's `npkmake`'s own limit. GNU Make 4.4.1 has none and ends with a signal on `A = $(call A)`: tried.

### 2.2 Functions

37 are provided since Stage 1, and `file` since Stage 2:

`subst patsubst strip findstring filter filter-out sort word wordlist words firstword lastword` (12) · `dir notdir suffix basename addsuffix addprefix join wildcard realpath abspath` (10) · `if or and foreach call value eval origin flavor shell` (10) · `error warning info` (3) · `let intcmp` (2, new in 4.4) · `file` (`>`, `>>` and `<`; it acts when it's expanded, with `-n` too, as in GNU Make)

`guile` and `load` are refused by name in the first release.

- **`wildcard`**: the result for each pattern is sorted as bytes, the patterns keep their order, and a name that two patterns match appears twice. `$(wildcard *.c a*)` in a directory with `a.c`, `ab` and `b.c` is `a.c b.c a.c ab`: tried.
- `sort` sorts as bytes and drops repeats. `shell` sets `.SHELLSTATUS`.
- Arguments are split at commas before expansion, at the level of the function's own parentheses. Leading white space of the first argument goes, as GNU Make has it.

### 2.3 Rules

- Explicit rules with one or more targets, grouped targets (`&:`), double-colon rules, static patterns, pattern rules, suffix rules, order-only prerequisites after `|`, target variables, `VPATH` and `vpath`, `.SECONDEXPANSION`.
- Automatic variables: `$@ $< $^ $+ $? $* $| $%`, and their `D` and `F` forms.
- Special targets: `.PHONY .DELETE_ON_ERROR .PRECIOUS .INTERMEDIATE .SECONDARY .NOTINTERMEDIATE .ONESHELL .SILENT .IGNORE .NOTPARALLEL .WAIT .SUFFIXES .DEFAULT .POSIX .EXPORT_ALL_VARIABLES`. **`.DEFAULT_GOAL` is a variable** and not a target.
- Archive members (`lib.a(x.o)`) are refused by name in the first release.
- Built-in rules and variables: those for C, C++, assembler, Fortran, Objective-C, Pascal, Ratfor, shell, yacc and lex, in the words that `make -p` prints, written out in one file of the source. `-r` and `-R` turn them off. A Makefile that leans on another built-in rule gets "no rule", as it would with `-r`.

**The search for a pattern rule**, for a target without a recipe of its own:

1. Take all pattern rules whose target pattern matches, in the order of the file, with the match-anything rules only when they're terminal or the target has no other. Sort them by the length of the stem, shortest first; equal ones keep their order.
2. **First round:** the first rule all of whose prerequisites exist or are named as a target or prerequisite somewhere in the Makefile wins.
3. **Second round:** only if none did, the same with prerequisites that could be made by another pattern rule. A rule is used at most once in one chain.
4. Files made in the middle of a chain are intermediate: they're deleted at the end, and one that's missing doesn't by itself cause work, unless `.SECONDARY` or `.PRECIOUS` says otherwise.

So a rule with a longer stem whose prerequisite exists wins over one with a shorter stem that needs a chain. Tried with `%.o: %.x`, `f%.o: %.y`, `%.y: %.z` and the files `foo.x` and `oo.z`: the first rule is used.

### 2.4 Text

- Lines are joined at `\` and newline: outside recipes the two and the white space around become one space; inside a recipe they stay, and the shell sees them. `#` starts a comment outside recipes, and `\#` doesn't.
- **A recipe line starts with a TAB**, or with the character in `.RECIPEPREFIX`. A line with spaces there is an error as in GNU Make (`missing separator`), with its line number, and with eight spaces the message asks for the TAB. Accepting spaces was in the reviewed plan; it would let a Makefile pass here that no other `make` can read, and what's a recipe and what isn't would be a guess. `Npkfile` is the way out of the TAB.
- Conditionals `ifdef ifndef ifeq ifneq else endif` with `else ifeq` and so on, on a stack of at most 10,000. They're decided while reading, and lines in a branch that isn't taken aren't parsed beyond counting.
- `include`, `-include`, `sinclude`: a file that's missing is remembered, all rules are read, and an attempt is made to build each included file. If one changed, the whole Makefile is read again from the start, with `MAKE_RESTARTS` counted. More than 100 restarts is an error of ours.

## 3. Depfiles

Two roads, with different rules.

**In a `Makefile`** a depfile is an included Makefile and has only GNU Make's rules. A header that's gone and has no line of its own is an error, exit 2; with `-MP`'s line for it, it's fine: both tried. This isn't softened, because the same Makefile must do the same thing under both programs.

**In an `Npkfile`** `depfile = "x.d"` names a file that a recipe writes and `npkmake` reads as doc 02 §3 says. The reader takes what these producers write:

| Producer | What it writes |
| :--- | :--- |
| GCC and Clang, `-MD`, `-MMD`, `-MF`, `-MT`, `-MQ`, `-MP` | GCC 13.3 and Clang 18.1.3 write a space as `\ `, `#` as `\#` and `$` as `$$`. Several targets can precede the colon. Long lines continue with `\` and a newline. With `-MP` each header also gets an empty rule. |
| `npkcee` | At `4da0a2f` the same options and `-M` and `-MM` include files read by C23 `#embed`. With `-MP` these get empty rules too. Backslashes before spaces and tabs are doubled, so the reader recovers all 30 header names in the fixtures. |
| `npkasm` | At `3874a6a` the options `-M`, `-MD`, `-MF`, `-MT`, `-MQ` and `-MP` name `%include` and `incbin` files, with ` : ` after the target. The last of `-MT` and `-MQ` counts. A backslash before a space in a name isn't doubled, so such a name reads as another one. See the [assembly example](../../README.md#assembly-with-npkasm). |

- `\` before any other character is that character itself, so a Windows path isn't changed. Backslashes before a space or a TAB count in pairs, as GNU Make reads them. Before `#` only the last one is the escape, since neither compiler doubles those in front of it; GNU Make reads such a name in another way.
- `-MT` writes its text without escapes, so a name with a space there can't be read back. That's an error with the hint to use `-MQ`.
- What the compilers' own files can't say: Clang writes every backslash in a name as a slash, and a TAB without an escape; GCC ends a name with a backslash as it is, and at a line's end that joins the next line.
- A target in the file that isn't the rule's output, nor the depfile itself, is an error: the file belongs to somebody else. A later line with nothing behind its colon is `-MP`'s and is passed over.
- Bytes from 0x80 on are passed through. A NUL, a colon that's missing and a file of over 64 MiB are errors.
- A name is compared after `./` and `//` are taken out. `..` stays, since a symbolic link can make it mean something else.

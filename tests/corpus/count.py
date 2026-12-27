#!/usr/bin/env python3
"""Counts what the Makefiles of the pinned projects use, from their text alone.

    tests/corpus/fetch.sh && tests/corpus/count.py            checks FEATURES.md
    tests/corpus/count.py --write                             writes it

It's a count of the text and not a parser: a use in a branch that's never taken
counts, and so does one in a comment at the end of a recipe line.
"""
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
FUNCTIONS = ("subst patsubst strip findstring filter filter-out sort word wordlist words firstword lastword "
             "dir notdir suffix basename addsuffix addprefix join wildcard realpath abspath "
             "if or and foreach call value eval origin flavor shell error warning info let intcmp file guile").split()
SPECIAL = ("PHONY DELETE_ON_ERROR PRECIOUS INTERMEDIATE SECONDARY NOTINTERMEDIATE ONESHELL SILENT IGNORE NOTPARALLEL "
           "WAIT SUFFIXES DEFAULT POSIX EXPORT_ALL_VARIABLES SECONDEXPANSION LOW_RESOLUTION_TIME").split()
REFUSED = {"function file", "function guile", "archive member", "directive load"}
ASSIGN = re.compile(r"^(?:(?:export|override|private|unexport)\s+)*([^\s:#=!?+]+)\s*(:::=|::=|:=|\?=|\+=|!=|=)")


def logical(text):
    """(is a recipe line, text) for each line, joined at a backslash, without comments outside recipes."""
    out, hold, recipe, inside = [], "", False, False
    for line in text.split("\n"):
        if not hold:
            recipe = line.startswith("\t") and inside
        if line.endswith("\\"):
            hold += line[:-1] + " "
            continue
        whole, hold = hold + line, ""
        if not recipe:
            whole = re.sub(r"(?<!\\)#.*", "", whole)
            s = whole.strip()
            if not s:
                continue
            if not re.match(r"(ifn?def|ifn?eq|else|endif)\b", s):
                inside = ":" in s and not ASSIGN.match(s)
        out.append((recipe, whole.strip()))
    return out


def count(text):
    n = Counter()
    for recipe, s in logical(text):
        for f in re.findall(r"(?<!\$)(?:\$\$)*\$[({]([a-z-]+)[ \t]", s):
            if f in FUNCTIONS:
                n["function " + f] += 1
        for a in re.findall(r"(?<!\$)(?:\$\$)*\$(?:([@<^+?*|%])|[({]([@<^+?*|%][DF]?)[)}])", s):
            n["automatic $" + (a[0] or f"({a[1]})")] += 1
        n["reference $(X:a=b)"] += len(re.findall(r"(?<!\$)\$[({][^\s(){}:$]+:[^\s(){}=]*=", s))
        n["reference $($(X))"] += len(re.findall(r"(?<!\$)\$[({][^\s(){}$,]*\$[({]", s))
        if recipe:
            n["recipe lines"] += 1
            head = re.match(r"[@+\- ]*", s).group()
            for c, what in (("@", "recipe line with @"), ("-", "recipe line with -"), ("+", "recipe line with +")):
                n[what] += c in head
            n["recipe calls $(MAKE)"] += bool(re.search(r"\$[({]MAKE[)}]", s))
            continue
        word = re.match(r"(ifdef|ifndef|ifeq|ifneq|else|endif|include|-include|sinclude|define|endef|export|unexport|override|private|undefine|vpath|load)\b", s)
        if word:
            what = word.group(1)
            if what == "else" and re.match(r"else\s+if", s):
                what = "else if..."
            n["directive " + what] += 1
            if what not in ("define", "export", "override", "private", "unexport"):
                continue
        a = ASSIGN.match(s)
        if a:
            n["operator " + a.group(2)] += 1
            n["variable VPATH"] += a.group(1) == "VPATH"
            n["variable .DEFAULT_GOAL"] += a.group(1) == ".DEFAULT_GOAL"
            n["variable SHELL or .SHELLFLAGS"] += a.group(1) in ("SHELL", ".SHELLFLAGS")
            continue
        if ":" not in re.sub(r"\$[({][^(){}]*[)}]", "", s):
            continue
        left, right = re.sub(r"\$[({][^(){}]*[)}]", lambda m: "V" * len(m.group()), s).split(":", 1)
        targets = left.split()
        special = [t[1:] for t in targets if t[1:] in SPECIAL and t[0] == "."]
        for t in special:
            n["target ." + t] += 1
        if special:
            continue
        if right.startswith(":") and not right.startswith((":=", "::=")):
            n["rule ::"] += 1
        elif left.rstrip().endswith("&"):
            n["rule &:"] += 1
        elif re.match(r"\s*(?:(?:export|override|private)\s+)*[\w.-]+\s*(?::::=|::=|:=|\?=|\+=|!=|=)", right):
            n["rule with a variable"] += 1
        elif re.match(r"[^:=|]*%[^:=]*:", right) or (right.count(":") and "%" in right):
            n["rule with a static pattern"] += 1
        elif "%" in left:
            n["rule with a pattern"] += 1
        elif re.fullmatch(r"\.[A-Za-z]\w*(\.[A-Za-z]\w*)?", left.strip()):
            n["rule with suffixes"] += 1
        else:
            n["rule, explicit"] += 1
        n["rule with order-only prerequisites"] += "|" in right.split(";")[0]
        n["rule with its recipe after ;"] += ";" in right
        n["archive member"] += bool(re.search(r"\w\.a\(", s))
    return +n


def main():
    pins = tomllib.loads((HERE / "pins.toml").read_text())
    each = {}
    for name, p in pins.items():
        each[name] = sum((count((HERE / "cache" / name / f).read_text(errors="replace")) for f in p["files"]), Counter())
    names = list(each)
    total = sum(each.values(), Counter())
    out = ["# What the seven projects' Makefiles use", "",
           "Written by `count.py` from the files that `pins.toml` names. It counts the text, and a branch that's never taken counts too.", "",
           "| | " + " | ".join(names) + " | all |", "| :--- |" + " ---: |" * (len(names) + 1)]
    for f in sorted(total):
        shown = "`" + f.split(" ", 1)[1].replace("|", "\\|") + "`" if f.split(" ")[0] in ("function", "automatic", "operator", "directive", "target", "reference", "variable") else f
        kind = f.split(" ")[0] + " " if shown[0] == "`" else ""
        out.append(f"| {kind}{shown} | " + " | ".join(str(each[p][f] or "") for p in names) + f" | {total[f]} |")
    unused = [f for f in FUNCTIONS if not total["function " + f]]
    out += ["", "**Functions that none of them uses:** " + ", ".join(f"`{f}`" for f in unused) + ".", "",
            "**Used, and refused by npkmake's first release:** " + (", ".join(sorted(f for f in total if f in REFUSED)) or "nothing") + ".", ""]
    text = "\n".join(out)
    if sys.argv[1:] == ["--write"]:
        (HERE / "FEATURES.md").write_text(text)
    elif (HERE / "FEATURES.md").read_text() != text:
        raise SystemExit("FEATURES.md isn't what the count gives; count.py --write writes it")
    print(f"{len(names)} projects, {sum(len(p['files']) for p in pins.values())} Makefiles, {len(total)} features")


if __name__ == "__main__":
    main()

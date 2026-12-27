#!/usr/bin/env python3
"""Plants faults in a copy of the source, one at a time. The tests have to find each.

    LLVM_BIN=... GNU_MAKE=... tests/planted.py
"""
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GNU = os.environ.get("GNU_MAKE", "")

# file, what's there, what's put in its place
FAULTS = [
    ("contracts/dag_spec", "if (a.ctime_nsec != b.ctime_nsec) { pass false; }", ""),
    ("contracts/dag_spec", "if (a.ino != b.ino)               { pass false; }", ""),
    ("contracts/dag_spec", "if (!f.outputs_same)    { pass RebuildReason.OutputChanged; }", ""),
    ("contracts/dag_spec", "(RebuildReason.EarlyCutoffHit) { pass false; }", "(RebuildReason.EarlyCutoffHit) { pass true; }"),
    ("contracts/dag_spec", "{ held = held - 1i64; back = 1i64; } },\n        (TokenEvent.JobEnded)", "{ back = 1i64; } },\n        (TokenEvent.JobEnded)"),
    ("contracts/dag_spec", "if (running > 1i64) { need = running - 1i64; }", ""),
    ("cache/key", "    drop buf_u64(b, s.len);\n", ""),
    ("cache/key", 'drop put(@b, "tools");', 'drop put(@b, "recipe");'),
    ("cache/state", "List<TraceRecord>:all = raw read_disk(false);", "List<TraceRecord>:all = raw list_init::<TraceRecord>(4i64);"),
    ("cache/state", "if (s.mine.count == 0i64) { pass true; }", "if (s.mine.count < 99i64) { pass true; }"),
    ("cache/serialize", "if (!(raw t_less(prev, string_from_bytes(t.target.ptr, t.target.len)))) { pass none; }", ""),
    ("cache/serialize", "raw t_slice(s, body_end, s.len)))) { pass none; }", "raw t_slice(s, body_end, s.len)))) { }"),
    ("cache/serialize", "if ((tag <= last) || (tag > 8i64))", "if (tag > 8i64)"),
    ("cache/serialize", "if (seen != 382i64) { r.ok = false; }", ""),
    ("cache/serialize", "(version != 1i64) || ", ""),
    ("cache/serialize", "if (r.at != fend) { r.ok = false; }", ""),
    ("graph/topo", "if (colour[m] == 1i64) {", "if (colour[m] == 3i64) {"),
    ("graph/topo", "next[top] = at + 1i64;", "next[top] = f.rules[r].inputs.count;"),
    ("parse/npkfile", "if (raw p_leaves(raw l_view(r.outputs, i))) {", "if (false) {"),
    ("parse/npkfile", "if (!x.failed) { drop check_outputs(@x, @f); }", ""),
    ("parse/npkfile", "if (e == 36u8)  { d = 36u8; }", ""),
    ("sched/scheduler", "if (!good) { drop remove_changed(@was); pass (0i64 - 1i64); }", "if (!good) { pass (0i64 - 1i64); }"),
    ("sched/scheduler", "bool:same = raw stamp_same(now.stamp, was.stamps[i]);", "bool:same = false;"),
    ("sched/scheduler", "if (!made.all_there) {", "if (!made.ok) {"),
    ("sched/scheduler", "f.outputs_same = raw same_files(store.recs[at].outputs, was.list);", "f.outputs_same = true;"),
    ("sched/scheduler", "f.env_same = raw t_eq(string_from_bytes(store.recs[at].environment.ptr, store.recs[at].environment.len), d_env);", "f.env_same = true;"),
    ("sched/scheduler", "outputs_exist: was.all_there", "outputs_exist: true"),
    ("sched/scheduler", "good: (e.exited && (e.code == 0i64))", "good: e.exited"),
    ("sched/scheduler", "good: (e.exited && (e.code == 0i64))", "good: (e.code == 0i64) || (!e.exited)"),
    ("sched/scheduler", "if (got < 0i64) { o.code = EXIT_BUILD; break; }", "if (got < 0i64) { o.code = EXIT_BUILD; continue; }"),
    ("sys/file_hash", "if (!(raw stamp_same(before.stamp, after.stamp))) {", "if (false) {"),
    ("sys/file_hash", "if (!(raw stamp_same(after.stamp, named.stamp))) {", "if (false) {"),
    ("sys/file_hash", "if (s.have >= 56i64) { room = 128i64; }", "if (s.have > 56i64) { room = 128i64; }"),
    ("sys/file_hash", "if (s.have < 64i64) { pass NIL; }", "if (s.have <= 64i64) { pass NIL; }"),
    ("sys/sys_ext", "if ((mask & (raw STATX_WANTED())) != (raw STATX_WANTED()))", "if (mask == 0i64)"),
    ("sys/sys_ext", "if (!l.ok) { break; }", "break;"),
    ("sys/sys_ext", "if (above.found == Found.Yes) { if (!(raw is_directory(above.stamp))) { pass (raw stat_none(Found.No)); } }", ""),
    ("sys/path_tool_hash", 'if (dir.len == 0i64) { dir = "."; }', "if (dir.len == 0i64) { }"),
    ("sys/path_tool_hash", 'if ((st.stamp.mode & 73u32) != 0u32) { drop field(@s, "program"); } else { drop field(@s, "file"); }', 'drop field(@s, "file");'),
    ("sys/launch", "Result<int64>:m = sx_sigmask(0i64);", "Result<int64>:m = sx_sigmask(16384i64);"),
    ("sys/launch", "for (int64:n in 1i64..64i64)", "for (int64:n in 1i64..12i64)"),
    ("sys/launch", 'if (raw t_eq(how, "g")) {', "if (false) {"),
    ("sys/launch", "if (!(raw sx_chdir(dir))) { pass", "if (false) { pass"),
    ("sys/launch", "if (to_eof && (fds.count == 0i64)) { break; }", "if (to_eof) { break; }"),
    ("sys/launch", "    driver_retire(j.slot);\n", ""),
    ("sys/launch", "if (child.err == WouldBlock) { pass (raw no_job(StartFault.Full)); }", ""),
    ("eval/strpool", "if (raw t_eq(string_from_bytes(p.items[i].ptr, p.items[i].len), s)) { pass at; }",
     "if ((raw fnv1a(string_from_bytes(p.items[i].ptr, p.items[i].len))) == (raw fnv1a(s))) { pass at; }"),
    ("eval/vars", "if (v.env_wins && (v.all[i].origin == Origin.Environment))", "if (false)"),
    ("eval/vars", "if (v.all[i].pass_on == Pass.Kept) { pass false; }", ""),
    ("eval/vars", "if (v.all[i].from_env) { pass true; }", ""),
    ("eval/vars", 'if (raw t_eq(name, "SHELL")) { v.shell_there = true; continue; }', ""),
    ("eval/vars", "if (v.var_line > 0i64) { v.bad_line = v.var_line; }", ""),
    ("eval/expand", "if (v.depth >= (raw DEPTH_LIMIT())) {", "if (v.depth >= 1000000i64) {"),
    ("eval/expand", "if ((v.all[i].busy > 0i64) && (!v.all[i].callable)) {", "if (v.all[i].busy > 0i64) {"),
    ("eval/expand", "if (s.ptr[i] == open) { deep = deep + 1i64; }", ""),
    ("eval/expand", "if (p.open) { pass (raw pattern_words(from, to, value)); }", ""),
    ("eval/assign", "if ((op == Op.Conditional) && v.all[i].defined) { pass NIL; }", ""),
    ("eval/assign", "if (f == Flavor.Simple) { more = raw expand(v, text); }", ""),
    ("eval/assign", "if (s.ptr[i] == 36u8) { drop buf_byte(@b, 36u8); }", ""),
    ("eval/assign", "if ((value.len > 0i64) && (more.len > 0i64)) {", "if (value.len > 0i64) {"),
    ("eval/assign", 'if (raw first_word_is(s, 0i64, "define")) { deep = deep + 1i64; }', ""),
    ("eval/words", "if ((before.len + after.len) > w.len) { pass false; }", ""),
    ("eval/words", "if (fits && (to.len == 0i64)) { w = raw next_word(text, w.hi); continue; }", ""),
    ("eval/words", "if (x.len != y.len) { c = 1i64;", "if (false) { c = 1i64;"),
    ("eval/glob", "if (!said) { pass false; }", ""),
    ("eval/glob", "if ((lo == 93u8) && (!first)) {", "if (lo == 93u8) {"),
    ("eval/functions", "if (n < outer) { n = outer; }", ""),
    ("eval/functions", "if (!v.failed) { out = raw apply(v, f.id, @args); }", "out = raw apply(v, f.id, @args);"),
    ("driver/makeflags", "if (c == 36u8) { drop buf_byte(@b, 36u8); }", ""),
    ("driver/makeflags", "if ((raw is_space(c)) || (c == 92u8)) { drop buf_byte(@b, 92u8); }", "if (raw is_space(c)) { drop buf_byte(@b, 92u8); }"),
    ("driver/makeflags", "if (minus) { s.kind = ServerKind.Closed; }", ""),
    ("driver/makeflags", "if (v.all[at].flavor == Flavor.Simple) { drop buf_byte(@b, 58u8); }", ""),
    ("driver/cli", 'if (raw t_eq(w, "--")) { ended = true; continue; }', 'if (raw t_eq(w, "--")) { continue; }'),
    ("driver/cli", 'if (hits > 1i64) { drop o_fail(o, "more than one option begins with --", name, ""); }', ""),
    ("driver/cli", "if (raw t_eq(n, name)) { pass (raw long_row(key)); }", ""),
    ("npkmake", "if (idle.len > 0i64) {", "if (false) {"),
    ("npkmake", "if (dir.len > 0i64) {", "if (false) {"),
]

# The programs that a fault in a directory of the source needs, with the check
# that has to find it. Faults in the others are for the seed and the thin path.
THIN = [("tests/seed/npkmake_seed.npk", "seed", "import subprocess; assert subprocess.run([program]).returncode == 0"),
        ("src/npkmake.npk", "npkmake", "import thin_path; thin_path.run_all(program, work)")]
SYSTEM = [("tests/drive/system.npk", "system", "import system; system.run_all(program, work, False)")]
EVAL = [("tests/drive/eval.npk", "eval", "import variables; bad = variables.run_all(program, gnu, work, True)[3]; assert not bad, bad[0]")]
OPTIONS = [("tests/drive/options.npk", "options", "import options; n, bad = options.run_all(program, gnu, work); assert not bad, bad[0]")]
CHECKS = {"sys": SYSTEM + THIN[1:], "eval": EVAL, "driver": OPTIONS + THIN[1:]}


def try_one(i):
    name, old, new = FAULTS[i]
    with tempfile.TemporaryDirectory(prefix="npkmake-planted-") as t:
        copy = Path(t) / "npkmake"
        for part in ("src", "scripts", "tests"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__", "corpus"))
        (copy / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
        f = copy / "src" / (name + ".npk")
        text = f.read_text()
        if text.count(old) != 1:
            return i, "STALE", f"the text is there {text.count(old)} times"
        f.write_text(text.replace(old, new))
        for source, program, check in CHECKS.get(name.split("/")[0], THIN):
            r = subprocess.run([copy / "scripts/build.sh", "-O0", source, "build/" + program], capture_output=True, text=True)
            if r.returncode != 0:
                return i, "NOT BUILT", (r.stdout + r.stderr)[:300]
            code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                    "program = Path(sys.argv[2]); work = Path(sys.argv[3]); gnu = sys.argv[4]; " + check)
            # no check waits this long; a fault may make a program that never ends
            try:
                r = subprocess.run([sys.executable, "-B", "-c", code, copy / "tests", copy / "build" / program, Path(t) / ("work-" + program), GNU],
                                   capture_output=True, text=True, timeout=300)
            except subprocess.TimeoutExpired:
                return i, "found", f"by {program}: it doesn't end"
            if r.returncode != 0:
                said = [x for x in r.stderr.strip().splitlines() if x[:1] != " " and not x.startswith("Traceback")]
                return i, "found", f"by {program}: " + (said or ["?"])[-1][:110]
        return i, "MISSED", ""


def main():
    if not GNU:
        raise SystemExit("set GNU_MAKE to the program of GNU Make 4.4.1")
    if not os.environ.get("LLVM_BIN"):
        raise SystemExit("set LLVM_BIN to the directory with llc, opt and ld.lld")
    found = 0
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for i, verdict, why in pool.map(try_one, range(len(FAULTS))):
            found += verdict == "found"
            print(f"{i + 1:2} {verdict:9} {FAULTS[i][0]}: {why}", flush=True)
    print(f"{found} of {len(FAULTS)} planted faults found")
    raise SystemExit(found != len(FAULTS))


if __name__ == "__main__":
    main()

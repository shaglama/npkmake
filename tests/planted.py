#!/usr/bin/env python3
"""Plants faults in a copy of the source, one at a time. The tests have to find each.

    LLVM_BIN=... tests/planted.py
"""
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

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
    ("sched/scheduler", "good: (w.value.status == 0i64)", "good: true"),
    ("sched/scheduler", "if (got < 0i64) { o.code = EXIT_BUILD; break; }", "if (got < 0i64) { o.code = EXIT_BUILD; continue; }"),
    ("sys/file_hash", "if (raw stamp_same(before.stamp, after.stamp)) {", "if (true) {"),
]


def try_one(i):
    name, old, new = FAULTS[i]
    with tempfile.TemporaryDirectory(prefix="npkmake-planted-") as t:
        copy = Path(t) / "npkmake"
        for part in ("src", "scripts", "tests"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        (copy / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
        f = copy / "src" / (name + ".npk")
        text = f.read_text()
        if text.count(old) != 1:
            return i, "STALE", f"the text is there {text.count(old)} times"
        f.write_text(text.replace(old, new))
        for source, program in (("tests/seed/npkmake_seed.npk", "seed"), ("src/npkmake.npk", "npkmake")):
            r = subprocess.run([copy / "scripts/build.sh", "-O0", source, "build/" + program], capture_output=True, text=True)
            if r.returncode != 0:
                return i, "NOT BUILT", (r.stdout + r.stderr)[:300]
        if subprocess.run([copy / "build/seed"], capture_output=True).returncode != 0:
            return i, "found", "by the seed"
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import thin_path; "
                "thin_path.run_all(Path(sys.argv[2]), Path(sys.argv[3]))")
        r = subprocess.run([sys.executable, "-B", "-c", code, copy / "tests", copy / "build/npkmake", Path(t) / "work"],
                           capture_output=True, text=True)
        if r.returncode == 0:
            return i, "MISSED", ""
        return i, "found", (r.stderr.strip().splitlines() or ["?"])[0][:110]


def main():
    if not os.environ.get("LLVM_BIN"):
        raise SystemExit("set LLVM_BIN to the directory with llc, opt and ld.lld")
    found = 0
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        for i, verdict, why in pool.map(try_one, range(len(FAULTS))):
            found += verdict == "found"
            print(f"{i + 1:2} {verdict:9} {FAULTS[i][0]}: {why}")
    print(f"{found} of {len(FAULTS)} planted faults found")
    raise SystemExit(found != len(FAULTS))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Plants faults in a copy of the source, one at a time. The tests have to find each.

    LLVM_BIN=... GNU_MAKE=... JSONSCHEMA=... tests/planted.py [FILE or NUMBER ...]

With files, like sched/make_run, or numbers, only those. The checks of each file run once
without a fault too: one that fails then would find everything.

Some faults show only when two things fall into one step of the kernel's clock, a
thousandth of a second here. So one that's missed is tried up to four times more at the
end, by itself, when nothing else keeps the machine busy.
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
    ("contracts/dag_spec", "held: t.held - 1i64, running: t.running }, give_back: 1i64", "held: t.held, running: t.running }, give_back: 1i64"),
    ("contracts/dag_spec", "held: t.running - 1i64, running: t.running }, give_back: t.held - (t.running - 1i64)", "held: t.held, running: t.running }, give_back: 0i64"),
    ("cache/key", "    drop buf_u64(b, s.len);\n", ""),
    ("cache/key", 'drop put(@b, "tools");', 'drop put(@b, "recipe");'),
    ("cache/state", "List<TraceRecord>:all = raw read_disk(false);", "List<TraceRecord>:all = raw list_init::<TraceRecord>(4i64);"),
    ("cache/state", "if (none && (!s.stamps.changed)) { pass true; }", "if (s.written < 99i64) { pass true; }"),
    ("cache/serialize", "if (!(raw t_less(prev, string_from_bytes(t.target.ptr, t.target.len)))) { pass none; }", ""),
    ("cache/serialize", "raw t_slice(s, body_end, s.len)))) { pass o; }", "raw t_slice(s, body_end, s.len)))) { }"),
    ("cache/serialize", "if ((tag <= last) || (tag > 8i64))", "if (tag > 8i64)"),
    ("cache/serialize", "if ((seen | 128i64) != 510i64) { r.ok = false; }", ""),
    ("cache/serialize", "(version != 1i64) || ", ""),
    ("cache/serialize", "if (r.at != fend) { r.ok = false; }", ""),
    ("graph/topo", "if (colour[m] == 1i64) {", "if (colour[m] == 3i64) {"),
    ("graph/topo", "next[top] = at + 1i64;", "next[top] = plain;"),
    ("parse/npkfile", "if ((!r.outside) && (raw p_leaves(o))) {", "if (false) {"),
    ("parse/npkfile", "if (!x.failed) { drop check_outputs(@x, @f); }", ""),
    ("parse/npkfile", "if (e == 36u8)  { d = 36u8; }", ""),
    ("sched/scheduler", "if (!f.rules[b.tasks[h].rule].precious) { drop remove_changed(@b.tasks[h].was); }", ""),
    ("sched/scheduler", "bool:same = raw stamp_same(now.stamp, was.stamps[i]);", "bool:same = false;"),
    ("sched/scheduler", "if (!made.all_there) {", "if (!made.ok) {"),
    ("sched/scheduler", "seen.outputs_same = raw same_files(store.recs[at].outputs, was.list);", "seen.outputs_same = true;"),
    ("sched/scheduler", "seen.env_same = raw t_eq(string_from_bytes(store.recs[at].environment.ptr, store.recs[at].environment.len), d_env);", "seen.env_same = true;"),
    ("sched/scheduler", "outputs_exist: was.all_there", "outputs_exist: true"),
    ("sched/scheduler", "if (e.exited && (e.code == 0i64)) {", "if (e.exited) {"),
    ("sched/scheduler", "if (e.exited && (e.code == 0i64)) {", "if ((e.code == 0i64) || (!e.exited)) {"),
    ("sched/scheduler", "if (!b.how.keep_going) { b.stop = true; }", ""),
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
    ("eval/vars", "if (v.var_line > 0i64) { v.bad_line = v.var_line; v.bad_file = v.var_file; }", ""),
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
    ("eval/functions", "if (n > 0i64) { if (t.text.ptr[n - 1i64] == 13u8) { n = n - 1i64; } }", ""),
    ("eval/functions", "if (!ended) { text = string_concat(text, \"\\n\"); }", ""),
    ("eval/expand", "drop buf_str(@b, raw reference(v, raw t_slice(text, from, end_)));\n            break;", "drop buf_str(@b, raw reference(v, raw t_slice(text, from, end_)));\n            i = end_ + 1i64; continue;"),
    ("parse/cond_include", "if ((a.op != Op.None) && (a.name_end == w.hi)) { pass false; }", ""),
    ("parse/cond_include", "if ((<-c).count >= (raw COND_LIMIT())) {", "if ((<-c).count > (raw COND_LIMIT())) {"),
    ("parse/cond_include", "if (raw cond_reads(c)) {", "if (true) {"),
    ("parse/cond_include", "if (was == CondState.Taken) { (<-c)[top].state = CondState.Over; }", ""),
    ("parse/cond_include", "if (v.mk.depth >= (raw INCLUDE_LIMIT())) {", "if (v.mk.depth >= 90i64) {"),
    ("parse/cond_include", "    v.line = line;\n    pass true;", "    pass true;"),
    ("parse/makefile", "            v.mk.targets[v.mk.targets.count - 1i64].phony = v.mk.targets[last].phony;\n", ""),
    ("parse/makefile", "if (strict != 0i64) { if (v.mk.targets[strict].is_target) { pass NIL; } }", ""),
    ("parse/makefile", "if (raw t_has_byte(name, 37u8)) { pass NIL; }", ""),
    ("parse/makefile", "    defer { drop buf_free(@b); }\n    for (int64:i in 1i64...w.count) {", "    for (int64:i in 1i64...w.count) {"),
    ("parse/makefile", "if (e < 0i64) { pass (0i64 - 1i64); }     // it takes", "if (e < 0i64) { e = i + 1i64; }     // it takes"),
    ("parse/target_vars", "if ((!v.failed) && for_some && (g.name.len == 0i64))", "if ((!v.failed) && (g.name.len == 0i64))"),
    ("parse/target_vars", "if (raw t_eq(word, \"private\"))  { g.own_only = true; continue; }", "if (raw t_eq(word, \"private\"))  { continue; }"),
    ("parse/target_vars", "    if (x.pass_on != Pass.Unsaid) { v.all[e].pass_on = x.pass_on; }\n", ""),
    ("parse/target_vars", "    if (x.pass_on != Pass.Unsaid) { v.all[e].pass_on = x.pass_on; }\n", "    if (x.pass_on != Pass.Unsaid) { v.all[e].pass_on = Pass.Exported; }\n"),
    ("parse/remake", "if (!x.may_miss) { may[at] = false; } continue;", "continue;"),
    ("parse/remake", "        drop v_pass_on(v, \"MAKE_RESTARTS\", Pass.Kept);\n", ""),
    ("parse/npkfile", "if ((raw lookup(x, name)) >= 0i64) {", "if (false) {"),
    ("parse/npkfile", "if ((v.kind != w.kind) || (v.kind == Kind.Flag))", "if (v.kind == Kind.Flag)"),
    ("parse/npkfile", "if ((p && r.phony) || (q && r.precious)) {", "if (false) {"),
    ("parse/npkfile", "{ drop sources_below(@compile.inputs, t); }", "{ }"),
    ("parse/npk_glob", "if (n.ptr[0i64] == 46u8) { continue; }", ""),
    ("parse/npk_glob", "if (!again) { drop l_push(@once, raw l_view(next, i)); }", "drop l_push(@once, raw l_view(next, i));"),
    ("parse/npk_glob", "Stat:s = raw sx_lstat(path);", "Stat:s = raw sx_stat(path);"),
    ("parse/depfile", "for (int64:i in 0i64...(n / 2i64)) { drop buf_byte(@b, 92u8); }", "for (int64:i in 0i64...n) { drop buf_byte(@b, 92u8); }"),
    ("parse/depfile", "if (after == 35u8) { keep = n - 1i64; }", ""),
    ("parse/depfile", "if ((all.count == before) && met) { continue; }", ""),
    ("parse/depfile", "if (raw t_has_byte(text, 0u8)) {", "if (false) {"),
    ("parse/depfile", "x.at = x.at + 1i64 + n;\n        x.line = x.line + 1i64;", "x.at = x.at + 1i64 + n;"),
    ("cache/key", "        if ((<-steps)[i].shell) {", "        if (false) {"),
    ("cache/key", "    drop put(@b, dir);\n", ""),
    ("graph/topo", "if (at >= (plain + f.rules[r].after.count)) {", "if (at >= plain) {"),
    ("sched/scheduler", "{ phony_prereq = true; continue; }", "{ continue; }"),
    ("sched/scheduler", "if (!(r.phony || found.moved)) {", "if (!found.moved) {"),
    ("sched/scheduler", "if (q.len > 0i64) { drop l_push(@found, q); }", ""),
    ("sched/scheduler", "if ((raw l_find(names, n)) < 0i64) { drop l_push(@names, n); }", ""),
    ("sched/scheduler", "if ((raw sx_stat(a)).found == Found.Yes) { continue; }", "continue;"),
    # running Makefiles: the rule search
    ("graph/instantiate", "if (before.long <= all[at].long) { break; }", "if (before.long < all[at].long) { break; }"),
    ("graph/instantiate", "long: (hi - lo) + from", "long: 0i64"),
    ("graph/instantiate", "if (lo >= hi) { continue; }", "if (lo > hi) { continue; }"),
    ("graph/instantiate", "if ((of_kind || between) &&", "if (of_kind &&"),
    ("graph/instantiate", "if ((of_kind || between) &&", "if (between &&"),
    ("graph/instantiate", "if ((round == 2i64) && p.terminal) { continue; }", ""),
    ("graph/instantiate", "if (again) { continue; }", ""),
    ("graph/instantiate", "if (w.target || w.fresh || w.aged) { pass true; }", ""),
    ("graph/instantiate", "if (s.said_is_enough) { pass true; } s.nearly = true;", "s.nearly = true;"),
    ("graph/instantiate", "if (s.said_is_enough) { pass true; } s.nearly = true;", "pass true;"),
    ("graph/instantiate", "if (raw is_need_of(v, s.for_, name)) { pass true; }", ""),
    ("graph/instantiate", "if (p.gone || ((p.recipe == 0i64) && (!p.of_suffix))) { continue; }", "if (p.gone) { continue; }"),
    ("graph/instantiate", "pass string_concat(dir, s);", "pass s;"),
    ("graph/instantiate", 'if (g.nodes[n].age == Age.Real) { pass NIL; }', ""),
    ("graph/instantiate", "if ((raw l_find(raw l_copy(g.back), dir)) >= 0i64) { pass NIL; }", ""),
    ("graph/instantiate", "if (a.sec != sec) { pass (a.sec > sec); }", ""),
    ("graph/instantiate", "|| w.goal || w.kept ||", "|| w.kept ||"),
    ("graph/instantiate", 'g.all_second || (raw pattern_listed(v, ".PRECIOUS", q.rule))', "g.all_second"),
    ("graph/instantiate", "if (!(raw t_starts(name, \"-l\"))) { pass \"\"; }", "if (true) { pass \"\"; }"),
    ("eval/builtin_rules", 'drop rule(v, ".c.o",', 'drop rule(v, ".c.x",'),
    ("eval/builtin_rules", "if (v.mk.targets[t].recipe != 0i64) { pass NIL; }", ""),
    ("parse/makefile", "if ((raw same_chain(v, p.deps, need)) && (raw same_chain(v, p.targets, made))) { pass NIL; }", ""),
    # and what's due
    ("sched/make_run", "if (r.g.nodes[c].middle && (!f.second)) { force = false; }", ""),
    ("sched/make_run", "pass (!(r.g.nodes[c].middle && (r.g.nodes[c].stage == Stage.New)));", "pass true;"),
    ("sched/make_run", "if ((r.needs[i].node == 0i64) || r.needs[i].after) { continue; }\n        due =", "if (r.needs[i].node == 0i64) { continue; }\n        due ="),
    ("sched/make_run", "if (due) { if (raw go_between(r, top)) { pass NIL; } }", ""),
    ("sched/make_run", "bool:due = (gone || (twice && (f.lo == f.hi)) ||", "bool:due = (gone ||"),
    ("sched/make_run", "|| r.g.nodes[n].phony);\n    bool:due", ");\n    bool:due"),
    ("sched/make_run", "if (raw was_cut(r, n, c)) { continue; }\n        drop list_push(@r.needs, Need{ node: c, after: so.after[i]", "drop list_push(@r.needs, Need{ node: c, after: so.after[i]"),
    ("sched/make_run", "if (r.g.nodes[o].age == Age.Missing) { f.age = Age.Missing; pass NIL; }", ""),
    ("sched/make_run", "if (r.just_print && (!r.in_earnest)) { r.g.nodes[n].age = Age.Newest; }", "if (false) { }"),
    ("sched/make_run", "if (was_missing && r.g.nodes[n].passing && (!r.touch) &&", "if (r.g.nodes[n].passing && (!r.touch) &&"),
    ("sched/make_run", "            f.second = false;\n", "            f.second = false; f.age = r.g.nodes[n].age; f.sec = r.g.nodes[n].sec; f.nsec = r.g.nodes[n].nsec;\n"),
    ("sched/make_run", "if (r.open[up].walk == f.walk) { r.open[up].failed = true; }", ""),
    ("sched/make_run", "if (r.g.nodes[up].has_vars) { r.g.nodes[n].scope = up; }", "if (false) { }"),
    ("graph/instantiate", "drop push_vars(v, g, up[i], true);", "drop push_vars(v, g, up[i], false);"),
    # commands
    ("sched/make_run", "if (r.just_print && (!must)) { continue; }", "if (r.just_print) { continue; }"),
    ("sched/make_run", "bool:must = (m.always || r.works[h].todo[i].always);", "bool:must = m.always;"),
    ("sched/make_run", "if (go_on && r.quiet) { pass true; }", ""),
    ("sched/make_run", "if ((raw said_of(@r.g, was.name)).precious) { pass NIL; }", ""),
    ("sched/make_run", "if ((was.age == Age.Real) && (was.sec == now.sec) && (was.nsec == now.nsec)) { pass NIL; }", ""),
    ("sched/make_run", "            drop close_all(r);\n            r.goals[r.next_goal - 1i64].over = true;\n            continue;", "            break;"),
    ("sched/make_run", "if (raw t_eq(text, \":\")) { pass Start1{ runs: false, code: 0i64 }; }", ""),
    ("sched/make_run", "if (raw plain_shell(v)) { s = raw t_slice(s, (raw marks_of(s)).at, s.len); }", ""),
    ("driver/make_main", "((o.dirs.count > 0i64) || (v.level > 0i64))", "(o.dirs.count > 0i64)"),
    ("driver/make_main", "if (r.due) { pass 1i32; }", ""),
    ("driver/make_main", 'if (goals.count > 1i64) { bad = ".DEFAULT_GOAL contains more than one target"; }', ""),
    ("parse/remake", "if ((more.keep_going != 0i64) && (o.keep_going == 0i64))", "if (more.keep_going != 0i64)"),
    ("parse/remake", "r.always = (o.always_make && (times == 0i64));", "r.always = o.always_make;"),
    ("parse/remake", "drop flags_in(v, c, s, o, overrides);", ""),
    ("parse/remake", 'pass "$(if $(MAKEOVERRIDES), -- $(MAKEOVERRIDES))";', 'pass "";'),
    ("parse/target_vars", "if (x.own_only && inherited) { continue; }\n        drop push_one", "drop push_one"),
    ("parse/target_vars", "if (outer != 0i64) { if (!(raw v_may_set(v, outer, x.origin))) { pass NIL; } }", ""),
    ("eval/expand", "if (v.outgoing > 0i64) { pass (raw started_with(v, raw v_name(v, i))); }", ""),
    ("graph/topo", "if (s.i >= made) { continue; }", "if (s.i > made) { continue; }"),
    ("parse/npkfile", "if (s.i >= maker.count) { drop list_push(@maker, i); continue; }", "if (s.i >= maker.count) { drop list_push(@maker, 0i64); continue; }"),
    # the files' times
    ("contracts/dag_spec", "    pass (nsec < now.nsec);", "    pass true;"),
    ("contracts/dag_spec", "pass (raw long_before(s.ctime_sec, s.ctime_nsec, now));", "pass true;"),
    ("contracts/dag_spec", "pass (s.ctime_sec >= (since.sec - 2i64));", "pass (s.ctime_sec >= since.sec);"),
    ("contracts/dag_spec", "pass (s.ctime_nsec >= since.nsec);", "pass (s.ctime_nsec > since.nsec);"),
    ("sys/stamps", "if (keep) { keep = raw stamp_settled(d.stamp, raw sx_now()); }", ""),
    ("sys/stamps", "if (raw stamp_same(now.stamp, t.files[s.i].stamp)) {", "if (true) {"),
    ("npkmake", "raw store_open(s.rehash);", "raw store_open(false);"),
    # the state file and the stamps
    ("cache/serialize", "if (!(raw in_order(t.found))) { r.ok = false; }", ""),
    ("cache/serialize", "if (r.has_depfile) { drop put_field(@b, 7u8, raw list_bytes(r.found)); }", "drop put_field(@b, 7u8, raw list_bytes(r.found));"),
    ("cache/serialize", "if (!(raw t_less(prev, path))) { pass false; }", ""),
    ("cache/serialize", "pass ((high << 32i64) | low);", "pass low;"),
    ("cache/serialize", "if (plen != (body_end - o.r.at)) { o.r.ok = false; }", ""),
    ("cache/serialize", "if (o.r.at != o.r.stop_at) { pass false; }", ""),
    ("cache/state", "    drop clear_left();\n    bool:ok = true;\n", "    bool:ok = true;\n"),
    ("cache/state", "    drop read_stamps(@all, false);\n", ""),
    ("cache/state", "all.files[i].have = ((now.found == Found.Yes) && (raw stamp_same(now.stamp, all.files[i].stamp)));", ""),
    ("cache/state", "if (lk.is_error) { pass none; }", "if (lk.is_error) { pass false; }"),
    ("cache/state", "string:tmp = raw tmp_name(raw FILE());", "string:tmp = raw FILE();"),
    # what a depfile names
    ("parse/depfile", "drop l_push(@all, raw from_dir(string_from_bytes(x.word.ptr, x.word.len), dir));", "drop l_push(@all, raw p_clean(string_from_bytes(x.word.ptr, x.word.len)));"),
    ("parse/depfile", "if (raw is_ours(raw from_dir(t, dir), ours, own)) { continue; }", ""),
    ("parse/depfile", "if (raw is_ours(t, ours, own)) { continue; }", ""),
    ("parse/npkfile", "if ((!r.outside) && (raw p_leaves(d))) {", "if (false) {"),
    ("graph/topo", "else { need = raw maker_in(m, raw l_view(f.rules[at].after, i - plain)); }", ""),
    ("sched/scheduler", "if (raw stamp_same(a.stamp, b.stamp)) { pass short; }", ""),
    ("sched/scheduler", "if (raw stamp_same(a.stamp, b.stamp)) { pass short; }", "pass short;"),
    ("sched/scheduler", 'if (raw t_eq(n, "/dev/null")) { continue; }', ""),
    ("sched/scheduler", "if (((raw l_find(r.inputs, n)) >= 0i64) || ((raw l_find(r.outputs, n)) >= 0i64)) { continue; }", ""),
    ("sched/scheduler", "if (!before[m]) { pass i; }", ""),
    ("sched/scheduler", "if (f.rules[m].phony) { continue; }      // it makes no file", ""),
    ("sched/scheduler", "if (raw listed(seen, d)) { pass true; }", ""),
    ("sched/scheduler", "    pass (raw listed(store.recs[made].outputs, d));", "    pass false;"),
    ("sched/scheduler", "&& (raw stamp_settled(last.stamp, began))) {", "&& false) {"),
    ("sched/scheduler", "if (!now.all_there) {", "if (!now.ok) {"),
    ("sched/scheduler", "if (!(raw stamp_touched(now.stamps[i], began))) { continue; }", "continue;"),
    ("sched/scheduler", "if (!store.stepped) { drop sx_next_step(); store.stepped = true; }", ""),
    ("sched/scheduler", "if (!(r.phony || found.moved)) {", "if (!r.phony) {"),
    ("sched/scheduler", "if (!found.ok) { drop give_up(b, f, h, 0i64); pass NIL; }", "if (!found.ok) { drop crew_free(@b.crew, h); drop ended(b, which, false); pass NIL; }"),
    ("sched/scheduler", "seen.discovered_same = (store.recs[at].has_depfile == has_dep);", "seen.discovered_same = true;"),
    ("sched/scheduler", "if (seen.discovered_same) { seen.discovered_same = raw same_files(store.recs[at].found, looked.list); }", ""),
    ("sched/scheduler", "if (seen.discovered_same) { seen.discovered_same = ((raw not_waited_for(f, @b.makers, which, last)) < 0i64); }", ""),
    # tools against the list, and the solver's answers
    ("cache/pin_check", "if (raw t_eq(string_from_bytes(p.digests[n.i].ptr, p.digests[n.i].len), digest)) { pass \"\"; }", "pass \"\";"),
    ("cache/pin_check", "if (n.i < p.digests.count) { pass string_concat(\"a second line for \", name); }", ""),
    ("cache/pin_check", "if ((hi < 0i64) || (lo < 0i64)) { pass \"\"; }", ""),
    ("sched/scheduler", "if ((b.counts[m] == -2i64) && (!f.rules[m].phony)) { continue; }", ""),
    ("sched/scheduler", "if (fault.len == 0i64) { continue; }", "continue;"),
    ("npkmake", "if (store.pins.msg.len > 0i64) {", "if (false) {"),
    ("cache/proof", "    drop put(@b, solver);\n", ""),
    ("cache/proof", "    drop put(@b, text);\n", ""),
    ("cache/proof", "{ drop put(@b, string_from_bytes(a.options[i].ptr, a.options[i].len)); }", "{ drop buf_str(@b, string_from_bytes(a.options[i].ptr, a.options[i].len)); }"),
    ("cache/proof", "(raw t_eq(raw entry_bytes(key, @a), s)) && ", ""),
    ("cache/proof", " && (raw is_answer(string_from_bytes(a.said.ptr, a.said.len), n))", ""),
    ("cache/proof", "if (!in_time)  {", "if (false) {"),
    ("cache/proof", "if (!e.exited) {", "if (false) {"),
    ("cache/proof", "if (!(raw is_answer(string_from_bytes(r.said.ptr, r.said.len), n))) {", "if (r.said.len == 0i64) {"),
    ("cache/proof", "pass ((from == said.len) && (got == n));", "pass (got == n);"),
    ("cache/proof", "pass ((from == said.len) && (got == n));", "pass ((from == said.len) && (got >= n));"),
    ("cache/proof", "if (!(raw t_eq(raw must_have(known, file), raw digest_of(text)))) {", "if (false) {"),
    ("cache/proof", "if (!(raw t_eq(raw must_have(known, string_from_bytes(a.solver.ptr, a.solver.len)), solver))) {", "if (false) {"),
    ("cache/proof", "    if (!a.fresh) {", "    if (true) {"),
    ("cache/proof", "if (n == 0i64) { pass (raw no_answer(\"the file asks nothing\")); }", ""),
    ("cache/proof", "if (files.count == 0i64) {", "if (false) {"),
    ("cache/proof", "if (c == 59u8)  { to = 10u8; }", ""),
    ("cache/proof", "if (c == 34u8)  { to = 34u8; }", ""),
    ("cache/proof", "if (c == 124u8) { to = 124u8; }", ""),
    ("sys/launch", "if (left <= 0i64) { drop job_signal(j, 9i64); pass false; }", "if (left <= 0i64) { pass false; }"),
    ("sys/launch", "while (taken < DRAIN_LIMIT) unbounded", "while (true) unbounded"),
    # several jobs at once: who may start, and when
    ("contracts/dag_spec", "if (left > 0i64) { now = left - 1i64; }", ""),
    ("sched/scheduler", "raw l_view(f.rules[r].after, i));\n            if (m >= 0i64) { drop edge(b, m, r); }", "raw l_view(f.rules[r].after, i));"),
    ("graph/topo", "drop tool_edges(f, i, @outputs);", ""),
    ("graph/topo", "drop held_edges(f, i, @outputs, @holders);", ""),
    ("graph/topo", "drop made_sources(f, i, @outputs, @holders);", ""),
    ("graph/topo", "if (raw waits_for(f, outputs, it.rule, at, @no)) { continue; }", ""),
    ("graph/topo", "if (raw waits_for(f, outputs, raw maker_in(outputs, n), at, @no)) { continue; }", ""),
    ("graph/topo", "for (int64:k in 0i64...met.count) { (<-no)[met[k]] = false; }", ""),
    ("graph/topo", "pass (raw maker_in(outputs, flat));", "pass m;"),
    ("sched/scheduler", "if (b.ran[raw maker_in(@b.makers, raw l_view(r.held, i))]) { prereq_ran = true; break; }", ""),
    ("sched/scheduler", "b.rank[r] = 0i64 - (far + own);", "b.rank[r] = 0i64;"),
    ("sched/scheduler", "if (b.lost[w]) { drop list_push(@todo, w); } else {", "if (false) { } else {"),
    ("sched/scheduler", "if (b.how.question) { b.due = true; b.stop = true; pass Begun.Printed; }", ""),
    ("sched/scheduler", "    if (b.flags.len > 0i64) {", "    if (false) {"),
    ("sched/scheduler", "drop give_up(b, f, h, 128i64 + n);", "drop crew_free(@b.crew, h);"),
    ("sched/make_run", "if (raw not_done(s)) { pass false; }", ""),
    ("sched/make_run", "if (r.needs[which].wait && (!r.one)) {", "if (false) {"),
    ("sched/make_run", "if (r.asleep > 0i64) { drop break_circle(v, r); continue; }", ""),
    ("sched/make_run", "if ((s == Stage.New) || (s == Stage.Waiting) || (s == Stage.Open)) { r.g.nodes[w.others[i]].stage = Stage.Running; }", ""),
    ("sched/make_run", "Sleeper{ used: true, f: f, left: left, number: f.number }", "Sleeper{ used: true, f: f, left: left, number: 0i64 - f.number }"),
    ("sched/make_run", "if (v.mk.targets[t].is_target && (v.mk.targets[t].deps.first == 0i64)) { r.one = true; }", ""),
    ("sched/make_run", "if (now) { drop print_kept(v, r, h); r.hand = 0i64 - 1i64; }", ""),
    ("sched/make_run", "drop note_end(r, h, x.exited);\n        drop drop_half_made(v, r, n, true, \"\");", "drop note_end(r, h, x.exited);"),
    ("parse/remake", "if (c.server.open && c.server.mine) { o.auth = \"\"; }", ""),
    # tokens
    ("sched/jobserver", "sx_write_byte(s.wr, b =>! uint8);", "sx_write_byte(s.wr, 43u8);"),
    ("sched/jobserver", "for (int64:i in 1i64...slots) {", "for (int64:i in 0i64...slots) {"),
    ("sched/jobserver", "if (b.err == WouldBlock) { drop step(s, TokenEvent.WouldBlock); pass false; }", ""),
    ("sched/jobserver", "lost = (s.t.slots - 1i64) - there;", "lost = 0i64;"),
    ("sched/jobserver", "if (s.dir.len > 0i64) { discard(raw sx_rmdir(string_from_bytes(s.dir.ptr, s.dir.len))); }", ""),
    ("sched/crew", "if (c.server.open) { drop server_ended(@c.server); }", ""),
    ("sched/crew", "if (c.server.open) { if (!(raw server_may_start(@c.server))) { pass (0i64 - 1i64); } }", ""),
    ("sched/crew", "if ((c.busy > 0i64) && (c.load >= 0i64)) {", "if (c.load >= 0i64) {"),
    ("sched/crew", "s.one_pipe = (keep && c.one_file);", "s.one_pipe = false;"),
    ("sched/crew", "discard(raw sx_unlink(string_from_bytes(c.lock_path.ptr, c.lock_path.len)));", ""),
    ("sched/loadavg", "if (!some) { pass (0i64 - 1i64); }", ""),
    ("sched/loadavg", "if (s.ptr[i] == 46u8) { i = i + 1i64; }", "if (s.ptr[i] == 46u8) { i = s.len; }"),
    ("driver/make_jobs", "if (o.said_jobs) { drop forced(v, c, o, name, \"submake\"); pass NIL; }", ""),
    ("driver/make_jobs", "if (!o.said_jobs) { o.jobs = jobs; }", ""),
    ("driver/make_jobs", "    c.sync = SyncMode.None;\n    if (n > 1i64) {", "    c.sync = SyncMode.None;\n    if (true) {"),
    ("driver/make_jobs", "        c.sync = SyncMode.Target;\n", ""),
    # what jobs write, and signals
    ("sched/output_sync", "if (s.mem.len > (raw SINK_LIMIT())) { drop spill(s); }", ""),
    ("sched/output_sync", "if (lock >= 0i64) { drop sx_byte_lock(lock, true); }", ""),
    ("sched/output_sync", "drop stream_print(@k.err, 2i64);", "drop stream_print(@k.err, 1i64);"),
    ("sched/output_sync", "pass (a.stamp.ino == b.stamp.ino);", "pass false;"),
    ("sched/cleanup_pgid", "if (c.groups || (came == 15i64)) {", "if (c.groups) {"),
    ("sched/cleanup_pgid", "if (e.what == Woke.Signal) { drop signal_all(c, 9i64, true); }", ""),
    ("sched/cleanup_pgid", "{ drop signal_all(c, 9i64, false); hard = true; }", "{ hard = true; }"),
    ("sys/sys_ext", "if (take) { h[0i64] = 1i16; }", "h[0i64] = 1i16;"),
    ("sys/sys_ext", "pass (b[0i64] =>! uint8) => int64;", "pass b[0i64] => int64;"),
    # the reports
    ("report/explain_graph", "if (n == 0i64) { drop buf_str(b, \"\\\\ufffd\"); i = i + 1i64; continue; }", "if (n == 0i64) { n = 1i64; }"),
    ("report/explain_graph", "if ((c == 34u8) || (c == 92u8)) {", "if (c == 34u8) {"),
    ("report/explain_graph", "if (l.all[i].executed) { drop json_number(@b, false, \"exitCode\"", "if (true) { drop json_number(@b, false, \"exitCode\""),
    ("report/explain_graph", "if (i >= said) { kind = EdgeKind.Discovered; }", ""),
    ("report/explain_graph", "drop report(Diag.ReportWrite, string_concat(path, \" can't be written\"));", ""),
    ("report/trace_json", "if (!l.all[i].executed) { continue; }", ""),
    ("npkmake", "string:trace_file = raw from_here(", "string:trace_file = raw t_copy("),
    ("driver/make_main", "if (!aside.is_error) { out = aside.value; }", ""),
    ("sched/make_run", "if (h >= r.crew.hands.count) { pass NIL; }", ""),
    ("sched/make_run", "if (r.needs[i].after) { kind = EdgeKind.OrderOnly; }", ""),
    ("graph/instantiate", "if (!s.nearly) { break; } continue;", "break;"),
    ("graph/instantiate", "if (s.used.count == 0i64) { discard(raw open_scope(v, g, s.node)); }", "if (false) { }"),
    ("graph/instantiate", "else { drop pattern_push(v, name, false); }", "else { discard(raw open_scope(v, g, s.node)); }"),
    ("graph/instantiate", "plain = (!(raw t_has_byte(piece, 37u8)));", ""),
    ("graph/instantiate", "if (q.plain || w.target", "if (w.target"),
    ("graph/instantiate", "if (so.plain[i]) { continue; }", ""),
    ("graph/instantiate", "if ((depth == 0i64) && (raw is_space(c))) { break; }", "if (raw is_space(c)) { break; }"),
    ("graph/instantiate", "if (bar) { after = true; }", ""),
    ("graph/instantiate", "if (seen[id.i]) { continue; }", "if (seen[id.i]) { break; }"),
    ("graph/instantiate", "if (!(raw ways_hold(v, g))) { drop take_ways(v, g); }", "if (g.ways_of.count != v.mk.paths.count) { drop take_ways(v, g); }"),
    ("graph/instantiate", "fits = raw pattern_fits(@p, name);\n", "fits = true;\n"),
    ("sched/make_run", "if ((p >= 0i64) && (found == 0i64)) {", "if (p >= 0i64) {"),
    ("sched/make_run", "int64:o = every[every.count - 1i64 - i];", "int64:o = every[i];"),
    ("parse/makefile", "x.deps = deps; x.shared = many;", "x.deps = deps;"),
    ("parse/makefile", "if (many) { deps = raw m_join(@v.mk, raw chain_none(), deps); }", ""),
    ("parse/npkfile", "if (x.depth >= 100i64) {", "if (false) {"),
    ("parse/npkfile", "    x.depth = x.depth - 1i64;\n", ""),
    ("sys/sys_ext", "(r.err == NotFound) || (raw too_long(path))", "r.err == NotFound"),
    ("cache/serialize", "pass 1073741824i64;", "pass 16777216i64;"),
    ("sys/sys_ext", "pass ((path.len - from) > 255i64);", "pass false;"),
    ("sys/sys_ext", "if (path.len >= 4096i64) { pass true; }", ""),
    # new faults for bug fixes, -p, -f -, and --hash on Makefiles
    ("graph/instantiate", "drop v_hide_privates(v);", ""),
    ("sched/make_run", "if (r.hash) { drop finish_hash(v, r); pass NIL; }", ""),
    ("sched/make_run", "if (color[c] == 1i64) {", "if (color[c] == 1i64) { continue; }\n            if (false) {"),
    ("sched/make_run", "        if (r.hash) {\n            drop hash_remove_changed(v, r, @r.works[h].hash_was);", "        if (r.hash) {"),
    ("driver/make_main", "if (o.print_data && (o.graph.len == 0i64)) {", "if (false) {"),
    ("parse/remake", "if (more.print_data) { o.print_data = true; }", ""),
    ("sched/crew", "if (c.groups && (c.signal != 0i64)) { drop job_signal(@c.hands[w].job, 9i64); }", ""),
    ("sched/make_run", "    if (due) { if (raw go_between(r, top)) { pass NIL; } }", "    if (due && (!f.second)) { if (raw go_between(r, top)) { pass NIL; } }"),
    ("sched/make_run", "    drop push_autos(v, r, @f, true);", "    drop push_autos(v, r, @f, f.age == Age.Missing);"),
    ("sched/make_run", 'discard(raw v_push(v, "@", lead));', ""),
    ("sched/make_run", "        if (want) { if (raw go_between(r, top)) { pass NIL; } }", ""),
    ("sched/make_run", "if (kept.len == 0i64) { need_middle = true; continue; }", "need_middle = true; continue;"),
    ("sched/make_run", "if (!(raw must_run(raw decide(seen)))) { drop keep_digest(r, n, held); }", "drop keep_digest(r, n, held);"),
    ("sched/make_run", "        drop graph_forget(@r.g);", ""),
    ("sched/make_run", "    if (run_it) { if (raw go_between(r, top)) { pass NIL; } }", ""),
    ("sched/make_run", "(dirs == HashDirs.ByNames)", "(dirs != HashDirs.Refused)"),
    ("sched/make_run", "        same = raw t_eq(raw l_view(r.env_last, i), raw l_view(env, i));", ""),
    ("cache/state", "        if (fresh) { i = s.order[mid]; }", ""),
    ("cache/state", "if (!s.mine[at]) { s.mine[at] = true; s.written = s.written + 1i64; }", ""),
    ("cache/state", "drop list_insert(@s.order, p.at, s.recs.count);", "drop list_push(@s.order, s.recs.count);"),
    ("base/text", "        if (!in_one) { k = two[i]; }", ""),
    ("base/text", "    if (sorted) { pass NIL; }", "    if (sorted || (n < 3i64)) { pass NIL; }"),
    ("sched/make_run", "if (read_in && (f.age == Age.Missing)) {", "if (f.age == Age.Missing) {"),
    ("sched/make_run", "        if (raw of_terminal(v, e)) { continue; }\n", ""),
    ("sched/make_run", "(raw t_eq(string_from_bytes(v.env[i].ptr, v.env[i].len), e)) { pass true; }", "(true) { pass true; }"),
]

# The programs that a fault in a directory of the source needs, with the check
# that has to find it. Faults in the others are for the seed and the thin path.
THIN = [("tests/seed/npkmake_seed.npk", "seed", "import subprocess; assert subprocess.run([program]).returncode == 0"),
        ("src/npkmake.npk", "npkmake", "import thin_path; thin_path.run_all(program, work)")]
SYSTEM = [("tests/drive/system.npk", "system", "import system; system.run_all(program, work, False)")]
EVAL = [("tests/drive/eval.npk", "eval", "import variables; bad = variables.run_all(program, gnu, work, True)[3]; assert not bad, bad[0]")]
OPTIONS = [("tests/drive/options.npk", "options", "import options; n, bad = options.run_all(program, gnu, work); assert not bad, bad[0]")]
PARSE = [("tests/drive/makefile_.npk", "makefile", "import makefiles as m, remake; n, bad = m.run_all(program, gnu, work / 'a', m.CASES); assert not bad, bad[0]; "
          "n, bad = m.own(program, work / 'b'); assert not bad, bad[0]; n, bad = remake.run_all(program, gnu, work / 'c'); assert not bad, bad[0]"),
         ("src/npkmake.npk", "npkmake", "import thin_path; thin_path.run_all(program, work)"),
         # the last one built is there too, so the builds can be run
         ("tests/drive/npkfile_.npk", "npkfile", "import npkfiles; n, bad, runs = npkfiles.run_all(program, program.parent / 'npkmake', work); assert not bad, bad[0]"),
         ("tests/drive/depfile_.npk", "depfile", "import depfiles, makefiles; n, k, bad = depfiles.run_all(program, makefiles, (program.parent / 'makefile', gnu), work); assert not bad, bad[0]")]
RUNS = [("src/npkmake.npk", "npkmake", "import makeruns as m; bad = m.run_all(program, gnu, work / 'c', m.CASES) + m.own(program, work / 'o')[1] + m.hash_and_p(program, work / 'hp')[1] + m.graphs(program, work / 'g'); assert not bad, bad[0]")]
HASHES = [("src/npkmake.npk", "npkmake", "import hashes; hashes.run_all(program, work / 'h', 40, False)")]
ANSWERS = [("tests/drive/answers_.npk", "answers", "import answers; answers.run_all(program, work / 'a')")]
JOBS = [("tests/drive/jobs_.npk", "jobs", "import jobs; jobs.run_all(program, work)")]
MAKEJOBS = [("src/npkmake.npk", "npkmake", "import makejobs; got = makejobs.run_all(program, gnu, work / 'j'); assert not got[0][1], got[0][1][0]")]
NPKJOBS = [("src/npkmake.npk", "npkmake", "import npkjobs; npkjobs.run_all(program, gnu, work / 'n')")]
REPORTS = [("src/npkmake.npk", "npkmake", "import os, reports; reports.run_all(program, work / 'r', os.environ['JSONSCHEMA'], 10)")]
MAKE_HASH = [("src/npkmake.npk", "npkmake", "import makeruns as m, hashmakes as h; bad = m.hash_and_p(program, work / 'hpm')[1] + h.run_all(program, work / 'hm', 80)[1]; assert not bad, bad[0]")]
CHECKS = {"base/text": RUNS + HASHES, "sched/crew": JOBS + NPKJOBS + MAKEJOBS, "sched/jobserver": JOBS + NPKJOBS + MAKEJOBS, "sched/output_sync": JOBS + NPKJOBS + MAKEJOBS, "sched/cleanup_pgid": JOBS + NPKJOBS + MAKEJOBS,
          "sched/loadavg": JOBS, "driver/make_jobs": NPKJOBS + MAKEJOBS, "report": REPORTS,
          "cache/proof": ANSWERS, "cache/pin_check": HASHES, "sys/launch": ANSWERS + SYSTEM + THIN[1:] + NPKJOBS, "cache/state": HASHES + THIN[1:], "cache/serialize": HASHES + THIN[1:], "sched/scheduler": HASHES + THIN[1:] + PARSE[2:3] + NPKJOBS, "sys/stamps": HASHES, "npkmake": THIN[1:] + HASHES + REPORTS,
          "parse/depfile": PARSE + HASHES, "contracts/dag_spec": THIN + HASHES, "graph/topo": THIN + PARSE[2:3] + HASHES,
          "graph/instantiate": RUNS, "eval/builtin_rules": RUNS, "sched/make_run": MAKE_HASH + RUNS + MAKEJOBS + REPORTS, "driver/make_main": RUNS + REPORTS, "parse/remake": PARSE + RUNS + MAKEJOBS, "sys": SYSTEM + THIN[1:], "eval": EVAL + PARSE[:1], "parse": PARSE, "cache": THIN + PARSE[2:3], "graph": THIN + PARSE[2:3], "sched": THIN + PARSE[2:3], "driver": OPTIONS + THIN[1:]}


def try_one(i):
    """`i` is a fault's number, or a file's name: then nothing is changed, and nothing may be found."""
    name, old, new = FAULTS[i] if isinstance(i, int) else (i, "", "")
    with tempfile.TemporaryDirectory(prefix="npkmake-planted-") as t:
        copy = Path(t) / "npkmake"
        for part in ("src", "scripts", "tests"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__", "corpus"))
        (copy / "roadmap/plan").mkdir(parents=True)
        shutil.copy(ROOT / "roadmap/plan/npkmake-contracts.schema.json", copy / "roadmap/plan")
        (copy / ".nitpick").symlink_to((ROOT / ".nitpick").resolve())
        f = copy / "src" / (name + ".npk")
        text = f.read_text()
        if old and text.count(old) != 1:
            return i, "STALE", f"the text is there {text.count(old)} times"
        if old:
            f.write_text(text.replace(old, new))
        for source, program, check in CHECKS.get(name, CHECKS.get(name.split("/")[0], THIN) + RUNS):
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
    if not os.environ.get("JSONSCHEMA"):
        raise SystemExit("set JSONSCHEMA to a Python that has the package jsonschema")
    if not os.environ.get("LLVM_BIN"):
        raise SystemExit("set LLVM_BIN to the directory with llc, opt and ld.lld")
    chosen = [i for i in range(len(FAULTS)) if not sys.argv[1:] or FAULTS[i][0] in sys.argv[1:] or str(i + 1) in sys.argv[1:]]
    clean = sorted({FAULTS[i][0] for i in chosen})
    found = wrong = 0
    again = []
    with concurrent.futures.ThreadPoolExecutor(max(2, (os.cpu_count() or 2) * 5 // 8)) as pool:
        for i, verdict, why in pool.map(try_one, clean + chosen):
            if not isinstance(i, int):
                wrong += verdict != "MISSED"
                print(f"{'clean' if verdict == 'MISSED' else 'WRONG'} {i}: {why}", flush=True)
                continue
            if verdict == "MISSED":
                again.append(i)
            found += verdict == "found"
            print(f"{i + 1:2} {verdict:9} {FAULTS[i][0]}: {why}", flush=True)
    for i in again:
        for _ in range(4):
            _, verdict, why = try_one(i)
            if verdict != "MISSED":
                break
        found += verdict == "found"
        print(f"{i + 1:2} {verdict:9} {FAULTS[i][0]}, by itself: {why}", flush=True)
    print(f"{found} of {len(chosen)} planted faults found")
    if wrong:
        print(f"the checks of {wrong} files fail without a fault")
    raise SystemExit(found != len(chosen) or wrong > 0)


if __name__ == "__main__":
    main()

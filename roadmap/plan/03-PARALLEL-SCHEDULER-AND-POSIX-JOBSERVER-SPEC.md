# 03 — Topological Parallel Scheduler, GNU Make 4.4 Jobserver & Chrome Trace Profiler

## 1. Iterative Kahn Topological Sort & Exact Cycle Pinpointing (`src/graph/topo.npk`)

- Builds the reachable subgraph from requested CLI goal targets (`default_goal` if none specified).
- Runs an **iterative** Kahn's algorithm (`in_degree: List<int64>`, ready queue ordered by critical-path depth then declaration order so `-j1` is 100% deterministic).
- If `scheduled_count < reachable_count`, runs an iterative 3-color (`WHITE`/`GRAY`/`BLACK`) explicit-stack walk over remaining non-zero `in_degree` nodes to extract and print the minimal cycle `NPKMAKE-DAG-001: circular dependency: a.o -> b.h -> a.o` and exits with code `2`.

## 2. GNU Make 4.4 POSIX Jobserver Protocol (`src/sched/jobserver.npk`)

Complies strictly with the [GNU Make POSIX Jobserver Specification](https://www.gnu.org/software/make/manual/html_node/POSIX-Jobserver.html):

1. **Token Conservation Invariant** (proved `SAFE` in `phase0-seed/src/npkmake_seed.npk`):
   - Every running `npkmake` process owns **1 implicit slot** (given by whoever spawned it).
   - Under `-j N` (`N >= 1`) as **Master** (no `--jobserver-auth` in incoming `MAKEFLAGS`):
     - Creates a private named FIFO `/tmp/npkmake-js-<pid>-<nonce>` via `mknodat(..., S_IFIFO | 0600, 0)` (unlinked in `defer` at exit) and writes **`N - 1`** `'+'` (`0x2B`) token bytes into it.
     - Passes `MAKEFLAGS=" -jN --jobserver-auth=fifo:/tmp/npkmake-js-<pid>-<nonce>"` to recursive make recipes (lines starting with `+` or referencing `$(MAKE)` / `${MAKE}`).
   - As **Client** (incoming `MAKEFLAGS` contains `--jobserver-auth=fifo:PATH` or `--jobserver-auth=R,W`):
     - Opens `PATH` (`O_RDONLY | O_NONBLOCK` + `O_WRONLY`) or validates inherited file descriptors `R,W` via `fcntl(F_GETFD)` (gracefully degrading to `-j1` with a warning if a non-make intermediate shell closed `R,W` without `+`!).
     - Records exact byte values read from the jobserver pipe in a bounded stack and **writes back the exact bytes read** as children finish.
     - At every point in execution: `0 <= held_tokens <= max_jobs - 1` and `active_children <= held_tokens + 1`.
2. **Guaranteed Token Return on `SIGINT` / `SIGTERM` / Recipe Failure**:
   - Blocks `SIGINT`, `SIGTERM`, and `SIGCHLD` via `rt_sigprocmask` and receives them synchronously through `signalfd4` inside the `poll` loop.
   - On `SIGINT`/`SIGTERM` (or first recipe failure without `-k`): sends `SIGTERM` to every active child's process group `kill(-child_pgid, SIGTERM)`, reaps all children via `wait4`, `unlinkat`s partial outputs (`.DELETE_ON_ERROR`), writes **all `held_tokens`** back to the jobserver pipe/FIFO, and exits cleanly with `0` leaked processes and `0` leaked jobserver tokens!

## 3. `-Otarget` Output Buffering & Chrome Trace (`--trace=build.json`)

- Each spawned job streams stdout/stderr through non-blocking pipes into `nproc` linear-doubling `Cap` buffers inside the single-threaded `poll` loop; upon `wait4(pid, &status, WNOHANG, &rusage)`, `npkmake` flushes the job's complete banner + output atomically (`-Otarget` default) and records `{ name, ph: "X", ts, dur, tid: slot_id, args: { reason, utime_us, stime_us, max_rss_kb } }` for Perfetto / `chrome://tracing`.

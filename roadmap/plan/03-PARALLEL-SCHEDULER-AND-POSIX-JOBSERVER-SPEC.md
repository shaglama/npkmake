# 03 — Parallel Scheduler, GNU Make 4.4 Jobserver & Chrome Trace Profiler

## 1. Order and cycles

A target may start when each normal and order-only prerequisite is **finished**: up to date, or its recipe ended well and its outputs were hashed. "Sorted" isn't enough: a correct order that starts a target while its prerequisite still runs is the fault to test for.

- **Generated tools in an `Npkfile`.** Before walking the goals, look up each explicit `run` path (relative to `cwd`) and each declared tool (relative to the build file). If a non-phony rule produces it, add an order-only edge unless that input is already present. This brings the producer into cycle detection, reports, dry runs and scheduling. The digest remains in the tool key, so a rebuilt tool with unchanged bytes allows early cutoff. A bare program name or a shell command needs an explicit `tools` entry for this ordering. A `run` path with `..` in it, as from a `cwd`, is looked up without them too.
- **Generated files in a directory.** A directory counts by what's in it (doc 02 §3), so a rule that has one among its inputs or tools gets an order-only edge to each rule that makes a file below it. Without the edge it would see an earlier build's files, or none, and still end well. A rule that needs this one's output, over whatever others, can't come first and gets no edge, so these edges never make a cycle. The `.npk` files that rules make beside an `npk_binary`'s entry or below its `tools` are its inputs like the ones that lie there.
- **Counting.** Kahn's method with a count of unfinished prerequisites per node, without recursion. A finished node lowers the counts of the nodes that wait for it.
- **Which ready target goes first.** In `gnu` mode: the order in which a depth-first walk over the prerequisites, left to right from the goals, would finish them. At `-j1` that's the order in which GNU Make runs them, and Makefiles that forgot a dependency lean on it. In `hash` mode with more than one job: the longest remaining path first, with each target's last time from its trace (1 ms when there's none), and ties by the same walk.
- **Cycles.** A walk with three colours and its own stack finds one. In `hash` mode the build stops with exit 2 before any recipe: `NPKMAKE-DAG-001: circular dependency: a.o -> b.h -> a.o`. The path that's shown is a real cycle and starts with its first member in declaration order; it isn't claimed to be the shortest. In `gnu` mode the edge that closes the cycle is dropped with GNU's message `Circular b <- a dependency dropped.`, and the build goes on.
- **`.NOTPARALLEL`** runs one recipe at a time in this process; with prerequisites (4.4) it does so for those targets' prerequisites. **`.WAIT`** in a prerequisite list means that what stands left of it finishes before what stands right of it starts.
- **A failed target.** Without `-k` nothing new starts, and what's running is allowed to finish, as in GNU Make. With `-k` only the targets that need the failed one are given up.

## 2. How a job is started

Nitpick's runtime has one way to start a child, `clone_exec`, and its limits shape this design. It gives the child standard input, output, error and at most one more descriptor on 3; it sets the parent-death signal and `NO_NEW_PRIVS`; it holds at most **16** children (doc 00 §1); and nothing can run in the child between the clone and the `execve`.

So a job is `npkmake` itself, started as `npkmake --npkmake-launch`, which then:
1. makes itself the leader of a new process group, in `hash` mode;
2. sets the signal mask to empty and every signal to its default. The mask outlives `execve`: without this step a compiler would start with `SIGINT` and `SIGTERM` blocked;
3. calls `execve` on the shell or tool. If that fails it exits with 127 and the reason on standard error.

The descriptor on 3 isn't used for this: GNU Make hands its pipe down as descriptors 3 and 4, and a job must inherit them as they are. So the parent doesn't know when step 1 is done, and to stop a job it signals the child through its `pidfd` and, if `getpgid` says that the child leads its own group, the group. A launcher that's still blocked gets the signal at step 2.

- **`-j` is at most 16** for an `Npkfile` and 15 in one process for a Makefile, where one child is kept for what has to run on the way, such as `$(shell)`. A larger number is lowered with a warning. The job server of a Makefile's build still gets as many tokens as were asked for, so makes below can run the rest. A plain `-j` without a number means as many as can be, and no more. A larger table in Nitpick's runtime would lift this.
- **`NO_NEW_PRIVS`:** `sudo` and other set-user-ID programs don't work inside a recipe. The user's documents say so, and `make install` with `sudo` in front of `npkmake` works.
- **Standard input** is `/dev/null` for all jobs. In GNU Make one job at a time has the real one.
- **The job's end** is `wait4` with `rusage`, before the runtime's slot is given back.

## 3. The jobserver

A process that runs jobs owns one slot of its own, given by whoever started it. Each further job needs one token.

**Invariant.** `held` is the number of tokens this process took and hasn't given back. At every moment: `0 <= held <= N - 1`, and `running <= held + 1`. A token that no job uses is given back at once, so when nothing runs, `held = 0`.

### 3.1 As the first `make` (no server in `MAKEFLAGS`)

| | |
| :--- | :--- |
| `-j1`, or no `-j` | No server, and no `--jobserver-auth` for sub-makes. `MAKEFLAGS` says ` -j1`. |
| `-jN` | A directory made by `mkdir` with mode 0700 and a random name under `TMPDIR`, with one FIFO in it (`mknodat`, `S_IFIFO \| 0600`). It's opened with `O_RDWR`, so the open doesn't wait for a partner and the FIFO never reports an end. Then `N - 1` bytes `+` are written with `O_NONBLOCK`; if that doesn't take all of them, it's an error. A pipe holds 65,536 bytes here and may hold as few as 4,096 for a user over the kernel's quota, so 15 always fit. |
| `--jobserver-style=pipe` | Refused: a job can't be given two more descriptors (§2). GNU Make before 4.4 as a sub-make then runs with `-j1` and says so. This is a limit of the first release. |
| At the end | The tokens are counted. If some are missing, a sub-make lost them: `NPKMAKE-JOBS-002` is a warning. The FIFO and its directory are removed. |

### 3.2 As a sub-make

- The **last** `--jobserver-auth=` in `MAKEFLAGS` counts, and `--jobserver-fds=` (before 4.2) means the same.
- `fifo:PATH`: opened with `O_RDWR | O_NONBLOCK | O_CLOEXEC`. This is our own open file, so `O_NONBLOCK` touches nobody else.
- `R,W` with a negative number: no server for us. One job at a time, without a warning when we aren't started as a sub-make.
- `R,W` otherwise: both must be open (`fcntl(F_GETFD)`) and be a FIFO (`statx`). They're shared with every other process of the build, and `O_NONBLOCK` belongs to the shared open file, so **we never set it on them**. Instead `/proc/self/fd/R` is opened again with `O_RDONLY | O_NONBLOCK`. That gives an open file of our own on the same pipe: tried, an empty pipe then answers `EAGAIN`, and the old descriptor stays as it was. Where that open fails we run one job at a time, and say so.
- Descriptors that don't fit (closed by a shell between, because the line had no `+`) mean one job at a time and GNU's kind of warning.
- An explicit `-jN` on a sub-make's own command line starts a new server, with a warning, as in GNU Make.

### 3.3 Taking and giving back

`poll` says that a byte **was** there. Another process may take it first, so only a `read` of one byte that returns 1 is a token; `EAGAIN` means wait on. The byte that was read is kept and the same byte is written back, on every road: job done, job failed, spawn failed, target turned out to be up to date, signal. Bytes other than `+` are kept too.

A token is asked for only when a target is ready and the own slot is in use. While we wait for one, `poll` also watches our jobs, because their end frees a slot.

**What can't be promised.** A process that's killed with `SIGKILL` doesn't give back its tokens. The first `make` notices at the end (§3.1). Tests that kill `npkmake` this way expect that and not a full count.

### 3.4 Who gets the server

A recipe line that has `+` or that contains `$(MAKE)` or `${MAKE}` before expansion is a sub-make: it runs under `-n`, `-t` and `-q` too, and its output isn't collected. The FIFO's name is in `MAKEFLAGS` for every recipe, as in GNU Make 4.4, so a program can use it without a `+`.

### 3.5 Proof jobs

A solver run (doc 02 §5) is an ordinary node in the graph and takes a slot as any job. The step that waits for all of them is a node that runs no process and holds no slot. So a build with `-j1` can't wait for itself.

**Tests** (`AT-15`, `AT-17`): `-j1`, `-j2`, `-j16` and `-j200`; two sub-makes and one token, where `poll` wakes both; a pipe server and another process that needs the pipe to stay blocking; a server given twice; negative descriptors; three levels with GNU Make 4.4 as first, middle and last. The number of jobs is counted by the jobs themselves: each writes a start and an end line to one file with `O_APPEND`, and the greatest number of open ones is worked out from it. Looking at `/proc` now and then can miss a moment, and counts shells and drivers as well.

## 4. Signals and cleaning up

`SIGINT`, `SIGTERM`, `SIGHUP` and `SIGCHLD` are blocked in `npkmake` and read through `signalfd4` in the `poll` loop.

| Step | |
| :--- | :--- |
| 1 | No new job starts. |
| 2 | `hash` mode: the signal goes to each job's process group. `gnu` mode: jobs share our group as in GNU Make, a Ctrl-C has reached them already, and `SIGTERM` is passed on to each job. |
| 3 | After 2 seconds, or at a second signal, `SIGKILL` to whatever is left. A sub-make gets 5 seconds, because it has its own jobs to end and their tokens to give back. Without this step one program that ignores `SIGTERM` keeps the build hanging. |
| 4 | Each job is waited for, its output is written, its outputs are dealt with as below, and its token goes back. |
| 5 | State is committed (doc 02 §4), and `npkmake` puts the signal back to its default and sends it to itself, so that a shell sees the true cause. |

In `hash` mode a shell can exit on Ctrl-C while a background child ignores the signal. During cancellation npkmake sends `SIGKILL` to any remaining members of the private group before reaping its leader. At that point the leader's PID still identifies the original group. Normal job completion leaves background processes alone. A program that leaves the group with `setsid` is outside this cleanup.

**Which outputs are deleted** after a failed or stopped recipe: each declared output whose stamp differs from the one taken before the recipe began, unless it's phony, a directory or in `.PRECIOUS`. An output that the recipe didn't touch stays. `hash` mode always does this. `gnu` mode does as GNU Make: always after a signal, and after a plain failure only with `.DELETE_ON_ERROR`. Files that a recipe wrote without declaring them are left alone.

## 5. Output and the trace

- **`-Otarget`** (default in `hash` mode; in `gnu` mode only when asked, as in GNU Make): a job writes into a pipe, and what it wrote is printed in one piece when it ends. If our standard output and error are one file, the job gets one pipe for both, and the order of its lines is kept. If they're two, it gets two, and the order between them isn't known.
- What's collected is kept in memory up to 8 MiB for a job and after that in an unnamed temporary file. The pipes are read as long as the job runs, so a job never stands still because its output is long. One turn takes at most 4 MiB from a pipe: a job that writes as fast as it's read can't grow our memory or keep a signal waiting.
- `-Oline`, `-Orecurse` and `-Onone` as in GNU Make. A sub-make's output isn't collected with `-Otarget`. Two processes that write at once are kept apart by a lock on the file named in `--sync-mutex=fnm:`, as in GNU Make 4.4: `fcntl`'s `F_SETLKW` on the first byte, and not `flock`, which wouldn't see the other's.
- A job's output that ends without a newline is printed as it is, and the next piece starts where it starts.
- **`--trace-file=PATH`** writes a Chrome trace: a JSON array of `{ name, cat, ph: "X", ts, dur, pid, tid, args: { reason, exitCode, utimeUs, stimeUs, maxRssKb } }`, with `ts` and `dur` in microseconds since the start and `tid` the number of the slot. `ChromeTraceV1` in the schema is its shape. `--trace` alone keeps GNU Make's meaning.

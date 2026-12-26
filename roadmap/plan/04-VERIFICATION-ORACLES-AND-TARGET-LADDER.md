# 04 — `npkmake` Verification Oracles & 6-Rung Trophy Ladder

## 1. Four Automated Verification Oracles

1. **Z3 & NIKOS Formal Invariant Suite (`tests/proofs.py`)**:
   - Proves via Z3 (`4.16.0`) and `NIKOS` (`var-pack-dbm-congruence`):
     - **Topological Order Soundness**: For any graph accepted by `topo_sort`, every normal and order-only prerequisite finishes strictly before its dependent starts (`finish_ts[prereq] <= start_ts[target]`).
     - **Jobserver Token Conservation**: Across arbitrary sequences of spawns, `EAGAIN` empty-pipe polls, recipe errors, and `SIGINT` aborts, `held_tokens` never goes negative, never exceeds `N - 1`, and equals `0` at exit.
     - **State-Cache Framing Injectivity**: Length-prefixed `.npkmake/state` records cannot collide even when filenames contain spaces, newlines, `:`, `=`, or `$`.
     - **Depfile Parser Memory Safety**: Zero `OutOfBounds` accesses across arbitrary byte streams under `NIKOS`.
2. **Differential Incremental-Build Oracle vs GNU Make 4.4 (`tests/diff_gnumake.py`)**:
   - Runs 500 multi-step edit/rebuild scenarios (initial build, touch leaf `.c`, comment-only edit testing early cutoff, change `CFLAGS=-O0` -> `-O2`, delete header listed in `.d`, add file matched by `$(wildcard src/*.c)`, `-k` partial failure, `-n` dry-run) comparing `Makefile` compat outputs against GNU Make 4.4 and verifying strict minimality + soundness.
3. **Fault-Injection & `SIGINT` Clean-Slate Oracle (`tests/fault_sigint.py`)**:
   - Injects mid-write recipe crashes (`kill -9` after writing half of `foo.o`) and parent `SIGINT` interrupts during `-j8` nested jobserver runs; asserts partial target files are deleted, `0` orphan processes survive, and all inherited jobserver pipe bytes are returned to the outer harness!
4. **100,000 Malformed `Makefile` / `Npkfile` / `.d` Fuzzer (`tests/malformed.py`)**:
   - Mutates recursive variable bombs (`A = $(B)`, `B = $(A)`), 10,000-deep `ifeq` chains, cyclic pattern rules (`%.a: %.b` / `%.b: %.a`), and corrupted `.npkmake/state` files; asserts `0` exit-code-3 internal defects.

## 2. The 6-Rung Real-World Trophy Ladder

| Rung | Target | What Must Pass |
| :---: | :--- | :--- |
| **Rung 1** | **`npkmake` Self-Build & Early-Cutoff Fixed Point** | `npkmake` builds `npkmake` from `Npkfile`; second invocation runs `0` commands in `< 10 ms`; comment edit in `src/` triggers `early-cutoff hit` before link. |
| **Rung 2** | **`noom` v1.1 5-Engine Parallel Build & Lockstep** | `npkmake -j4` compiles `noom-npk`, `noom-npk-o0`, `noom-c-clang`, `noom-c-gcc`, and `noom-c-ncc` and runs the 720-tic tour (`digest=2102df0305e182c1`). |
| **Rung 3** | **`npkcee` `Makefile` Corpus (`MAKE=npkmake -j4`)** | Builds & tests `chibicc` (3-stage bootstrap `Makefile`), `lua`, `lz4`, `xxhash`, `qoi`, `zlib`, and `libtommath` using `npkmake` in `Makefile` compatibility mode. |
| **Rung 4** | **Bidirectional GNU Make 4.4 <-> `npkmake` Jobserver Torture** | 3-level nested `gnu-make -j6` -> `npkmake` -> `gnu-make` build sampled continuously via `/proc`, proving total active compiler processes never exceed `6` and `6 - 1 = 5` tokens return at exit. |
| **Rung 5** | **Out-of-Tree Nitpick Z3 `--obligations` -> `--elide` Build** | `npkmake verify && npkmake build --elide` discharges and caches Z3 obligations for `npkasm`, `npkld`, and `npkcee` outside Nitpick's own repository tree! |
| **Rung 6** | **Grand Unified 100% Nitpick Toolchain Bootstrap** | `npkmake` orchestrates **`npkc` + `npkcee` + `npkasm` + `npkld`** building and testing the entire 4-tool stack + `noom` v1.1 with zero GNU Make, zero NASM, zero GCC/Clang, and zero `ld.lld` link calls! |

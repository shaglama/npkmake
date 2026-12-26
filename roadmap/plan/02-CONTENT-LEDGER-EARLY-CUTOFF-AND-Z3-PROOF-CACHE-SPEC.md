# 02 — Content-Addressed Verifying Traces, Early Cutoff & Out-of-Tree Z3 Proof Cache

## 1. Theoretical Foundation: Verifying Traces with Early Cutoff

Following Mokhov, Mitchell & Peyton Jones ([*Build Systems à la Carte*](https://www.microsoft.com/en-us/research/publication/build-systems-a-la-carte/)), `npkmake` combines a **topological static/depfile scheduler** with a **content-addressed verifying trace store** (`.npkmake/state`):

1. **`statx` Metadata Fast-Path (`O(1)` when untouched)**:
   - For every input or output file, `.npkmake/state` stores `StatStamp { dev_ino_xor, size, mtime_sec, mtime_nsec }` alongside `sha256: uint8[32]`.
   - On warm incremental builds, if `statx` matches all 4 fields of `StatStamp`, `npkmake` reuses the cached 32-byte SHA-256 without reading file contents (`< 2 ms` overhead across 1,000 source files).
2. **Complete Causality Fingerprint (`TraceRecord`)**:
   - Each target node `T` records:
     - `argv_sha256`: exact expanded recipe command string(s),
     - `env_sha256`: values of environment variables referenced during recipe expansion,
     - `tool_sha256`: SHA-256 of the primary executable (`argv[0]` resolved via `PATH`, cached once per `npkmake` run via `StatStamp`),
     - `inputs_sha256`: ordered `(path, content_sha256)` pairs of all normal prerequisites + discovered `.d` headers,
     - `outputs_sha256`: `(path, content_sha256)` of produced target file(s).
3. **Early Cutoff Optimization**:
   - When `T` rebuilds (e.g., a comment changed in `foo.c`, or `npkcee` re-emitted identical `.ll` IR), `npkmake` hashes `T`'s newly produced output. If `new_output_sha256 == prev_output_sha256`, `T`'s trace record updates in `.npkmake/state`, and downstream dependents whose *only* dirty ancestor was `T` skip execution (`RebuildReason.EarlyCutoffHit` in `--explain`)!
4. **Crash-Safe Atomic Commit**:
   - Writes length-prefixed binary ledger (magic `"NPKMK01\n"` + trailing 32-byte self-SHA-256) to `.npkmake/state.tmp.<pid>` via `nfs.create_beneath` and commits atomically via `renameat2`. Any truncated/checksum-mismatched state file degrades gracefully to a clean rebuild with a warning.

## 2. Out-of-Tree Nitpick Z3 Proof-Ledger Cache (`.npkmake/proofs/`)

In `FINDINGS.md` #1, npkcee noted that external Nitpick repositories cannot use `npkg verify --record` or `npkc --elide` because `npkg` hardcodes `in_root(c, "runtime/npkrt.ll")`. `npkmake` closes this ecosystem gap directly:

1. **Step 1 — Emit Obligations**: Runs `<npkc> <entry.npk> -o <out.ll> --obligations .npkmake/proofs/tmp_<target> --extra-picky=no-wildx`.
2. **Step 2 — Content-Addressed Z3 Caching**:
   - Each `.smt2` obligation file is keyed by `obl_key = SHA-256(smt2_bytes || z3_binary_sha256 || "smt.random_seed=0,sat.random_seed=0,rlimit=20000000,lp.dio=false")`.
   - Cache hits in `.npkmake/proofs/verdicts.db` return immediately; cache misses schedule `z3` invocations across `npkmake`'s parallel `-jN` jobserver pool!
3. **Step 3 — Verified `--elide` Codegen**:
   - Once 100% of obligations return `unsat`, `npkmake` writes the canonical `nitpick.obligations` ledger for `<entry.npk>` and invokes `<npkc> <entry.npk> -o <out.elided.ll> --elide .npkmake/proofs/<target>.obligations --extra-picky=no-wildx`, unlocking zero-overhead formally proved Nitpick release binaries for **every** external project (`npkcee`, `npkasm`, `npkld`, `npkmake`, `noom`, `nitgb`)!

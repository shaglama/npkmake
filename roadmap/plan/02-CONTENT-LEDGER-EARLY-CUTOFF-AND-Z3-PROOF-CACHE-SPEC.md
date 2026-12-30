# 02 — Content-Addressed Verifying Traces, Early Cutoff & Out-of-Tree Z3 Proof Cache

This document applies to `hash` mode (doc 00 §2). In `gnu` mode a target is rebuilt when GNU Make would rebuild it, by timestamps, and no state file is read or written.

## 1. What `npkmake` promises, and on what condition

After a build that exits 0, each file target reached from the goals has the content that its recipe gives for the present inputs, **if** each recipe:

1. reads only files that are declared, named in its depfile, or inside a declared tool tree;
2. writes only its declared outputs;
3. depends on nothing else that changes, such as the time, the network or a random number.

`npkmake` doesn't watch what a recipe reads, so it can't see when one of these fails. `--explain` prints what was recorded for a target, and `--rehash` and `-B` exist for the doubtful case. The user's documents repeat the condition next to the promise.

## 2. Is a file unchanged? The stamp

Reading and hashing a file is always right. The stamp only saves that work, so it must never say "unchanged" about a file that changed.

`StatStamp` is these fields from `statx`, each kept by itself: device major, device minor, inode, file type and permission bits, size, `mtime` (seconds, nanoseconds), `ctime` (seconds, nanoseconds). The device and inode aren't combined into one number: `dev ^ inode` is equal for different files.

| Rule | Why |
| :--- | :--- |
| A stamp exists only if `stx_mask` has all the bits asked for. | A file system may leave some out. |
| `ctime` counts. | A program can rewrite a file with the same length and put the old `mtime` back. Then inode, size and `mtime` are equal and `ctime` isn't: tried, and so. |
| To hash: open, `statx` on the descriptor, read to the end, `statx` on the descriptor again, then `statx` on the name. All three must be equal. | Else the file changed while it was read. Tried again 3 times, and then an error, `NPKMAKE-STATE-004`. |
| A stamp whose `mtime` or `ctime` is within 2 seconds of the time it was taken, or later than it, is **recent** and isn't kept: the file is hashed again next time, and gets an ordinary stamp then. | Two writes in one clock step have the same times. Kernels and file systems have steps from a few milliseconds to 2 seconds. |
| A symbolic link is followed; its target's stamp and digest count. A directory as an input counts by its sorted list of names. | |
| `--rehash` trusts no stamp of an earlier run, so each file is read at least once. | For a clock that was set back, a restored backup of `.npkmake/`, or a network file system with weak times. A release build uses it. |

**Where they're kept.** `.npkmake/stamps`, beside the state file and apart from it, with one entry for each file, so a header that a thousand targets read is there once, and tools have one too. It's only a shortcut. One that's damaged is set aside with a warning, one that can't be written is no error, and it isn't flushed to the disk, since a file that a crash cut short is noticed by its digest. It has the frame of the state file (§4) with the name `NPKST01\n`; its records are sorted by path, and each is the path's length (`u32`), the path, 32 bytes of SHA-256, and the stamp in 52 bytes: device major and minor (`u32` each), inode (`u64`), mode (`u32`), size (`u64`), `mtime` and `ctime` (each seconds as `i64` and nanoseconds as `u32`). A commit leaves out the entries that no longer fit their files.

**What a stamp can't see.** A program that keeps a file mapped and goes on writing to a page that it has already written to leaves the times alone until the kernel writes the page out. `--rehash` is for that too.

**Fixtures:** same length with the old `mtime` put back; the file replaced by `rename` with another of equal size; a write between the two `statx` calls (a hook in the reader makes it); a rewrite straight after the build; a file system that leaves out a field (a fake `statx`).

## 3. When does a target run? The key

There are no "dirty" marks that are set and later cancelled. When everything a target needs is finished, its **key** is worked out from what's there now, and the recipe runs if any of these holds, tested in this order. The first that holds is the reason that `--explain` prints.

| Reason | Condition |
| :--- | :--- |
| `AlwaysMakeFlag` | `-B` |
| `PhonyTarget` | the target is phony |
| `PhonyPrerequisite` | a normal prerequisite is phony, so it has no content to compare |
| `NoRecord` | no trace, or one written by another format version |
| `OutputMissing` | a declared output isn't there |
| `OutputChanged` | an output's content isn't what the trace recorded: somebody wrote to it, or a second build did |
| `RecipeChanged` | the expanded recipe, its kind, its shell, the shell's flags or its directory differ |
| `EnvironmentChanged` | the recipe's environment differs |
| `ToolChanged` | a tool's digest differs |
| `InputChanged` | the list of normal prerequisites or the content of one differs |
| `DiscoveredInputChanged` | the content of an input that the depfile named differs, or it's gone |

Otherwise the reason is `UpToDate`. `EarlyCutoffHit` is printed instead when something it depends on did run in this build, and gave the same content.

**Early cutoff** needs no more rules than that. If `foo.o` is rebuilt to the same bytes, the key of the program that links it is what it was, and the link doesn't run. If another input of the link changed too, it runs.

**After the recipe.** Each declared output that isn't phony must be there. One that's missing fails the target (`NPKMAKE-RECIPE-002`, exit 1) though the recipe ended with 0, and no trace is written: otherwise what depends on it would run, or be called up to date, without it.

**The key's parts.** Each is a digest over length-prefixed fields, so that no two lists have one encoding. A field is its length as `u64` little-endian and then its bytes, and a list is a field with its count as `u64` before its members. The digest is SHA-256 over the fields in order, the first of them the part's name in lower case (`recipe`, `environment`, `tools`).

| Part | Content |
| :--- | :--- |
| Recipe | format version, mode, `run` (no shell) or `shell`, the shell's path and `.SHELLFLAGS`, `.ONESHELL`, the working directory relative to the root, and each line after expansion with its `@`, `-` and `+` marks taken off and kept as bits |
| Environment | every variable the recipe gets, sorted by name, except those that `npkmake` itself writes for the job server. An `Npkfile` recipe gets only `PATH`, `HOME`, `TMPDIR`, `LANG`, `LC_ALL` and what the file passes on by `env`. In a Makefile with `--hash` the variables that only describe the terminal or the login don't count as they come from outside; the README has the list. |
| Tools | the digest of the shell (for a shell recipe), of the file that `run` executes, and of every file or directory tree in `tools = [...]` |
| A directory in `tools` | everything below it, in the order of the names: for each its path from the directory, what it is (`file`, `program` if it may be executed, `link`, `directory`, `special`) and its content's digest. A link counts by its text and, if it leads to a file, that file's content; a link to a directory isn't followed. |
| Inputs | ordered pairs of path and content digest, normal prerequisites first; then discovered ones sorted by path |
| Outputs | ordered pairs of path and content digest. An output is a file, and a directory is refused. In a Makefile with `--hash` a target may be a directory, as in `out/a.o: a.c \| out`: it counts by being there. |

A shell line can call anything, and reading it doesn't tell what. So for a shell recipe the first word of each line is resolved in `PATH` and hashed when it's a plain word, and `--explain` marks the target `tools: partly known`. A compiler driver starts other programs: `tools` is where the author names them. Order-only prerequisites are never in the key. One that's missing is made first, and doesn't by itself make the target run.

**Several outputs** from one recipe (`a b &: c`, a pattern rule with several targets, `outputs = [...]`) are one node with one trace. One missing output runs the recipe once.

**Files between, in a Makefile with `--hash`.** One that's gone (`.INTERMEDIATE`, `.SECONDARY`, or found by a chain of pattern rules) is looked at before it's needed: if its own key and its recorded outputs are the last trace's, its recorded digest goes into the key of the target above it. Only when that target has to run, or the file's own key has changed, is it made, and everything it waits for with it.

**Discovered inputs.** After the recipe, its depfile is read and the inputs in it are hashed and recorded.
- The names start from the rule's `cwd`. The rule's own inputs and outputs are left out, since the key has them already, and so is `/dev/null`. A directory counts by its names. A named file that isn't there after the recipe fails the target (`NPKMAKE-RECIPE-005`): a depfile whose names can't be found can't be trusted to name them all.
- A depfile from an earlier run is no answer. If its stamp is what it was before the recipe, the recipe didn't write it, and the target fails.
- An input that the depfile names is known only afterwards, so its digest is taken after the recipe read it. If it was written since the recipe began, what the recipe read isn't known. Then no trace is written, a warning says so (`NPKMAKE-RECIPE-006`), and the target runs again next time. It's no doubt when the content is the one that was there before the recipe: the one its own rule recorded, or the one that was compared with the last trace.
- A named header that's gone next time is `DiscoveredInputChanged`, and never "no rule to make".
- A named file that has a rule in this build and that the target doesn't depend on is an error in an `Npkfile` (`NPKMAKE-GRAPH-003`, with the edge to add): the recipe may have read it before it was made. The way there may lead over other rules, over `order_only` and over phony targets. A file counts as the rule's also when the depfile has its absolute name or one with `..`, if that leads to the same file; by way of a symbolic link it isn't recognised. An edge that's taken out of the `Npkfile` later makes the target run, and the error comes then. In a `Makefile` with `--hash` it's a warning, no trace is written, and so the target runs again next time.
- A target whose rule names a depfile that isn't there after the recipe fails.

## 4. The state file

`.npkmake/state`, in the directory of the build file.

| Bytes | Field |
| :--- | :--- |
| 0..8 | `NPKMK01\n` |
| 8..12 | format version, `u32` little-endian, 1 |
| 12..16 | zero |
| 16..24 | payload length, `u64` |
| 24..32 | number of records, `u64` |
| 32.. | records, sorted by target name as bytes |
| last 32 | SHA-256 of everything before it |

A record is its length (`u32`) and then fields, each a one-byte tag, a `u32` length and its bytes, in ascending tag order. The fields:

| Tag | Field | Bytes |
| :---: | :--- | :--- |
| 1 | Target | the first declared output, as the file names it. Records are sorted by this. |
| 2 | Recipe | digest, 32 |
| 3 | Environment | digest, 32 |
| 4 | Tools | digest, 32 |
| 5 | Inputs | a list, in the order of the rule |
| 6 | Outputs | a list, in the order of the rule |
| 7 | Discovered inputs | a list, sorted by path, each once; left out when the rule has no depfile, and there without members when the depfile named nothing more |
| 8 | Duration | `u64`, milliseconds the recipe took |

A list is a `u32` count, and for each member a `u32` length, the path's bytes and 32 bytes of SHA-256. Tags 1 to 6 and 8 must be there. A tag that isn't in this table makes the file unusable, as does a byte left over in a field, a record or the file. A phony target has no record. Stamps have a file of their own (§2).

Limits: a field 1 GiB, a record 2 GiB. A record that's longer isn't written, and its target runs again next time. (The plan had 16 MiB for a field, which a rule with 300,000 inputs goes over.) A length is tested against the bytes that remain before anything is allocated. **Known answer:** the file without records is 64 bytes: the header with zero payload and count, then the digest of those 32 bytes. The package writes it out in hex, and a reader in another language reads it.

- **A file that can't be used** (short, wrong digest, other version, out of order) is set aside with a warning, and everything counts as `NoRecord`. It's never half used.
- **Commit:** remove what a stopped commit left, write `.npkmake/state.tmp.<pid>`, `fsync` it, `rename` it over the state file, `fsync` the directory. After a crash there's the old file or the new one, whole. A record is added only after its outputs were hashed, so a crash in the middle of a recipe leaves the old record, and `OutputChanged` finds the half-written file.
- **When:** at the end of the build, and after a failure or a signal too, for the targets that finished.
- **Two builds at once:** a commit takes `flock` on `.npkmake/lock`, reads the state again, puts its own records in and writes. Records of other targets stay. If two builds ran the same recipe, one record wins, and because a trace is compared with the files that are there, a record that doesn't fit them only causes a run. The lock is held during the commit alone, so an `npkmake` that a recipe starts in the same directory can't block.

## 5. Proofs for Nitpick programs outside Nitpick's own tree

### 5.1 What Nitpick gives

This is how it is in the pinned Nitpick, read from its source:

- `npkc entry.npk -o out.ll --obligations DIR` writes one SMT-LIB file per function, `index.txt` and `rows.txt`. A file asks several questions, one `(check-sat)` each, and the solver answers with as many lines.
- `npkc entry.npk -o out.ll --elide FILE` reads a manifest. A run-time check is left out only when the hash of the obligation that this very run builds for it is in the manifest as `discharged`. So a manifest that's out of date takes out fewer checks and never a wrong one. A manifest with a false `discharged` in it does harm: whoever writes that word is trusted.
- The manifest is text: `# nitpick.obligations v1`, a line with the solver's version and SHA-256, a line with its options, then rows `<hash> <kind> <tier> <verdict> <elision> <symbol>`, sorted by symbol and then hash.
- The verdict isn't always `discharged`. In Nitpick's own manifest fewer than half the rows are, and the checks of the others stay in the program. A rule that "all must be `unsat`" would never let a real program through.
- `npkg verify --record` is what writes the manifest, and it needs Nitpick's own tree around it.

### 5.2 Who writes the manifest

Turning the answers into rows takes `npkg`'s rules for kinds, tiers, checks with several contexts and rows without a question. Two programs with those rules can come apart, and then a check is left out that nobody proved. **So `npkg` writes the manifest**, given an entry file and an output path, and `npkmake` never writes a verdict itself (settled, doc 05 §5). `npkg` can't do this yet for a program outside its tree. The form this plan expects is `npkg verify --entry FILE --manifest OUT`, with a hook that asks `npkmake`'s cache for a solver answer; the real one decides. `AT-14` waits for it. Everything else in this plan works without it: a program is then built with all its checks.

### 5.3 The cache of solver answers

`npkmake` caches the solver's **answer** to a file, and not a verdict about a check.

- **Key:** SHA-256 over the length-prefixed fields `NPKPRF01`, the bytes of the SMT-LIB file, the solver binary's SHA-256, the number of options as a field of 8 bytes, and each option that the solver was started with. They're taken from the list that it's started with, so they can't differ from those that were applied. The file's name comes behind them on the command line and isn't in the key: the same questions under another name have the same answer. The solver gets no environment variable, so none can change an answer unseen.
- **Value:** the solver's standard output, whole, and its exit code.
- **What the key names is what was read.** The solver opens the file by its name after it was hashed. So when it has ended, the file and the solver's own file have to have the digests that they had before. If not, there's no answer.
- **Stored only if** the solver exited by itself, and its output is exactly as many lines as the file has `(check-sat)`, each `sat`, `unsat` or `unknown`. A time limit, a kill or a crash fails the build and stores nothing. `unknown` at the pinned resource limit is an answer, repeats, and is stored.
- **What counts as `(check-sat)`** is the command, also with white space in its parentheses, and not the text in a comment, a string or a `|name|`. A file with none is an error.
- **Each entry** is `.npkmake/proofs/<key in hex>`: `NPKPRF01`, the key's 32 bytes, the exit code and the output's length (`u64` each), the output, and the SHA-256 of all that. It's written as in §4, with the lock held. One that doesn't check, or has another's key in it, is deleted and asked again. An answer that can't be stored is still an answer. Nothing removes old entries; the directory can be deleted at any time.
- **An empty set** (no functions, no files) is an error and not "all proved".
- **`--fresh-proofs`** ignores the cache. A release build uses it, so that a release never rests on a file from an earlier day.

The obligations are written, answered and used in one `npkmake` run with the source's digest taken before the first `npkc` run and compared after the last one. If it changed, the build fails and says so.

## 6. Tools against a list: `--strict-tools`

A changed tool is a reason to run (§3), and by itself no fault. With `--strict-tools` it is one: every tool that a target of this build has in its key must be in `npkmake.tools`, beside the build file, with the digest that it has now. Else the target fails before its recipe starts, also when it's up to date otherwise (`NPKMAKE-TOOL-001`), and the message has the digest to compare.

- **The list** has the lines that `sha256sum` writes: 64 digits in lower case, a space, a space or `*`, and the name. Empty lines and lines with `#` are passed over. Names are compared as in the `Npkfile`, so `./gen` and `gen` are one. A list that's missing, a line of another form and a second line for one name are errors (`NPKMAKE-TOOL-002`, exit 2).
- **A program is named as it was found,** `/usr/bin/gcc` and not `gcc`.
- **For npkcee**, run `-print-programs` with the recipe's options and environment. Put the reported paths in `tools` and pin them along with the driver. Keep the paths as printed, even for symbolic links. See the [example](../../README.md#c-with-npkcee).
- **A directory** in `tools` has the digest of §3, which `sha256sum` can't make. It's taken from the message, after a look at what's in it.
- **A tool produced by a rule of the same `Npkfile`** needs no line once that rule has succeeded or been verified up to date in this build. A phony rule or a matching name outside the plan provides no exemption. For tools found through `PATH` or launched indirectly, declare the generated path in `tools` so the rule is included.
- **A shell step** is checked as far as it's known: the shell and the first word. What else it starts isn't seen, as `--explain` says.

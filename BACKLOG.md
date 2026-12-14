# Backlog

This file and the GitHub **[Issues tab](https://github.com/CryptoJones/omind/issues)** are two
views of the same list and must stay in sync. Every backlog item below has a matching GitHub issue
and vice versa — when an item ships and its issue closes, check the box (or move it to `Done`)
here so neither side drifts.

## Open

_Mirrors the [GitHub Issues tab](https://github.com/CryptoJones/omind/issues).
All open items are sequenced by priority (Priority 1 to 7) so future agents know
the exact order of operations._

### Epic: omind is a single Rust binary and Python is gone (v11.0.0) ([#534](https://github.com/CryptoJones/omind/issues/534))

Full Python → Rust migration as a strangler: the guard gate moves first behind a
corpus-parity differential, then the data core, search, MCP + web, mesh, the 16
harness provisioners, and finally Python is deleted at v11.0.0. Wire contracts
frozen byte-for-byte; `uv tool install` stays a working fallback channel through
all of 10.x while GitHub Releases become the binary channel. Tracked on the
[omind → Rust project board](https://github.com/users/CryptoJones/projects/1).

- [ ] Phase 0: golden corpus + Rust CI rails (decision spikes, workspace stubs, conformance generator) ([#535](https://github.com/CryptoJones/omind/issues/535))
- [ ] Phase 1: GitHub Release pipeline + guard native sidecar (opt-in, reversible) ([#536](https://github.com/CryptoJones/omind/issues/536)) — after #535
- [ ] Phase 2: guard fully in Rust — 5-stage pipeline, blocking corpus parity (long pole) ([#537](https://github.com/CryptoJones/omind/issues/537)) — after #536
- [ ] Phase 3: data core in Rust — store/txn/merge/lock, twin-vault differential ([#538](https://github.com/CryptoJones/omind/issues/538)) — after #537
- [ ] Phase 4: search in Rust — rusqlite+FTS5 schema v6, RRF fusion, keyword leg ([#539](https://github.com/CryptoJones/omind/issues/539)) — after #538
- [ ] Phase 5: MCP server + web app in Rust (rmcp or hand-rolled stdio; axum) ([#540](https://github.com/CryptoJones/omind/issues/540)) — after #539
- [ ] Phase 6: CLI completion — mesh, 16 provisioners, binary self-update + uv migration bridge ([#541](https://github.com/CryptoJones/omind/issues/541)) — after #540
- [ ] Phase 7: cutover and v11.0.0 — Python deleted, gates swapped ([#542](https://github.com/CryptoJones/omind/issues/542)) — after #541

## Not planned

_Closed as not planned or rejected. Kept for the record; nothing here is pending, so these items have no checkbox._

- **Run conveyor as omind's backlog factory on dl380** ([#428](https://github.com/CryptoJones/omind/issues/428), closed not-planned) — _closed: deployed outside this repo_ —
  conveyor was deployed on 2026-10-02: the CryptoJones/conveyor fork with omind's
  `factory.config.json` and `principles.md`, a `factory` user on dl380 behind an nftables lockdown,
  and a systemd timer. **Closed not-planned 2026-10-03** by the factory's own groom, because nothing
  was left to build in omind.
- **Machine-readable capability contract verified by `doctor`** ([#196](https://github.com/CryptoJones/omind/issues/196), closed not-planned) — _closed: solved by other work_ —
  they declare every capability's tier, read/write scope, network need, and
  destructiveness in `config/capabilities.json`, verify it, and state explicitly
  where no automated verifier exists. omind's `doctor` checks are hand-written per
  concern with no declaration of what each surface may touch, and nothing fails when
  code and declaration drift. Natural home for the #190 `serve` risk model.
  **Closed not-planned 2026-08-02.** The concrete gap it named — nothing states which
  surfaces can destroy a memory — was closed by other work rather than by a declaration
  file: `docs/serve.md` (v6.4.0) states the risk model for the unauthenticated destructive
  API this issue called out as its natural home.

- **Contextual-prefix indexed chunks (Anthropic Contextual Retrieval)** ([#193](https://github.com/CryptoJones/omind/issues/193), closed not-planned) — _rejected on measurement_ —
  built behind `OMI_CONTEXTUAL_CHUNKS` and evaluated on the live 784-note vault, both
  ways, with the semantic leg on. **recall@1 60% → 60%, recall@5 60% → 60%, MRR 0.640 →
  0.640**, for +31% index size (13,908 → 18,248 KiB) and +20% rebuild time. Of the five
  labelled cases, three were already rank 1 in both; the two misses went 7→8 and 13→11.
  Noise, not signal.

  The reason is the part worth remembering: **the issue's premise did not hold for omind.**
  It assumed a mid-note chunk "competes on its own words alone", which is true of
  claude-obsidian but not here — `_ingest` has always embedded `title + heading + tags +
  chunk.text`, and `chunks_fts` has always given BM25 separate title/heading/tags columns.
  omind already had contextual retrieval without the name. The prefix's only genuine
  addition is the note's `Summary`, which on descriptive titles is largely a restatement
  of a signal already indexed. The upstream 35–49% figure is measured against a baseline
  that indexes bare chunks; omind is not that baseline.

  Caveat kept honest: the labelled set is only 5 cases, so each is worth 20pp and an
  effect under ~15% could hide. A 25–40 case set is worth building for retrieval work in
  general — and would be the thing that could reopen this.

- **Long game: fine-tune a model on the accumulated violation corpus** ([#91](https://github.com/CryptoJones/omind/issues/91), closed not-planned) — _roadmap (Phase 4)_ — deferred: the blocker is data, not compute. The live `compliance.jsonl` corpus is ~91% relevance-noise, ~6% real denies, and 100% DENY (zero ALLOW), so training on it as-is yields an always-deny model. Revisit only after `export-corpus` is reworked to synthesize balanced ALLOW examples (from the deterministic `guard.decide()`) and split the relevance corpus from the action corpus. The mechanical guard remains the backstop.
- **claude-obsidian's source capture, Canvas/Bases emitters, and methodology filing modes** — _rejected_ —
  evaluated during the 2026-08-02 comparison. Their `capture` (immutable content-addressed
  copies of PDFs/images/URLs under `.raw/`), their Obsidian Canvas and `.base` emitters, and
  their PARA/LYT/Zettelkasten routing modes are all well built, and all solve a problem omind
  does not have. omind's notes are written *by an agent about its own work*, not ingested from
  external documents, so there is no source to retain and no filing taxonomy to pick. The
  Canvas/Bases emitters are Obsidian-presentation features; omind already ships a web graph
  view and leaves presentation to Obsidian itself. Revisit only if omind ever grows an ingest
  path for external material.
- **Adopt an external memory framework (Mem0 / Cognee / Zep) as the storage layer** — _rejected_ — evaluated during the 2026-07-24 survey. Every one of them wants to own storage, and omind's whole premise is that the Markdown vault is the source of truth: plain files, git-replicated across the mesh, readable in Obsidian, with no service to run. The techniques are worth copying; the dependency is not.

## Done

### Shipped — 2026-12-13 (v10.4.6)

- [x] **Antigravity (`agy`) lazy `call_mcp_tool` deadlock, `omind hook --omi-dir`, and `PreInvocation` mid-turn reset** — **v10.4.6** — _bug_ —
  Unwrap `call_mcp_tool` in `harness.translate_event` (`FMT_AGY`), accept
  `--omi-dir` on `omind hook`, and skip `preflight_turn` when `invocationNum > 0`
  so `agy` hooks and lazy OMI MCP consults work end to end.

### Shipped — 2026-12-12 (v10.4.5)

- [x] **Grok's rules primer never named Dix** ([#525](https://github.com/CryptoJones/omind/issues/525)) — **v10.4.5** — _bug_ —
  `~/.grok/rules/omind.md` lists the session-start notes, including `Voice and
  Persona - Dix and Shelly` and `CLAUDE CODE PERSONALITY`, and tells the model
  to accept Dix. The voice stays in those notes. `omind setup --agent grok`
  rewrites an existing managed block.

### Shipped — 2026-11-23 (v10.4.4)

- [x] **omi-guard plugin does not load under OpenCode V2 (plugin API + Bun `$` removal)** ([#517](https://github.com/CryptoJones/omind/issues/517)) — **v10.4.4** — _bug_ —
  one dual-entrypoint plugin file serves V1 and V2: V1 `server()`/named export,
  V2 `ctx.tool.hook()` via `setup()`; portable `node:child_process` replaces the
  removed Bun `$`; the adapter receives the harness `cwd` so repo-scoped note rules
  apply. Single install in `plugin/`, which V2 discovers too.

### Shipped — 2026-11-22 (v10.4.3)

- [x] **omi-guard: OMI MCP read-note consults are never recorded under OpenCode, so the git-rules consult gate can never be cleared** ([#513](https://github.com/CryptoJones/omind/issues/513)) — **v10.4.3** — _bug_ —
  the OpenCode plugin calls `omind guard verify` from `tool.execute.after` after an `omi_*` tool,
  and `verify.consult_target` treats that spelling as an OMI consult. A full `read-note` writes
  the session ack the repo-work gate checks.

### Shipped — 2026-10-31 (v10.4.2)

#### ✅ Epic: search ranks the same on every machine, and a newer title-only match can't beat a full-body match ([#505](https://github.com/CryptoJones/omind/issues/505))

_Done 2026-10-31: both children shipped (#506 in v10.4.1, #507 in v10.4.2) and the epic is closed. Found 2026-10-28: two `test_name_timelines` decoy cases passed on CI and failed locally, because the index was built in raw filesystem order and the recency leg let a newer note's title-only chunk outrank a note whose body matched every query word._

- [x] **Recency must not lift a newer note's title-only match above a note whose body matches every query word** ([#507](https://github.com/CryptoJones/omind/issues/507)) — **v10.4.2** — _bug_ —
  the recency boost is credited to a note's best matched content chunk (first in the keyword list,
  else the vector list) instead of its `ord = 0` title chunk. Candidates stay the notes whose title
  chunk a content leg returned; when any of them holds a chunk matching every query word, only those
  receive the boost. (Epic decision 4's wider gate, and decision 7's no-gate fallback, each cost one
  bench case on the reference vault; this rule ranks all 30 identically to 10.4.1.) Weights unchanged;
  recency still never adds a note. `Hit.recency_rank` is filled in and `omind search --explain`
  prints it. The strict `xfail` from v10.4.1 is removed. Last child of epic #505.

### Shipped — 2026-10-31 (v10.4.1)

- [x] **Index the vault in a deterministic order and break BM25 ties on a stable key** ([#506](https://github.com/CryptoJones/omind/issues/506)) — **v10.4.1** — _bug_ —
  `SearchIndex._note_paths` iterates `sorted(glob)`, and `_bm25` orders by
  `bm25(...), c.filename, c.ord` before its `LIMIT`, so exact ties no longer break on rowid (that is,
  on the order ext4 happened to list the vault). Applies to existing indexes at query time; no
  rebuild. Tests: one vault indexed A→Z and Z→A ranks identically; the decoy cases run under both
  orders. Child of epic #505; #507 (the recency-boost half) stays open behind a strict `xfail`.

### Shipped — 2026-10-28 (v10.4.0)

- [x] **Drop Python 3.10 support (EOL Oct 2026) to clear the last 7 Dependabot alerts** ([#502](https://github.com/CryptoJones/omind/issues/502)) — **v10.4.0** — _dependencies_ —
  `requires-python = ">=3.11"`; the 3.10 lock split (filelock 4.1.0, dnspython 2.8.0, no fixed
  release on 3.10) is gone, and CI drops its 3.10 legs and pip-audit ignores. A pip install still
  on 3.10 runs its old (≤10.3.7) updater, whose throwaway-venv trial refuses 10.4.0 and changes
  nothing, though its message may show pip's `[notice]` banner instead of the cause. Reinstall on a
  newer Python with `uv tool install --force omind`. uv-tool installs move to a compatible Python on
  their own. From 10.4.0 on, the refusal names the Python mismatch and that fix.

### Shipped — 2026-10-28 (v10.3.7)

- [x] **Security: bump locked deps for 21 open Dependabot alerts** ([#499](https://github.com/CryptoJones/omind/issues/499)) — **v10.3.7** — _security_ —
  `uv.lock` relocked (brotli, brotlicffi, aiohttp, dnspython, filelock, msgpack, mcp, multidict,
  opentelemetry-api) and `pyproject.toml` floors raised so PyPI installs get the fixes too:
  `mcp>=2.2.0`, `opentelemetry-api>=1.45.1`, `filelock>=4.2.1` (embed extra, Python 3.11+),
  `msgpack>=1.2.3` (dev). `pip-audit` clean.
- [x] **Mesh sync fails silently for weeks on a stale git ref lock** ([#498](https://github.com/CryptoJones/omind/issues/498)) — **v10.3.7** — _bug_ —
  doctor fails on a stale git `*.lock` under `.git/` (path + age) and warns when the last
  successful sync is older than 2 intervals, naming the consecutive failures. The daemon logs one
  clear line and self-heals provably stale REF locks (never `index.lock`) under the write lock,
  then runs `git fsck --connectivity-only` and records a `mesh-stale-lock` event.

### Shipped — 2026-10-28 (v10.3.6)

- [x] **Guard fail-open fallback ignores Antigravity send_command_input Input (follow-up to #475)** ([#496](https://github.com/CryptoJones/omind/issues/496)) — **v10.3.6** — _bug_ —
  `adapters._fail_open_verdict` now derives the command through `guard.shell_command_text`, so a
  `send_command_input` `Input` that hits the adapter error path still meets the hard rules.
- [x] **README: link Flatline Roundtable and conveyor in the first lines** ([#436](https://github.com/CryptoJones/omind/issues/436)) — **v10.3.6** — _docs_ —
  prerequisites: #429 (merged) and #428 (conveyor deployed on dl380 2026-10-02). Also adds the Nebraska banner, leads the install section with `uv tool install omind` (PyPI since 10.3.4; git install kept), and drops the stale Codeberg badge.

### Shipped — 2026-10-28 (v10.3.5)

- [x] **Guard does not see commands typed into an already-running shell** ([#475](https://github.com/CryptoJones/omind/issues/475)) — **v10.3.5** — _bug_ —
  **Antigravity is fixed:** `send_command_input` is a shell tool and its `Input` text (trailing
  Enter stripped) is judged by the hard rules, the repo-work gate and the commit freshness gate,
  like `run_command`. Each write is judged on its own; a command split across keystroke writes is
  a known limit. **Codex `write_stdin` cannot be intercepted:** it never fires PreToolUse
  ([Codex hooks docs](https://learn.chatgpt.com/docs/hooks)), so no hook event carries its text.

### Shipped — 2026-10-26 (v10.3.3)

- [x] **rules: unique-prefix push options (`--al`, `--mirr`) and glob refspecs reach main from a feature branch** ([#443](https://github.com/CryptoJones/omind/issues/443)) — **v10.3.3** — _bug_ —
  a unique prefix of a git push long option is read as that option (`--al`/`--bra` are `--all`,
  `--mirr` is `--mirror`); a glob refspec, on the command line or in `remote.<name>.push`, is judged
  against the local refs its source matches, mapped to the destination. Fails open to the literal
  destination.

- [x] **guard: Grok full read-note of the git-rules note never clears repo-work-read-git-rules** ([#483](https://github.com/CryptoJones/omind/issues/483)) — **v10.3.3** — _bug_ —
  Grok may present the MCP call under the already-qualified name (`omi__read-note`)
  while `tool_input` is still the `use_tool` wrapper. The unwrap only fired on the
  dispatcher names, so the consult target read as empty and neither the consult nor
  the session ack was recorded. `_translate_grok` and `omi-guard.sh` now unwrap a
  wrapper whose inner `tool_name` names the same tool as the outer event.
- [x] **guard: Grok's middle-elided read-note result is not treated as truncated** ([#484](https://github.com/CryptoJones/omind/issues/484)) — **v10.3.3** — _bug_ —
  Grok shows a long tool result with a `[…trimmed…]` elision even when the MCP call
  returned the whole note. `verify._response_truncated` now matches it the same way
  it matches read-note's own `[truncated: showing N of M chars` marker, so an
  elided read does not satisfy "read it in full".

### Shipped — 2026-10-14 (v10.3.2)

- [x] **guard: git-rules gate forces a full re-read of an unchanged note every turn** ([#478](https://github.com/CryptoJones/omind/issues/478)) — **v10.3.2** — _bug_ —
  one full read per session per note version: the read is remembered with the note's version
  token and carries across turns until the note changes, the context is compacted or cleared, or
  a new session starts. Truncated, section-only and offset/limit reads still never count.

### Shipped — 2026-10-09 (v10.3.1)

- [x] **Grok Claude-hook fast path does not count a `use_tool` recall as a consult** ([#472](https://github.com/CryptoJones/omind/issues/472)) — **v10.3.1** — _bug_ —
  `omi-guard.sh` unwraps `use_tool` / `CallMcpTool` and camelCase Grok events before the consult
  case, and maps `run_terminal_command` onto Bash. A snake_case-only dispatcher on the Claude
  harness is translated too, so PostToolUse records the consult. Listing tools still do not clear
  the gate. JSON-string `arguments` are parsed in both paths.
- [x] **Commit freshness gate skipped every non-Claude shell tool** ([#473](https://github.com/CryptoJones/omind/issues/473)) — **v10.3.1** — _bug_ —
  the gate matched `Bash` only, so Antigravity, Gemini, Hermes, OpenCode and Poolside commits
  never needed a fetch. The adapter maps their shell tools onto `Bash`; Antigravity takes the
  repo from `run_command`'s `Cwd`. Cross-harness fetch-then-multi-line-commit tests added.

### Shipped — 2026-10-04 (v10.3.0)

- [x] **Grok Build client: setup, doctor, guard payloads, and quickstart** ([#470](https://github.com/CryptoJones/omind/issues/470)) — **v10.3.0** — _feature_ —
  `omind setup --agent grok` registers the MCP server, hooks, skill, and rules file.
  The guard reads Grok's camelCase events (including when Grok runs the Claude-compatible
  hook), counts `omi__…` as a consult, and denies with stdout JSON so the reason is visible.
  `omind quickstart --agent grok` prints the same wiring.

### Shipped — 2026-10-02 (v10.2.28)

- [x] **guard: `decide()` raises OSError (ENAMETOOLONG) on long cd chains; add an overall fail-closed hook deadline** ([#460](https://github.com/CryptoJones/omind/issues/460)) — **v10.2.28** — _bug_ —
  unlookable paths (too long, embedded NUL) degrade to an unknown repo; a `cd` chain is walked in
  linear time; judging runs under an 8 s cooperative deadline past which the action is denied with
  the #445 reason and a `deadline-exceeded` event; each `gh`/`git` fact lookup has its own timeout,
  so a slow lookup leaves only that fact unknown.

### Shipped — 2026-10-02 (v10.2.27)

- [x] **guard hard rules: quoted wrapper switch values and unique-prefix long options hide sudo** ([#464](https://github.com/CryptoJones/omind/issues/464)) — **v10.2.27** — _bug_ —
  a quoted switch value with blanks (`env -iC "/a b" sudo id`, `xargs -0I '{} x' sudo id`) is one word
  to the command-position regex and the stage parser, and a long value-taking switch matches by unique
  prefix (`env --chd /x sudo id`) in the regex and `_switch_width`. An ambiguous prefix stays a flag.
  Every value-taking wrapper switch has its long twin (`timeout --kill-after`, `xargs --max-args`, …),
  and both parsers share one shell-word definition, so `\"` and `a\ b` read the same in each.

### Shipped — 2026-10-02 (v10.2.26)

- [x] **guard hard rules: `find -exec sudo`, `$(…)`/`${…}` program names and `eval "$(…)"` are not judged** ([#455](https://github.com/CryptoJones/omind/issues/455)) — **v10.2.26** — _bug_ —
  the words after `-exec`/`-execdir`/`-ok`/`-okdir` up to `\;`, `';'` or `{} +` are judged as a
  command, and an expansion that prints a literal program name (`$(printf sudo) id`, `${X:-sudo} id`,
  `` `echo sudo` id ``, `eval "$(echo sudo id)"`) is judged with that name in its place. Expansions the
  guard would have to evaluate (`$X`, `$(cat f)`, format strings) are documented as out of scope.

### Shipped — 2026-10-02 (v10.2.25)

- [x] **guard hard rules: bundled wrapper option clusters (`env -iC dir sudo …`) are not read getopt-style** ([#451](https://github.com/CryptoJones/omind/issues/451)) — **v10.2.25** — _bug_ —
  the command-position wrapper regex reads a cluster the way `_switch_width` does, so a cluster
  ending in a value-taking letter consumes the next word: `env -iC /x sudo id`, `xargs -0I {} sudo id`
  and `time -po /x sudo id` are denied, and `env -iC sudo echo hi` is no longer a false positive.

### Shipped — 2026-10-02 (v10.2.24)

- [x] **guard: repo-scoped note rules ignore the repo a Bash write targets** ([#458](https://github.com/CryptoJones/omind/issues/458)) — **v10.2.24** — _bug_ —
  a repo-scoped note rule now judges each matching non-git command against every repo it
  writes into, as the Write tool on that path is judged, as well as where it runs.

### Shipped — 2026-10-02 (v10.2.23)

- [x] **guard: positional `"$@"` shell bodies are not classified as repo work** ([#449](https://github.com/CryptoJones/omind/issues/449)) — **v10.2.23** — _bug_ —
  the consult and freshness classifiers reuse the hard rules' subjects, so the words a positional
  body runs (`bash -c '"$@"' _ git commit -m x`) and code piped into a shell on stdin
  (`printf 'git commit -m x' | sh`, `cat <<'EOF' | bash`) are repo work, and a commit reached either
  way hits the freshness gate.

### Shipped — 2026-10-02 (v10.2.22)

- [x] **guard: `_shell_walk` / `_program_stages` scale superlinearly** ([#445](https://github.com/CryptoJones/omind/issues/445)) — **v10.2.22** — _bug_ —
  `x=1;` and `bash -c 'echo hi; '` repeated 100,000 times are judged in under
  0.35 s each by the walk, the hard rules, the note rules and the repo-work
  classifier. A command-position search too costly to run fails closed.

### Shipped — 2026-10-02 (v10.2.21)

- [x] **guard: Bash writes into a repo other than the resolved one skip the consult gate** ([#448](https://github.com/CryptoJones/omind/issues/448)) — **v10.2.21** — _bug_ —
  each write target, in-place `sed -i`/`perl -pi` operands included, resolves its own enclosing repo, so
  `echo x > README.md && cd /other/repo` and `cat > <repo>/src/x.py <<EOF` from
  `/tmp` are repo work; a target in no repo is not.

### Shipped — 2026-10-02 (v10.2.20)

- [x] **guard: more write tools for the repo-work classifier (`install`, `dd of=`, `truncate`, `touch`, `ln`, `rsync`)** ([#450](https://github.com/CryptoJones/omind/issues/450)) — **v10.2.20** — _enhancement_ —
  each counts as repo work when its target is inside the repo, and not otherwise.
  Value-taking switches are read per tool; remote `rsync` destinations
  (`host:path`, `rsync://`) and device paths never count.

### Shipped — 2026-10-02 (v10.2.19)

- [x] **guard: shells reading a bare `-` stdin operand (and process substitution) are not judged by hard rules** ([#444](https://github.com/CryptoJones/omind/issues/444)) — **v10.2.19** — _bug_ —
  `bash <(echo sudo id)`, `source <(…)`, `bash < <(…)`, `echo sudo id > >(bash)`
  and `. /dev/stdin <<< '…'` have their code judged. `setsid` is a stage wrapper
  and `stdbuf`'s long value switches are read. The bare `-` forms were already
  caught by #446 and now have tests. `find -exec sudo`, `$(printf sudo) id`,
  `${X:-sudo} id` and `eval "$(…)"` are deferred to
  [#455](https://github.com/CryptoJones/omind/issues/455).

### Shipped — 2026-10-02 (v10.2.18)

- [x] **deps: bump transitive PyJWT (>=2.15.0) and urllib3 (>=2.8.0) in uv.lock** ([#452](https://github.com/CryptoJones/omind/issues/452)) — **v10.2.18** — _bug (dependency security)_ —
  `uv lock --upgrade-package pyjwt --upgrade-package urllib3`: PyJWT 2.13.0 → 2.15.1 (via `mcp[crypto]`)
  and urllib3 2.7.0 → 2.8.0 (via `requests`/`botocore`/`sentry-sdk`, dev and e2e extras only). Clears the
  fixable Dependabot alerts; nothing else in the lock moved. One moderate PyJWT alert has no patched
  release yet.

### Shipped — 2026-10-02 (v10.2.17)

- [x] **guard: the repo-work classifier misses `bash -c` bodies, redirects/`tee`/`cp`/`mv`/`rm` into the repo, and `python3 -m pytest`** ([#434](https://github.com/CryptoJones/omind/issues/434)) — **v10.2.17** — _bug (pre-existing)_ —
  `-c`/`eval` bodies go through the same stage classifier (and the commit
  check), a redirect/`tee`/`cp`/`mv`/`rm` target inside the target repo is repo
  work while `/dev/null`, `2>&1`, outside paths, comparisons and `find -exec`
  placeholders are not, every python spelling follows one rule (a test module
  or a script file counts; `-c`, other modules and stdin do not),
  git/`gh`/test runners are matched behind wrappers, and
  `stdbuf`/`caffeinate`/`ionice`/`chronic` are stage wrappers.

### Shipped — 2026-10-02 (v10.2.16)

- [x] **rules: shell-site walker gaps from #413** ([#432](https://github.com/CryptoJones/omind/issues/432)) — **v10.2.16** — _bug, includes a regression_ —
  A heredoc piped into a shell (`cat <<EOF | bash`, `echo … | sh`) is judged again,
  and a heredoc fed that way is walked. An interpreter heredoc that execs a push is
  opaque, like its `-c` twin. `cd ~nouser` no longer discards the walk. `env -C` /
  `--chdir` move the directory (getopt clusters too). A `-c` body, `source`,
  or interpreter that reads its stdin as code has its pipeline judged. Long
  `find -exec {} +` chains, with or without `2>&1`, stay under 0.15 s.

### Shipped — 2026-10-02 (v10.2.15)

- [x] **provision/doctor robustness** ([#435](https://github.com/CryptoJones/omind/issues/435)) — **v10.2.15** — _bug (pre-existing)_ —
  A non-UTF-8 config file no longer raises: setup refuses it with a
  `ProvisionError` and doctor reports a `fail` for every agent. The Git Bash form
  writes a UNC path as `//srv/share/...` (MSYS2 halves every `\\` before bash
  runs) and single-quotes a `$`, backtick or trailing `\`. Doctor's Go `cmd /c`
  warning names a spaced folder. `_scripts_dirs` also skips a `ValueError`.

### Shipped — 2026-10-02 (v10.2.14)

- [x] **guard: hard seed rules miss `bash -c` / `eval` / piped-shell bodies and `env`/`nice`/`timeout`-wrapped `sudo`** ([#430](https://github.com/CryptoJones/omind/issues/430)) — **v10.2.14** — _bug (security)_ —
  Each hard rule is now tested against every `-c`/`eval` body the cached shell walk
  unwraps, the stages piped into a shell that reads stdin, a here-string, the
  positional words a `-c` body runs, `env -S` values, and an opaque site's quoted
  text. The command-position wrapper list is derived from the stage parser's
  wrapper table (`policy.STAGE_WRAPPERS`), so `env`, `nice` and `timeout` are
  covered in every argument shape. `command -v sudo` stays allowed, and
  `guard explain` agrees with `check`.

### Shipped — 2026-10-02 (v10.2.13)

- [x] **rules: push `--all` / `--mirror` and `push.default=matching` reach main from a feature branch** ([#433](https://github.com/CryptoJones/omind/issues/433)) — **v10.2.13** — _bug_ —
  `--all` / `--branches` / `--mirror` are judged against every local branch, and a
  matching push (`push.default=matching`, a configured `:` refspec, or
  `git push origin :`) against every local branch the remote also has (every
  local branch when that is unknown). `--mirror` adds the remote branches it
  deletes, and `remote.<name>.mirror`, `git -c` settings, a detached HEAD and a
  tag named `main` are handled too.

### Shipped — 2026-10-02 (v10.2.12)

- [x] **guard: `_GIT_OPT_VALUE` backtracks exponentially (16x `git -c` => 6.5 s; hook timeout skips soft gates)** ([#431](https://github.com/CryptoJones/omind/issues/431)) — **v10.2.12** — _bug (enforcement)_ —
  guard.py now uses rules.py's non-backtracking one-shell-word value pattern
  (#413). Every regex built on `_GIT_GLOBAL_OPTS` rejects 40 options in under a
  second, so the soft gates no longer time out.

### Shipped — 2026-10-02 (v10.2.11)

- [x] **Windows hook shells: OpenClaw undetermined; verify `cmd /c` spaced paths (agy, pool) and Claude Code without Git Bash** ([#425](https://github.com/CryptoJones/omind/issues/425)) — **v10.2.11** — _bug (Windows)_ —
  Every rendered hook now runs through its harness's real shell on windows-latest
  CI (`tests/test_windows_hook_shells.py`). agy/pool render spaced paths by 8.3
  short name, because Go's `cmd /c` escaping breaks any inner quote. Claude Code
  without Git Bash gets the PowerShell form and `"shell": "powershell"`. OpenClaw's
  `hooks.agent` guard entry is removed, because OpenClaw rejects it and its
  Gateway will not start.

### Shipped — 2026-10-02 (v10.2.10)

- [x] **rules: pushing HEAD from a public repo's main is not judged as a push to main** ([#423](https://github.com/CryptoJones/omind/issues/423)) — **v10.2.10** — _bug_ —
  a `HEAD` / `@` refspec resolves to the target repo's checked-out branch, so
  `git push -u origin HEAD` from a public main is denied and from a feature branch is not;
  `src:dst` is judged by its destination (a literal `HEAD` destination stays literal), and
  a push with no refspec by `@{push}`.

### Shipped — 2026-10-02 (v10.2.9)

- [x] **guard: in-place edits still missed — gsed -i, second -exec after `\;`, case arms, poetry/pipx run, fs.rmSync/os.rename/shutil.move** ([#419](https://github.com/CryptoJones/omind/issues/419)) — **v10.2.9** — _bug_ —
  `gsed` is an editor; an escaped `\;` no longer splits the stage, so a second
  `find -exec` is read (and find's own `-iname` after it is not sed's `-i`); a case arm's
  `)` ends a stage; `poetry`/`pipx`/`uv`/`pipenv`/`pdm`/`hatch`/`conda run` exec the next
  word, past the tool's global options; `fs.rmSync(`, `.renameSync(`, `os.rename(`,
  `shutil.move(` count as script writes, and `rm`/`rmdir`/`rename` only on a file-system
  receiver (not pandas `df.rename`); a quoted `';'` ends a `find -exec`.

### Shipped — 2026-10-02 (v10.2.8)

- [x] **guard: the hook's check action does not fail open on a classifier exception (AGENTS.md invariant 2)** ([#420](https://github.com/CryptoJones/omind/issues/420)) — **v10.2.8** — _bug_ —
  `check_action`, `guard preflight` and `guard adapter` now catch an unexpected exception,
  report it to stderr and (best-effort) the compliance log (`guard-internal-error`), and
  allow. A deny already decided, and the static hard-policy rules, still block and are
  logged once under their own rule id. The SEED hard rules hold even when the state dir
  cannot be resolved, in every entry point and adapter format.

### Shipped — 2026-10-02 (v10.2.7)

- [x] **Windows: Smart App Control blocks the unsigned `omind.exe` uv trampoline in every hook and MCP entry; pin `python -m omind` instead** ([#380](https://github.com/CryptoJones/omind/issues/380)) — **v10.2.7** — _bug (Windows)_ —
  Windows now pins `<python.exe> -m omind` (the running interpreter, once `-m omind --version`
  exits 0) in every hook, MCP entry, guard script and service line, falling back to the #377
  launcher resolution. `doctor` reads, probes and compares the module form, and flags hooks
  still on `omind.exe`. macOS/Linux are unchanged.
- [x] **doctor/setup: `_HOOK_EXE_RE` truncates a quoted omind path containing a space (Windows %USERPROFILE% with spaces)** ([#417](https://github.com/CryptoJones/omind/issues/417)) — **v10.2.7** — _bug (Windows)_ —
  the hook parser takes a quoted path whole, so a pin under `C:\Users\Jane Doe\` round-trips
  setup → doctor as healthy instead of a false non-canonical / dead-pin fail.

### Shipped — 2026-10-02 (v10.2.6)

- [x] **namehints/timeline: `…`-truncated titles are documented as resolvable by recall-note, but nothing resolves a prefix** ([#406](https://github.com/CryptoJones/omind/issues/406)) — **v10.2.6** — _bug, follow-up of #384 (raised in the #405 review)_ —
  name hints and timelines now name each note by its full stored filename, which
  `recall-note` opens as-is; `name_timelines` entries carry it as `note`. A test passes
  every emitted name through `recall.compact_recall`. A timeline line is never sliced
  mid-link; one whose newest entry cannot fit is dropped.
- [x] **related_by_entity entries and the preflight topic hint still name notes by title, not a resolvable filename** ([#416](https://github.com/CryptoJones/omind/issues/416)) — **v10.2.6** — _bug, follow-up of #406_ —
  `related_by_entity` entries carry the stored filename as `note`; the preflight hint
  and its stale-note message name candidates by stored filename.

### Shipped — 2026-10-02 (v10.2.5)

- [x] **rules: repo-scoped rules judge the hook's cwd repo, not the command's target repo** ([#394](https://github.com/CryptoJones/omind/issues/394)) — **v10.2.5** — _bug_ —
  each git a repo-scoped rule matches is judged against its own repo (`cd`/`pushd`/`popd`,
  subshells, `-C`) and refspec; `sh -c`/`eval` bodies are walked as code; only an ssh
  remote command is skipped; the hook adapters pass the event `cwd`.
- [x] **rules: seed rule `*git push*` does not match `git -C <dir> push` (or `git -c k=v push`)** ([#414](https://github.com/CryptoJones/omind/issues/414)) — **v10.2.5** — _bug_ —
  rules also match with git's global options dropped, so `git -C d push` counts as a push
  and `git log --grep push` does not.

### Shipped — 2026-10-02 (v10.2.4)

- [x] **guard: any `-i` flag (e.g. `grep -iE`) next to sed/perl marks a command as repo work** ([#391](https://github.com/CryptoJones/omind/issues/391)) — **v10.2.4** — _bug_ —
  the in-place flag is now read from the `sed`/`perl`/`ruby` stage's own arguments, so
  `grep -iE` / `ls -i` elsewhere in the pipeline no longer count; `sed -i ''`,
  `sed --in-place`, `-Ei`, BSD `-I`, `perl -pi`, editors behind `xargs`/`sudo`/`env`/
  `find -exec`/`do`/`then`/`{`, and python writes inside a quoted `-c`/heredoc are caught.
  A write marker counts only as a call inside the interpreter's own payload.

### Shipped — 2026-10-02 (v10.2.3)

- [x] **Windows: `canonical_omind_exe()` extension gap pins an orphaned shim, breaking the omi MCP server (CONNECTION_CLOSED)** ([#377](https://github.com/CryptoJones/omind/issues/377)) — **v10.2.3** — _bug (Windows)_ —
  the stable pin probed the extension-less `~/.local/bin/omind`, so it never engaged on Windows.
  Resolution there now tries the running interpreter's script dirs, then
  `~/.local/bin/omind.exe`, then `which()`, and pins the first launcher whose `--version`
  exits 0 (bare `omind` when none runs, never a dead pin). `doctor` fails a dead hook or MCP
  pin, and Windows path compares ignore case.

### Shipped — 2026-10-02 (v10.2.1)

- [x] **entities: dotted Python names like `asyncio.run` are read as hostnames** ([#402](https://github.com/CryptoJones/omind/issues/402)) — **v10.2.1** — _bug, follow-up of #384_ —
  endings that double as attribute names need hostname-only evidence: `.name`/`.info`/
  `.test`/`.int` a hyphen or a `//` before the token; `.run`/`.live`/`.page`/`.site`/`.home`
  also three or more labels with no `self`/`cls`/`this`/`super` label. A token followed by
  `(` is a call, never a host. Bare `hello.run`/`notion.site`/`nas.home` no longer extract.

### Shipped — 2026-10-02 (v10.2.0)

- [x] **Name hints: names shown at write time are not marked as already hinted** ([#403](https://github.com/CryptoJones/omind/issues/403)) — **v10.2.0** — _enhancement, follow-up of #384_ —
  a name a `create-note`/`edit-note` response listed under `related_by_entity` or
  `name_timelines` is recorded in the session's name-hint ledger by the PostToolUse hook,
  so a later tool result naming it does not hint it again.

### Shipped — 2026-10-02 (v10.1.2)

- [x] **guard: the "read it in full" git-rules demand is unsatisfiable (8000-char cap) and unverified** ([#392](https://github.com/CryptoJones/omind/issues/392)) — **v10.1.2** — _bug_ —
  the gate now names `read-note` (raw, `max_chars` 65536), which returns the whole
  governing note; the verifier credits only an untruncated, non-section read (recall at
  8000 still truncated, a short `read-note`, and a section drill-down no longer clear it),
  and recall's truncation marker points at `read-note` once a note exceeds the recall cap.

### Shipped — 2026-10-01 (v10.1.1)

- [x] **recall-note: gate-suggested titles containing `:` fail with "note not found"** ([#393](https://github.com/CryptoJones/omind/issues/393)) — **v10.1.1** — _bug_ —
  the gate's `recall-note` call now carries the stored filename stem (resolves even for
  retitled notes), and `safe_name` resolves a validated-but-missing name holding a stripped
  character onto the note whose title matches it. Import and create resolve strictly.

### Shipped — 2026-10-01 (v10.1.0)

#### ✅ Epic: memory reaches the agent when the named thing appears, not just when the prompt's words match ([#384](https://github.com/CryptoJones/omind/issues/384))

_Done 2026-10-01: all six children merged (PRs #396–#401) and every definition-of-done line verified on main at `6228405`. Shipped in v10.1.0._

_Filed 2026-09-30 after an agent saw a volume label only in `diskutil` output, never got the
~10 notes explaining that the label had moved between three drives, and wrote a wrong claim
into a new note. In dependency order; each child is flag-gated._

- [x] **Name index: identifiers → notes** ([#385](https://github.com/CryptoJones/omind/issues/385)) — _enhancement_ — exact-token index of
  labels, hosts, serials, repos and domains; foundation, injects nothing. — **shipped** in [#396](https://github.com/CryptoJones/omind/pull/396)
  - [x] **Preflight: a rare identifier hit clears the 3-term threshold** ([#386](https://github.com/CryptoJones/omind/issues/386)) — _enhancement_ — **shipped** in [#397](https://github.com/CryptoJones/omind/pull/397)
  - [x] **Budget: the agent's own reads don't spend the push-injection budget** ([#387](https://github.com/CryptoJones/omind/issues/387)) — _enhancement_ — **shipped** in [#398](https://github.com/CryptoJones/omind/pull/398)
  - [x] **PostToolUse: name hints from tool output, once per name per session** ([#388](https://github.com/CryptoJones/omind/issues/388)) — _enhancement_ — **shipped** in [#399](https://github.com/CryptoJones/omind/pull/399)
  - [x] **create-note / edit-note: return existing notes about the same names** ([#389](https://github.com/CryptoJones/omind/issues/389)) — _enhancement_ — **shipped** in [#400](https://github.com/CryptoJones/omind/pull/400)
  - [x] **Name timelines: dated history instead of suppressed CORRECTION notes** ([#390](https://github.com/CryptoJones/omind/issues/390)) — _enhancement_ — **shipped** in [#401](https://github.com/CryptoJones/omind/pull/401)

### Shipped — 2026-09-29 (v10.0.3)

- [x] **`mesh daemon` log lines were block-buffered under systemd; sync failures invisible until restart** ([#382](https://github.com/CryptoJones/omind/issues/382)) — **v10.0.3** — _bug (mesh, observability)_ —
  the daemon logs through `print`, and under the systemd user unit stdout is a pipe, so
  three days of `sync failed: fatal: .git/index: index file smaller than expected` on
  pluto reached the journal as 182 lines with one timestamp, at restart. The daemon now
  flushes every line; the systemd unit and launchd plist set `PYTHONUNBUFFERED=1`.

### Shipped — 2026-09-20 (v10.0.0)

- [x] **`self-update` on Windows deleted the install it was running from** ([#375](https://github.com/CryptoJones/omind/issues/375)) — **v10.0.0** — _bug (installer, data-plane outage)_ —
  `uv tool install --force` deletes the environment before building the new one and
  cannot delete a running `python.exe` on Windows, so 9.4.0 -> 9.7.5 left no omind at
  all. Self-update and `bootstrap.sh` now preflight and refuse: tools present, no
  in-place replace on Windows (the manual route is printed), a trial install in a
  throwaway tool dir (uv) or venv (pip) everywhere else, and a post-install start check. Also fixed: the
  uv receipt was looked up at an XDG-only path, dropping `omind[embed]` on Windows.
  **Open follow-up:** a hand-off updater (a helper outside the venv that waits for
  omind to exit) would let Windows self-update for real instead of refusing.

### Shipped — 2026-09-19

- [x] **[Tracking / Priority 3-4] The guard's blind spots** ([#329](https://github.com/CryptoJones/omind/issues/329)) — _tracking (2/2 — both children shipped; closed 2026-09-19 with #290)_ —
  the enforcement gaps where the guard does not see part of the session it governs. Both
  children are the same defect class: the guard reads a slice of the session, treats it as
  the whole, and reports itself as functioning.
  - [x] **[Priority 3 / P1] Guard: mid-turn user messages are invisible to the authorization classifier** ([#290](https://github.com/CryptoJones/omind/issues/290)) — **v9.5.3** — _bug (enforcement)_ —
    authorization is classified from the *opening* message of a turn, but Claude Code
    delivers messages sent while a turn is running alongside a tool result. An explicit
    mid-turn imperative therefore cannot lift a block the opening message armed.
    **Shipped 2026-09-19:** the guard reads this turn's human `queued_command` transcript
    entries when a turn-level authorization block would fire; the latest one can lift it.
    Machine-authored `task-notification` entries never count.
  - **[Priority 4 / P1] Guard: long sessions run dozens of tool calls with no memory contact** ([#296](https://github.com/CryptoJones/omind/issues/296)) — shipped in v9.5.0; listed under that release below.
- [x] **[Tracking / Priority 5-6] Memory that knows when it is wrong** ([#328](https://github.com/CryptoJones/omind/issues/328)) — _tracking (2/2 — both children shipped; closed 2026-09-19 with #321)_ —
  omind detecting and reporting its own retrieval failures instead of assuming its
  instrumentation is sound. Both children share one thesis: omind was measuring itself
  the whole time and nobody read the meter.
  - [x] **[Priority 5 / P2] `omind audit`: a self-assessment that can indict omind** ([#326](https://github.com/CryptoJones/omind/issues/326)) — **v9.6.0** — _enhancement (instrument)_ —
    every omind surface that spends the agent's context gets a measured number, a
    declared threshold and a verdict — and the tool must be able to return a failing
    one, including "turn this off". Generalizes the two instruments 9.2.0 shipped for
    the one surface that happened to get caught. The others are in exactly the state
    preflight was in the day before #321: instrumented, unexamined, assumed fine —
    priming 2.88M tokens, MCP responses 2.49M, verifier 642K, none with a threshold.
    #321 was found by accident after months invisible; the ledger that proved it had
    been written faithfully since 4.0.0 and never read.
    **Shipped 2026-09-19:** `omind audit` — 14 declared thresholds across 7 surfaces,
    `ok`/`FAIL`/`unmeasured` verdicts, exit 1 on any fail, `--json`, read-only. First run
    on the real vault: 6 failing. See [docs/audit.md](docs/audit.md).
  - [x] **[Priority 6 / P2] Preflight injection is a context-rot engine: A/B needle replay harness** ([#321](https://github.com/CryptoJones/omind/issues/321)) — **v9.7.0** — _bug + enhancement_ —
    the per-turn push shipped ~3.4M tokens of unrequested recall across 5,816 turns at
    ~25% precision, framed as binding instruction and never removed. Invisible by
    construction; surfaced as "the model has gotten worse in long sessions". **The
    push→pull rework, the framing revert, stale/action-item filtering, the session
    budget, `omind bench --precision` and `omind rules export` shipped in v9.2.0.**
    Still open: the A/B needle-in-haystack replay harness (planted needles at 20/50/80%
    depth, preflight on vs off) — the one acceptance criterion that needs an
    instrument, not a change.
    **Shipped 2026-09-19:** `omind bench --needle` — replays a real transcript with and
    without the preflight, needles at 20/50/80% depth, scoring recall and instruction
    adherence; read-only replay; verified end-to-end against a live model. See
    [docs/needle.md](docs/needle.md). The large-window, multi-trial run is operator spend.
- [x] **doctor: search index always reads "corrupt or incompatible" when embeddings are on** ([#373](https://github.com/CryptoJones/omind/issues/373)) — **v9.7.5** — _bug_ —
  the index stores the encoder identity (`name:digest`), but `searchindex.health` compared it
  to the bare model name, so every `omind[embed]` machine got a permanent false alarm that
  `reindex --rebuild` could not clear. Found on makemake after the 9.4.0 → 9.7.3 upgrade.
  **Shipped 2026-09-19:** health matches on the configured name, with or without a digest.
- [x] **filelock: a real lock failure is polled for 10 s and misreported as contention** ([#371](https://github.com/CryptoJones/omind/issues/371)) — **v9.7.4** — _bug_ —
  `try_lock_fd` returned `False` for every `OSError`, so `EBADF`/`ENOLCK` stalled the Windows
  `lock_fd` poll for its full ceiling and came back as `EDEADLK`, and made `omind maintain`
  refuse with "already running". **Shipped 2026-09-19:** only the contention errnos mean
  "held elsewhere"; anything else propagates on the first attempt, and `try_exclusive` no
  longer leaks its fd on that path. The one piece of #362 that #368 did not carry over.
- [x] **Guard/merge: review findings on #363 — pristine-seed check ignored summary/tags; a failed read still cleared the ordinary gate** ([#369](https://github.com/CryptoJones/omind/issues/369)) — **v9.7.3** — _bug (data loss + enforcement)_ —
  found by the automated review of #363, read only after it merged. An operator's
  summary-only or tags-only edit to the starter git-rules note was discarded on mesh
  join; `recall-note` on a made-up name cleared the consult gate; retraction also
  flagged earlier successful reads; the seed text named one revision range. All fixed
  and pinned by tests before any of it reached a tagged release.
- [x] **[Priority 2 / P1] Flaky: `test_concurrent_appends_serialize` drops one append on `windows-latest`** ([#319](https://github.com/CryptoJones/omind/issues/319)) — **v9.7.2** — _bug (filelock)_ —
  a real lock gap, not a harness race: `msvcrt.locking(LK_LOCK)` retries ten times in
  lockstep one second apart, so a herd of writers can starve one out and its
  best-effort caller swallows the `OSError`. Replaced with a jittered non-blocking poll
  under the same 10 s ceiling. **Reproduced and verified on real Windows** (pluto Win11 VM,
  Python 3.13, `scripts/stress_append_lock.py`): unpatched, 40 threads x 30 trials lost
  466 of 1,200 lines with every trial stalling ~9.2 s; patched, 0 lost at 40, 200 and 400
  threads, worst trial 0.54 s. Flaky test 50/50, full suite 1,161 passed / 33 skipped.
- [x] **[Priority 0 / P0] Guard: repo-work gate demands `Operational Rules - Git Repos and Secrets`, which setup never seeds, and a not-found read clears it** ([#358](https://github.com/CryptoJones/omind/issues/358)) — **v9.5.2** — _bug (enforcement)_ —
  setup seeds a starter note (never overwrites); `doctor` checks it exists; a failed
  read is retracted at PostToolUse instead of clearing the gate; a vault that still
  lacks the note gets a once-per-turn warning plus a `demanded-note-missing`
  compliance event, with only the read demand waived. A pristine starter yields to
  the fleet's real note on mesh join.
- [x] **[Priority 1 / P0] `edit-note` silently guts a note when `details` contains a `##` heading** ([#292](https://github.com/CryptoJones/omind/issues/292)) — _bug (data loss)_ —
  shipped in [PR #361](https://github.com/CryptoJones/omind/pull/361): the write path
  refuses an un-fenced `##` heading inside `summary`/`details` (fence-aware) and
  recommends `###`, instead of silently relocating the content.

### Shipped — 2026-09-16 (v9.5.1)

- [x] **Windows: hooks fail silently when `python3` resolves to the Store app-execution-alias stub** ([#356](https://github.com/CryptoJones/omind/issues/356)) — **v9.5.1** — _bug (hooks)_ — **Shipped 2026-09-16:** `_resolve_python` prefers `python` over `python3` on Windows and detects the `WindowsApps` stub; `check_prereqs` fails setup with a `winget install` hint; `omind doctor` adds a `tool:python` check and flags stale stub-based enforcement hook commands.

### Shipped — 2026-09-15 (v9.5.0)

- [x] **Agents: add Antigravity CLI (`agy`) as an omind setup target** ([#354](https://github.com/CryptoJones/omind/issues/354)) — _enhancement (agents)_ —
  wire Google Antigravity CLI (`agy` / `antigravity`) into OMI:
  - Register `omi` MCP server in `~/.gemini/config/mcp_config.json` under `mcpServers`.
  - Install lifecycle hooks in `~/.gemini/config/hooks.json` (`PreToolUse`, `PostToolUse`, `PreInvocation`, `Stop`).
  - Install packaged skill in `~/.gemini/config/skills/omind/`.
  - Install managed bootstrap rules in `~/.gemini/config/AGENTS.md`.
  - `omind doctor --agent agy` checks wiring and reports status.
  - `omind guard adapter --harness agy` supports hard blocking, tool call normalization, and self-protection.
  - `omind hook --harness agy` supports `PreInvocation` context injection (`injectSteps`), `PostToolUse` action accounting, and `Stop` loop control.
  - `omind quickstart --agent agy` renders copy-paste manual configuration steps.
- [x] **Guard: long sessions run dozens of tool calls with no memory contact** ([#296](https://github.com/CryptoJones/omind/issues/296)) — _bug (enforcement)_ —
  consult continuity: continuation-aware preflight + retry carry + per-turn action budget.
- [x] **Agents: add goose (Block) as an omind setup target** ([PR #353](https://github.com/CryptoJones/omind/pull/353)) — _enhancement (agents)_ —
  wire Block's `goose` agent into OMI memory + priming.

### Shipped — 2026-09-13 (v9.4.0)

- [x] **Merge: 3-way note merge driver silently drops note Scope** ([#341](https://github.com/CryptoJones/omind/issues/341)) — _bug (data loss)_ —
  `merge_fields()` in `merge.py` omits `scope` when constructing the merged `NoteFields`,
  causing any 3-way note merge to silently clear the note's `Scope:` field even when all
  three sides agree.
- [x] **Notes: `upsert_note` and `omind note` CLI wipe note Scope, Agent, and OKF metadata** ([#342](https://github.com/CryptoJones/omind/issues/342)) — _bug (data loss)_ —
  `_keep_existing_when_unset` in `notes.py` does not preserve `scope`, `agent`, `confidence`,
  `conflicts_with`, or OKF fields, and `update_note` in `store.py` does not inherit `scope` or
  `agent`, permanently wiping them on CLI updates.
- [x] **Store: `_write_index` leaks machine-local scratch notes into replicated `index.md`** ([#343](https://github.com/CryptoJones/omind/issues/343)) — _bug (invariant)_ —
  ephemeral `*.scratch.md` notes are gitignored but listed in `index.md`, committing
  and replicating broken wikilinks to missing local files across the git mesh (violating
  AGENTS.md Invariant 1).
- [x] **Store: `safe_name` cannot resolve or recall scratch notes by title** ([#344](https://github.com/CryptoJones/omind/issues/344)) — _bug (store)_ —
  `_validated_name` and `_name_from_title` only probe `.md` filenames rather than `*.scratch.md`,
  causing `read-note`, `recall-note`, and wikilinks to fail with `NoteNotFoundError` on scratch note titles.
- [x] **Rules: `_PUSH_ARGS_RE` fails on quoted or spaced `-C` paths, bypassing public repo push guard** ([#345](https://github.com/CryptoJones/omind/issues/345)) — _bug (enforcement)_ —
  `\S+` in `_PUSH_ARGS_RE` fails to match quoted/spaced `-C` paths or blanked literals, causing
  `_pushed_branches` to return `None` and fall back to the worktree branch. Direct pushes of `main`
  from a feature branch bypass enforcement, and feature pushes while on `main` falsely deny.
- [x] **Guard: `record_freshness_outcome` retracts freshness from cwd instead of `-C` repo on failed fetch** ([#346](https://github.com/CryptoJones/omind/issues/346)) — _bug (enforcement)_ —
  `record_freshness_outcome(event)` passes the raw hook event to `_repo_root_for_action`, which expects
  `action.get("command")` rather than `event["tool_input"]["command"]`, retracting freshness from cwd
  and leaving the failed target repo marked fresh.
- [x] **Guard: missing sibling file locks on `repo-visibility.json` and `_git_fresh_path`** ([#347](https://github.com/CryptoJones/omind/issues/347)) — _bug (locking)_ —
  `_repo_visibility()` and `_record_git_freshness()` perform read-modify-write without sibling `.lock`
  mutexes, violating the universal locking invariant on small state files.
- [x] **Maintain: `omind maintain --report-note` silently fails to update on subsequent runs** ([#348](https://github.com/CryptoJones/omind/issues/348)) — _bug (maintain)_ —
  `_write_report_note` uses `create_note()` which raises `NoteError` when the report note already exists,
  and exceptions are suppressed, leaving `Maintenance Report.md` frozen on the initial run's output.
- [x] **Verify: short-circuit always-relevant, demanded, and hard-rule notes before `_judge_scored`** ([#349](https://github.com/CryptoJones/omind/issues/349)) — _enhancement (perf)_ —
  `verify_consult()` evaluates `_judge_scored()` before checking hard-rule and demanded exemptions,
  incurring disk I/O, embedding cosine compute, and potential LLM tiebreak latency on notes already known to be relevant.
- [x] **Deps: resolve 8 known vulnerabilities in `httpx2`, `httpcore2`, and `pip` flagged by `pip-audit`** ([#350](https://github.com/CryptoJones/omind/issues/350)) — _bug (security / CI)_ —
  `uv run pip-audit` fails with exit code 1 on 6 CVEs in `httpx2`/`httpcore2` 2.9.1 (fixed in 2.12.0)
  and 2 in `pip` 26.1.2, breaking the CI security gate.
- [x] **Guard: `git -C "<quoted path>" commit|push` not classified as repo work** ([#333](https://github.com/CryptoJones/omind/issues/333)) — _bug (enforcement)_ —
  shipped in 9.2.1 ([PR #334](https://github.com/CryptoJones/omind/pull/334)).
- [x] **Guard: REQUIRE-mode verifier re-closes the gate over the read the guard itself demanded** ([#335](https://github.com/CryptoJones/omind/issues/335)) — _bug (enforcement)_ —
  shipped in 9.3.0 ([PR #339](https://github.com/CryptoJones/omind/pull/339)).
- [x] **Hooks: SessionStart re-primes on every resumed headless turn** ([#336](https://github.com/CryptoJones/omind/issues/336)) — _enhancement (tokens)_ —
  shipped in 9.3.0 ([PR #338](https://github.com/CryptoJones/omind/pull/338)).

### Shipped — 2026-09-09

- [x] **Guard: a git verb inside an ssh payload or a string literal is judged as LOCAL repo work** ([#317](https://github.com/CryptoJones/omind/issues/317)) — _bug_ —
  `_is_repo_sensitive_action` matches a git verb anywhere in the command text, so
  `ssh host '...'` running a commit on another machine is classified as local repo
  work; `_repo_root_for_action` then falls back to `Path.cwd()` and demands a
  freshness fetch of an unrelated local repo. The check the operator is forced to
  satisfy is vacuous, and the guard records the remote commit as having a fresh
  base. Same family as the escalation-keyword substring bug; `policy._CMD_POSITION`
  is the existing anchoring primitive. Reproduced four times while filing it.
  **Fixed** by `policy.shell_code_text()`: a quoted body, and a heredoc body fed to
  anything that is not a shell, are blanked before any command-position test, so the
  separators inside a payload stop counting as separators. Routed the local-repo
  classifiers and every `match="command"` rule through it; the side-effect gate keeps
  the raw text on purpose (a remote restart is a real side effect). Reproduced three
  more times by the installed guard while fixing it.

### Shipped — moved out of Open on 2026-09-08

_These landed and were closed upstream; they sat under `## Open` because the
box was checked but the item never moved. Grouped by the review round that
produced them, as they were originally filed._

### From the 2026-08-27 multi-agent review (code round — fixes in the working tree)

_A nine-slice review (memory core, MCP surface, mesh, enforcement, retrieval,
fleet/ops, web/CLI, lifecycle) plus a 2025–26 SOTA survey. 35 code findings — all
fixed, gates green (1,004 tests / ruff / mypy strict). Full report:
[docs/reviews/2026-08-27-multi-agent-review.md](docs/reviews/2026-08-27-multi-agent-review.md).
Issues [#272](https://github.com/CryptoJones/omind/issues/272)–[#284](https://github.com/CryptoJones/omind/issues/284)
filed and linked below; they close when the fix branch merges._

- [x] **Force-refspec push bypassed the public-main deny** ([#272](https://github.com/CryptoJones/omind/issues/272)) — `+main` stripped
- [x] **`omind guard reset` was an unlogged, agent-reachable gate clear** ([#273](https://github.com/CryptoJones/omind/issues/273)) — logged
- [x] **A failed git fetch still satisfied the freshness gate** ([#274](https://github.com/CryptoJones/omind/issues/274)) — retracted on PostToolUse
- [x] **txn `prepare` didn't fsync the journal dir entry** ([#275](https://github.com/CryptoJones/omind/issues/275)) — parent fsynced
- [x] **Self-update installed from a mutable tag with no rollback** ([#276](https://github.com/CryptoJones/omind/issues/276)) — SHA-pinned + `--rollback`
- [x] **Vector spaces could silently mix; vector-less notes never backfilled** ([#277](https://github.com/CryptoJones/omind/issues/277)) — model identity + backfill
- [x] **Tombstones destroyed edits that raced the purge** ([#278](https://github.com/CryptoJones/omind/issues/278)) — Rev capture + keep/report
- [x] **Node-id minting / backup / settings merges were unlocked RMWs** ([#279](https://github.com/CryptoJones/omind/issues/279)) — `filelock.exclusive` everywhere
- [x] **Gate sentinels, re-close/off-topic counters, loopguard lost increments** ([#280](https://github.com/CryptoJones/omind/issues/280)) — locked RMW
- [x] **Consolidation bypassed the #169 Supersedes chain** ([#281](https://github.com/CryptoJones/omind/issues/281)) — wired in
- [x] **`edit-note` was silent last-write-wins without a token; `read-note` unbounded** ([#282](https://github.com/CryptoJones/omind/issues/282)) — flagged / capped
- [x] **Merge scalar LWW losses invisible; `mesh purge` ungated; verifier injectable** ([#283](https://github.com/CryptoJones/omind/issues/283)) — `merge-lww` tag / `--yes` / fenced
- [x] **Web cross-site POST; ai-usage ledger unbounded; journal rollup stranded appends; okf/checkpoint lost-update** ([#284](https://github.com/CryptoJones/omind/issues/284)) — Origin check / rotation / flocks / version pinning

_(Feature roadmap from the same review — agent identity, usefulness feedback
loop, sleep-time consolidation, write-time dedup, scoped writes — is Part 2 of
the report. All five have SHIPPED: agent identity, the usefulness feedback loop
and write-time near-duplicate warnings in v8.11.0; the sleep-time janitor
(`omind maintain`) and scoped writes + scratch tier in v9.2.1. Each followed the
FlatlineRoundtable design rulings (zero REJECTs, majority rulings on every split)
in [docs/design/2026-08-27-roadmap-consensus.md](docs/design/2026-08-27-roadmap-consensus.md).)_

### Windows fresh-install test (2026-08-15, first fully-cold install)

- [x] **`setup --dry-run` warns about a missing claude CLI but the real run hard-fails** — fixed in 8.7.1: claude is a soft prerequisite, real run degrades like the dry-run promises ([#258](https://github.com/CryptoJones/omind/issues/258)) — either fail the dry-run too, or degrade the real run gracefully (do vault/seed work, skip only MCP registration)
- [x] **Windows: POSIX `.sh` hooks + `fleet-sudo` installed unverified** — fixed in 8.7.2: direct omind hook commands on Windows, sh-gated bash guards, doctor probe, UTF-8 console ([#259](https://github.com/CryptoJones/omind/issues/259)) — doctor should probe hook executability (needs an `sh` on PATH); setup should warn or ship PowerShell equivalents; also `�` mojibake in doctor output under PS 5.1
- [x] **Windows: codex hook verifier false-negatives on its own SessionStart/PostToolUse entries** — fixed in 8.7.1: shared Windows-tolerant command_is_omind_hook predicate ([#261](https://github.com/CryptoJones/omind/issues/261)) — hooks are written correctly but setup/--force/doctor all report them missing (quoting-form mismatch in the matcher); guard selftest passes for all six harnesses on Windows

### From the 2026-08-01 top-to-bottom code review

_A full read-only pass over every module (memory core, retrieval, enforcement, mesh, ops,
shell hooks, web frontend). The codebase held up unusually well — no correctness or security
bugs found. What follows are the five findings worth tracking; all are perf, test-coverage,
hardening, or docs, not defects._

- [x] **Per-query full-table Python scans in the search weighting passes** ([#186](https://github.com/CryptoJones/omind/issues/186)) — _perf (retrieval)_ —
  `_weight_generated`, `_weight_superseded`, and `_owners` now share one map built once
  per index `generation` and cached per process, like the packed vector matrix. Query
  cost tracks the fused candidate set instead of the vault size.
- [x] **A `SCHEMA_VERSION` bump that adds a column wedged an existing search index** ([#210](https://github.com/CryptoJones/omind/issues/210)) — _bug (retrieval)_ —
  shipped in 6.6.0 and caught while setting up the #193 eval gate: the baseline read
  `recall@1 = 0%`. `_wipe` deleted rows but never dropped tables, so a new column never
  materialised and every ingest failed silently forever. Retrieval fell back to the
  substring scan, so it degraded quietly instead of erroring. `_wipe` now drops and
  recreates; a test exercises the upgrade path from the previous shape.
- [x] **Compliance-log rotation silently never fired on Windows** ([#202](https://github.com/CryptoJones/omind/issues/202)) — _bug (enforcement)_ —
  found by CI on the #188 PR, before it shipped. The rotation renamed the log while this
  process still held its fd; Windows refuses that, and the `PermissionError` was swallowed
  by the never-raise-into-the-agent handler, so the log would have grown forever there with
  no breadcrumb. Rotation now runs after the fd is closed, under a separate lockfile.
- [x] **compliance.py recidivism helpers re-parse the whole append-only log per call** ([#188](https://github.com/CryptoJones/omind/issues/188)) — _perf (enforcement)_ —
  `read_events()` is memoized against the log's `(mtime_ns, size)`, and `summary()` counts
  the list it already read. The log now rotates at 8 MiB to `compliance.jsonl.1`; readers
  span both generations so escalation counts survive a rotation.
- [x] **Append-only hot-path writers flock the data fd after open (TOCTOU hardening)** ([#187](https://github.com/CryptoJones/omind/issues/187)) — _hardening (low)_ —
  the journal, compliance, and ai-usage writers now share one
  `filelock.append_locked` context manager that opens with `O_NOFOLLOW`, so a symlink
  swapped in at the path cannot redirect the append. One definition of the discipline
  instead of three hand-copied copies.
- [x] **No regression test that run_hook(PostToolUse) invokes the compliance detector** ([#189](https://github.com/CryptoJones/omind/issues/189)) — _testing_ —
  one spy test now pins all four side effects of that branch — `loopguard.reset`,
  `ai_usage.record_mcp_response`, `compliance.record_post_tool`, `verify.verify_consult` —
  independently of policy content. The detector was covered only indirectly (via a seed
  rule that a policy change had already forced an edit to); the other two were not covered
  at all.
- [x] **One failing PostToolUse side effect silently cancels the rest** ([#204](https://github.com/CryptoJones/omind/issues/204)) — _hardening_ —
  found while writing the #189 test. Each side effect now runs isolated through
  `hooks._best_effort`, which leaves a breadcrumb naming which one failed, so
  `hook-failures.log` tells "it ran and failed" from "it never ran". The `Stop` branch
  is isolated the same way.
- [x] **Document that `omind serve` is an unauthenticated destructive API (localhost-only by design)** ([#190](https://github.com/CryptoJones/omind/issues/190)) — _docs_ —
  `docs/serve.md` states the risk model: every route an unauthenticated caller reaches,
  what already protects you and why, how to expose the port safely, and what to check if
  it was exposed. Also in `--help`, the module docstring, the README, and a startup line
  on every run. A test fails if a new destructive route is added without documenting it.

### From the 2026-08-02 claude-obsidian comparison

_A read of [`AgriciDaniel/claude-obsidian`](https://github.com/AgriciDaniel/claude-obsidian)
v2.1.0 (~23k lines of Python, MIT) against omind, working from its source rather than its
README. It is the closest serious analogue to omind — plain-Markdown Obsidian vault, Claude
Code host, local-first, no service to run — but aimed at a research wiki built from external
sources rather than at durable agent memory. omind is ahead on retrieval mechanics (FTS5 +
quantized int8 vectors + RRF beats their JSON BM25 index), on multi-machine replication
(they have none), on enforcement, and on shipping a real MCP server. What follows are the
five places their design is genuinely better and the idea transfers._

- [x] **Journaled plan→apply→recover transactions for multi-note operations** ([#194](https://github.com/CryptoJones/omind/issues/194)) — _enhancement (durability)_ —
  shipped as `omind.txn` + `omind recover`. Pre-images captured and fsynced before the
  first write, atomic per-file replace, a commit record, deterministic rollback. Recovery
  refuses to overwrite a note edited after the crash — that edit is newer than the
  pre-image — reporting a conflict and keeping the journal instead. In-process failures
  roll themselves back. `create_and_disable_sources` migrated; the docstring that conceded
  "a process crash can still leave extra recoverable copies" is gone. Skipped their
  `approved_plan_sha256` handshake as planned.
- [x] **Frontier/boundary scoring to rank what to consolidate next** ([#197](https://github.com/CryptoJones/omind/issues/197)) — _enhancement (efficiency)_ —
  shipped as `omind graph frontier` and `graph(op="frontier")`:
  `(out - in) * 0.5 ** (days/30)`, generated notes excluded by default, read-only,
  no new scan or state. Original description follows.
  `(out_degree - in_degree) * recency_weight` finds notes that point outward, are
  pointed at by few, and were touched recently. Every `omind graph` op answers a
  structural yes/no question; none rank what to work on next. Complements
  `consolidate`, which finds candidates by similarity — this finds them by structure.
  Cheap: the `links` table is already built. Read-only, no write path.

_From a 2026-07-24 survey of open-source AI memory layers (Mem0, Zep/Graphiti, Letta/MemGPT,
Cognee, memvid, Memori) and the 2025–2026 agent-memory literature (Memori arXiv:2603.19935 —
81.95% LoCoMo at 1,294 tokens/query; SimpleMem arXiv:2601.02553 — 26.4% F1 gain at 30× fewer
tokens; H-MEM, EACL 2026; RecMem arXiv:2605.16045; Multi-Layer Memory arXiv:2603.29194), scoped
to what omind actually needs. The foundation — a derived SQLite hybrid index (BM25 + vectors +
RRF), excerpt-returning search, and paged MCP payloads — shipped first; see `docs/retrieval.md`.
These are the next tier, ranked by leverage._

### Memory shape

- [x] **Typed confidence + symmetric `Conflicts with` provenance on notes** ([#195](https://github.com/CryptoJones/omind/issues/195)) — _enhancement_ — optional `Confidence:` and `Conflicts with:` note fields. Shipped in 6.6.0.

### Efficiency

- [x] **Remove the deprecated `graph-*` MCP compatibility aliases after one release**
  ([#181](https://github.com/CryptoJones/omind/issues/181)) — _chore (tokens)_ —
  Removed `graph-path`, `graph-orphans`, `graph-dangling`, and `graph-stats`
  after the 5.0 bridge release; `graph-neighbors` stays.
- [x] **Graph view collapsed into a hairball above 1,800 notes**
  ([#300](https://github.com/CryptoJones/omind/issues/300)) — _perf (web UI)_ —
  The O(n^2) all-pairs repulsion was switched off past `REPEL_LIMIT = 1800`, so
  large vaults laid out on springs and gravity alone (radius of gyration 29 vs
  461 at n=2,500). Replaced with a Barnes-Hut quadtree, O(n log n): the cap is
  gone and `graph.js` stays dependency-free — the algorithm, not the library.

### From the 2026-08-10 ten-model hive review

_Ten ephemeral lanes, one per model family, compared omind's feature set against Mem0,
Zep/Graphiti, Letta/MemGPT, LangMem, Cognee, Memary, txtai and Basic Memory. Two of the
review's headline recommendations are deliberately NOT tracked here: temporal validity
already shipped (#169), and adopting an external memory framework as the storage layer is
already rejected below._

- [x] **Capture the agent's own work without requiring it to remember a tool call** ([#221](https://github.com/CryptoJones/omind/issues/221)) — _enhancement (memory)_ —
  7 of 10 lanes named this the largest gap. Every write needs the agent to *decide* to call
  `create-note`; a forgotten call loses the memory silently, with no error and no warning.
  Explicitly NOT the external-document ingest rejected below — this captures the agent's own
  work, which is what omind's notes already are. Open question is whether it belongs here or
  in the harness; a cheaper middle option is a detector that flags "this session wrote no
  notes" without omind ever reading a transcript.
- [x] **Flat note namespace: every agent on every machine sees every note** ([#222](https://github.com/CryptoJones/omind/issues/222)) — _enhancement (mesh)_ —
  single-lane finding. Two axes: retrieval precision (unrelated notes compete in every
  search, where Mem0/LangMem/Letta all partition by user/agent/run) and blast radius (no way
  to scope a note to a project, machine, or agent). Distinct from #196, which covered the
  scope of the MCP *surfaces* rather than of the notes. May well not be worth it for a
  single-operator vault — if so, record that rather than leaving it to be re-proposed.

### From the 2026-08-14 "reads OMI, then ignores it" investigation

_A three-box investigation (hermes, pluto, makemake) into why the agent reads injected memory
and then acts against it. Headline finding: on the `economy` profile (the shipped default,
live on two of the three boxes) the 4,000-char capsule slices priming notes into
preamble-only stubs — the agent was "ignoring" rules that were never actually in its context.
Secondary mechanisms: dead-end truncation markers, enforcement that verifies the reading
ceremony rather than compliance, rules injected 200 turns away from the action they govern,
self-discounting framing, and one box silently failing every vault write since 2026-08-09.
Each issue below is written to be executable by any agent without further context._

- [x] **Capsule budget shreds priming notes into preamble-only stubs** ([#238](https://github.com/CryptoJones/omind/issues/238)) — _fix (hooks)_ —
  shipped in 8.3.0 (#245). The allocator now fits sections whole in priority order and
  replaces an oversized note with an omitted-stub naming the exact `recall-note` call
  (index.md, a catalog, may still truncate mid-list); an upstream-clipped digest is
  stubbed, never shipped partial. Default profile is `balanced` (8k), and `Rules.md`
  joins `PRIMING_FILES` first so a compact operator rules note always arrives whole.
- [x] **Truncation markers are dead ends; a truncated read satisfies the gate** ([#239](https://github.com/CryptoJones/omind/issues/239)) — _fix (recall/guard)_ —
  shipped in 8.3.2 (#248). The recall marker names the note and the exact follow-up call;
  a guard-demanded note that comes back truncated records as an incomplete consult that
  keeps the gate armed, with a deterministic un-wedge (truncated:false, a section
  drill-down, or max_chars at the 8k API cap).
- [x] **Compile machine-readable note rules into deterministic PreToolUse checks** ([#240](https://github.com/CryptoJones/omind/issues/240)) — _feat (guard)_ —
  shipped in 8.6.0 (#251). `omind.rules` compiles fenced `omind-rule` YAML blocks in
  vault notes into deny/warn PreToolUse checks evaluated before everything else;
  visibility via gh (24h cache, fail-open on unknown), `omind rules list`, seed rule for
  the public-main-push incident class (note rules replace seeds by id).
- [x] **Place governing rule text adjacent to the action it governs** ([#241](https://github.com/CryptoJones/omind/issues/241)) — _feat (guard)_ —
  shipped in 8.4.0 (#249). Repo-work denies embed the git-rules note's summary +
  leading excerpt after the demand sentence; action-shaped turns re-inject the full
  preflight excerpt; preflight surfaces a runner-up match as title+summary (skipped on
  economy).
- [x] **Injected-memory framing invites the model to discount it** ([#242](https://github.com/CryptoJones/omind/issues/242)) — _fix (hooks, text-only)_ —
  shipped in 8.3.1 (#247). Both preambles now lead with what the content IS —
  standing operator instructions, follow as if typed at session start — keeping the
  explicit-override clause plus "silence is not an override."
- [x] **Loudly surface sustained vault-write failures** ([#243](https://github.com/CryptoJones/omind/issues/243)) — _feat (doctor)_ —
  shipped in 8.5.0 (#250). Shared streak parser drives a doctor `vault_writes` check
  (fail at ≥5 append_entry failures/24h, macOS Full-Disk-Access hint, direct write
  probe) and a SessionStart "MEMORY WRITES ARE FAILING" banner. The manual FDA grant on
  makemake remains operator work.

### Harness + repo hygiene (2026-09-07)

- [x] **`ToolError` text masked by mcp >= 2.1, reddening CI on every PR**
  ([#294](https://github.com/CryptoJones/omind/issues/294)) — _fix (server)_ —
  Anticipated domain failures re-raised as `ToolError` so their message survives.
- [x] **Windows CI broken underneath #294's redness**
  ([#306](https://github.com/CryptoJones/omind/issues/306)) — _fix (journal/test)_ —
  Journal rollup re-opened a file it held a mandatory Windows lock on; and a test
  moved `HOME` without `USERPROFILE`.
- [x] **CI: Windows test jobs failed on every run since 2026-08-26**
  ([#297](https://github.com/CryptoJones/omind/issues/297)) — _fix (ci)_ —
  The same two root causes as #306; closed as fixed by it.
- [x] **Version lockstep unguarded for `uv.lock`; two releases had no CHANGELOG section**
  ([#307](https://github.com/CryptoJones/omind/issues/307)) — _fix (test/docs)_ —
  `test_version_is_set` now checks `uv.lock` as well; 8.10.0 and 8.10.1 backfilled
  from their GitHub release bodies.

- [x] **Poolside's `pool` CLI wasn't connected to omind at all**
  ([#302](https://github.com/CryptoJones/omind/issues/302)) — _feat (agents)_ —
  `pool mcp list` reported "No MCP servers configured", so the CmdrData/Laguna
  roundtable lane ran with no memory. `PoolsideProvisioner` registers the omi
  MCP server in `~/.config/poolside/settings.yaml`.
- [x] **Poolside (`pool`) client doesn't surface omi MCP tools**
  ([#309](https://github.com/CryptoJones/omind/issues/309)) — _closed: not a bug_ —
  A JSON-RPC wire trace showed `initialize`, `tools/list` (all omi tools) and
  `tools/call` succeeding; the integration works.
- [x] **Nothing enforced the `Co-authored-by` trailer**
  ([#303](https://github.com/CryptoJones/omind/issues/303)) — _chore (ci)_ —
  Five commits in `v8.8.0..v8.10.1` carry no trailer, so 8.10.0 and 8.10.1 are
  unattributable. `scripts/check-attribution.sh` now backs a `commit-msg` hook
  and a CI job; a commit declares `Co-authored-by:` or `No-agent: true`.
- [x] **Poolside can't be hard-blocked — the guard needs an ACP proxy**
  ([#304](https://github.com/CryptoJones/omind/issues/304)) — _feat (guard)_ —
  Superseded by #311: `pool` 1.0.16 does have pre-tool hooks, so no proxy is
  needed. Closed in favour of the hook mount.
- [x] **Poolside ships a hooks system; mount the guard directly**
  ([#311](https://github.com/CryptoJones/omind/issues/311)) — _feat (guard)_ —
  `pool` >= 1.0.16 runs Claude-shaped `PreToolUse`/`PostToolUse`/
  `UserPromptSubmit`/`Stop`/`SessionStart` hooks from a `hooks:` key in
  `settings.yaml`. `omind setup --agent poolside` now mounts all five with
  `--harness poolside`, which translates pool's payload (`<server>__<tool>`,
  `tool_input.cmd`, `tool_output`) onto the Claude shape and replies in pool's.
- [x] **The consult gate blocks Poolside's `exit`/`todo_action` control tools**
  ([#313](https://github.com/CryptoJones/omind/issues/313)) — _fix (guard)_ —
  `pool exec` ends a run through the `exit` tool; gating it aborted trivial runs
  with `exit_tool_called: unexpected error`. Both are now in `_GATE_EXEMPT_TOOLS`
  beside `ToolSearch`; hard rules still apply.

- [x] **`self-update`: post-update heal ran in the outgoing interpreter; immutable hint never fired on macOS** ([#315](https://github.com/CryptoJones/omind/issues/315)) — _bug_ —
  8.10.1 -> 9.1.1 ended on `re-provision failed (module 'omind.filelock' has no
  attribute 'exclusive')`: the heal ran in-process after uv had already swapped
  the package, so new `provision.py` got the old release's `filelock` out of
  `sys.modules`. It now re-enters a clean interpreter via a hidden
  `self-update --heal`. Separately, `is_immutable` shelled to `lsattr` (absent on
  macOS), so a `chflags uchg` hook produced a bare "Operation not permitted"
  instead of the unlock instructions — it now reads `st_flags` and prints
  `chflags`, not `chattr`. Shipped in 9.1.2.
- [x] **Consolidate near-duplicate notes instead of only listing them** ([#172](https://github.com/CryptoJones/omind/issues/172)) — _enhancement (memory)_ —
  `omind consolidate` creates machine-local JSON plans and editable Markdown
  drafts without changing the vault. Explicit `--apply PLAN_ID` revalidates
  both source versions, creates the reviewed merged note through OmiStore, and
  archives rather than destroys the originals.
- [x] **Consolidate the four `graph-*` audit tools into one paged `graph` tool** ([#177](https://github.com/CryptoJones/omind/issues/177)) — _chore (tokens)_ —
  `graph(op=path|orphans|dangling|stats)` is the new surface; list operations
  remain paged. The old names are deprecated compatibility aliases for one
  release, with their removal tracked in #181.
- [x] **Tiered memory: a small always-loaded core, a large searched archive** ([#173](https://github.com/CryptoJones/omind/issues/173)) — _enhancement
  (memory)_ — actual note reads update machine-local frequency/recency state;
  SessionStart promotes at most three earned notes and ages them out after 90
  days. Generated, credential-looking, archived, missing, and unsafe targets are
  excluded; the fixed operational/persona core stays pinned.
- [x] **Wire `lint` to the index (one scan, vector-based near-duplicate detection)** ([#174](https://github.com/CryptoJones/omind/issues/174)) — _chore
  (perf)_ — the index stores a fence-stripped lint link view alongside the raw
  graph and exposes title-presence/archive state. Lint uses quantized chunk
  centroids for semantic duplicate pairs, falling back to title Jaccard when
  embeddings are off. Indexed and fallback live-vault issue counts match.
- [x] **Temporal validity on facts, so superseded memories stop being retrieved as current** ([#169](https://github.com/CryptoJones/omind/issues/169)) —
  _enhancement (retrieval)_ — `Supersedes:` / `Superseded by:` metadata
  round-trips through Markdown, CLI, MCP, and mesh merges. The index resolves
  those relationships and de-ranks obsolete notes without deleting history.
- [x] **Quantize stored embeddings (int8) and shrink the index** ([#175](https://github.com/CryptoJones/omind/issues/175)) — _enhancement (efficiency)_ —
  vectors use symmetric int8 storage with a per-vector scale and residual-error
  tie-breaker. The live 5,691-vector index rebuilt at 13 MiB versus roughly
  19 MiB before, with unchanged quality metrics.
- [x] **Adaptive retrieval scope by query complexity** ([#171](https://github.com/CryptoJones/omind/issues/171)) — _enhancement (efficiency)_ — simple,
  normal, and multi-hop queries now use progressively larger candidate depths,
  result caps, and excerpt budgets (20/5/120, 60/10/180, 90/25/240).
- [x] **Rerank the fused top-k so the result tail is clean** ([#167](https://github.com/CryptoJones/omind/issues/167)) — _enhancement (retrieval)_ — the
  fused top 20 receive one bounded, local embedding pass over each whole matched
  chunk body. Weak candidates are rescaled without an API call; an unavailable
  or malformed embedding backend fails open to the original RRF order.
- [x] **Weight auto-generated notes below hand-curated ones** ([#170](https://github.com/CryptoJones/omind/issues/170)) — _enhancement (retrieval)_ —
  journal/worklog/checkpoint OKF types and the established Session Journal /
  Worklog filename conventions receive a modest score penalty, keeping them
  retrievable while comparable curated notes win.
- [x] **A retrieval-quality eval harness** ([#168](https://github.com/CryptoJones/omind/issues/168)) — _chore (testing)_ — `omind bench --quality`
  evaluates a version-controlled labelled query set against the live vault and
  reports recall@1, recall@5, MRR, skipped targets, and the worst misses.
- [x] **Throttle the per-query index refresh** ([#176](https://github.com/CryptoJones/omind/issues/176)) — _enhancement (perf)_ — a burst of indexed reads
  pays the full-vault stat sweep once. OmiStore writes invalidate the process
  cache immediately through the existing signal; direct external edits are
  discovered after a one-second bound.
- [x] **Adversarial review hardening: MCP/web transport deadlocks and API fallback** — _bug (availability/security)_ — `omind node` no longer depends on the SDK's AnyIO file-wrapper stdio path; it uses fd readiness and still feeds the normal MCP session streams, so stdin handshakes and EOF shutdown cannot wedge. The web API no longer relies on Starlette's thread-backed sync handlers or `StaticFiles` fallback; malformed encoded `/api/...` traversal paths return API 404/400 instead of falling into static serving, and packaged assets are served by a direct path-resolved responder that rejects escapes before reading bytes.
- [x] **Adversarial review hardening: transfer archives + subprocess error redaction** — _bug (security/perf)_ — tar.gz export now excludes VCS control directories (`.git`, `.hg`, `.svn`) so mesh vault exports do not leak git history or produce giant bundles; tar.gz import now rejects control-directory members so crafted bundles cannot plant git config/hooks. Shared subprocess failures now redact URL userinfo, GitHub tokens, and Authorization headers before surfacing command/error text.
- [x] **`omind doctor`: report search-index health** ([#178](https://github.com/CryptoJones/omind/issues/178)) — _chore_ — reports FTS5 availability,
  semantic-leg status and its disabled reason, index size/age/note/vector counts,
  and stale, corrupt, or incompatible files with the one-line
  `omind reindex --rebuild` fix.
- [x] **Hybrid search index + MCP token budgets** — _enhancement_ — `omind.searchindex`: FTS5/BM25 over heading-split chunks, quantized chunk vectors, RRF fusion with a weak recency leg, excerpt-returning hits, and the link graph, all in one disposable state-dir SQLite file. Retired `omind.vectorindex` (metadata-only embeddings, JSON float storage, per-query refresh, pure-Python cosine). Paged every list-shaped MCP tool; `read-note` stopped returning the body twice. Added `omind bench`, `omind search --explain`, `omind reindex --index-only/--rebuild`, `docs/retrieval.md`. Measured on a 744-note vault: search 268 ms → 18 ms, natural-language queries 0 hits → ranked answers, `list-notes` ~90,800 → 3,136 tokens.
- [x] **Deferred adversarial-review batch: #125–#131** — _meta_ — all seven shipped and closed upstream: web XSS/Host allowlist ([#125](https://github.com/CryptoJones/omind/issues/125)), macOS CI + wheel smoke ([#126](https://github.com/CryptoJones/omind/issues/126)), tombstone GC ([#127](https://github.com/CryptoJones/omind/issues/127)), per-session loopguard ([#128](https://github.com/CryptoJones/omind/issues/128)), web graph O(n²) ([#129](https://github.com/CryptoJones/omind/issues/129)), vault I/O off the event loop + store lock ([#130](https://github.com/CryptoJones/omind/issues/130)), dependency pinning ([#131](https://github.com/CryptoJones/omind/issues/131)).
- [x] **Hardening batch from adversarial code review** ([#132](https://github.com/CryptoJones/omind/issues/132), [PR #124](https://github.com/CryptoJones/omind/pull/124)) — _meta_ — v3.7.6: note data-integrity (frontmatter/lead + fence-aware parse, symmetric mesh-merge convergence), one-bad-byte read hardening, guard false-positive fixes (freshness `-C`/compound forms, command-anchored forge rules, bare `>` side-effect, project-vs-global `.claude/`, negation-aware auth), guard crash-hardening, enforcement fail-open holes (adapter fail-closed, contentless-consult gate-dodge, secret-output `2>/dev/null` leak), atomic config/hook/backup writes, checkpoint/mesh/update/lint availability, and the migrate-hook data-loss. 714 tests + ruff + mypy green. Deferred items → #125–#131. Shipped in 3.7.6.
- [x] **Codex CLI: `omind setup` only wired the guard, not the `omi` MCP server** ([GitHub #114](https://github.com/CryptoJones/omind/issues/114)) — _enhancement_ — `omind setup --agent codex` now also merges `[mcp_servers.omi]` into `~/.codex/config.toml` (via `tomlkit`, TOML round-trip preserved) so Codex can call the OMI memory tools directly, not just get blocked by the guard. `doctor --agent codex` reports `codex_mcp_registration` alongside `codex_guard`. Shipped in 3.7.0.
- [x] **Rotate `MCP_CONFORMANCE_TOKEN` before it expires** ([Codeberg #88](https://codeberg.org/CryptoJones/omind/issues/88), [GitHub #105](https://github.com/CryptoJones/omind/issues/105)) — _chore_ — `MCP_CONFORMANCE_TOKEN` is set on the omind repo's Actions secrets and verified live: a re-run of `test.yml` installed the private `mcp-conformance` package and ran the suite (`10 passed, 1 skipped`), no graceful-skip. The PAT is non-expiring (Contents:Read on `CryptoJones/mcp-conformance`), so there is no rotation-before-expiry deadline.
- [x] **Guard false-positives on an escalation keyword anywhere in the command** ([#98](https://github.com/CryptoJones/omind/issues/98), [Codeberg #94](https://codeberg.org/CryptoJones/omind/issues/94) / [GitHub #108](https://github.com/CryptoJones/omind/issues/108)) — _bug_ — #98 and #108 were the same root cause and shipped as one PR: the `TIER_SUDO` rules matched `sudo`/`su`/`pkexec`/`doas`/`run0` as a token anywhere in the command (grep args, paths, commit messages, `pass show sudo/...`, the sanctioned `fleet-sudo --entry`). Both rules now use a `Rule.match="command"` mode anchoring to command position (`policy._CMD_POSITION`). Codeberg PR #95.
- [x] **`omind setup` wedges the agent on machines without `jq`** ([Codeberg #93](https://codeberg.org/CryptoJones/omind/issues/93), [GitHub #107](https://github.com/CryptoJones/omind/issues/107)) — _bug_ — the `"*"` guard hook failed closed without `jq`, blocking even the `Bash` call to install it. The hook now routes through the pure-Python `omind guard adapter` when `jq` is missing (enforcement preserved); `doctor` warns instead of failing; `jq` stays out of `REQUIRED_TOOLS`. Codeberg PR #96.
- [x] **LICENSE was paraphrased (non-canonical) Apache 2.0 — replaced with verbatim text** ([Codeberg #91](https://codeberg.org/CryptoJones/omind/issues/91), [GitHub #113](https://github.com/CryptoJones/omind/issues/113)) — _bug_ — the repo-root `LICENSE` declared `Apache-2.0` but the body was a reworded rendering missing the entire `1. Definitions` section (150 lines vs. the canonical ~201), which breaks the SPDX identifier and license scanners. Replaced with the verbatim canonical Apache License 2.0, preserving `Copyright 2026 Aaron K. Clark`. Same bad text also propagated to other repos (`120xSocrates`, `MacminiM2Pro_LocalModelConfig`, `TimeTrackerAPI`, the `scaffold-apache-project` skill, and more) — tracked separately. Shipped in 3.5.3.
- [x] **GitHub-PR hard-block: allow third-party OSS PRs (owner-aware exception)** ([Codeberg #87](https://codeberg.org/CryptoJones/omind/issues/87), [GitHub #104](https://github.com/CryptoJones/omind/issues/104)) — _enhancement_ — the `gh-pr-create-merge` and `gh-api-pr-create` guard rules now BLOCK PRs only to `CryptoJones`-owned repos (Codeberg-only) and ALLOW PRs to third-party repos named explicitly with `--repo <owner>/<repo>` (or `gh api repos/<owner>/<repo>/pulls`); bare `gh pr create|merge` stays BLOCKED. Existing DELETE/push red-team rules untouched. Shipped in 3.5.0.
- [x] **New `secret-output-guard.sh` PreToolUse(Bash) hook** ([Codeberg #86](https://codeberg.org/CryptoJones/omind/issues/86), [GitHub #103](https://github.com/CryptoJones/omind/issues/103)) — _enhancement_ — portable bash guard wired through `omind setup` (registered first in the `Bash` matcher, ahead of `git-fresh-base.sh`); blocks Bash commands that would print a credential VALUE to the transcript (`pass show X | head`, `gh auth token`, literal tokens) while allowing safe forms (`TOK=$(pass show X)`, redirects, curl headers), with an audited `OMI_SECRET_OK=1` override. Shipped in 3.5.0.
- [x] **Interactive `[[wikilink]]` graph view in the web UI** ([#101](https://github.com/CryptoJones/omind/issues/101), [Codeberg #82](https://codeberg.org/CryptoJones/omind/issues/82)) — _enhancement_ — clickable canvas force-graph in `omind serve` (`/api/graph` + dependency-free renderer; click→open note, hover/drag/zoom, theme-aware). Shipped in 3.4.0.
- [x] **Sidebar tag bar pushes the note list off-screen on large vaults** ([#102](https://github.com/CryptoJones/omind/issues/102), [Codeberg #83](https://codeberg.org/CryptoJones/omind/issues/83)) — _bug_ — `#tag-bar` had no height cap; now capped + scrollable. Shipped in 3.4.0.
- [x] **More `omind setup --agent` targets: Claude Desktop, Kiro, VS Code, Amazon Q** ([#100](https://github.com/CryptoJones/omind/issues/100), [Codeberg #79](https://codeberg.org/CryptoJones/omind/issues/79)) — _enhancement_ — register the `omi` MCP server into each tool's config (`claude-desktop`, `kiro`, `vscode`, `q`); MCP-registration only, idempotent, with `quickstart`/`doctor` support. Shipped in 3.3.0.
- [x] **Knowledge Graph Functionality** ([#99](https://github.com/CryptoJones/omind/issues/99)) — _enhancement_ — `omind graph` (neighbors, path, orphans, dangling, stats, export) + `graph-*` MCP tools over the `[[wikilink]]` vault. Shipped in 3.2.0.

### Earlier closed issues (filed before BACKLOG.md tracked every issue)

_Added 2026-10-02 so every closed issue has a line here. Details live on each issue._

- [x] Implement omind setup + serve (MCP provisioning + memory web UI) ([#1](https://github.com/CryptoJones/omind/issues/1))
- [x] Docs: end-user install methods + CONTRIBUTING guide ([#3](https://github.com/CryptoJones/omind/issues/3))
- [x] Redesign the web UI + add theme switcher ([#5](https://github.com/CryptoJones/omind/issues/5))
- [x] Add a web UI screenshot to the README ([#7](https://github.com/CryptoJones/omind/issues/7))
- [x] i18n: switchable UI language with RTL support ([#9](https://github.com/CryptoJones/omind/issues/9))
- [x] v1.0.0: bundle offline UI, conflict guard, backlinks, shortcuts, and omind doctor ([#11](https://github.com/CryptoJones/omind/issues/11))
- [x] obsidian-mcp orphans on Claude Code exit; tool calls can appear to hang ([#13](https://github.com/CryptoJones/omind/issues/13))
- [x] Trim dead code and run mypy in CI ([#15](https://github.com/CryptoJones/omind/issues/15))
- [x] Add a pip-audit dependency CVE scan to CI ([#17](https://github.com/CryptoJones/omind/issues/17))
- [x] feat: `omind backup` — encrypted, unattended vault backup (the vault currently has zero redundancy) ([#21](https://github.com/CryptoJones/omind/issues/21))
- [x] fix: `_write_index` destroys hand-curated descriptions and lists every note unbounded ([#22](https://github.com/CryptoJones/omind/issues/22))
- [x] feat: prime the latest Session State note (and journal tail) at SessionStart ([#23](https://github.com/CryptoJones/omind/issues/23))
- [x] fix: daily journals accumulate in the vault root and will pollute the index/priming ([#24](https://github.com/CryptoJones/omind/issues/24))
- [x] fix: `_extract_outcome` marks any tool response with stderr as "error" ([#25](https://github.com/CryptoJones/omind/issues/25))
- [x] doctor/setup false-negative when CLAUDE_CONFIG_DIR is set ([#27](https://github.com/CryptoJones/omind/issues/27))
- [x] Headline description says Claude Code; should be AI agents (generalized) ([#29](https://github.com/CryptoJones/omind/issues/29))
- [x] Provision Hermes Agent and OpenClaw, not just Claude Code ([#31](https://github.com/CryptoJones/omind/issues/31))
- [x] omind is POSIX-only: fcntl import crashes every command on Windows ([#35](https://github.com/CryptoJones/omind/issues/35))
- [x] obsidian-mcp goes silently deaf after idle: MCP transport detaches from stdin, requests discarded, clients hang forever ([#49](https://github.com/CryptoJones/omind/issues/49))
- [x] mesh: peers with a space in the URL silently disappear ([#61](https://github.com/CryptoJones/omind/issues/61))
- [x] mesh: one-command provisioning for a passive bare seed repo (+ hosted mirror) ([#63](https://github.com/CryptoJones/omind/issues/63))
- [x] omind setup should install a fresh-base git guard hook ([#76](https://github.com/CryptoJones/omind/issues/76))
- [x] Extend OMI session-priming to Hermes Agent and OpenClaw ([#81](https://github.com/CryptoJones/omind/issues/81))
- [x] Cross-harness: OpenAI Codex CLI guard installer ([#89](https://github.com/CryptoJones/omind/issues/89))
- [x] Cross-harness: Google Gemini CLI guard installer ([#90](https://github.com/CryptoJones/omind/issues/90))
- [x] Verifier (Layer C): prime with the agent's past mistakes on that action-type ([#92](https://github.com/CryptoJones/omind/issues/92))
- [x] Verifier (Layer C): score relevance against what the agent is DOING, not just the last user message ([#95](https://github.com/CryptoJones/omind/issues/95))
- [x] Verifier: blend the gate-blocked action (pending intent) so the first consult after a work-transition clears ([#96](https://github.com/CryptoJones/omind/issues/96))
- [x] Verifier: strip path/scaffold noise from the pending intent (#96) so path-heavy blocked commands clear cleanly ([#97](https://github.com/CryptoJones/omind/issues/97))
- [x] Consult-gate dodge: reading the vault index (`index.md`) clears the gate without a real consult ([#109](https://github.com/CryptoJones/omind/issues/109))
- [x] Guard current-turn authorization does not unblock global hook mutations ([#121](https://github.com/CryptoJones/omind/issues/121))
- [x] Guard should block side effects from capability questions without explicit authorization ([#122](https://github.com/CryptoJones/omind/issues/122))
- [x] guard: git -C freshness misattributed to cwd; single-slot marker; consult-gate blocks provably-inert commands ([#147](https://github.com/CryptoJones/omind/issues/147))
- [x] First PyPI publish of omind package — live as 10.3.4, uploaded by `publish.yml` with the `PYPI_API_TOKEN` environment secret ([#267](https://github.com/CryptoJones/omind/issues/267))
- [x] verifier: credit guard-demanded note reads; stop scoring vault writes as consults; log judgement context on off-topic denials ([#148](https://github.com/CryptoJones/omind/issues/148))
- [x] omind guard locked on new repos with no remotes because pulls / fetches are not possible ([#149](https://github.com/CryptoJones/omind/issues/149))

*Proudly Made in Nebraska. Go Big Red! 🌽 <https://xkcd.com/2347/>*

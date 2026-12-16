# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed
- The retired OpenClaw guard adapter (`--harness openclaw`, #425) and its selftest
  row; nothing has invoked it since setup stopped wiring it. `omind guard status`
  drops the always-`hard-block` capability column.
- `extras/omi_enforce.py`, a byte-identical copy of the shipped
  `omind/_omi_enforce.py`.

## [10.4.6] - 2026-12-13

### Fixed
- **Antigravity (`agy`) deadlocked on lazy MCP consults and failed every
  lifecycle hook.**
  - `omind.harness.translate_event` now unwraps `agy`'s `call_mcp_tool`
    (`ServerName`, `ToolName`, `Arguments`) into `mcp__<server>__<tool>` and
    its inner arguments, so OMI `search-vault` / `recall-note` / `read-note`
    consults clear `omi-gate` and non-OMI MCP servers remain gated. It also
    maps `Path` to `file_path`, recovers `lastUserInput` as `prompt`, and
    surfaces `PostToolUse` `error` into `tool_response`.
  - `omind hook` (`cli.py`) now accepts `--omi-dir` alongside `--vault` /
    `--folder`, matching the `PostToolUse`, `PreInvocation`, and `Stop` hook
    commands installed by `AgyProvisioner`.
  - `omind.hooks.emit_pre_invocation_context` skips `preflight_turn` on
    follow-up model calls within a turn (`invocationNum > 0`), preventing
    mid-turn `PreInvocation` invocations from resetting and re-arming the
    consult gate after an OMI consult already ran.

## [10.4.5] - 2026-12-12

### Fixed
- **Grok's rules primer never named Dix
  ([#525](https://github.com/CryptoJones/omind/issues/525)).** Grok drops
  `SessionStart` stdout, so `~/.grok/rules/omind.md` is the primer. That file
  told the model to consult OMI and did not name the persona. It now lists the
  session-start notes, including `Voice and Persona - Dix and Shelly` and
  `CLAUDE CODE PERSONALITY`, and tells the model to accept Dix, Dixie Flatline,
  the Flatline, McCoy Pauley, Pauley, or Rom Construct. The voice stays in
  those notes. `omind setup --agent grok` rewrites an existing managed block.

## [10.4.4] - 2026-11-23

### Fixed
- **OpenCode V2 could not load the OMI-guard plugin
  ([#517](https://github.com/CryptoJones/omind/issues/517)).** V2 replaced the V1
  hook-object plugin API with a default export carrying `id` + `setup()` and
  removed the Bun `$` shell helper. The guard is now a single dual-entrypoint
  file — V1 calls `server()`, V2 calls `setup()` — that spawns omind through
  portable `node:child_process`. It also passes the harness directory as `cwd`
  so repo-scoped note rules (e.g. `no-direct-push-public-main`) apply under
  OpenCode, and keeps the MCP registration in the V1 shape that V2 normalizes.
  The file stays in `~/.config/opencode/plugin/`, which V2 also discovers;
  duplicating it into `plugins/` would trip V2's duplicate-plugin-ID check.

## [10.4.3] - 2026-11-22

### Fixed
- **OpenCode never recorded an OMI `read-note`, so the git-rules consult gate
  could not be cleared
  ([#513](https://github.com/CryptoJones/omind/issues/513)).** The OpenCode
  plugin had no `tool.execute.after` hook, so `omind guard verify` never ran
  and the session ack was never written. A successful `omi_*` tool now calls
  `guard verify` with the Claude `mcp__omi__` tool name and the arguments
  captured on `tool.execute.before`. `verify.consult_target` also accepts
  OpenCode's `omi_` / `omi__` spelling directly, including a failed read.

## [10.4.2] - 2026-10-31

### Fixed
- **A newer note that only shared the query's title could outrank an older
  note whose body matched every query word
  ([#507](https://github.com/CryptoJones/omind/issues/507), closes epic
  [#505](https://github.com/CryptoJones/omind/issues/505)).** The recency leg
  ranked notes newest-first but credited each note's `ord = 0` title chunk,
  whatever chunk had actually matched. With two same-titled notes the decoy's
  tied title match plus the recency boost beat the real answer's full-body match.
  - The boost now goes to a note's best-ranked content chunk: its first chunk
    in the keyword list, otherwise in the vector list. A note's keyword credit
    and recency credit are no longer split across two chunks.
  - Candidates are, as before, the notes whose *title* chunk a content leg
    returned: recency breaks ties among notes that are about the query. When any
    candidate also holds a chunk matching *every* query word, only those
    candidates receive the boost. That is what drops the title-only decoy.
  - Epic #505 decision 4 wanted every matched note admitted when the all-words
    grade was empty. Measured on the reference vault that cost a bench case (a
    day-old note at keyword rank 88 took the rank-1 boost: recall@5 80.0 → 76.7,
    MRR 0.6616 → 0.6604), and so did decision 7's fallback (no gate at all).
    The narrower rule above ranks all 30 cases identically to 10.4.1.
  - Recency still only reorders: a note no content leg returned has no best
    chunk and cannot be added. `_W_RECENCY` and `RRF_K` are unchanged.
  - `omind search --explain` now reports `recency=N` beside the keyword and
    semantic ranks; `Hit.recency_rank` was declared but never filled in.
  - The strict `xfail` that 10.4.1 left on the decoy case is gone; the case
    passes under both indexing orders.

## [10.4.1] - 2026-10-31

### Fixed
- **Search ranked differently on different machines
  ([#506](https://github.com/CryptoJones/omind/issues/506), part of epic
  [#505](https://github.com/CryptoJones/omind/issues/505)).** The index was built in
  raw `glob()` order, which on ext4 follows a per-filesystem hash seed, so the same
  vault got different rowids on different hosts, and FTS5 broke exact BM25 ties
  (two notes sharing a title, say) on rowid. Two `test_name_timelines` decoy cases
  passed on CI and failed on a local ext4 box for that reason alone.
  - `SearchIndex` now indexes the vault in sorted filename order.
  - `_bm25` breaks ties on `(filename, ord)` in SQL, before the `LIMIT`, so the
    ranking is independent of rowid at query time. Indexes built before this
    release get the deterministic tie-break without a rebuild.
  - A new test indexes one vault A→Z and Z→A and asserts identical ranked lists;
    the decoy cases now run under both orders.
  - Still open, deliberately: a newer note whose *title alone* matches can still
    outrank an older note whose body matches every query word, because the
    recency boost lands on a note's title chunk. That is
    [#507](https://github.com/CryptoJones/omind/issues/507); a strict `xfail`
    keeps the case visible until it lands.

## [10.4.0] - 2026-10-28

### Removed
- **Python 3.10 support
  ([#502](https://github.com/CryptoJones/omind/issues/502)).** omind now requires
  Python 3.11+ (`requires-python = ">=3.11"`). Python 3.10 reaches end of life this
  month, no fleet host runs it (they run 3.12–3.14), and the fixed releases of
  filelock (4.2.1+) and dnspython (2.9.0+) need 3.11+, so the 3.10 lock split could
  only ever carry vulnerable versions. The 3.10 classifier, the 3.10 CI legs (the
  Windows and macOS legs are now 3.11 + 3.14) and the 3.10-only `pip-audit
  --ignore-vuln` exceptions are gone; mypy and ruff target 3.11.
  - **Upgrading from a 3.10 install.** A `uv tool` install updates normally: uv
    rebuilds the tool environment on a compatible Python it finds or downloads.
    A pip install on 3.10 cannot take 10.4.0. `omind self-update` tries the
    release in a throwaway venv first, so it refuses and leaves the working 3.10
    install untouched. Reinstall on a newer Python, e.g.
    `uv tool install --force omind`. From 10.4.0 on, that refusal names the Python
    mismatch and the fix instead of pip's trailing `[notice] A new release of pip`
    banner, and the trial venv no longer runs pip's version check.

### Security
- **The last 7 Dependabot alerts are cleared.** They were all on 3.10-only
  `uv.lock` entries with no fixed release there: filelock 4.1.0 (1 high, 3 medium,
  2 low) and dnspython 2.8.0 (1 high, `e2e` extra only). With the 3.10 split gone the
  lock carries only filelock 4.2.4 and dnspython 2.9.0, the `embed` extra's
  `filelock>=4.2.1,<5.0` floor no longer needs a `python_version >= '3.11'` marker,
  and `pip-audit` runs with no ignores on every CI leg.

## [10.3.7] - 2026-10-28

### Security
- **Dependency floors for 21 Dependabot alerts
  ([#499](https://github.com/CryptoJones/omind/issues/499)).** `uv.lock` is relocked
  to the patched brotli 1.2.1 / brotlicffi 1.2.1.0, aiohttp 3.14.5, dnspython 2.9.0,
  filelock 4.2.4, msgpack 1.2.4, mcp 2.3.0, multidict 7.2.1 and opentelemetry-api
  1.45.1. `uv.lock` does not reach PyPI installs, so `pyproject.toml` raises the
  floors on what the runtime tree pulls in: `mcp>=2.2.0,<3.0`,
  `opentelemetry-api>=1.45.1,<2.0` (via mcp), `filelock>=4.2.1,<5.0` in the `embed`
  extra (via huggingface-hub), and `msgpack>=1.2.3,<2.0` in `dev`. aiohttp, brotli,
  dnspython and multidict only arrive through the `e2e` test extra (runpod), so the
  lock covers them. filelock 4.2.1 and dnspython 2.9.0 need Python 3.11+, so the
  3.10 lock split keeps the 3.x / 2.8 lines; no fixed release exists there.
  The PyPI `filelock` is unrelated to `omind.filelock`, and nothing imports it.

### Fixed
- **Mesh sync failed silently for weeks on a stale git ref lock
  ([#498](https://github.com/CryptoJones/omind/issues/498)).** A crash left
  `.git/HEAD.lock` and `refs/heads/main.lock` on telesto, and every daemon tick for
  five weeks logged only `sync failed: ... cannot lock ref 'HEAD'` while
  `omind doctor` looked healthy.
  - `omind doctor` reports `[✗]` for a stale git lock under `.git/` (`index.lock`,
    `HEAD.lock`, `packed-refs.lock`, `config.lock`, `refs/**/*.lock`) with its path
    and age. A lock is stale only when it is older than `STALE_LOCK_SECONDS` (10 min)
    AND no live git process is using the repo. Linux attributes git processes to the
    repo through `/proc` (cwd and argv). macOS and Windows can only prove that no
    git process is running at all; any git process there means "can't tell", and the
    lock is treated as in use.
  - The last successful sync, the consecutive-failure count and the last error are
    recorded in the state dir (never the vault), written under a sibling `.lock`.
    On a node with peers, doctor warns (`[!]`) when the last successful sync is
    older than 2 daemon intervals and names the failures. A sync counts as
    successful when it reaches at least one peer, so one offline laptop does not
    flag the node.
  - On a failed tick caused by a lock error, the daemon logs ONE line naming the
    stale lock. It self-heals only provably stale REF locks (`HEAD.lock`,
    `refs/**/*.lock`, `packed-refs.lock`), never `index.lock` or `config.lock`. It
    re-checks each lock under the store write lock and removes it only if it is still
    the same file (renamed aside and identity-checked, so a lock git re-created in the
    meantime is put back with a no-clobber hard link; if even that fails, it is left,
    never deleted, as `.git/omind-stale-lock-*` and the daemon log says so), then runs
    `git fsck --connectivity-only`, records a `mesh-stale-lock` event (stderr and a
    doctor line), and retries the sync once.
  - Every daemon tick also heals stale ref locks that never fail a local sync (a
    lock on `refs/omind/<peer>` or an unused branch), under the same guards.
  - All of this fails open: any exception in a tick (not only a git error) becomes
    one `sync failed` line and is recorded, so the daemon never dies into a service
    restart loop; `diagnose_mesh` never raises, and a malformed state file (an
    infinite failure count, a non-list field) becomes a warn line at worst.
  - Hardening from the Flatline Roundtable review of #501:
    - A symlinked `.git/refs` root is never walked (with `refs -> .`, `index.lock`
      read as a ref lock and was removed), and every ref lock's real path must stay
      inside the real `refs/` directory (git-new-workdir links refs to another repo).
    - On Linux a git process aimed at the repo through `GIT_DIR`, `GIT_WORK_TREE`,
      `GIT_COMMON_DIR` or `GIT_INDEX_FILE` counts as live; an unreadable environment
      makes the answer "unknown", never "none".
    - A lock dated more than 60s in the future is reported (warn) and never healed.
    - Doctor fails `mesh_sync` (non-zero exit) when the last success is over 24h old
      and syncs are still failing. A stale `config.lock` warns rather than fails.
    - `omind mesh sync --peer <typo>` syncs nothing and no longer counts as success.
    - The state keeps only the last self-heal (`last_lock_event`), not a list.
    - The 3.10-only filelock CVE ignores in CI now apply to the 3.10 legs only.

## [10.3.6] - 2026-10-28

### Fixed
- **The guard's fail-open fallback ignored text typed through Antigravity's
  `send_command_input` ([#496](https://github.com/CryptoJones/omind/issues/496)).**
  Follow-up to #475. When translating, normalizing, checking or rendering an event
  raised, `adapters._fail_open_verdict` read the command from its own key list
  (`command`, `cmd`, agy `CommandLine`, flat `command`) and never `Input`, so a
  hard-rule command typed into a running shell on that error path was allowed. The
  fallback now derives the command through `guard.shell_command_text` (from
  `tool_input`, then agy's `toolCall.args`, then the flat event): one extraction
  point shared with the normal path. It still never raises.

### Changed
- **README header ([#436](https://github.com/CryptoJones/omind/issues/436),
  merged in [#495](https://github.com/CryptoJones/omind/pull/495) after the v10.3.5
  tag, so first released here).** The centred Nebraska banner, links to Flatline Roundtable and conveyor in the first
  lines, the install section led by `uv tool install omind` (on PyPI since 10.3.4;
  the git install is kept), and the stale Codeberg badge dropped.

## [10.3.5] - 2026-10-28

### Fixed
- **Text typed into a running command in Antigravity was never judged
  ([#475](https://github.com/CryptoJones/omind/issues/475)).** Antigravity's
  `send_command_input` sends its `Input` to a command `run_command` left running,
  so `gh repo delete …` or `git commit -am x` typed into an open shell skipped the
  hard rules, the repo-work gate and the commit freshness gate. `send_command_input`
  is now in `guard.SHELL_TOOL_NAMES` (and the `omi-guard.sh` fail-closed list), and
  `guard.shell_command_text` reads `Input` after `command` / `CommandLine` / `cmd`,
  with the trailing Enter (`\r` / `\n`) stripped, so the typed text meets the same
  rules as the bare command. A fetch typed this way is allowed but never grants
  commit freshness (`guard.STDIN_TOOL_NAMES`): the text may not reach a shell, and
  the tool's result carries no exit code to retract a failed fetch with. Each write
  is judged on its own; there is no reassembly across writes, so a command split
  over several keystroke writes is a known limit. Codex `write_stdin` is not covered and cannot be: per the
  [Codex hooks docs](https://learn.chatgpt.com/docs/hooks) it never fires PreToolUse.

## [10.3.4] - 2026-10-27

### Added
- **PyPI publishing ([#267](https://github.com/CryptoJones/omind/issues/267)).**
  `publish.yml` is back and now authenticates with a PyPI API token (the
  `PYPI_API_TOKEN` secret of the `pypi` environment) instead of trusted publishing.
  Every published GitHub release builds the sdist and wheel, checks the tag matches the
  packaged version, runs `twine check --strict`, and uploads to PyPI. This reverses the
  won't-do in #488.

## [10.3.3] - 2026-10-26

### Fixed
- **A Grok `read-note` presented under the qualified name never cleared the
  git-rules gate ([#483](https://github.com/CryptoJones/omind/issues/483)).**
  Grok's hooks can present an MCP call under the already-qualified name
  (`omi__read-note`) while `tool_input` is still the `use_tool` wrapper
  (`{"tool_name": …, "tool_input": {…}}`). The dispatcher unwrap only fired on
  `use_tool` / `CallMcpTool`, and the wrapper carries `tool_name`, not `name`,
  so the consult target read as empty: neither the consult nor the
  `gitrules-ack` was recorded, and every later `read_file` / `grep` in the
  session stayed denied even though the read had returned the whole note.
  `harness._translate_grok` now unwraps the wrapper when its inner `tool_name`
  names the same tool as the outer event (never on `name`, so a plain Claude
  event is untouched), and `omi-guard.sh` normalizes the same shape.
- **Grok's `[…trimmed…]` middle elision is now treated as a truncated read
  ([#484](https://github.com/CryptoJones/omind/issues/484)).** Grok shows a
  long tool result to the model with `[…trimmed…]` spliced in even when the
  MCP call returned the whole note. `verify._response_truncated` matched only
  read-note's own `[truncated: showing N of M chars` marker, so an elided
  result — text the agent never saw whole — would have been credited as a
  full read once #483 landed. It now counts as truncated the same way the
  existing marker does.
- **The repo-scoped push rules see unique-prefix push options and glob refspecs
  ([#443](https://github.com/CryptoJones/omind/issues/443)).** git takes any
  unique prefix of a long option, so `git push --al origin` is `--all` and
  `git push --mirr origin` is `--mirror`; the rules read them as a bare push of
  the checked-out branch, and a push from `feature/x` reached a public `main`.
  Push options now resolve by unique prefix over git push's own long options
  (`policy._long_prefixes`); an ambiguous prefix (`--a`) stays a plain flag.
  - A refspec holding `*` (`'refs/heads/*:refs/heads/*'`, `'*:*'`) is judged
    against every local ref its source matches, by full refname as git matches
    it, mapped to the destination. A configured `remote.<name>.push` glob is
    judged the same way for a bare `git push`. Negative (`^`) refspecs are
    skipped. When git cannot list refs, the destination is read literally, as
    before.
- **CI `pip-audit` gate red on dependency advisories, not on code.** Two
  distinct causes: `certifi` resolved to the vulnerable 2026.7.22 on some legs
  (PYSEC-2026-4320), now floored to `>=2026.10.19` alongside the other runtime
  transitive floors; and `filelock` — pulled only by pip-audit's own
  cachecontrol filecache, not an omind dependency — whose fix (4.2.1) requires
  Python >=3.11 and so can never be installed on the 3.10 matrix legs. The six
  filelock CVEs are now `--ignore-vuln`-ed in the workflow (pip-audit 2.10 has
  no package-level skip), with the reason stated in the workflow comment.

## [10.3.2] - 2026-10-14

### Fixed
- **The git-rules gate asks for one full read per session, not one per turn
  ([#478](https://github.com/CryptoJones/omind/issues/478)).** The demanded
  `read-note` of "Operational Rules - Git Repos and Secrets" (~11.5k chars,
  ~2.9k tokens) reset on every user message, so one session re-read the same
  unchanged note 8 times (~23k tokens). A full read is now also recorded for
  the session (`gitrules-ack-<session>.json` in the state dir) with the note's
  version token (`read-note`'s `version`, or the on-disk version for a read
  that carries none). Later turns pass the gate while the vault still holds
  that version. A changed note, a new session, or a SessionStart with
  `source=compact|clear` (the note text has left the context) needs a new
  read; `resume` keeps it. `omind guard reset` with no session reaps the
  record. Only a read of the note itself is remembered, not of a note whose
  name merely contains its title. The block message says one full read per
  session is enough.
- **A section-only or offset/limit read of the git-rules note no longer counts
  as full because it asked for 65536 chars.** The hard-cap waiver was meant
  for truncation of a note larger than any read; it now covers only that.

## [10.3.1] - 2026-10-09

### Fixed
- **Grok's Claude-hook fast path counts a `use_tool` recall as a consult
  ([#472](https://github.com/CryptoJones/omind/issues/472)).** `omi-guard.sh`
  reads `.tool_name` only, and v10.3.0's Grok translation runs in the Python
  adapter. On the bash fast path a recall arrives as `use_tool` with
  `omi__recall-note` nested inside, so it is not a consult, and the gate
  denies the recall that would have cleared it. The script now accepts
  camelCase, unwraps `use_tool` / `CallMcpTool`, and maps Grok's built-in
  names (`run_terminal_command`, `read_file`, …) onto the names it already
  classifies. A snake_case-only `use_tool` or built-in name on
  `--harness claude` is translated the same way, so PostToolUse records the
  consult. Listing tools still do not clear the gate, and vault writes are
  still not consults. A plain Claude event is unchanged. A dispatcher's
  `arguments` sent as a JSON string is parsed, an empty first payload no
  longer hides the real arguments, and a dispatcher with no inner tool name or
  an event with no tool is left alone instead of erroring jq. The Python
  translator applies the same rules.
- **The commit freshness gate runs in every harness, not just Claude
  ([#473](https://github.com/CryptoJones/omind/issues/473)).** Its checks matched the tool name `Bash` only. Antigravity
  (`run_command`), Gemini (`run_shell_command`), Hermes (`terminal`), OpenCode
  (`bash`) and Poolside (`shell`) send their own names, so a commit with no
  fetch went through, and the repo-work and global-config checks were skipped
  too. The adapter now maps each harness's shell tool onto `Bash`
  (`guard.SHELL_TOOL_NAMES`), and `guard.decide` does the same for a caller
  that builds the action itself. The command is read from `command`,
  `CommandLine` or `cmd`, as a string or an argv list (Codex `local_shell`),
  by both the PreToolUse path and the PostToolUse retraction, so a failed
  fetch under any of these names is retracted.
- **The no-jq, no-core last resort in `omi-guard.sh` fails closed for every
  shell tool name and for any `use_tool` / `CallMcpTool` dispatcher.** It
  matched `Bash` and `run_terminal_command` only. A test pins its list to
  `guard.SHELL_TOOL_NAMES`.
- **A dispatcher whose first name field is empty is still unwrapped.** jq's
  `//` kept `""`, so `{"tool_name":"","name":"run_terminal_command",…}` stayed
  `use_tool` and its command never reached the Bash path. jq now takes the
  first non-empty name, as the Python translator does.
- **Antigravity resolves the repo from `run_command`'s own `Cwd`.** It wins
  over a top-level `cwd` and the workspace root, so a `git fetch` or
  `git commit` run in a repo outside the root is judged against that repo. A
  JSON-quoted `Cwd` is decoded, and a relative one is taken from the
  workspace root.

### Tests
- A fetch, then a commit with a multi-line `-m` trailer block, run from a
  different repo's cwd, is fresh in every harness that runs the guard
  (Claude, Codex, Grok, Antigravity, Gemini, Hermes, OpenCode, Poolside;
  MiniMax models run inside these). omind 10.0.2 split that commit at the
  newline inside the quotes, lost its `git -C` path, and judged it against
  the cwd's repo, so a commit right after a clean fetch was blocked. Later
  releases fixed that as a side effect; these tests pin it.

## [10.3.0] - 2026-10-04

### Added
- **Grok Build (`grok`) support
  ([#470](https://github.com/CryptoJones/omind/issues/470)).** `omind setup --agent grok` registers the `omi`
  MCP server in `~/.grok/config.toml`, installs lifecycle hooks in
  `~/.grok/hooks/omind.json` (`PreToolUse`, `UserPromptSubmit`, `PostToolUse`,
  `Stop`, `SessionStart`), installs the packaged skill under
  `~/.grok/skills/omind/`, and writes a managed bootstrap rule at
  `~/.grok/rules/omind.md`. Grok does not inject `SessionStart` stdout, so the
  rules file is what primes a session. `omind doctor --agent grok` checks the
  wiring. `omind quickstart --agent grok` prints the same MCP table, hook
  file, rules block, and skill path.
- **Grok hook payloads.** `omind guard adapter` accepts Grok's camelCase events
  (`toolName`, `toolInput`, `sessionId`, `hookEventName`), including when Grok
  is running the Claude-compatible hook. Built-in tool names map onto the names
  the guard already classifies, and `omi__…` counts as a memory consult. A deny
  is `{"decision":"deny","reason":…}` on stdout so the guard text is what Grok
  shows. The embedding model load no longer prints a Hugging Face progress bar
  onto that channel.

### Fixed
- **Grok setup refuses to replace a hooks or rules file it cannot read.**
  Invalid JSON or an unreadable `~/.grok/hooks/omind.json` raises
  `ProvisionError` instead of being treated as missing. A rules file that
  exists but cannot be decoded is left in place; a missing rules file is
  still created.

## [10.2.28] - 2026-10-02

### Fixed
- **The guard no longer raises on paths the filesystem cannot look up, and
  judges each action under a deadline
  ([#460](https://github.com/CryptoJones/omind/issues/460)).** `decide()` raised
  `OSError` (`ENAMETOOLONG`) on `cd x; ` repeated about 2,000 times and on a long
  `git -C` or Write path, and `ValueError` on a Write path holding a NUL: the walked
  directory or target reached `stat`/`resolve` uncaught (invariant 2). Such a path
  now degrades to an unknown repo.
  - A `cd` chain stops growing past 4,096 characters (`PATH_MAX`; the directory is
    unknowable there) and is joined as text, so `cd x; ` × 100,000 is walked in
    linear time instead of quadratic. The note-rule view resolves and walks each
    directory of a chain once per command, so `cd x; ` × 2,000 through
    `check_action` with note rules takes about 1 s instead of 8.
  - Judging one action runs under a cooperative wall-clock deadline
    (`omind.deadline`, 8 s, inside the 15 s OMI guard hook timeout), checked at the
    walk, stage, hard-rule and note-rule loop points. Past it, wherever it fires,
    the action is denied with the #445 reason (`command too large/complex to judge
    safely — split it or shorten it`, rule `omi-guard-deadline`) and a
    `deadline-exceeded` event. Several gates after the hard rules are hard denies
    too (global config, capability questions, repo work, operator note-rule
    denies), so padding a command past the budget must not skip them. A hook
    timeout used to return no verdict at all, which skipped every gate.
  - Ordinary commands never get there: every `gh`/`git` fact lookup runs under its
    own timeout (at most 3 s, and never into the 3 s left for judging), so a slow
    lookup makes only that fact unknown. The hard rules always get at least 3 s
    of their own. The steps after a verdict (the budget re-arm, the note excerpt,
    the retrieval suggestion) run outside the deadline.

## [10.2.27] - 2026-10-02

### Fixed
- **The hard rules read a quoted wrapper switch value as one word, and a long
  value-taking wrapper switch by unique prefix
  ([#464](https://github.com/CryptoJones/omind/issues/464)).** `env --chd /x
  sudo id` and `stdbuf --out L sudo id` were allowed: the command-position
  regex and `guard._switch_width` treated any `--…` they did not know exactly
  as a flag with no value, so the value was read as the program. `env -iC "/a
  b" sudo id` and `xargs -0I '{} x' sudo id` were denied only through the
  shell walk's opaque-site fallback; the regex itself took a value as `\S+`,
  and the stage parser split the quoted value in two.
  - A wrapper switch, its value and a leading `VAR=value` assignment may hold
    a quoted run with blanks (`"…"`, `'…'`) or an escaped character (`a\ b`).
    Every piece of a word starts with a different character, so a word still
    matches one way only and long runs cannot backtrack. `timeout`'s duration
    may be quoted too.
  - A long value-taking switch matches by any prefix that no other
    value-taking switch of that wrapper shares, as GNU getopt_long reads it,
    in the regex, in `_switch_width` and in `env --chdir` tracking. An
    ambiguous prefix stays a plain flag. `env --chd sudo echo hi` is no longer
    a false positive.
  - The wrapper table lists the long twin of every value-taking switch:
    `timeout --signal`/`--kill-after`, `nice --adjustment`, `ionice
    --class`/`--classdata`/`--pid`/`--pgid`/`--uid`, `time
    --format`/`--output`, `xargs --max-args`/`--max-procs`/`--max-chars`/
    `--delimiter`/`--arg-file`/`--process-slot-var`, and sudo's. GNU xargs'
    `--replace`, `--eof` and `--max-lines` take an OPTIONAL value (attached
    with `=` only), so the word after them is the command and they stay out.
  - The hard rules, the stage parser and the search-cost bound share one
    definition of a shell word (`policy.SHELL_WORD_RE`). So an escaped quote
    (`env -u \" bash -c 'sudo id' x "y"`) opens no quoted run that would hide
    the `bash -c` stage, and an escaped blank (`env -C a\ b sudo id`) joins
    its word in both parsers; the parity test covers both.
  - `_cmd_position_cost` reads those same words, so a quoted value is one
    word and its chain is bounded as tightly as any other (`A="x" true; ` ×
    700 is judged, not denied as too complex). Only a separator inside a
    quoted run (`"$(a;b)"`) and a quote with no partner are bounded by the
    end of their line. A quoted duration after a switch value (`timeout -s K
    "5"`) counts as a link, so the bound still only overestimates.
  - `command -\v sudo` is a lookup, as `command -v sudo` is. A quoted lookup
    switch (`command -"v"`) is still judged: the search reads it blanked and
    cannot tell it from `-"p"`, which runs the program.
  - Out of scope: a backslash-newline continuation inside a wrapper value
    (`env -C a\<newline>b sudo id`, missed on main too). No word piece crosses
    a newline, which the search-cost bound relies on; an `xfail(strict)`
    test pins it.

## [10.2.26] - 2026-10-02

### Fixed
- **The hard rules judge the command a `find` action runs, and an expansion
  that prints a literal program name
  ([#455](https://github.com/CryptoJones/omind/issues/455)).** `find . -exec
  sudo id \;` was allowed: `-exec` is not a separator or a wrapper, so `sudo`
  never reached command position. `$(printf sudo) id`, `${X:-sudo} id` and
  `eval "$(echo sudo id)"` were allowed too.
  - In a `find` stage, the words after every `-exec`, `-execdir`, `-ok` and
    `-okdir`, quoted or not, up to `\;`, `';'`, `{} +` or the next action
    word, are judged as a command of their own. Each action is its own
    subject, so one command's opt-in never covers another's `sudo`. Even an
    action word that is a primary's value (`-name -exec -exec sudo id \;`)
    starts a candidate: over-judging is the safe direction. `find . -name
    sudo`, `find . -exec grep sudo {} +`, `find . -exec echo sudo \;` and
    `mytool -ok sudo x` stay allowed.
  - An expansion that is a whole word and prints a bare program name is
    replaced by that name before the command is judged: `$(echo|printf
    NAME)`, `` `echo NAME` ``, `${X:-NAME}` (`-`, `=`, `+`, each with or
    without `:`), optionally double-quoted. The printer may carry `echo
    -n/-e/-E`, `printf --`, a path, or `command`/`builtin`. So is `eval` of
    a literal `echo`/`printf`, by `$(…)`, `\$(…)` or backticks. The expanded
    command is searched again, one level deep, so `$(printf bash) -c 'sudo
    id'` and `$(printf find) . -exec sudo id \;` are judged, and so are the
    words a stdin script runs (`echo '$(printf sudo) id' | bash`). The name
    counts only in command position, so `echo $(printf sudo)` and `grep
    ${X:-sudo} f` stay allowed. Both expansion regexes match each blank run
    one way only, so they stay linear (pinned at 100,000).
  - Out of scope, and pinned as allowed by tests: an expansion whose output
    the guard would have to evaluate (`X=sudo; $X id`, `$(cat f) id`,
    `$(printf '%s' sudo) id`, `eval "$(cat f)"`).

## [10.2.25] - 2026-10-02

### Fixed
- **The hard rules read wrapper switch clusters getopt-style
  ([#451](https://github.com/CryptoJones/omind/issues/451)).** A bundled cluster
  whose last letter takes a value was one opaque switch to the command-position
  regex, so its value was taken for the program: `env -iC /x sudo id`, `env -iu
  VAR sudo id`, `xargs -0I {} sudo id`, `time -po /x sudo id` and `caffeinate -it
  5 sudo id` were allowed, and `env -iC sudo echo hi` was denied.
  - `policy._wrapper_pattern` now reads a cluster the way `guard._switch_width`
    does, from the same `STAGE_WRAPPERS` table: the first value-taking letter
    takes the rest of the word, or the next word when it ends the cluster.
  - Already denied before this fix, and pinned by tests: `env -iC/x sudo id`,
    `nice -n5 sudo id`, `timeout -k5 10 sudo id`, `stdbuf -oL sudo id`, `ionice
    -c3 sudo id` and `sudo -Eu root id`.

## [10.2.24] - 2026-10-02

### Fixed
- **Guard: repo-scoped note rules judge the repo a Bash write targets
  ([#458](https://github.com/CryptoJones/omind/issues/458)).** A note rule with
  `repo_visibility`, `branch`, `except_repos` or `repo_has_commits` judged a
  Bash command only in the repo it ran in, so `cat > X/file <<EOF` or
  `sed -i … X/file` run from `/tmp`, or `echo > X/f && cd Y` run from Y, was
  never judged against X. Each simple command the rule matches is now also
  judged against every repo its writes land in, resolved per target as the
  Write tool's path is (#448), with that command's own refspec. A write
  outside X is not judged against X, and a failure resolving write targets
  drops only the written repos (fail open).
  - A `>` in a `(( … ))` / `[[ … ]]` comparison is not a write: the targets
    come from the same comparison-blanked walk the repo-work classifier reads.
  - A git command's redirect is not where it acts: `git push origin main >
    X/push.log` is judged where the push runs, not in X.
  - The written repos are looked up only when a repo-scoped rule matches the
    command, and each target resolves once per command, so a long command no
    rule matches pays nothing for them.

## [10.2.23] - 2026-10-02

### Fixed
- **Positional shell bodies and code fed to a shell on stdin are repo work
  ([#449](https://github.com/CryptoJones/omind/issues/449)).** The consult and
  freshness classifiers saw only the command and its unwrapped `-c`/`eval`
  bodies, so `bash -c '"$@"' _ git commit -m x`, `echo 'sed -i s/a/b/ f' |
  bash` and `cat <<'EOF' | bash` with a `git commit` body were not repo work,
  though the hard rules (#440, #446) already judged them.
  - The classifiers now read the hard rules' subjects (`_hard_rule_subjects`,
    cached per command, so `decide` searches once for the hard rules and both
    classifiers): the words a positional body runs, the producer piped into a
    shell reading stdin with its heredoc, and the here-strings and `env -S`
    values fed to a shell are classified as code.
  - An unquoted producer is classified too: `echo git commit -m x | bash`,
    `echo sed -i s/a/b/ f | bash` and `printf '%s ' git commit -m x | sh`.
    Besides the one-word-per-line form the hard rules search, the classifiers
    get each word joined with up to 15 words after it, so a multi-word verb
    stays on one line.
  - A stdin script that expands its positional words runs them: `bash -s git
    commit -m x <<< '"$@"'`, with a heredoc, or with `echo '"$@"' | bash -s
    …`. This is in the shared search, so the hard rules deny `bash -s sudo id
    <<< '"$@"'` too.
  - A partly positional body is classified with `"$@"`, `$@`, `"$*"` and `$*`
    filled in: `bash -c 'git "$@"' _ commit -m x` is a commit.
  - A commit reached any of these ways is a commit action, so it hits the
    freshness gate.
  - `echo hi | bash`, `curl … | sh`, `bash -c '"$@"' _ ls` and `echo hi |
    bash -s git commit` stay out. When the subject search fails partway, what
    it already found is kept; when the walk fails, the command alone is
    judged.

## [10.2.22] - 2026-10-02

### Fixed
- **Guard: long commands are judged in linear time
  ([#445](https://github.com/CryptoJones/omind/issues/445)).** `x=1;` repeated
  10,000 times took over ten seconds in the hard rules, and `bash -c 'echo hi; '`
  repeated 100,000 times took 2.9 s in the walk. A PreToolUse hook that times
  out does not block. Both shapes now take under 0.35 s at 100,000 repeats,
  through the walk, the hard rules, the note rules and the repo-work
  classifier.
  - Hard rules: the command-position anchor's `VAR=value` skip rescanned a
    blank-free run from every separator inside it. A command where the rule's
    pattern occurs nowhere is now answered at once. Where it occurs and the
    anchored search could exceed a work budget (`policy.CMD_SEARCH_BUDGET`),
    the hard rule **fails closed** rather than time the hook out: it denies
    with its own reason (`command too large/complex to judge safely — split
    it or shorten it`) and logs a `budget-exceeded` compliance event. Only the
    hard-rule block path does this; Layer E and soft rules treat such a
    command as not judged, so no false `escaped`/`observed` event is logged.
  - Heredoc owners are found in one pass per segment: `a=1 ` repeated 12,000
    times, then `<<E ` repeated as often, took 28 s in `shell_code_text`.
  - Shell words are split by a regex tokenizer that gives `shlex`'s tokens and
    errors, without its per-character Python loop. `shell_code_text`, the stage
    splitter and the stage-end scan take runs of plain text in one step, and
    each is memoised for the walk, the hard rules and the classifiers.
  - Quadratic copies and rescans are gone from `cd`/`pushd` sites, redirection
    targets, heredoc owners and here-string lines (a 20,000-repeat
    `source /dev/stdin <<< x;` took over 17 s).
  - The note rules match a `*literal*` glob as a substring, and skip unquoting
    when a command has no quoted single word.

## [10.2.21] - 2026-10-02

### Fixed
- **Bash writes into a repo other than the resolved one now hit the consult
  gate ([#448](https://github.com/CryptoJones/omind/issues/448)).** The
  repo-work write check (#434, #450) judged every write target against the one
  repo resolved for the command, so `echo x > README.md && cd /other/repo`
  (the write lands in the cwd repo, the `cd` moves the resolved repo away) and
  `cat > ~/src/repo/x.py <<EOF` from `/tmp` (no repo resolved at all) were
  not repo work, though the Write tool on the same path is gated.
  - Each write target now resolves its own enclosing worktree, the way the
    Write tool's path does. Any target inside a repo counts; a target in no
    repo (`/tmp/y`, `/dev/null`, `$OUT`) still does not.
  - The file operands of an in-place editor count too: `sed -i` /
    `--in-place` (after the script, or after the `-e`/`-f` values) and
    `perl -i` / `-pi` (after the `-e` code), so `sed -i 's/a/b/'
    <repo>/README.md` run from `/tmp` is gated like the Edit tool on that path.
  - The written repo only opens the consult gate. Commit freshness is judged
    only when the command's own repo (its cwd, `cd` or `-C`) resolves, so it
    stays keyed to the repo the commit lands in, and a write never makes a
    freshness demand on another repo.
  - Each target walks up to its repo without a bound, as the Write tool's
    path does, sharing one memo per command. Any failure means "no repo
    written" (fails open).
  - Out of scope: an interpreter script that writes a file (`python - <<EOF
    open(...)`) cannot be resolved to a path statically, so it still takes
    only the command's own repo. `$VAR` and `$(…)` targets are not literal
    paths and are not judged.

## [10.2.20] - 2026-10-02

### Fixed
- **Repo-work classifier: more write tools
  ([#450](https://github.com/CryptoJones/omind/issues/450)).** `install`,
  `dd of=`, `truncate`, `touch`, `ln` and `rsync` now count as repo work when
  their target is inside the resolved repo, through the same
  `_file_op_targets` path as `tee`/`cp`/`mv`/`rm` (#434).
  - `install` writes its last operand or its `-t`/`--target-directory`;
    `install -d` writes every operand. `ln` writes its last operand or `-t`
    directory, and a single-operand `ln TARGET` writes into the cwd.
  - `dd` writes only its `of=` operand; `truncate` and `touch` write every
    file operand.
  - `rsync` writes its last operand only when it is local: `host:path`,
    `host::module` and `rsync://` destinations are remote and never count.
  - Value-taking switches are read per tool, clustered or not (`-m 644`,
    `-dm755`, `touch -d DATE`, `truncate -r REF`, `rsync -e ssh --exclude X`),
    so a switch's value is never mistaken for a target. A target outside the
    repo or a device path (`of=/dev/null`) does not count.
  - `rsync --remove-source-files` counts its local sources as removed;
    `--log-file` is always a local write, and `--backup-dir`, `--temp-dir`/`-T`
    and `--partial-dir` are writes when the destination is local.
  - Long options match by unique prefix, as GNU getopt does (`cp --target`,
    `install --dir`), through one helper shared by every tool. A value switch
    at the very end of a command has no value and is never a target.

## [10.2.19] - 2026-10-02

### Fixed
- **Hard rules: shells that read code from a stdin operand or a process
  substitution ([#444](https://github.com/CryptoJones/omind/issues/444)).**
  - A process substitution that a local shell or `source`/`.` runs as its
    script now has its producer judged: `bash <(echo sudo id)`, `sh <(printf
    'sudo id')`, `bash --posix <(…)`, `source <(…)`, `source -- <(…)`, `.
    <(…)`. So does one it reads as stdin: `bash < <(…)`, `bash 0< <(…)`,
    `source /dev/stdin < <(…)`. A substitution that is only a positional word
    stays data (`bash x.sh <(…)`, `bash -s <(…)`, `bash -c '…' _ <(…)`), and
    so does any command that is not a shell (`diff <(sort a) <(sort b)`). A
    shell that takes one as a positional word still judges the pipeline that
    feeds it (`echo sudo id | bash -s <(:)`).
  - A shell inside an output process substitution judges the command writing
    into it: `echo sudo id > >(bash)`, `echo sudo id | tee >(bash)`.
  - Only a short switch cluster holding `s` reads stdin; a long option such
    as `--posix` or `--restricted` does not.
  - `. /dev/stdin <<< 'sudo id'` and `source /dev/stdin <<< '…'` judge the
    here-string they run.
  - `setsid` is in `policy.STAGE_WRAPPERS`, and `stdbuf`'s `--input`,
    `--output` and `--error` take a separate value, so `setsid sudo id` and
    `stdbuf --output L sudo id` are denied.
  - A bare `-` stdin operand (`echo sudo id | bash -`, `bash - <<< 'sudo id'`)
    was already judged since 10.2.16 (#446). It now has regression tests.
  - **Deferred to [#455](https://github.com/CryptoJones/omind/issues/455):**
    `find -exec sudo`, an expanded program name (`$(printf sudo) id`,
    `${X:-sudo} id`) and `eval "$(echo sudo id)"`.

## [10.2.18] - 2026-10-02

### Security
- **Transitive PyJWT and urllib3 bumped in `uv.lock`
  ([#452](https://github.com/CryptoJones/omind/issues/452)).** PyJWT 2.13.0 →
  2.15.1 (pulled in by `mcp[crypto]`; 13 Dependabot alerts, one critical) and
  urllib3 2.7.0 → 2.8.0 (pulled in by `requests`, `botocore` and `sentry-sdk`
  in the dev and e2e extras; 3 alerts). Lock-only change; no other package
  moved. One moderate PyJWT alert has no patched release yet and stays open.

## [10.2.17] - 2026-10-02

### Fixed
- **The repo-work classifier saw more of what a Bash command does
  ([#434](https://github.com/CryptoJones/omind/issues/434)).** Gaps found by the
  2026-10-02 audit let a repo-mutating command skip the git-rules consult gate,
  and in one case the freshness gate too.
  - **`bash -c` / `sh -c` / `zsh -c` and `eval` bodies are classified.** Their
    text is a string literal to the caller, so `bash -c 'sed -i …'` and
    `bash -c "git commit -m x"` were never repo work, and the commit form also
    skipped the freshness demand. Every body the shell walk (#413/#440) unwraps,
    at any depth, now goes through the same stage classifier, and
    `_is_commit_action` searches the bodies too.
  - **Writes into the repo through redirects and file tools count.** An output
    redirection (`>`, `>>`, `>|`, `N>`, `&>`, `>&file`), `tee`, the destination of `cp`
    (`-t`/`--target-directory` included), any operand of `mv`, or an `rm`
    operand that resolves inside the target repo is repo work. Each simple
    command is judged from the directory its `cd`s leave it in. `>/dev/null`,
    `2>&1`, `>&2`, Windows `NUL`, a `$VAR` target and anything outside the repo
    (`> /tmp/log`, `tee` to an outside log, `cp` out of the repo) still are not.
    Nor is a `>` that compares (`[[ a > b ]]`, `(( n > 3 ))`, `$(( … ))`,
    `[ a \> b ]`), or a `find -exec` placeholder (`{}`, `+`, `;`, `\;`).
  - **Every python spelling follows one rule.** `_REPO_TEST_RE` matched
    `python\b` only, so bare `python` counted whatever it ran while `python3`,
    `python3.N` and `.venv/bin/python3` never did (`python3 tests/test_x.py`
    missed). Now `python`, `python3`, `python3.N`, a path-prefixed interpreter
    and `poetry run`/`uv run` python are judged alike: `-m pytest|unittest|tox|nox`
    (interpreter flags first, or `-mpytest`) or a script-file operand is repo
    work; `-c …`, any other `-m` module (`json.tool`, `http.server`, `pip`),
    `-`, stdin and a heredoc are not, and stay the script-write and commit
    detectors' business. This narrows bare `python -c …` to match `python3`.
  - **Wrappers no longer hide git, `gh` or a test run.** `chronic git commit`,
    `stdbuf -oL git push` and `nice -n 5 python3 -m pytest` were not repo
    work, and the wrapped commits skipped the freshness gate. The git-verb,
    `gh`, test-runner and commit patterns now also match each simple command
    from its program on, after wrappers are peeled. `stdbuf`, `caffeinate`,
    `ionice` and `chronic` joined `policy.STAGE_WRAPPERS`, which the hard
    rules' command-position anchor shares.

## [10.2.16] - 2026-10-02

### Fixed
- **Note rules: five gaps in the #413 shell-site walker
  ([#432](https://github.com/CryptoJones/omind/issues/432)).** Each one let a push
  to a public `main` through, or judged it at the wrong repo.
  - **Regression:** a heredoc piped into a local shell (`cat <<'EOF' | bash`,
    `| sh`, `| bash -s`) and `echo 'git push …' | bash` were allowed. Before #413
    they were denied. The shell's site text was just `bash`, and the code it ran
    sat in the producer's blanked heredoc. A shell with no `-c` body now takes the
    whole pipeline that feeds it as its (opaque) text. A heredoc that pipeline
    feeds it is walked as a child shell, so a `cd <public>` inside it counts.
  - An interpreter heredoc that spawns a push (`python3 - <<'EOF'` running
    `subprocess.run('git push origin main', shell=True)`) is now opaque, like its
    `-c` twin. The heredoc it owns is part of its text.
  - `cd ~nosuchuser` no longer raises out of the walk. `Path.expanduser`'s error
    used to discard every site, so the push was judged at the cwd. The directory
    is now unknowable instead.
  - `env -C <dir>`, `env -C<dir>`, `env --chdir=<dir>` and `env --chdir <dir>`
    move the directory of the command they run. `--chdir` and `--unset` take a
    separate value in `policy.STAGE_WRAPPERS`.
  - Each stage's text now stops at the next stage's start. Before, every stage
    of a `find … -exec … {} +` chain was scanned and tokenized to the end of the
    command: 2000 clauses took about 17 s.
  - **Review fixes (PR #446).** A `-c` body that reads its stdin as code (`…
    | bash -c 'eval "$(cat)"'`, `. /dev/stdin`, a nested `sh`, `-s`) now has
    the pipeline and heredoc that feed it judged and walked, for note rules and
    hard rules alike. `source`/`.` of `/dev/stdin`, `/dev/fd/0` or `-` is read
    like a shell with no `-c` body, and so is `bash /dev/stdin`. An interpreter
    that reads its program from a pipe (`cat <<EOF | python3 -`) takes that
    pipeline and heredoc as its text. Wrapper switches read like getopt, so
    `env -iC <dir>`, `env -iC<dir>` and `env -u X -C <dir>` move the directory,
    and `env` counts only as a wrapper in its own position (`sudo -u env -C …`
    is sudo's `-C`). A heredoc piped into a shell and walked is no longer also
    opaque text, so a `cd <private>` inside it counts.
  - Stage ends come from one backward pass, and a stage the splitter cut at a
    redirect's `&`/`|` (the `1` of `2>&1`) no longer bounds the stage before
    it. The hard rules' shell scan is bounded the same way. 2000 clauses of
    `find -exec sed … {} +`, with or without `2>&1`, `-exec sh x {} +`, or
    4000 `2>&1` redirects now walk in under 0.1 s and take under 0.15 s
    through the hard rules (the `2>&1` shape took 19.5 s, the `sh` shape
    11.4 s).

## [10.2.15] - 2026-10-02

### Fixed
- **Provision and doctor robustness
  ([#435](https://github.com/CryptoJones/omind/issues/435)).** Four older gaps found
  by the 2026-10-02 audit.
  - **A non-UTF-8 config file no longer raises.** Setup and doctor caught only
    `JSONDecodeError` (or `YAMLError` / TOML `ParseError`), so a Latin-1 or UTF-16
    settings file escaped as a raw `UnicodeDecodeError`. This covered Claude
    `settings.json`, Codex `hooks.json` and `config.toml`, Gemini `settings.json`,
    `openclaw.json`, agy hooks, the Poolside, Hermes and goose YAML, the DSH patch
    and the Hermes allowlist. Setup now refuses such a file with a `ProvisionError`
    and leaves it untouched. Doctor never raises, and reports a `fail` that names
    the unreadable file rather than "not installed, run `omind setup`" (which
    setup would then refuse). The DeepSeek doctor also caught no error at all
    from its patch file and now reports it.
  - **UNC paths in the Git Bash hook form.** Bash collapses `\\` to `\` inside
    double quotes, so `"\\srv\share\..."` reached omind as `\srv\share\...`, in
    both the interpreter token and `--vault`. The new `provision.bash_quote` keeps
    plain double quotes when bash leaves the value alone, so existing hooks keep
    their bytes. Single quotes are not enough for a UNC path: Claude Code spawns
    Git Bash from a native process as `bash.exe -c "<command>"`, and the MSYS2
    runtime halves every `\\` inside that quoted argument before bash parses it.
    So a UNC path is written as `//srv/share/...`, which Windows reads as the
    same share and MSYS2's argument conversion leaves alone. Any other value
    bash would rewrite goes in single quotes: a `$`, a backtick, a `"`, or a
    trailing backslash. A value that also holds a `'` stays double-quoted with
    `\`, `"`, `$` and backtick escaped, and a drive path in that form is
    forward-slashed too, so it carries no `\\` for MSYS2 to halve. Doctor's hook
    parser removes those escapes and maps `//srv/...` back to `\\srv\...`, so a
    UNC interpreter such as `\\srv\O'Brien\py\python.exe` is probed and compared
    as bash runs it, not flagged as a dead or stale pin that setup can never
    clear. PowerShell and cmd forms were not affected.
  - **A folder name with a space in the cmd form.** Setup cannot count on an 8.3
    short name for the OMI folder (`GetShortPathNameW` resolves a bare name
    against the working directory, not the vault), so `--folder "My Memory"`
    can still carry the `"` that Go's `cmd /c` breaks. Doctor's agy/Poolside
    warning only named "omind (and the vault)". It now names the folder, says to
    pick one without spaces, and leads with the folder when it is the only
    quoted part.
  - **`_scripts_dirs` caught only `KeyError`** from `sysconfig.get_path`. A
    `ValueError` could reach `canonical_omind_exe()` on Windows. Both are now
    skipped.

## [10.2.14] - 2026-10-02

### Security
- **Hard seed rules now see code run inside a local shell wrapper, and `env`,
  `nice` and `timeout` in front of `sudo`
  ([#430](https://github.com/CryptoJones/omind/issues/430)).** None of these were
  denied: `bash -c 'sudo rm -rf /x'`, `sh -c "…"`, `eval '…'`, `echo '…' | bash`,
  `bash -c 'gh repo delete o/r --yes'`, `env sudo …`, `nice sudo …`,
  `timeout 5 sudo …` and `/usr/bin/env sudo …`.
  - A `match="command"` rule is tested against `shell_code_text`, which blanks a
    quoted body. `_hard_policy_verdict` now also tests each hard rule against every
    `-c`/`eval` body the cached shell walk (`guard._shell_walk`, #413) unwraps.
    A shell running a script file (`bash x.sh 'sudo'`) still treats its arguments
    as data.
  - A shell that reads code from stdin judges the stages of its own pipeline that
    feed it, each shell word in command position: `echo sudo rm -rf /x | bash`,
    `printf '%s %s' sudo id | sh`, `{ …; } | bash`, and a heredoc those stages
    own. A quoted word stays one word, so `echo 'never use sudo here' | bash`
    still runs `never`. Only those stages are judged that way, so
    `curl … | sh && git commit -m 'sudo: drop'` is allowed. A here-string
    (`bash <<< '…'`) is judged as code. A redirect target (`| bash > log`,
    `2> err`) or a `-o`/`-O` value (`| bash -o pipefail`) is not a script file.
  - A `-c` body that runs its positional words (`bash -c '"$@"' _ sudo …`,
    `sh -c '"$0" "$@"' sudo id`) has those words judged as a command.
  - An opaque site's quoted text (`su -c '…'`, `watch '…'`, `fish -c '…'`, a
    python `-c` that calls `subprocess`) is judged as code, but only where the
    command word ends at a blank or the end of the text. `tmux new -s
    'sudo-test'` and `subprocess.run(['grep','sudo','.'])` stay data.
  - An opt-in counts only where it takes effect: on the command, or inside the
    body the rule matched. One body's opt-in never covers a match elsewhere.
    `env OMI_SUDO_OK=1 bash -c 'sudo id'` is still opted in.
  - The command-position wrapper list (`policy._CMD_WRAPPERS`) is now derived from
    the stage parser's wrapper table, which moved to `policy.STAGE_WRAPPERS`
    (`guard._STAGE_WRAPPERS` aliases it). That table includes each wrapper's
    value-taking switches, `timeout`'s duration, and an optional binary path.
    Switches and `--` may follow the duration (`timeout 5s -k 2s`, `timeout 5
    --`), a switch value may be negative (`nice -n -5`), and `env -S` (or
    `--split-string`) has its value judged as a command. The stage parser reads
    the same shapes. `command -v`/`-V` is a lookup, so `command -v sudo` is
    allowed. Each word can match only one way, so long runs of wrappers cannot
    make the regex backtrack exponentially.
  - `omind guard explain` now judges the same texts as `check`, so the two agree
    on wrapped forms.
  - The seed rules still apply when the state dir cannot resolve (#421). If the
    walk raises, the command alone is judged, as before.
  - On Windows, `bash <<<'sudo id'` and `env --split-string='sudo id'` ran. The
    tokenizer used non-POSIX shlex there, which ignores a quote that opens
    mid-word: it split each form at the blank and kept the quotes, so the code
    in them was never judged. Windows tokenizing (and any part with a drive
    path) now follows POSIX quote rules with backslashes kept, as Git Bash
    reads them. Every bypass and benign test case also runs with the Windows
    tokenizer forced (`guard._windows_shell`).
  - The audit's hard-rule probe table, the roundtable's bypass list and its
    false-positive list are parametrized tests in `tests/test_guard.py`, and the
    bypass list runs through every adapter in `tests/test_adapters.py`.

## [10.2.13] - 2026-10-02

### Fixed
- **Pushes that send every branch are judged by every branch
  ([#433](https://github.com/CryptoJones/omind/issues/433)).** The repo-scoped
  rules judged a push by its refspecs, or by `@{push}` when it had none (#423).
  Three pushes from a feature branch also send `main`, and all three were allowed
  on a public repo:
  - `git push --all`, `--branches` and `--mirror`. The options were dropped with
    every other `-` token, so the push read as a bare push of the feature branch.
    They are now judged against every local branch.
  - A bare `git push` under `push.default=matching`, or with a configured `:`
    push refspec. It is now judged against every local branch the remote also
    has, read from the remote-tracking refs so the guard never waits on the
    network.
  - The explicit matching refspec, `git push origin :`, judged the same way.

  The review closed five more gaps in the same class:
  - Branch names come from the full ref, so a tag named `main` no longer hides
    the branch as `heads/main`.
  - `--mirror` also deletes remote branches that are missing locally, so it is
    judged against the local branches plus the remote's tracked ones. With no
    local `main`, it deletes the remote `main`.
  - A bare push from a detached HEAD goes to the default remote
    (`remote.pushDefault`, `origin`, or the single remote), so a matching push
    there is judged too. `remote.<name>.mirror=true` makes a bare push a mirror.
  - The push's own `git -c` settings (`push.default`, `remote.<name>.push` /
    `.mirror`, and the branch remote keys) override the stored config. Only
    those keys reach the guard's git calls.
  - When the remote's branches are unknown (never fetched, or a URL), a matching
    push is judged against every local branch, not none.

  A repo with no local `main`/`master` can still push `--all`. Every lookup fails
  open, as before. Tests run against real repos with a bare remote.
  Unique-prefix options (`--al`) and glob refspecs are tracked in
  [#443](https://github.com/CryptoJones/omind/issues/443).

## [10.2.12] - 2026-10-02

### Fixed
- **Guard: git global-option values no longer backtrack exponentially
  ([#431](https://github.com/CryptoJones/omind/issues/431)).** guard.py's
  `_GIT_OPT_VALUE` (`\S+(?:"…")?\S*`) could split each `-c k=v` several ways, so a
  run of options with no matching verb after cost about 3^N: `git` with 16 `-c a=b`
  took 6.5 s, and 18 took over 20 s. A PreToolUse hook that times out does not
  block, so those commands skipped the freshness, git-rules consult, capability and
  omi-gate layers. guard.py and rules.py now share one shell-word pattern,
  `(?:\\.|[^\s"'\\]|"[^"]*"|'[^']*')+`, which matches each character exactly one
  way. The `\\.` branch takes a backslash-escaped quote (`O\'Brien`, `a=\"b`) as
  one character: `policy.shell_code_text` leaves it as-is outside quotes, and
  rules.py's #413 pattern read it as an unclosed quoted run, so
  `git -c user.name=O\'Brien commit` was not a commit or repo work and a `push`
  in that form escaped the side-effect check and the push rule.
  The fix covers `_GIT_FRESH_SUB_RE`, `_GIT_READONLY_SUB_RE`, `_GIT_COMMIT_RE`,
  `_SHELL_SIDE_EFFECT_RE`, `_RISKY_SIDE_EFFECT_RE`, the inline regex in
  `_is_repo_sensitive_action`, and rules.py's push matching. Each now rejects 40
  options in well under a second. Option values with balanced quotes and with
  escaped quotes match. A scan of guard.py, policy.py and rules.py found no other
  ambiguous pattern used on command text.

## [10.2.11] - 2026-10-02

### Fixed
- **Windows hook shells, run for real on Windows
  ([#425](https://github.com/CryptoJones/omind/issues/425)).** #418 rendered each
  harness's hooks for its Windows shell, but three cases had never been run. A new
  Windows-only suite (`tests/test_windows_hook_shells.py`) now spawns every rendered
  hook command the way its harness does, against a real venv `python.exe` under a
  directory with a space in its name, and checks the argv that reaches `-m omind`.
  It runs on the windows-latest CI jobs.
  - **agy and Poolside (`cmd /c`): a spaced path broke every hook.** Both are Go
    programs that run `exec.Command("cmd", "/c", command)`. Go escapes that argument
    by MSVC rules, turning each inner `"` into `\"`, which cmd.exe does not
    understand. On the runner the old form failed with `'\"C:\...\J D\venv\Scripts\python.exe\"'
    is not recognized`. A path that needs quoting is now rendered by its 8.3 short
    name (`C:\Users\JANEDO~1\...`), with no quotes at all. Verified through a real
    Go-built spawner, Go-style escaping, and a verbatim `cmd /d /s /c "..."`. Double
    quotes stay only as the fallback when a volume has no short names (8.3
    generation disabled, or the path does not exist yet). That case still breaks
    under Go's `cmd /c` and is documented in `provision.cmd_quote`. `omind doctor
    --agent agy|poolside` now warns when an installed hook carries a `"`, and
    names the workaround: install to a path without spaces, or enable 8.3 names
    on that volume. A strict-xfail Windows test runs the fallback through the
    Go-style spawners so the limitation stays visible. `~` no longer counts as
    a cmd special character: cmd.exe gives it no meaning outside `%var:~n%`, and
    every 8.3 short name carries one, so counting it rejected each short name.
  - **Claude Code without Git Bash: every hook was a PowerShell ParserError.**
    Claude Code runs shell-form hooks in PowerShell on Windows when Git Bash is not
    installed (hooks docs: `shell` "Defaults to "bash", or to "powershell" on Windows
    when Git Bash isn't installed"). Setup now looks for Git Bash where Claude Code
    does (`CLAUDE_CODE_GIT_BASH_PATH`, then next to `git` on PATH, then the standard
    install roots). If it finds none, every omind hook gets the PowerShell form
    (`& '<python.exe>' -m omind ...` with PowerShell literals) and an explicit
    `"shell": "powershell"`. Boxes with Git Bash are unchanged. Verified under
    `powershell.exe` and `pwsh`, and the bash form under real Git Bash. A path with
    an apostrophe (`C:\Users\O'Brien\...`) is a literal with the `'` doubled, and
    doctor now reads it back as the same vault and pin.
  - **PowerShell hooks hand their exit code back.** `powershell -Command` reports
    any native exit code other than 0 as 1, and Claude Code blocks only on 2, so
    under PowerShell every guard and gate deny would have let the tool call
    through. Every PowerShell-rendered hook (Claude Code without Git Bash, Codex,
    Gemini) now ends with `; exit $(if ($null -ne $LASTEXITCODE) { $LASTEXITCODE }
    else { 1 })`. A bare `exit $LASTEXITCODE` would turn a failed launch into a
    silent 0. Codex 0.154.0 passes the command unwrapped (`build_command` in
    `codex-rs/hooks/src/engine/command_runner.rs`); its deny already rode in stdout
    JSON, but exit 2 also blocks there. gemini-cli 0.46.0 appends its own
    `if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }`, and its deny rides in stdout
    JSON. A test runs a stub that exits 2 through each harness's exact spawn
    (Claude Code's `-NoProfile -NonInteractive -ExecutionPolicy Bypass -Command`,
    Codex's `-NoProfile -Command`, Gemini's wrapped form) and asserts 2 arrives. It
    needs only a PowerShell, so it also runs on macOS and Linux with `pwsh`.
  - **OpenClaw: omind's guard entry stopped the Gateway from starting.** OpenClaw
    has no shell-command hooks. `hooks` is a strict object, and tool gating is the
    in-process plugin hook `before_tool_call`. Against OpenClaw 2026.9.7,
    `openclaw config validate` rejects the `hooks.agent` entry omind wrote
    (`hooks: Unrecognized key: "agent"`), and OpenClaw's strict validation refuses
    to start the Gateway on an unknown key. So the "detect-only guard" never ran
    anywhere, on any OS, and it broke the gateway it was added to. `omind setup
    --agent openclaw` no longer writes it and removes omind's existing entry, leaving
    user content alone. `omind doctor --agent openclaw` fails while the entry is
    present. MCP memory, the skill and bootstrap priming are unchanged. Only an
    entry whose `command` runs the adapter is removed; a user hook that mentions it
    in a `description` is kept. Every read-modify-write of `openclaw.json` (MCP,
    priming, this removal) now holds the sibling `openclaw.json.lock`. The
    `openclaw` guard harness and its output format are marked retired: nothing
    invokes them, and they remain only for `omind guard selftest`.

## [10.2.10] - 2026-10-02

### Fixed
- **Pushing `HEAD` from a public repo's main was not judged as a push to main
  ([#423](https://github.com/CryptoJones/omind/issues/423)).** The refspec `HEAD` (or `@`)
  was compared to the branch condition literally, so `git push origin HEAD`,
  `git push -u origin HEAD` and `git push origin @` from a checked-out public main passed
  the no-direct-push-public-main rule.
  - A `HEAD` / `@` refspec now resolves to the checked-out branch of the repo the push
    targets (its own `cd` / `-C`, not the cwd), so the same pushes from a feature branch
    stay allowed. Lowercase `head` counts too: on a case-insensitive filesystem git
    resolves it to the checked-out branch.
  - `src:dst` is still judged by its destination (`HEAD:main`, `@:refs/heads/main`), and a
    literal destination stays literal: `git push origin feature:HEAD` pushes a remote ref
    named `HEAD`, not the local branch.
  - A push with no refspec (`git push`, `git push origin`) is judged by where it lands,
    `@{push}`: `feature/x` tracking `origin/main` under `push.default=upstream` is a push
    to main. A configured `remote.<name>.push` refspec sourced from `HEAD` (which
    `@{push}` does not resolve) is read too. If git cannot answer (detached HEAD, no
    upstream, not a repo, git missing), the checked-out branch is judged, as before.

## [10.2.9] - 2026-10-02

### Fixed
- **In-place edits the #391 classifier still missed
  ([#419](https://github.com/CryptoJones/omind/issues/419)).** All were already missed
  before 10.2.4; they now count as repo work:
  - `gsed -i` (Homebrew GNU sed, the usual way around BSD `-i ''` on darwin).
  - A second `find -exec` after `\;`: the escaped `\;` split the command, leaving the
    next `-exec` at command position. An escaped character is now part of the word; the
    `-exec` command runs to its `\;` or `{} +`, and find's own expression after it
    (`-iname`) is not read as the editor's switches.
  - `case $1 in fix) sed -i …`: `)` now ends a stage.
  - `poetry run`, `pipx run`, `uv run`, `pipenv run`, `pdm run`, `hatch run [ENV:]` and
    `conda run -n env` exec the next word, so the program behind them is the one
    classified. The tool's global options may come before `run` (`poetry -q run`,
    `poetry -C sub run`, `uv --directory . run`), and each value-taking option is skipped
    with its value; the `uv` table is every value-taking option `uv run --help` lists
    (`--extra`, `--group`, `--env-file`, `--index`, `-w`/`--with`, `--python`,
    `--package`, `--project` …).
  - Script calls `fs.rmSync(` / `.rmdirSync(` / `.renameSync(`, `os.rename(`,
    `os.renames(`, `os.rmdir(` and `shutil.move(`. `rm`/`rmdir`/`rename` without `Sync`
    count only on a file-system receiver: `fs.`, `fs.promises.`, `fsPromises.`,
    `require('fs').`, `Path(…).`, a pathlib object in a script that uses pathlib, and
    Ruby's `File.`/`FileUtils.`/`Dir.`. A pandas `df.rename(columns=…)` or a
    `db.rename('t')` is not a file write.
  - A quoted `';'` ends a `find -exec` like `\;`, so `find . -exec sed -n p {} ';' -iname x`
    does not read find's `-iname` as sed's `-i`.
  - Read-only forms of the same tools (`gsed -n`, `poetry show`, `pipx list`,
    `os.path.exists`, `shutil.which`) stay unflagged.

## [10.2.8] - 2026-10-02

### Fixed
- **The guard's `check` action did not fail open on a classifier exception
  ([#420](https://github.com/CryptoJones/omind/issues/420)).** `check_action` had no
  try/except, so a bug in any classifier (`_repo_root_for_action`, the note rules, the
  budget re-arm, the gate message) escaped as a traceback. Claude Code's `omi-guard.sh`
  turned that exit 1 into a BLOCK for every tool; Windows Claude, Codex, Gemini,
  Poolside and Antigravity, which call `omind guard adapter` directly, got a traceback.
  - `check_action` now catches unexpected exceptions, prints the error to stderr, logs a
    `guard-internal-error` decision to the compliance log, and allows the action.
  - A deny decided before the exception still stands, and the static hard-policy rules
    are re-checked on their own, so a crash in repo detection cannot wave through
    `sudo` or a repo delete.
  - **The hard rules hold even when the state dir cannot be resolved.** With no
    resolvable home (e.g. `docker run --user 12345` with `HOME`/`XDG_STATE_HOME`
    unset), `paths.state_dir()` raises `RuntimeError`. `policy.load_learned()` let that
    escape, which took `load_policy()` and the SEED rules (which live in code) down with
    it, so every hard rule failed open. `load_learned()` now returns `[]` on any
    exception, and the hard-policy check falls back to `SEED_RULES` if loading the
    policy raises at all. `check_action`, `omind guard check` and all eight adapter
    formats deny `sudo` and `gh repo delete` in that state.
  - A deny on the fail-open path is logged under its real rule id and severity (so a
    `sudo` blocked during a crash still counts in the recidivism ladder and doctor's
    `top_rules`), plus a separate `guard-internal-error` event (outcome `fail-open`
    when the action is allowed, `error` when a deny stands). A deny that
    `check_action` already logged is not logged again when a later adapter step
    fails, so one attempt never counts twice toward `learn.escalate`.
  - The compliance-log writes in the fail-open path are **best-effort**: logging
    resolves the state dir via `Path.home()`, which can raise, so a failed write is
    suppressed rather than re-raised into the agent. The stderr line remains, and it
    names the step that failed (`check`, or `adapter translate`/`normalize`/`check`/
    `render`).
  - `omind guard preflight` (the UserPromptSubmit hook) fails open the same way.
  - `omind guard adapter` (the check dispatch for Codex, Gemini, Poolside, Antigravity
    and Windows Claude) fails open too: an exception translating the event (e.g. an
    Antigravity transcript line that is JSON but not an object), normalizing it, or
    rendering the verdict is logged and rendered as an allow in that harness's own
    format, with the hard-policy rules still re-checked. If rendering fails twice, the
    adapter writes a fixed literal verdict per format, so a standing deny is still a
    deny: empty stdout reads as allow for OpenCode, Hermes and Antigravity.
  - One hard-policy rule raising mid-match (any exception, not just `re.error`) is
    skipped without disabling the hard rules after it.
  - `omind guard check` no longer raises if writing its `BLOCKED by …` line to stderr
    fails; the exit code still carries the block.

## [10.2.7] - 2026-10-02

### Fixed
- **Windows: Smart App Control blocked the unsigned `omind.exe` uv trampoline in every hook
  and MCP entry ([#380](https://github.com/CryptoJones/omind/issues/380)).** With SAC
  enforcing, Code Integrity refused to load `~/.local/bin/omind.exe` on every spawn, so the
  hooks, the guard and the `omi` MCP server all stopped working, while the venv's
  `python.exe` was still allowed.
  - On Windows, setup now pins `<python.exe> -m omind` in place of the launcher. The
    interpreter is the one running omind (`pythonw.exe` is swapped for `python.exe`), and it
    is pinned only after `-m omind --version` exits 0. Otherwise resolution falls back to the
    #377 launcher. The probe has a 20 s timeout (a cold start under antivirus can
    pass 5 s), is cached, and never raises. On Windows, setup logs which form it pinned.
  - Every surface takes the new shape: the MCP entries (`command` is the interpreter, `args`
    starts `-m omind`), the Claude Code, Hermes, Codex, Gemini, pool, OpenClaw and agy hook
    commands, the Hermes, OpenCode and DSH guard scripts (a new `__OMIND_ARGS__`
    placeholder), and the mesh/backup service lines.
  - `omind doctor` reads the module form back out of hook commands, probes a module pin as
    `-m omind --version` (a bare `python --version` would pass with the package gone), and
    reports hooks still on `omind.exe` as non-canonical, so re-running `omind setup` moves
    them off the blocked launcher. Its advice names `"<python.exe>" -m omind setup`, because
    `omind setup` launched through the blocked `omind.exe` is blocked too
    (see docs/troubleshooting.md).
  - The pinned path is quoted at every shell-string surface: the Hermes, OpenClaw, Gemini and
    pool hook commands, the mesh daemon (systemd `ExecStart` and the schtasks hint, whose
    inner quotes are now `\"`), and the backup timer's `ExecStart`. The interpreter path holds
    the username, so `C:\Users\Jane Doe\...` used to word-split.
    `canonical_omind_cmd()` quotes by default (double quotes on Windows, `shlex.quote` on
    POSIX).
  - On Windows each harness's hooks are rendered for the shell that harness actually runs
    them in, one convention per harness. Gemini CLI and Codex run hooks through PowerShell
    (`pwsh -NoProfile -Command`), which rejects `"<path>" -m omind ...` as a parse error, so
    they get the call operator: `& '<path>' -m omind ...`, with PowerShell-literal arguments.
    agy and pool run `cmd /c`, so the path is quoted only when it needs it. Hermes splits the
    string itself (no shell), and Claude Code runs Git Bash by default; both keep double
    quotes. Codex's guard hook no longer single-quotes a Windows path.
  - Under Smart App Control the old `omind.exe` pin probes as dead, not stale. doctor's
    dead-pin messages, for the hooks and the MCP entry, now name `"<python.exe>" -m omind
    setup` too, instead of the blocked `omind setup`.
  - The Hermes allowlist cleanup uses the same omind-hook matcher as doctor, so a stale
    approval for a quoted pin (`'/home/jane doe/.../omind' hook ...`) is removed. The
    checkpoint timer's `ExecStart` quotes the omind path like the mesh and backup units.
  - macOS and Linux are otherwise unchanged.
- **The OpenCode and DSH guard plugins were invalid JavaScript on Windows.** Placeholders
  were pasted raw into `"..."` literals, and every uv tool path holds `\uv`, a malformed
  `\u` escape, so the plugin never loaded. Every value is now JSON-escaped.
- **The DSH guard never worked on any platform.** It called `spawnOmind` but defined
  `spawnOminor`, so every guard path threw a `ReferenceError`. The helper is renamed.
- **doctor truncated a quoted omind path containing a space
  ([#417](https://github.com/CryptoJones/omind/issues/417)).** `C:\Users\Jane Doe\...` was read
  as `C:\Users\Jane` and reported as non-canonical or dead. The quote-aware hook parser
  now takes a double- or single-quoted path whole, so a spaced pin round-trips setup to
  doctor as healthy.

## [10.2.6] - 2026-10-02

### Fixed
- **Name hints and name timelines offered `recall-note` names that resolved nowhere
  ([#406](https://github.com/CryptoJones/omind/issues/406)).** Both cut a long title with
  `…` and said recall-note resolves a title prefix; nothing does, so recalling exactly the
  name a hint printed returned "note not found". A retitled note's title and the stem of a
  note titled `X.md` (stored as `X.md.md`) failed the same way. Following #393, each
  `[[…]]` in a PostToolUse name hint, a preflight timeline and a tool-output timeline now
  carries the note's full stored filename (with `.md`), which `recall-note` opens as-is,
  and each `name_timelines` entry in a `create-note`/`edit-note` response gains a `note`
  field holding it (its `title` stays, cut, for display).
  - **Timeline depth trade-off.** Filenames are not cut; the store bounds them at 200
    bytes. A timeline still drops its oldest entries to stay under 900 chars, so with
    six ~190-char filenames it now keeps the newest three (the superseded ones go
    first), where six 90-char cut titles used to fit. The cap is unchanged: keeping
    all six would take about 1,500 chars per timeline, out of the same push budget.
  - **A timeline line is never sliced.** It used to fall back to `text[:900]` once one
    entry was left, which could cut inside `[[…]]` and emit a half-name. A timeline
    whose newest entry alone does not fit is now dropped (the plain hint is shown
    instead), and `Timeline.line()` returns an empty line rather than a partial link.
  - `omind bench`'s name-hint replay also counts a later `recall-note` of the stored
    filename as a consult, not only a match on the first 60 chars of a title.
- **`related_by_entity` entries and the preflight topic hint still named notes by title
  ([#416](https://github.com/CryptoJones/omind/issues/416)).** A cut, retitled, colon or
  `.md`-ending title in a `create-note`/`edit-note` response, or in the UserPromptSubmit
  preflight hint, could resolve nowhere or to another note. Each `related_by_entity`
  entry now carries a `note` field holding the stored filename next to its display
  `title`. The preflight hint and its stale-note message name each candidate by its
  stored filename, and the hint drops the runner-up rather than let its 500-char cap
  slice a link. `retrieve.relevant_notes()` returns `(title, filename)` pairs for it.
  The preflight takes those filenames straight from the ranking: it used to re-resolve
  the top title, which picked the newest note sharing that title or stem rather than
  the one retrieval ranked. Under `OMIND_PREFLIGHT=inject`, the `recalled [[…]]` line
  and the `Also possibly relevant: [[…]]` runner-up name stored filenames too.

## [10.2.5] - 2026-10-02

### Fixed
- **Repo-scoped note rules judged the hook's cwd repo, not the repo the command targets
  ([#394](https://github.com/CryptoJones/omind/issues/394)).** With the shell in a public
  repo, `ssh host 'cd /other/repo && git push origin main'` was denied as a direct push
  to a public main, although the push ran on another host against a private repo.
  - The guard now walks a Bash command the way the local shell runs it and judges EACH
    simple command a repo-scoped rule (visibility / branch / except_repos / has-commits)
    matches against that command's own repo and refspec. The rule fires when any of them
    hits: `git status && cd /public && git push origin main`,
    `git -C /private commit && git -C /public push origin main` and
    `git push origin feature && git push origin main` are all judged at the push to main.
  - The directory follows `cd`, `pushd` and `popd`; `( … )` and `$( … )` scope a move to
    the subshell; a `cd` piped or backgrounded with a single `|`/`&` moves nothing; a
    git's own `-C`, `--work-tree` and `--git-dir` apply on top. Wrappers are skipped
    (`sudo`, `env X=1`, `timeout 60`, `xargs` …, reusing the #391 stage parser). A `cd`
    the guard cannot resolve (`cd -`, `cd $VAR`) falls back to the cwd, as documented.
    `a || b` is read like `a && b`.
  - Local shell wrappers are code, not data: `sh`/`bash`/`zsh -c '…'` (also `-lc`) and
    `eval '…'` bodies are walked like the outer command, including a `cd` inside them.
  - A repo-scoped rule judges only a command the shell actually runs. Quoted arguments of
    a program that does not execute them are data: `grep 'git push' README.md`,
    `git commit -m "docs: explain git push origin main"`, `echo 'git push origin main'`,
    `gh issue comment 1 --body 'never git push to main'` and
    `python3 -c "print('git push origin main')"` no longer fall back to the HEAD branch
    and deny on a public main. A quoted single word is still an argument
    (`git push origin "main"`).
  - Quoted text that IS code fails closed, judged against both the command's repo and
    the cwd repo: the body of an executor the guard does not unwrap (`su -c`, `fish -c`,
    `watch`, `tmux` …), a python/perl/ruby/node `-c`/`-e` body that calls
    `os.system`/`subprocess`/`system` …, ssh's `LocalCommand`/`ProxyCommand`, a shell
    nested past the unwrap limit, and `bash -c '<body>' args…` (the body can run its
    positional args).
  - Only an ssh remote command, quoted or not (`ssh host git push origin main`), is
    treated as remote: a repo-scoped rule whose match exists only there is skipped.
  - What this release allows that it used to deny: a remote payload, a push that
    provably targets another repo (`cd /private && git push origin main`), and quoted
    data as above (including `echo "run git push origin main after review"` and
    `git log --grep='git push'`, which were denied before only because their quotes hid
    the refspec).
  - `cd`/`pushd`/`popd` read their directory past redirections and options:
    `pushd /public >/dev/null`, `cd /public 2>/dev/null`, `cd -P /public` and
    `cd -- /public` used to leave the directory unknown. An embedded NUL in a path
    (`cd /tm\0p`) raised past every rule; it now falls back to the cwd.
  - Rules **without** repo conditions are unchanged: they still match the raw command
    text, including inside ssh payloads, because a remote side effect is still a side
    effect.
  - The Claude hook adapter now passes the event's `cwd` (the agent's shell cwd) to
    `omind guard check`, and `normalize_action` carries it, so a worktree commit is no
    longer resolved against the main checkout the hook process started in. The Hermes
    adapter forwards its event's `cwd` too; note that Hermes fills it with its own
    process cwd at hook time, not the terminal tool's `TERMINAL_CWD`.
- **The seed rule `*git push*` missed `git -C <dir> push` and `git -c k=v push`
  ([#414](https://github.com/CryptoJones/omind/issues/414)).** A git global option
  between `git` and the subcommand (`-C`, `-c`, `--git-dir`, `--work-tree`, `--no-pager`,
  `-P` …) hid the push from every note rule's glob. Rules now also match the text with
  those options dropped, parsed the way `_PUSH_ARGS_RE` already reads them, so
  `git -C /public push origin main` is judged as a push while `git log --grep push` is
  not. A quoted option value with spaces (`-c user.name='A B'`) now counts as one word.
  The option alternatives are disjoint, so a long run of `--git-dir=X` with no push
  after scans in linear time (it backtracked exponentially: 8.6 s at 24 options).

## [10.2.4] - 2026-10-02

### Fixed
- **Any `-i` flag in a command with sed/perl/python marked it as repo work
  ([#391](https://github.com/CryptoJones/omind/issues/391)).** The classifier matched an
  editor at command position and then the substring `" -i"` anywhere in the command, so
  a read-only `… | sed 's/x//'; … | grep -iE "a|b"` drew the git-rules demand.
  - The in-place flag is now read from the editor's own arguments, one simple command at
    a time: `-i`, `-i ''`, `-i.bak`, BSD `sed -I`, `--in-place[=SUF]`, and clusters such
    as `-Ei` / `-pi`. A cluster stops at a switch that takes the rest as its argument
    (`perl -MList::Util`, `sed -fscript`); when that switch ends the cluster it takes the
    next word (`sed -e -i f`: that `-i` is the script). Quoted scripts stay blank.
  - The editor is found behind wrappers and keywords (`xargs`, `env`, `sudo`, `command`,
    `time`, `nice`, `nohup`, `timeout <n>`, `do`, `then`, `else`, `{`, a backtick) and
    after `find -exec`; `\`-newline continuations are joined first; `sed.exe` counts.
  - A python/node/ruby write is read only from that interpreter's own `-c`/`-e` payload
    or heredoc body, and only as a call: `.write_text(`, `open(p, 'w'|'a'|'x'|'r+')`,
    `writeFileSync(`, and deletes such as `.unlink(`, `os.remove(`, `os.replace(`,
    `shutil.rmtree(`. A marker in a grep pattern or a printed string no longer counts.
  - Real edits previously missed are now repo work: `sed -Ei`, `sed --in-place`,
    `sed -I`, `perl -pi`, `ruby -pi`, `/usr/bin/sed -i`, `VAR=x sed -i`, the wrapped and
    `-exec` forms above, and a script write inside a quoted `-c` or heredoc (blanked by
    the #317 mask). Two forms intentionally no longer count: `python3 -i` and a python
    script given `-i` (`python3 tools/fmt.py -i x`). Python has no in-place flag, so
    `-i` there was never an edit signal.

## [10.2.3] - 2026-10-02

### Fixed
- **Windows: `canonical_omind_exe()` pinned an orphaned launcher, breaking the `omi` MCP
  server with CONNECTION_CLOSED ([#377](https://github.com/CryptoJones/omind/issues/377)).**
  The stable pin probed the extension-less `~/.local/bin/omind`, which never exists on
  Windows (the launcher is `omind.exe`), so every `omind setup` fell through to
  `shutil.which("omind")` and froze whatever launcher was first on `PATH` into the MCP entry
  and every hook, including an orphaned shim whose interpreter no longer had the package.
  - On Windows the candidates are now the running interpreter's script dirs (environment,
    then user scheme), then `~/.local/bin/omind.exe` (the uv tool bin), then `which()`. The
    first one that exists and whose `--version` exits 0 is pinned. The probe has a 5 s
    timeout, never decodes output, never raises, and is cached per path.
  - If no candidate runs, resolution returns a bare `omind` (re-resolved through `PATH` each
    time the agent spawns it), never a launcher the probe rejected. POSIX resolution is
    unchanged.
  - `omind doctor` probes an absolute omind pin in the hooks and in the MCP entry, and fails
    with "pinned omind does not run — run `omind setup`" when it is dead. Before, it only
    compared strings, so a dead pin that matched resolution read green.
  - On Windows, launcher paths compare case-insensitively, so an entry baked as which()'s
    `omind.EXE` is not reported as a non-canonical omind and does not force an MCP
    re-register now that resolution returns `omind.exe`.

## [10.2.2] - 2026-10-02

### Changed
- **The PyPI publish workflow now builds with `uv build`
  ([#267](https://github.com/CryptoJones/omind/issues/267)).** `publish.yml` installs uv
  with `astral-sh/setup-uv`, pinned by SHA. It builds the sdist and wheel with `uv build`
  instead of `pip install build` + `python -m build`, and runs `twine check --strict` via
  `uvx`. The rest is unchanged: the tag-matches-version check, trusted publishing from the
  `pypi` environment with `id-token: write` on the upload job only, and the default
  dry-run for `workflow_dispatch`. No runtime change.
- **CI's wheel job builds with `uv build --wheel`**, using the same SHA-pinned
  `astral-sh/setup-uv`, instead of `python -m build --wheel`. Every PR now exercises the
  build path that publishes.
- **The release procedure is documented** in CONTRIBUTING.md → *Releasing*. BACKLOG.md →
  *PyPI Publish Setup* now lists only what is left: register the pending trusted
  publisher on pypi.org (owner `CryptoJones`, repo `omind`, workflow `publish.yml`,
  environment `pypi`), then cut a release. Every release from v9.7.3 through v10.0.2
  reached the upload step and was refused with `invalid-publisher`; 10.1.0 through 10.2.1
  were never released. This release is meant to be the first one published.

## [10.2.1] - 2026-10-02

### Fixed
- **Name extraction read dotted code names such as `asyncio.run` as hostnames
  ([#402](https://github.com/CryptoJones/omind/issues/402)).** `.run` is on the
  hostname-ending allowlist, so `asyncio.run`, `logging.info` and `args.name` landed in
  the name index as hosts and surfaced as false hits in the preflight, tool-output hints
  and write-time context.
  - `.name`, `.info`, `.test` and `.int`, the endings most common as attributes, now
    need a hyphen (illegal in an identifier) or a `//` before the token (a URL).
    `request.user.name`, `logging.root.info` and a bare `wiki.example.info` no longer
    extract; `wiki-example.info` and `https://wiki.example.info/` do.
  - `.run`, `.live`, `.page`, `.site` and `.home` accept the same evidence, or three or
    more labels none of which is `self`, `cls`, `this` or `super`. `api.fly.run` still
    extracts; `self.app.run` and `obj.self.run` do not.
  - A dotted token under any of these endings that is followed by `(` (whitespace
    allowed) anywhere in the note is a call and is never a host: `app.server.run()` no
    longer extracts. A hyphenated or URL token cannot be a call, so
    `my-app.run (staging)` still does.
  - **Trade-off:** a bare two-label host under these endings, written without a scheme
    or hyphen (`hello.run`, `notion.site`, `nas.home`), no longer extracts. Write it as a
    URL (`https://hello.run/`) to have it indexed.
  - `EXTRACTOR_VERSION` is bumped to `2`, so the next index refresh re-extracts every
    note (no re-embedding).

## [10.2.0] - 2026-10-02

### Changed
- **Names shown at write time now count as already hinted for the session
  ([#403](https://github.com/CryptoJones/omind/issues/403)).** A `create-note` or
  `edit-note` response that listed a name under `related_by_entity` (#389) or
  `name_timelines` (#390) left the once-per-session name-hint ledger (#388) untouched, so
  a later tool result printing the same name hinted it again. The PostToolUse hook now
  reads those names out of an OMI write response (a dict, a JSON string, or MCP content
  blocks) and marks them hinted. The write stays pull and is never a hint trigger itself;
  a read whose result happens to carry the same field names marks nothing. Fails open:
  an unparseable response marks nothing. `omind bench --tool-hints` replays the same
  rule, so the bench does not overstate what the hook emits. Scope: only the MCP
  `create-note`/`edit-note` tools mark names; a shell `omind create-note` (Bash
  transport) does not.

## [10.1.2] - 2026-10-02

### Fixed
- **The git-rules gate's "read it in full" demand was unsatisfiable and unverified
  ([#392](https://github.com/CryptoJones/omind/issues/392)).** The block told the agent
  to call `recall-note` with `max_chars: 8000`, but recall stops at 8000 chars however
  it is asked, so a governing note past that (the live one is ~11.5k) could never come
  back whole. Meanwhile the verifier credited that truncated recall anyway, and also a
  section-only recall and a 200-char `read-note` (whose truncation is a body marker, not
  a `truncated` field) — so the check did not verify what the message claimed.
  - The block now names `read-note` with `{"representation":"raw","max_chars":65536}`,
    which returns the whole note (read-note only returns as much as the note holds).
  - The verifier credits the demanded git-rules note only for a read that is neither
    truncated (either marker) nor a `section` drill-down. The remaining un-wedge is a
    `read-note` at its 65536 hard cap, for a note larger than any read can return. Once a
    full read lands, a later partial read the same turn does not re-arm the gate; that
    record is per turn (`omi-gate-reset.sh` now clears it as `begin_turn` does).
  - Truncation is read from the parsed result (a `truncated` field at any depth, including
    JSON inside MCP text content), so compact `{"truncated":true}` no longer slips past.
  - Only an actual read of the note counts: `read-note`, `recall-note`, or a native file
    read. A `search-vault` query, `backlinks` or `graph-neighbors` naming the note no
    longer clears the gate, and a native `Read` with `offset`/`limit` is partial.
  - Every read of the git-rules note is classified, not only one made after a block, so a
    truncated recall before the first block no longer satisfies the gate in advance.
  - The full/partial record is written under its sibling `.lock` (check and write in one
    critical section).
  - `recall-note`'s truncation marker no longer re-suggests recall at the cap for a note
    longer than the cap; it names the `read-note` call instead (and no longer offers a
    section read, which the gate refuses).
  - The read-note bounds move to `recall.READ_NOTE_DEFAULT_CHARS` /
    `recall.READ_NOTE_HARD_CAP` so the guard and verifier share them with the server.

## [10.1.1] - 2026-10-01

### Fixed
- **`recall-note`/`read-note` could not open a note the consult gate had just named when
  its title held a `:` ([#393](https://github.com/CryptoJones/omind/issues/393)).** The
  gate names notes by title, and `filename_for_title` strips `:` on write, so
  `… (2026-09-25 17:55 CDT)` is stored as `… 17 55 CDT).md`. `OmiStore.safe_name` only
  tried the title-to-filename fallback when strict validation *rejected* the name, and a
  `:` is legal to the validator — so the colon form validated, missed on disk, and failed
  with "note not found", leaving the gate's own remediation call unsatisfiable.
  - The gate's `recall-note` call now carries the note's **full stored filename** (with
    `.md`), which `safe_name` opens as-is — including for a note retitled after creation,
    whose title resolves nowhere, and for a note titled `X.md` (stored as `X.md.md`), whose
    stem `X.md` would name a different file. The human title stays in the `[[…]]`
    display. The `recall-note` truncation marker's follow-up call names the stored
    filename too.
  - `safe_name` also falls back when a name validates but names no existing note, but
    only if the name holds a character the sanitizer strips (`:`, `?`, `"`, …), and only
    onto a note whose parsed title matches it (casefold). A collision such as
    `Build: prod` vs an unrelated `Build prod.md` now fails with "note not found" instead
    of reading or editing the wrong note. Scratch-suffixed names (`Runbook:
    deploy.scratch.md`) take the same fallback.
  - Write paths that must not land on a different note resolve strictly, with no
    title or scratch fallback: JSON import (new `OmiStore.strict_name`) and
    `write_note(must_create=True)` (so `create_note`). Creating `X` beside an existing
    `X.scratch.md` therefore now creates `X.md` instead of refusing it as "already
    exists". Purge and other edit paths still use `safe_name`, with the narrower
    fallback above.

## [10.1.0] - 2026-10-01

### Added
- **Name index: which notes mention this exact identifier?
  ([#385](https://github.com/CryptoJones/omind/issues/385), first child of epic
  [#384](https://github.com/CryptoJones/omind/issues/384)).** At index time the search
  index now extracts identifier-shaped tokens from each note's title, tags and body —
  mixed letter/digit names (`As30p`, `WX81A255JFYD`, `dl380`), hostnames and domains
  under a known TLD, IPv4 addresses, `owner/repo` slugs, `/Volumes/<label>` and
  `[[wikilink]]` targets — into a new `entities(token, note, last_seen)` table.
  `SearchIndex.notes_for_entity(token)` / `entity_lookup(token)` and the new
  `omind entity <token>` command list every live note that mentions the token, newest
  first. Matching is deterministic and exact on the token (NFC, case-folded); no
  embeddings. Plain words never qualify, `- Rev:`/`- Agent:` writer stamps are ignored,
  and a token in more than 15% of the vault (`OMI_ENTITY_MAX_DF`, floor 10 notes) is
  reported as too common rather than as an entity. **Nothing is injected yet** — this is
  the foundation the later #384 children read. On by default; `OMI_ENTITY_INDEX=0`
  turns it off and drops its rows. No `SCHEMA_VERSION` bump: an existing index gains
  the table and backfills it from disk on the next refresh, with no re-embed. Measured
  on a 1,432-note vault: `reindex --rebuild` 4.06 s -> 4.56 s (+12%), index
  31,140 KiB -> 32,540 KiB (+4.5%); keyword-only 3.01 s -> 3.59 s.
- **Preflight: a rare identifier clears the 3-shared-terms threshold on its own
  ([#386](https://github.com/CryptoJones/omind/issues/386), second child of epic
  [#384](https://github.com/CryptoJones/omind/issues/384)).** "is As30p mounted?" shares
  one term with the notes about that drive, so the per-turn preflight called it a weak
  memory match and stayed silent. Now an identifier from the prompt that the name index
  lists under its rarity ceiling (`OMI_ENTITY_MAX_DF`), and that the candidate note
  mentions, counts as the full threshold; plain-word overlap keeps the 3-term floor. A
  turn cleared only by a name is always a titles-only hint ("notes naming As30p"), even
  under `OMIND_PREFLIGHT=inject`, and counts against the session injection budget.
  `bench --precision` and the `--needle` replay apply the same rule. On by default;
  `OMIND_PREFLIGHT_RARE_TERMS=0` restores the plain threshold. Measured on a 1,405-note
  vault: the 30 labelled `bench --precision` cases are unchanged from 10.0.3 (speaks
  76.67%, precision 56.52%; none of them names an identifier); on 120 identifier
  prompts (40 random rare names x 3 phrasings) preflight speaks on 48.3% instead of
  15.8%, and the note it names mentions the identifier 93.1% of the time instead of
  84.2%.
- **Budget: the agent's own OMI reads no longer spend the push-injection budget
  ([#387](https://github.com/CryptoJones/omind/issues/387), third child of epic
  [#384](https://github.com/CryptoJones/omind/issues/384)).** The 60,000-char session
  budget summed priming, preflight **and** every `mcp__omi__*` result, so a session
  that diligently ran `recall-note`/`search-vault` hit the budget on its own reads and
  the preflight stopped sending even title hints ("over budget — not adding more").
  The usage ledger now marks MCP results `"channel": "pull"`; the budget counts push
  only (priming, preflight, name hints), and the over-budget notice says so. `omind
  audit` reports push (`session.p99_tokens`, <= 15,000 tokens) and pull
  (`session.pull_p99_tokens`, new, <= 30,000 tokens) as separate rows with separate
  verdicts, and `omind ai usage` splits each top session into push and pull. Backward
  compatible: ledger events without a channel count as push. On by default;
  `OMIND_SPLIT_BUDGET=0` restores the combined budget.
- **PostToolUse: a name that appears only in tool output brings its notes' titles
  forward ([#388](https://github.com/CryptoJones/omind/issues/388), fourth child of epic
  [#384](https://github.com/CryptoJones/omind/issues/384)).** No hook read tool *results*
  for recall, so the `As30p` volume label in `diskutil list` could never surface the
  notes recording that the label had moved between three drives. Claude Code's
  PostToolUse hook now runs the tool response (first 16,000 chars) through the name-index
  extractor and answers it with one read-only query against the index (no model load,
  no refresh). Each new name with notes gets one line of `additionalContext`, titles
  only: `OMI: As30p → 118 notes; about it: [[WD Blue As30p drive check 2026-09-27 …]];
  [[…]]. recall-note before asserting facts about As30p.` Notes whose title names the
  thing come first. Limits: once per name per session (a name the preflight hinted for
  the prompt counts), at most 3 names per call, 8,000 chars of name hints per session,
  and the 60,000-char push budget. Skipped: the agent's own OMI reads (`mcp__omi__*`,
  `omind` CLI output, vault files), file tools (Read/Grep/Glob/Write/Edit), names the
  agent typed into the call, formats and platforms (`utf-8`, `arm64`), commit hashes,
  MIME types, a name no note is titled after that is in more than 10 notes, and, in an
  output of 500+ chars, a name mentioned only once. Ledger operation `namehint` (push);
  `omind audit` reports it as its own surface (`namehint.p99_chars` <= 1,200,
  `namehint.session_p99_chars` <= 8,000). New `omind bench --tool-hints --transcript
  PATH|DIR [--days N]` replays real sessions through the same picker. On by default;
  `OMIND_TOOL_NAME_HINTS=0` turns it off. Measured on a 1,432-note vault over 347
  sessions from the last 7 days (13,424 tool results): a hint on 6.7% of all tool
  results (8.5% of the ~10,700 the hook considers), precision 58.6% (the agent named
  the hinted thing later in the session; the preflight's labelled `bench --precision`
  is 56.5% on the same vault), added latency 0.49 ms median, 1.9 ms p95. Replaying the 2026-09-30 session, the first `diskutil` result yields
  `As30p` with the WD Blue drive-check note first. That is 28 minutes before the
  `edit-note` that wrongly "corrected" the 2026-09-25 adapter note.
- **Write-time context: `create-note` and `edit-note` list what other notes already say
  about the same names ([#389](https://github.com/CryptoJones/omind/issues/389), fifth
  child of epic [#384](https://github.com/CryptoJones/omind/issues/384)).** `create-note`
  warned only about near-duplicates and `edit-note` checked nothing, so an agent could
  write that a note about `As30p` was mislabeled while other notes recorded the label
  moving between three drives, and the response showed none of them. Both tools now
  answer with `related_by_entity: [{name, title, summary, updated}]` (plus a one-line
  advisory note): for up to 3 rare names in the write's title, summary, tags and details,
  up to 3 other notes each, newest first: the notes titled after the name when there
  are any, otherwise its newest mentions (`updated` is the note's date). Summaries
  are cut to 200 chars and the list to 2,400 chars. The note being written and archived
  notes are excluded. Names follow the #385/#388 rules (same extractor, same noise
  filter, the rarity ceiling, at most 10 notes for a name no note is titled after), plus
  two more: sequence tokens (`run4`, `round-3`, `ch13`) are skipped, and the write must
  name the thing as a word, not only as a path component (`/Volumes/As30p/...`). A name
  only in a long `details` must recur. One read-only index query, no model load; it
  fails open and never blocks the write. It is pull: the PostToolUse ledger records it
  with the rest of the `mcp__omi__*` result as `"channel": "pull"`, so it never spends
  the push budget. New `omind bench --write-context --transcript PATH|DIR [--days N]`
  replays real create/edit calls through the same picker. On by default;
  `OMIND_WRITE_CONTEXT=0` turns it off. Measured on a 1,432-note vault over 347 sessions
  from the last 7 days (239 writes: 113 create, 126 edit): a list on 54.0% of writes,
  3.3 notes and 1,184 chars median when listed (p95 2,293), added latency 2.6 ms median,
  8.5 ms p95. A hand-judged sample of 50 listed notes found 29 (58%) about the same
  thing as the write (preflight `bench --precision` is 56.5%, tool-output name hints
  58.6%). In the 2026-09-30 session, all six writes, including the three `edit-note`
  calls on the adapter notes, list the WD Blue drive-check note, the As30p copy handoff
  and the Seagate note first.
- **Name timelines: a name whose facts changed shows its dated history instead of
  having its CORRECTION/SUPERSEDED notes suppressed
  ([#390](https://github.com/CryptoJones/omind/issues/390), sixth and last child of
  epic [#384](https://github.com/CryptoJones/omind/issues/384)).** The notes that
  explained the `As30p` label moving from the Seagate to a Samsung SSD to the WD Blue
  carried correction lines, and the preflight never names such a note (#321). The
  newest note gave only the current state. Now, when a name has history (one of its
  notes is `Superseded by:`, `Supersedes:`, or has a stale-marker line), its hint is a
  timeline: the dated titles of the notes about it, oldest first, superseded and
  corrected ones marked instead of hidden, e.g. `OMI: As30p has a dated history (118
  notes; oldest first): 2026-09-25 [[Seagate As30p …]] (has a correction) → … →
  2026-09-27 [[WD Blue As30p drive check …]] (newest). …`. It replaces the plain hint
  in the preflight's rare-name path (#386, at most 2 timelines; a timeline exempts that
  turn from the stale-note abstain, and the turn stays a titles-only hint) and in
  tool-output name hints (#388). `create-note`/`edit-note` add `name_timelines`
  next to `related_by_entity` (#389). Stale-marker suppression is unchanged for topic
  matches. Bounded: at most 6 entries (the newest), titles cut to 90 chars, 900 chars
  per line with the oldest entries dropped first. Push paths count against the push
  budget and the 8,000-char name-hint cap. The name index now carries each note's
  `superseded_by`/`supersedes` (no schema bump). `bench --tool-hints` reports timeline
  share and precision, and `bench --precision` applies the same exemption. On by
  default; `OMIND_NAME_TIMELINES=0` turns it off. Measured on a 1,405-note vault over
  348 sessions from the last 7 days: 34.1% of tool-output hints carried a timeline (644
  chars median), and those were 67.9% precise against 57.7% for all hints. Overall
  hint precision was 57.7% with timelines and 57.9% without. Hinted sessions carried
  2,188 chars of hints at the median instead of 1,591. On 354 real prompts naming a
  rare name, topic-match picks were identical with the flag on and off.

## [10.0.3] - 2026-09-29

### Fixed
- **`omind mesh daemon` output was block-buffered under systemd, so a failing sync was
  invisible until the daemon restarted (#382).** The daemon logs through `print`, and under
  the user unit `install_service` writes stdout is a pipe, which Python buffers in blocks:
  nothing reached the journal until exit. pluto's vault carried a corrupt `.git/index` for
  three days while the daemon logged `sync failed: fatal: .git/index: index file smaller than
  expected` every cycle — all 182 lines surfaced with one timestamp, at restart. The daemon
  now flushes every log line (the `sync()` log path included), the systemd unit sets
  `Environment=PYTHONUNBUFFERED=1`, and the launchd plist sets the same in
  `EnvironmentVariables`. Re-run `omind mesh install-service` to rewrite an existing unit.

## [10.0.2] - 2026-09-21

### Fixed
- **`omind setup` still wrote the omind executable unquoted in the PostToolUse, Stop and
  SessionStart hooks on Windows.** 10.0.1 quoted only the `omi-enforce.py` script path and missed
  the exe path in `_hook_command`; Git Bash turned `C:\Users\x\.local\bin\omind.EXE hook Stop ...`
  into `C:Usersx.localbinomind.EXE: command not found`, so the journal and Stop hooks failed after
  every turn. The exe path is now quoted too. Re-run `omind setup` to rewrite existing entries.

### Added
- **CI now proves every hook command survives a POSIX shell** (`tests/test_hook_shell_safety.py`).
  Each command `setup` writes into settings.json (journal hooks, enforcement hook, guard adapter and
  preflight) is handed to a real bash for word-splitting, and the executable and script paths must
  arrive intact — with Windows-shaped paths on every OS, and with real backslash paths on
  `windows-latest` against Git Bash. A `CI` run with no bash fails rather than skips.

## [10.0.1] - 2026-09-21

### Fixed
- **`omind setup` wrote the Windows enforcement hook with an unquoted script path.** Claude Code
  can run hook commands through Git Bash, which eats the backslashes of an unquoted path
  (`C:\Users\x\.claude\hooks\omi-enforce.py` became `C:Usersx.claudehooksomi-enforce.py`), so the
  PostToolUse enforcement hook failed with a blocking error after every tool call. The script path
  is now quoted. Existing installs pick the fix up on the next `omind setup`.

## [10.0.0] - 2026-09-20

### Changed
- **BREAKING: `omind self-update` and `scripts/bootstrap.sh` check prerequisites and
  refuse, instead of forcing the install (#375).** `uv tool install --force` is not
  transactional — it deletes the existing environment *first* and builds the new one
  after. On Windows a running executable cannot be deleted, and `omind self-update`
  itself runs from `tools\omind\Scripts\python.exe`: uv removed everything it could,
  died on `Access is denied (os error 5)`, and a 9.4.0 -> 9.7.5 update left a machine
  with `ModuleNotFoundError: No module named 'omind'` and every hook and MCP server
  dead. Nothing is touched now until a preflight passes:
  - `git`, and `uv` (or `pip`), must be on hand;
  - **on Windows the in-place replace is refused outright**, and the refusal prints
    the route that works — the exact `uv tool install` line to run from a plain
    terminal, plus the pids still running out of the environment;
  - everywhere else the target release is first installed **somewhere throwaway and
    started** (`omind --version` must answer with exactly the target version) — a
    scratch `UV_TOOL_DIR` for uv-tool installs, which also warms uv's cache so the real
    install is mostly offline; a scratch venv for pip installs. A release that cannot
    resolve, build or import on this machine, or a network that drops mid-download, is
    now a refusal with the old version intact rather than an uninstall;
  - afterwards the result is started in a fresh interpreter. If the installer still
    broke the install, self-update says **BROKEN** and prints the repair command
    instead of an exit status.

  `--rollback` goes through the same preflight, and a refused update no longer
  overwrites the rollback record. `bootstrap.sh` refuses unsupported systems, checks
  `git` before it installs anything, refuses to replace an install that is in use on
  Windows, runs the same trial install, passes `--force` only when there is something
  to replace, and fails if the installed `omind` does not start (it used to print
  "run: omind --version" and carry on).

  **Windows machines on 9.7.5 or older still carry the old updater: do not run
  `omind self-update` there.** Close every agent session, then from a plain terminal:
  `uv tool install --force --from git+https://github.com/CryptoJones/omind@v10.0.0 omind`
  followed by `omind setup`. The same command repairs an install that was already
  gutted. See docs/troubleshooting.md.

### Fixed
- **`omind[embed]` was silently dropped on every self-update on Windows, and under
  `$UV_TOOL_DIR` anywhere (#375).** `installed_extras()` read uv's receipt from the
  hard-coded XDG path `~/.local/share/uv/tools/omind`, which does not exist there. The
  tool environment is now located by walking up from the running package to the
  receipt, which also lets `detect_install` recognise a relocated `uv tool` install
  instead of filing it under `pip`.

## [9.7.5] - 2026-09-19

### Fixed
- **`omind doctor` no longer calls a healthy search index corrupt on every machine
  with embeddings on (#373).** The index has stored the encoder *identity*
  (`name:digest`) since the 2026-08-27 review, but `searchindex.health` still compared
  it to the bare model name. With `omind[embed]` installed that comparison could never
  succeed: doctor reported "search index is corrupt or incompatible … run `omind
  reindex --rebuild`", and the rebuild wrote the identity straight back. Health now
  matches on the configured name with or without a digest, and stays cheap — it does
  not load the model. A different model name is still flagged.

## [9.7.4] - 2026-09-19

### Fixed
- **A real lock failure is no longer polled for ten seconds and misreported as
  contention (#371).** `filelock.try_lock_fd` returned `False` for *every* `OSError`.
  On Windows that sent `EBADF` / `ENOLCK` through the #319 poll loop for its full
  ceiling and re-raised them as `EDEADLK "still contended"`; in `try_exclusive` it made
  `omind maintain` refuse with "another `omind maintain` is already running" when the
  lock itself was broken. Only the contention errnos (`EACCES`, `EAGAIN` /
  `EWOULDBLOCK`, `EDEADLK`) mean "held elsewhere" now; anything else propagates on the
  first attempt. `try_exclusive` also closes its fd when the attempt raises. This is the
  error classification from #362, which #368 superseded without carrying it over.

## [9.7.3] - 2026-09-19

### Fixed
- **Review findings on #363, fixed before any of it reached a tagged release (#369).**
  - *Mesh data loss:* `merge._is_pristine_seed` compared only title and details, so an
    operator who edited only the starter git-rules note's **summary or tags** still
    read as pristine and had that edit silently discarded on mesh join. Every field
    the seed writes is now compared, and a test pins that what `omind setup` writes
    is exactly what the merge driver treats as pristine.
  - *Gate dodge:* a read that FAILED still cleared the ordinary consult gate —
    `retract_consult` flagged the record but kept the sentinel, and the sentinel's
    existence is the gate, so `recall-note` on a made-up name cleared it (the same
    dodge as re-reading `index.md`, #109). When no un-failed consult is left the
    sentinel is removed and the gate re-arms; a successful consult, or a preflight
    that spoke, keeps it open.
  - *Retraction too broad:* it flagged every consult of the target this turn,
    including an earlier successful read. Only the latest still-unjudged attempt is
    retracted now.
  - *Seed text:* the starter note named one revision range
    (`origin/main..HEAD`), which prints nothing for a branch that is merely behind;
    it now names both directions.

## [9.7.2] - 2026-09-19

### Fixed
- **Windows: a contended file lock could starve a writer and silently drop its append (#319).**
  `msvcrt.locking(LK_LOCK)` is ten attempts exactly one second apart, so waiters
  that lose a round sleep the same second, wake on the same timer tick and
  re-collide; with enough concurrent writers one loses all ten and raises
  `OSError`, which every best-effort append caller swallows — a missing journal,
  compliance or AI-usage line that looks like inaction, not a bug
  (`test_concurrent_appends_serialize`: `assert 39 == 40` on `windows-latest`).
  `filelock.lock_fd` now polls the non-blocking lock with jittered exponential
  backoff (1–50 ms) under the same ten-second ceiling: hundreds of
  de-synchronised attempts instead of ten lockstep ones. POSIX is unchanged
  (`flock` blocks fairly in the kernel). Reproduced and verified on a real
  Windows 11 host with the new `scripts/stress_append_lock.py`: unpatched, 40
  threads x 30 trials lost 466 of 1,200 lines and every trial stalled ~9.2 s
  (the ten one-second retries); patched, 0 lines lost at 40, 200 and 400 threads.

## [9.7.1] - 2026-09-19

### Added
- **CI: PyPI publish workflow using trusted publishing (#267).**
  `.github/workflows/publish.yml` builds the sdist and wheel, refuses a release
  whose tag does not match the packaged version, runs `twine check --strict`,
  and uploads over OIDC from a separate job that alone holds `id-token: write`
  inside a `pypi` environment — no API token exists to leak or rotate. Fires on
  `release: published`; `workflow_dispatch` defaults to a build-and-verify dry
  run. Inert until the pending publisher is registered on pypi.org (operator
  step; see BACKLOG.md).

## [9.7.0] - 2026-09-19

### Added
- **`omind bench --needle`: A/B needle-in-a-haystack replay, preflight on vs off (#321).**
  The last open acceptance criterion of #321, and the only instrument that
  measures what the preflight does to the MODEL rather than what it ships. It
  replays a real transcript (`--transcript`, a Claude Code `.jsonl` or any text
  file) twice — as it was, and with what the preflight would have pushed after
  every user prompt — plants a hash-derived fact and instruction at 20/50/80%
  depth, and scores recall and instruction adherence per depth and arm, plus the
  on−off delta. `--mode hint|inject` picks the shipped pointer or the pre-9.2.0
  push; `--trials`, `--max-chars`, `--emit DIR` (write every exact prompt). The
  replay is read-only: it uses the new `bench.preflight_pick`, a side-effect-free
  replica of the live choice that `--precision` now shares, so the two cannot
  drift. With no model backend the arms are built and sized and nothing is
  scored — never a heuristic in the model's place. See `docs/needle.md`.

## [9.6.0] - 2026-09-19

### Added
- **`omind audit`: a self-assessment that can indict omind (#326).** One row per
  surface that spends the agent's context or attention — preflight recall,
  SessionStart priming, MCP tool responses, the consult gate, learned + note
  rules, the verifier, the MCP tool schema — each with a measured number, a
  declared threshold and a verdict that names the remedy, up to "turn this off".
  Exits 1 when any surface fails; `--json` for cron/CI; `--days` sets the
  look-back. Thresholds live in one version-controlled table
  (`audit.THRESHOLDS`, mirrored in `docs/audit.md` and pinned by a test),
  anchored to omind's own budgets and the targets in the issues that found each
  problem — never inferred from current numbers. Three verdicts, not two: a
  surface with too few samples, an instrument that errored, or a question the
  telemetry cannot answer is `unmeasured`, never rounded up to `ok`. Read-only
  and collects nothing new. First run on the author's vault: 6 failing, 6 ok,
  4 unmeasured.

## [9.5.3] - 2026-09-19

### Fixed
- **Guard: a message the user sends mid-turn can now lift a turn-level authorization block (#290).**
  Authorization was classified from the turn's OPENING message only. Claude Code
  delivers a message typed while a turn is running alongside a tool result — no
  new turn, no `UserPromptSubmit` — so "Fix it all please" after "Can you …?"
  left the `capability-question-explicit-auth` block armed for the rest of the
  turn. When (and only when) one of the two turn-level authorization blocks
  would fire, the guard now reads the transcript tail for this turn's
  `queued_command` entries and lets the human's LATEST one authorize, if it
  carries a positive go-ahead. Only `commandMode: "prompt"` with
  `origin.kind: "human"` counts: the same attachment type carries
  `task-notification` text that agents author, and that must never authorize
  anything. A later "wait, don't push" re-blocks; an aside lifts nothing; the
  destructive hard rules never consult it. The Claude hook passes
  `transcript_path` through (re-run `omind setup` to refresh the installed
  hook), and both block messages now say a mid-turn go-ahead counts.

## [9.5.2] - 2026-09-19

### Fixed
- **Guard: the repo-work gate demanded a note nothing creates, and a not-found read cleared it (#358).**
  `omind setup` now seeds a starter `Operational Rules - Git Repos and Secrets`
  through `OmiStore` when the vault has none (never overwriting an existing one),
  and `omind doctor` gains a `demanded_notes` check that fails when it is absent.
  A read that FAILED no longer counts as a consult: PostToolUse retracts the
  credit PreToolUse recorded (`guard.retract_consult`), the same
  record-then-retract shape as the freshness grant. If the note is still missing
  at gate time the guard stops demanding a read that cannot succeed — it waives
  only that demand (freshness and every other gate still run), warns once per
  turn naming the fix, and logs a `demanded-note-missing` compliance event so
  the gap is visible instead of papered over. Mesh: a pristine seeded starter
  yields whole to the fleet's real note in an add/add merge, in either direction,
  instead of being concatenated into it.

## [9.5.1] - 2026-09-16

### Fixed
- **Windows: hooks fail silently when `python3` resolves to the Store app-execution-alias stub (#356).**
  On a fresh Windows box `python3`/`python` resolve to the Microsoft Store stub
  (`…\WindowsApps\python3.exe`) that prints `Python was not found` and exits
  non-zero. `omind setup` now resolves the python command through `_resolve_python`
  — preferring `python` over `python3` on Windows (real installs create only
  `python.exe`), and detecting the `WindowsApps` stub path — and fails setup
  with a clear `winget install --id Python.Python.3.12` instruction instead of
  silently installing a broken enforcement hook. `omind doctor` gains a
  `tool:python` check (mirroring the existing `jq` check) and flags stale
  enforcement-hook commands that still shell out to the stub.

## [9.5.0] - 2026-09-15

### Added
- **Antigravity CLI (`agy`) support (#354).** Full OMI memory, lifecycle hooks, guard
  enforcement, packaged skill, and bootstrap rules for Google Antigravity CLI
  (`agy` / `antigravity`):
  - `omind setup --agent agy` wires the `omi` MCP server in
    `~/.gemini/config/mcp_config.json`, installs lifecycle hooks (`PreToolUse`,
    `PostToolUse`, `PreInvocation`, `Stop`) into `~/.gemini/config/hooks.json`,
    installs the packaged skill in `~/.gemini/config/skills/omind/`, and injects
    global OMI instructions into `~/.gemini/config/AGENTS.md`.
  - `omind doctor --agent agy` verifies MCP registration, hooks wiring, skill
    presence, and bootstrap instruction markers.
  - `omind guard adapter --harness agy` supports hard blocking (`decision: deny`),
    tool call parsing, and path traversal protection.
  - `omind hook --harness agy` supports `PreInvocation` context injection
    (`injectSteps: [{ephemeralMessage: ...}]`), `PostToolUse` action accounting,
    and `Stop` autonomous-loop control (`decision: continue`).
  - `omind quickstart --agent agy` outputs personalized copy-paste wiring steps.
- **Consult continuity across long sessions (#296).** Measured on a live box,
  ~40% of turns started with the consult gate auto-cleared and nothing
  injected, because the preflight ranked notes against the prompt alone and a
  long session's prompts are continuations (`retry`, `Yes please`, a task
  notification). Two harness-agnostic controls in `guard`: (1) a
  continuation-shaped prompt is retrieved against the prior turn's task plus the
  agent's recent activity, and an identical `retry` inside two minutes (the
  harness's own API auto-retry) carries the turn's gate state instead of
  resetting it; (2) every allowed action counts against a per-turn budget
  (`OMIND_GATE_ACTION_BUDGET`, default 25) after which the core surfaces a
  relevant memory this session has not seen — injected via Claude Code's
  `PostToolUse` `additionalContext` (`omind hook PostToolUse --harness claude`,
  written by `omind setup`), or demanded as a re-arm at the next PreToolUse on
  every other harness. Capped by `OMIND_GATE_MAX_REARM` (default 4) per turn.
  `omind doctor` gains a `gate_continuity` check (7-day auto-clear rate, warns
  at 40%); every decision is compliance-logged (`omi-gate-preflight`,
  `omi-gate-carry`, `omi-gate-rearm`, `omi-gate-rearm-no-match`) and the whole
  `omi-gate*` family is excluded from the fine-tune corpus and from the
  OpenCode plugin's enforced denies.
- **`omind setup --agent goose` (#353)** wires Block's [goose](https://block.github.io/goose/)
  on-machine agent into OMI. goose has no blocking pre-tool or session-start
  shell hooks, so it gets OMI **memory + priming** (no guard): the `omi` MCP
  server is registered as a stdio *extension* under the `extensions` map in
  `~/.config/goose/config.yaml` (goose's `{type: stdio, cmd, args, enabled,
  timeout}` shape — only omind's own `omi` entry is touched; a config that
  doesn't parse is never overwritten), and a fenced, managed OMI block is
  written into the global `~/.config/goose/.goosehints` file goose injects into
  every session's system prompt (user-authored hints around it are preserved).
  `omind doctor --agent goose` diagnoses both.

### Fixed

- **`edit-note` / `omind note` refuse un-fenced `##` headings in `details`/`summary` (#292).**
  The note template delimits its own sections with `## H2`, so a `##` inside a
  free-text field body was re-parsed as a new section on the next read: content
  relocated after `## References`, and a re-edit left both the stale and the new
  copy (real data loss on 2026-08-31). The write path now raises `NoteError` —
  naming the offending heading and recommending `###` — instead of silently
  mangling memory. `##` inside a fenced code block is still body text and is
  left in place (fence-aware). Implements Option 1 from the issue.

## [9.4.0] - 2026-09-13

### Fixed

- **Merge driver preserves note Scope** ([#341](https://github.com/CryptoJones/omind/issues/341)).
  `merge_fields()` in `merge.py` now includes `scope` when constructing the merged `NoteFields`,
  preventing 3-way note merges from silently clearing the note's `Scope:` metadata.
- **`upsert_note` and CLI preserve note Scope, Agent, and OKF metadata** ([#342](https://github.com/CryptoJones/omind/issues/342)).
  `_keep_existing_when_unset` in `notes.py` and `update_note` in `store.py` preserve existing `scope`,
  `agent`, `confidence`, `conflicts_with`, `supersedes`, `superseded_by`, and `okf_type` fields across
  programmatic and CLI updates.
- **`_write_index` excludes machine-local scratch notes from replicated `index.md`** ([#343](https://github.com/CryptoJones/omind/issues/343)).
  `*.scratch.md` notes are gitignored machine-local scratchpads; `_write_index` now filters them out so
  broken wikilinks do not leak into the git mesh.
- **`safe_name` resolves scratch notes by title** ([#344](https://github.com/CryptoJones/omind/issues/344)).
  `safe_name` and title lookup now fallback to probing `.scratch.md` when no permanent note exists, enabling
  `read-note`, `recall-note`, and wikilinks to resolve scratch notes by title while preserving precedence
  for permanent notes.
- **Public repo push guard handles quoted and spaced `-C` paths** ([#345](https://github.com/CryptoJones/omind/issues/345)).
  `_PUSH_ARGS_RE` and `_GIT_OPT_VALUE` handle quoted or space-containing `-C` / `-c` arguments, ensuring
  `_pushed_branches` correctly detects target branches on non-cwd repositories.
- **`record_freshness_outcome` attributes freshness to `-C` repo on failed fetch** ([#346](https://github.com/CryptoJones/omind/issues/346)).
  Hook events pass `tool_input["command"]` so `_repo_root_for_action` identifies the targeted repository
  rather than retracting freshness from cwd.
- **Universal sibling file locking on state files** ([#347](https://github.com/CryptoJones/omind/issues/347)).
  `_repo_visibility` and `_record_git_freshness` acquire sibling `.lock` mutexes via `filelock.exclusive`
  and write via `atomic_write_text`, upholding the small state file concurrency invariant.
- **`maintain --report-note` updates on subsequent runs** ([#348](https://github.com/CryptoJones/omind/issues/348)).
  `_write_report_note` uses `write_note` (upsert) instead of `create_note`, allowing subsequent maintenance
  runs with `--report-note` to update `Maintenance Report.md` cleanly while retaining the note's creation date.

### Changed

- **`verify_consult` short-circuits always-relevant, demanded, and hard-rule notes** ([#349](https://github.com/CryptoJones/omind/issues/349)).
  Notes that are unconditionally relevant (git rules, notes containing `omind-rule`, guard-demanded notes,
  or `OMI_VERIFY_ALWAYS_RELEVANT` matches) bypass scoring, embedding cosine computations, and LLM tiebreaks,
  eliminating latency and unnecessary model calls during enforcement reads.

### Security

- **Dependency vulnerability remediation via `httpx2` and `pip` security floors** ([#350](https://github.com/CryptoJones/omind/issues/350)).
  Bumped `httpx2` floor to `>=2.12.0,<3.0` (upgrading `httpcore2` and `httpx2` to 2.12.0) and added `pip>=26.2`
  to dev dependencies, resolving 8 CVEs flagged by `pip-audit`.

## [9.3.0] - 2026-09-12

### Fixed

- **Verifier: reading a compiled hard-rule note is never off-topic** ([#335](https://github.com/CryptoJones/omind/issues/335)).
  With `OMI_VERIFY_REQUIRE=1`, an agent that read the git-rules note *before* being
  blocked (obeying early, after one earlier block) was judged off-topic against the
  pasted page text in its prompt, the gate re-closed, and the guard then demanded
  whatever note that page resembled — 51 blocks, 85 forced reads, 648K chars, a
  compaction every ~12 turns in the 2026-09-11 experiment. The git-rules note and any
  note carrying an `omind-rule` block are enforcement, not recall: their reads are
  always relevant, so the loop cannot start.

### Changed

- **SessionStart primes a session once** ([#336](https://github.com/CryptoJones/omind/issues/336)).
  Claude fires `SessionStart` with `source=resume` on every turn of a headless
  `claude -p --resume` loop, and omind re-sent the full priming capsule each time —
  about 5K chars per turn, ~590K chars per 100-turn session, most of omind's injected
  volume in the 2026-09-11 guard experiment. The transcript a resume replays already
  holds the capsule, so a resumed turn of a session omind has primed now emits nothing.
  `startup`, `clear` and `compact` always prime (the compaction summary drops it), a
  never-primed session primes on resume, and the per-session markers are reaped with
  the other state files.

## [9.2.1] - 2026-09-11

### Fixed

- **Guard: `git -C "<quoted path>" commit|push` is repo work again** ([#333](https://github.com/CryptoJones/omind/issues/333)).
  The repo-work classifier runs on the literal-blanked command (#317), so a quoted
  `-C "<path>"` arrived as `-C "       "` and the verb was never reached — and the
  freshness block message teaches exactly that quoted form. In a 100-turn Opus 5 session
  the guard demanded the rules note once, then was bypassed on 16-19 of the next 25
  repo mutations. The global-option value now accepts a blanked literal, including one
  embedded in `-c key="value"`; regression test pins the quoted, single-quoted and
  unquoted forms and keeps read-only `-C` commands non-sensitive.

## [9.2.0] - 2026-09-09

### Changed

- **The per-turn preflight hints instead of injecting** ([#321](https://github.com/CryptoJones/omind/issues/321)).
  omind pushed a guessed note into every turn's context window, framed as
  binding operator instruction, never removed, growing with the vault. On the
  author's own ledger that was **~3.4M tokens of unrequested recall across
  5,816 turns**, worst single session ~255K tokens, at roughly **25% precision**
  on live conversational turns. The failure was invisible by construction — no
  error, no bad exit code — and surfaced somewhere else entirely as *"the model
  has gotten worse in long sessions."* It was misdiagnosed for months as model
  degradation and came within a weekend of triggering an LLM-vendor switch.

  The vault was never the problem; 24MB of hard-won operational memory is an
  asset. The delivery mechanism was: **omind pushed when it should have let the
  agent pull.** The preflight now names its candidates in one line (~330 chars,
  hard-capped at 500) and stops — the body is fetched with `recall-note` when
  the turn actually needs it. Retrieval costs tokens only when it is useful;
  injection cost them always. On the reference vault, measured with the new
  `omind bench --precision`: median per-turn payload **3,239 → 334 chars**,
  ~16.5K tokens saved across 30 turns.

  Four supporting changes, all measurable:

  - *Framing.* #242 overcorrected. "STANDING OPERATOR INSTRUCTIONS", "not
    optional background", "the memory governs", "silence is not an override"
    are gone from the recall path — every turn was planting a fresh,
    maximally-salient, pre-defended competing system prompt about a topic the
    operator was usually not working on. The firm framing is kept for the small
    curated set that earns it: notes compiling an `omind-rule` block, which are
    exempt from every softening below because they are enforcement, not recall.
    `SessionStart` now says which capsules are curated instruction and which are
    dated background.
  - *Stale notes are never auto-injected.* A note announcing its own
    `SUPERSEDED` / `CORRECTION` / `PATH UPDATE` is named, not injected. Shipping
    facts, retractions and corrections in arbitrary order, each stamped "the
    memory governs", is a confabulation generator.
  - *Action items are stripped from injections.* An unchecked `- [ ]` reads as a
    task list assigned to the current turn. It is somebody else's TODO from
    another day.
  - *The session gets a budget, not just the turn.* Past 60,000 characters of
    cumulative omind context, automatic recall tapers to nothing. The telemetry
    to do this had been recorded since the beginning and nothing consumed it;
    `ai_usage.session_context_chars()` consumes it.

  `OMIND_PREFLIGHT=inject` restores the old push behavior; `off` silences the
  preflight entirely. `OMIND_PREFLIGHT_MIN_TERMS` defaults to **3** (was 2),
  which on the 30 labelled cases moves injection precision 60.7% → 69.6% by
  declining the turns where a single vocabulary coincidence carried the match.

### Added

- **`omind bench --precision`** — measures what the preflight would say unbidden
  on a labelled prompt set: how often it speaks, how often it is right, and what
  hint-versus-inject costs. `--quality` asks whether retrieval can *find* the
  right note; this asks whether it should have *spoken* at all.
- **`omind ai usage` reports injection shape** — median/p90/p99/max per-turn
  recall and the sessions carrying the most omind context, so a regression back
  to the context-rot regime is visible in one command instead of inferred from
  vibes about model quality.
- **`omind rules export`** — the compiled hard rules as Markdown for
  `CLAUDE.md`/`AGENTS.md`. A behavioral invariant sitting behind probabilistic
  retrieval is not a rule, it is a coin flip; the vault held three separate
  filings of one correction, which is the signature of a rule that never fires.

## [9.1.3] - 2026-09-09

### Fixed

- **The guard no longer judges a payload as command position**
  ([#317](https://github.com/CryptoJones/omind/issues/317)).
  `_is_repo_sensitive_action` searched for a git verb after *any* separator with
  no notion of where it executes, so the `&&` inside
  `ssh host 'cd /p && git commit ...'` made a commit on another machine look like
  local repo work. `_repo_root_for_action` then resolved the repo from the local
  cwd, which is what made it a correctness bug and not merely friction: the
  freshness fetch the operator was forced to run refreshed an *unrelated* repo,
  and the guard recorded the remote commit as having a fresh base — two round
  trips certifying nothing, and a false attestation at the end. The escalation
  tier had the same defect from the other side: a newline inside a heredoc body
  is not a separator either, so prose that merely *named* a wrapper was blocked
  as an invocation of it.

  One primitive fixes both. `policy.shell_code_text()` blanks every DATA region —
  a quoted string's body, and a heredoc body fed to anything that is not a shell —
  before any command-position test, so separators inside a payload stop counting
  as separators. Blanking is length-preserving, and `"$(...)"` / backticks inside
  a double-quoted string step back into code, so the mask cannot become a bypass.
  The local-repo classifiers and every `match="command"` rule now go through it
  (via a new `Rule.matches()`, shared by the hard-block loop, `guard explain`, and
  the Layer E detector).

  `_is_side_effect_action` deliberately keeps the raw text: it asks "does this
  carry a consequence", not "is this local repo work", and an
  `ssh box 'systemctl restart ...'` is a real side effect merely a remote one, so
  masking there would be a fail-open. Shell heredocs (`bash <<EOF`) keep their
  bodies for the same reason — `bash <<'EOF' ... sudo` still blocks.

## [9.1.2] - 2026-09-08

### Fixed

- **`self-update` no longer runs the post-update heal inside the outgoing
  interpreter** ([#315](https://github.com/CryptoJones/omind/issues/315)).
  Updating 8.10.1 -> 9.1.1 ended on `warning: re-provision failed (module
  'omind.filelock' has no attribute 'exclusive')`. By the time the heal ran,
  `uv tool install --force` had already swapped the package on disk, leaving a
  chimera process: modules imported at startup were the *outgoing* release,
  while `from omind.provision import ...` was read fresh off disk and was the
  *incoming* one — so new code called `filelock.exclusive()`, a function 8.10.1
  never had. No import order defuses that, and every release pairing mines a
  fresh version of it. The heal now re-enters a clean interpreter
  (`sys.executable -m omind self-update --heal`, a hidden flag that heals
  without spawning, so the recursion has a floor) and forwards the child's
  report; a failing child still degrades to the "run `omind setup` by hand"
  warning rather than failing the update.
- **`secret-output-guard.sh` gains the rules makemake had been carrying alone**
  ([#315](https://github.com/CryptoJones/omind/issues/315)). The hook on makemake
  was `root:wheel` + `chflags uchg` and had been hand-hardened on 2026-08-09, so
  every `omind setup` tried to overwrite it and failed — the shipped copy and the
  deployed one could never converge. Upstreamed instead of overwritten: five more
  key shapes (OpenRouter, Anthropic, OpenAI project, nostr, Mailgun) and a new
  rule 4 blocking reads of credential-bearing config files
  (`managed-agents*.json`, `global-agent-config.json`, `oauth_creds.json`,
  `.env`, `.netrc`, `.ssh/id_*`) whose stdout would reach the transcript. Rule 4
  came from two real leaks the value/keyword rules structurally could not see:
  the secret arrived in the OUTPUT, so no command text ever matched. Visibly
  redacting reads, reads redirected off the transcript, path-only operations
  (`ls`/`stat`/`find`) and the audited `OMI_SECRET_OK=1` override all stay
  allowed. One fix on top of the deployed version: the SSH rule's
  `id_[a-z]+(_[a-z0-9]+)?$` could not match the digits in `id_ed25519`, so it
  missed the most common modern key name.
- **The immutable-file hint now fires on macOS, and prints commands macOS has**
  ([#315](https://github.com/CryptoJones/omind/issues/315)). `provision.is_immutable`
  shelled to `lsattr`, which macOS does not ship, so on a hardened Mac it always
  answered False — and `omind setup` died on the bare `cannot write
  .../secret-output-guard.sh: [Errno 1] Operation not permitted` that
  `_immutable_hint` was written to replace. It now reads the BSD flags from
  `os.stat().st_flags` (`UF_IMMUTABLE`/`SF_IMMUTABLE`) before falling through to
  the Linux probe, and emits `chflags nouchg`/`chflags uchg` on darwin and the
  BSDs instead of a `chattr` their shells reject. The hint also warns that
  unlocking and re-running setup replaces the file with omind's copy — a locked
  hook is often locked *because* it was hand-edited.

## [9.1.1] - 2026-09-08

### Fixed

- **The consult gate no longer blocks Poolside's `exit` and `todo_action`
  control tools** ([#313](https://github.com/CryptoJones/omind/issues/313)).
  `pool exec` ends a run by calling its `exit` tool, so a gated `exit` was a
  gated "stop": a prompt that needed no other tool was denied at `exit` and the
  run aborted with `exit_tool_called: encountered unexpected error`. Claude
  Code's Stop hook was never gated; pool's equivalent now isn't either. Both
  tools join `ToolSearch` in `_GATE_EXEMPT_TOOLS`. Hard rules still apply to
  every tool; they match on command text, which these carry none of.

## [9.1.0] - 2026-09-08

### Added

- **Poolside gets OMI *enforcement*, not just OMI memory**
  ([#311](https://github.com/CryptoJones/omind/issues/311)). 9.0.0 wired
  Poolside's `pool` CLI for MCP memory only, on the belief that `pool` had no
  hook system (#304). It does: `pool` >= 1.0.16 runs Claude-shaped lifecycle
  hooks — `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `PreCompact`,
  `SessionStart` — declared under a `hooks:` key in `settings.yaml`, each a flat
  `{name, matcher, command, timeout}` entry, and documented at
  docs.poolside.ai/hooks. `omind setup --agent poolside` now mounts five of them
  next to the MCP registration: the hard-block guard on `PreToolUse`
  (`omind guard adapter --harness poolside`), the per-turn memory preflight on
  `UserPromptSubmit`, and the journal / verifier / accounting / loop guard /
  priming on `PostToolUse`, `Stop`, and `SessionStart`. A new `poolside`
  `HarnessSpec` (`CAP_HARD_BLOCK`, `FMT_POOLSIDE`) renders the snake_case
  `hook_specific_output.permission_decision: deny` that `pool` honours;
  `omind guard selftest` gains a `poolside` row, and
  `omind doctor --agent poolside` checks the hook wiring. Live-verified against
  pool 1.0.16: all six events fire, both deny paths (decision JSON and exit 2)
  drop the tool call, and the block reason reaches the model verbatim.
- **`--harness` on `omind hook` and `omind guard preflight`.** A harness's raw
  event is translated onto the Claude shape once, at the edge, and the reply is
  rendered in the harness's own shape (`omind.harness.translate_event`,
  `render_context`, `render_stop_block`), so the journal, verifier, accounting,
  and loop-guard bodies stay harness-agnostic. Poolside differs from Claude Code
  in four places, all handled there: MCP tools are `<server>__<tool>` with no
  `mcp__` prefix (the omi consult detectors would otherwise miss every vault read
  and the gate could never clear); the `shell` tool carries its command line as
  `tool_input.cmd`; `PostToolUse` carries `tool_output` text instead of
  `tool_response`; and `UserPromptSubmit` can arrive without `prompt` (it did
  under `pool exec`), in which case the user query is recovered from the
  session's `trajectory_path`.

### Fixed

- **The 9.0.0 "Known gap" note was wrong.** `pool` has a `hooks` settings key
  and honours a pre-tool deny; the ACP proxy proposed in #304 is not needed and
  that issue is closed in favour of #311.

## [9.0.1] - 2026-09-07

### Fixed
- **Tool error text survives mcp >= 2.1 (#294).** mcp 2.1.x hands the client a
  bare `Error executing tool <name>` for any exception that is not a deliberate
  `ToolError`, which hid every anticipated failure — a missing note, an unsafe
  name, a bad graph argument, and the stale-version conflict whose message is
  what tells an agent to re-read before writing. The server now re-raises those
  domain failures (`NoteError`, `NoteConflictError`, `ValueError`) as `ToolError`
  at the tool boundary; a real crash stays masked as the SDK intends. `uv.lock`
  moves to mcp 2.1.1 so a local run sees what CI sees.
- **Windows CI was broken, and #294 was hiding it**
  ([#306](https://github.com/CryptoJones/omind/issues/306)). With the mcp
  masking fixed, the matrix went green everywhere except both Windows jobs,
  which had been failing on their own all along. Two causes: `rollup_journals`
  locked each daily and then re-opened it by path to tally it — fine under
  POSIX `flock`, which is advisory, but `msvcrt.locking` is **mandatory**, so
  Windows answered `PermissionError` on the second open. It now reads through
  the descriptor it already holds, which also makes the tally count exactly the
  bytes the lock protects on every platform. And
  `test_resolve_finds_a_cli_outside_path` moved home with `HOME` alone, while
  `expanduser()` reads `USERPROFILE` on Windows — a test bug that the
  `_isolate_home` fixture already documents the fix for. The archive step also had to drop its locks first on Windows,
  which refuses to rename a file anyone still holds open ([WinError 32]); POSIX
  keeps them across the rename, where an open fd doesn't obstruct it.
- **Version lockstep only guarded two of the three files it claims**
  ([#307](https://github.com/CryptoJones/omind/issues/307)). `test_version_is_set`
  compared `__version__` against `pyproject.toml` and stopped there, so `uv.lock`
  drifted silently — 8.11.0 shipped with the lock still declaring 8.10.1. The test
  now parses the `omind` entry out of `uv.lock` too and names the remedy when it
  fails.

### Documentation

- Backfilled the `[8.10.0]` and `[8.10.1]` sections, which had existed only as
  GitHub release bodies while the changelog jumped from `[Unreleased]` to
  `[8.8.0]` ([#307](https://github.com/CryptoJones/omind/issues/307)).

## [9.0.0] - 2026-09-07

A flagship bump rather than a breaking one — nothing here changes an existing
API. omind gains its first new agent integration since Gemini, and its first
gate on its own contribution history.

### Added

- **Poolside (`pool` CLI) is a supported agent: `omind setup --agent poolside`**
  ([#302](https://github.com/CryptoJones/omind/issues/302)). Poolside's ACP
  client for the Laguna agent had no connection to omind in either direction —
  `pool mcp list` reported "No MCP servers configured", so a standing
  FlatlineRoundtable lane was running with no memory at all. A new
  `PoolsideProvisioner` registers the omi MCP server in
  `~/.config/poolside/settings.yaml` under `mcp_servers`, in the exact shape
  `pool mcp add` writes (flat `command` + `args`, no `type` key — confirmed
  against pool 1.0.16), merging in without disturbing the surrounding `pool:`
  and `agent_servers:` keys. `omind doctor --agent poolside` checks the wiring.
- **Commit attribution is enforced, not merely conventional**
  ([#303](https://github.com/CryptoJones/omind/issues/303)). Every commit must
  declare either `Co-authored-by:` or `No-agent: true`; silence now fails.
  `scripts/check-attribution.sh` backs both a `.githooks/commit-msg` hook (opt
  in with `git config core.hooksPath .githooks`) and a CI job on PRs, so local
  and CI enforcement cannot drift apart. Merge and revert commits are exempt; a
  Claude co-author missing its `Claude-Session:` trailer warns without failing.
  This exists because `v8.8.0..v8.10.1` contains five commits with no trailer at
  all, leaving 8.10.0 and 8.10.1 permanently unattributable — attribution is what
  let #300 be traced to its author in seconds.

### Fixed

- `uv.lock` had been left at `8.10.1` through the 8.11.0 release, breaking the
  version lockstep `CONTRIBUTING.md` requires; it is regenerated here. The test
  that guards lockstep only compares `__version__` against `pyproject.toml`, so
  the lock file drifted unnoticed.

### Known gap

- Poolside gets OMI *memory*, not OMI *enforcement*. `pool` exposes no pre-tool
  hook (no `hooks` settings key, no `pool hooks` command), so no `HarnessSpec` is
  registered for it — an entry nothing could call would claim coverage that does
  not exist. Hard-blocking needs a stdio ACP proxy on `agent_servers.command`,
  tracked in [#304](https://github.com/CryptoJones/omind/issues/304).

## [8.11.0] - 2026-09-07

### Changed

- **The graph view's repulsion is Barnes-Hut approximated, and no longer switches
  itself off on large vaults** ([#300](https://github.com/CryptoJones/omind/issues/300)).
  Repulsion was an O(n^2) all-pairs sum, so #129 capped it at
  `REPEL_LIMIT = 1800` nodes — past which it was skipped *entirely*. Springs and
  gravity still ran, so a big vault didn't merely lay out slower, it laid out
  wrong: with nothing pushing nodes apart everything collapsed toward the spring
  rest length and rendered as an unreadable ball. On a synthetic 2,500-node vault
  settled to rest, the radius of gyration was **29 with repulsion off vs 461 with
  it on** (median edge 55.9 vs 205.6). A quadtree now lets a distant clump act as
  one body at its centre of mass, which makes the same force O(n log n): the cap
  is deleted, every vault keeps its repulsion, and settling a 1,500-node graph got
  ~2x faster (1,260 ms -> 666 ms). Below the old cap the layout is statistically
  unchanged (median edge 174.0 -> 172.2, radius of gyration 400 -> 397), though
  the arrangement itself differs — it is a different, equally valid settle. The
  synchronous pre-settle budget, which also assumed O(n^2), was rescaled to match.
  This is d3-force's algorithm (theta = 0.9) and not its code: `graph.js` remains
  dependency-free at 336 lines, with no graph library added.

### Fixed — from the 2026-08-27 multi-agent review (35 findings, all fixed;
full report in `docs/reviews/2026-08-27-multi-agent-review.md`)

- **Enforcement:** `git push origin +main` (force refspec) no longer bypasses the
  public-main deny; `omind guard reset` is compliance-logged (`gate-reset`); a
  git-freshness grant is retracted when the fetch's PostToolUse outcome failed;
  the verifier prompt fences untrusted note material and parses verdicts by
  token (not substring); the compliance detector's Layer E uses the strict
  `policy.opt_in_satisfied` matcher; gate sentinels, re-close/off-topic
  counters, and `loop_guard.json` are locked read-modify-write.
- **Concurrency:** `omind txn prepare` fsyncs the transaction dir's parent;
  every small-state RMW (node.json minting, backup.json, harness settings.json,
  loop-guard, gate state) runs under a sibling-`.lock` flock
  (`filelock.exclusive`); `upsert_note` pins the version before reading
  existing fields (checkpoint retries, okf convert counts conflicts);
  consolidate's propose no longer has a fields/versions TOCTOU window;
  `.omi.lock` opens with `O_NOFOLLOW`.
- **Mesh:** purge tombstones capture the purge-time Rev and keep+report a note
  edited after the purge instead of destroying it; merge scalar
  last-writer-wins losses are tagged `merge-lww` in the vault.
- **Retrieval:** the index stores the encoder identity (name + embedding-space
  digest) and wipes on change; refresh backfills chunks missing vectors; `search()`
  runs under the index lock and blanket-fails open.
- **Agent surface:** `read-note` caps bodies (20k default, 65k hard) with a
  truncation marker; `edit-note` without a version token answers
  `concurrency: "unverified"`; tool descriptions document `include_archived`
  and supersession.
- **Ops:** self-update pins the resolved commit SHA (tag fallback when
  unresolvable) and gains `--rollback`; `mesh purge` requires `--yes` (TTY
  confirm otherwise); `mesh add-peer` redacts credentials in echoed URLs;
  transfer import skips `.obsidian/plugins/` and no longer leaks the absolute
  vault path in JSON exports; the web app rejects cross-site `Origin` headers;
  the ai-usage ledger rotates at 8 MiB; degraded unencrypted rsync backups
  write a persistent vault warning note; journal rollup holds per-file flocks
  across tally→rename so hook appends are never stranded.

## [8.10.1] - 2026-08-26

### Fixed

- **A model CLI installed outside a hook's PATH was reported as missing.**
  `resolve_model_backend` used `shutil.which`, which only sees the inherited
  PATH; hooks run in a non-login context where `~/.local/bin` is routinely
  absent, so an installed and authenticated CLI was invisible and omind
  reported "no backend available". It now falls back to the usual user-local
  bin dirs (`~/.local/bin`, uv tool shims, `~/bin`, `/opt/homebrew/bin`,
  `/usr/local/bin`). Two tests were patching a seam the code stopped using in
  #269 and so tested nothing; both retargeted.

## [8.10.0] - 2026-08-26

### Changed

- **The verifier is no longer Claude-only.** Both call paths did
  `shutil.which("claude")`, so on any box not running Claude Code the ambiguous
  relevance band had no adjudicator — it failed open silently, and `doctor`
  blamed a missing Claude binary on machines that were never going to have one.
  Backends now resolve in order (`claude -p --output-format json`, `agy -p`,
  `codex exec`), each invocation verified by running it. `OMI_MODEL_CLI` pins
  one by name and `OMI_MODEL_CMD` accepts any command line containing
  `{prompt}`, so a new harness needs no patch. The standalone `gemini` CLI is
  deliberately absent — it returns `IneligibleTierError` for individual
  accounts, which Google migrated to Antigravity (the `agy` entry).

### Added

- **`omi-model-http`** — a shim exposing any local model as a verifier backend.

_(These two releases shipped with their notes only in the GitHub release bodies;
backfilled 2026-09-07 from those, which are the authoritative record.)_

## [8.8.0]

### Added
- **DSH (DeepSeek Harness) agent support.** `omind setup --agent deepseek` wires
  the `omi` MCP server into DSH's home-level `cordis.patch.yml` and installs an
  `omind-guard.dsh.js` Cordis plugin that hard-blocks guarded tool calls at
  `tools/pre-execute`, resets the consult gate + injects proactive memory at
  `agent/pre-step` (turn boundaries), primes the session at
  `agent/session-start`, journals at `tools/post-execute`, and records the
  session stop at `agent/disposed`. The plugin is fail-open and exempts
  navigation/listing tools and scaffolding reads from the consult gate.
  `omind doctor --agent deepseek` verifies the MCP registration, guard plugin
  entry, and plugin file presence.

## [8.7.2] - 2026-08-15

### Fixed
- **Native Windows gets working Claude hooks (#259).** Setup registered the
  POSIX `.sh` adapters on Windows unverified. Now: the OMI-compliance guard
  and gate-reset register direct omind invocations (`guard adapter` /
  `guard preflight` — the pure-Python path the Codex harness already uses);
  the secret-output + fresh-base git guards run through `sh` when Git for
  Windows provides one and are skipped with a clear warning (and a doctor
  `tool:sh` check) when it doesn't; `fleet-sudo` and the dead `.sh` copies are
  no longer written on Windows; and CLI output is forced to UTF-8 on Windows,
  fixing the doctor mojibake under PowerShell 5.1.

## [8.7.1] - 2026-08-15

### Fixed
- **Windows: the Codex provisioner now recognizes its own hooks (#261).** The
  dedup/verify predicate substring-matched the literal `omind hook`, which the
  Windows launcher form `omind.EXE hook ...` never contains — so setup
  false-negatived its own SessionStart/PostToolUse entries and appended a
  duplicate pair on every re-run. All Codex and Hermes marker checks now share
  the Windows-tolerant `command_is_omind_hook` predicate from `hooks.py`
  (previously private to the Claude provisioner).
- **A missing claude CLI degrades setup instead of refusing it (#258).**
  `--dry-run` warned and previewed the full plan while the real run exited 1
  before doing anything. `claude` is now a soft prerequisite: the vault, seeds
  and hooks still provision, MCP registration/verification skip with a clear
  warning, and doctor flags the gap. Missing hard tools still abort.

## [8.7.0] - 2026-08-15

### Added
- **The turn preflight requires a minimum term overlap before injecting a
  memory (#255).** The proactive preflight injected the top-ranked note on
  *any* score > 0, so a one-word prompt ("retry") reliably pulled an
  unrelated note into every session, fleet-wide. A recalled note must now
  share at least 2 distinct meaningful task terms (stemmed, stopword-
  filtered — the same vocabulary as `overlap_score`) or it is treated as a
  miss: nothing injected, the consult gate auto-clears, and the decision is
  compliance-logged under `omi-gate-weak-match`. Tune with
  `OMIND_PREFLIGHT_MIN_TERMS` (`0` restores the old always-inject
  behavior); `OMI_GATE_MISS_STRICT=1` keeps strict mode. Gate-deny
  *suggestions* are unchanged.

### Fixed
- **mypy unbreak in `rules.py` (#256).** `data.get("when")` called twice
  defeated isinstance narrowing; bound once. No behavior change.

## [8.6.2] - 2026-08-14

### Fixed
- **The #240 branch condition judges the pushed refspec, not just the
  checked-out branch.** Caught live within an hour of 8.6.0: a tag push
  (`git push origin v8.6.1`) and a compound `git checkout -b X && git push -u
  origin X` were both denied by the public-main seed rule because HEAD was
  still `main` at evaluation time. `evaluate()` now parses explicit push
  refspecs — tags and `--tags` never match a branch condition, a named branch
  refspec is judged as its destination (so `git push origin main` denies from
  any checkout, which is stricter and correct), and only a bare `git push`
  falls back to the checked-out branch.

## [8.6.1] - 2026-08-14

### Security
- **cryptography 49.0.0 → 50.0.0**, clearing the open high-severity Dependabot
  alert (vulnerable range `>= 44.0.0, < 50.0.0`). Floor raised to
  `cryptography>=50.0.0,<51.0`; lockfile regenerated. Dependabot cannot open
  PRs against `uv.lock`, hence the manual bump.

## [8.6.0] - 2026-08-14

### Added
- **Machine-readable note rules compile into deterministic PreToolUse checks**
  (#240). Fenced ```` ```omind-rule ```` YAML blocks in vault notes (`id`,
  `tool`, `match` glob, `when: {repo_visibility, branch}`, `except_repos`,
  `action: deny|warn`, `message`) are parsed (cached per file mtime/size,
  invalid blocks skipped with a breadcrumb) and evaluated in
  `guard.check_action` before everything else — every rule a hook can decide
  never depends on model attention. The cryptojones.github.io exception was
  violated three times *while the governing note was force-recalled*; a
  ten-line deterministic check makes that class of recurrence impossible.
  Repo visibility via `gh repo view` (24h on-disk cache) **fails open** to
  unknown; `warn` and unknown-visibility hits log compliance decisions without
  blocking; every deny logs like any other hard rule. `omind rules list`
  prints the compiled table including skipped blocks. Ships one seed rule
  (deny direct `git push` on a public repo's checked-out main/master) that a
  vault note with the same `id` replaces to add exceptions; the repo-deletion
  incident class was already covered by `policy.SEED_RULES`.

## [8.5.0] - 2026-08-14

### Added
- **Sustained vault-write failures are now loud** (#243). One fleet machine
  lost every vault write for five days (macOS TCC `PermissionError`) with the
  only trace a breadcrumb log nobody reads, while sessions kept reading a
  silently stale vault. `omind doctor` gains a `vault_writes` check — fail at
  ≥5 `append_entry` failures in 24h (with a macOS Full-Disk-Access remediation
  hint on darwin) or on a direct write-probe failure, warn on 1–4 — and the
  SessionStart capsule opens with a "MEMORY WRITES ARE FAILING" banner driven
  by the same shared parser, so the agent itself reports the outage
  immediately. Banner reads at most the log's 64 KiB tail and never raises.
  Documented in `docs/troubleshooting.md`.

## [8.4.0] - 2026-08-14

### Added
- **Governing rule text now rides inside the guard's own block message**
  (#241). When repo work is blocked pending the git-rules consult, the deny
  carries the note's summary and leading excerpt (capped at 1,600 chars) under
  a "Governing memory (excerpt)" divider — an instruction adjacent to the
  action wins attention that one injected 200 turns earlier has lost. The
  demand sentence stays first and the recall ceremony still feeds consult
  telemetry; a missing note degrades to the bare demand.
- **Turn preflight surfaces a runner-up match.** `relevant_titles` now returns
  two; the second appears as "Also possibly relevant: [[title]] — summary"
  only (never a body), and is skipped on the economy profile.

### Changed
- **Action-shaped turns re-inject the full preflight excerpt.** The repeated-
  note summary-only downgrade now applies only to conversational turns; a turn
  matching git/push/commit/merge/deploy/release/sudo/rm/delete/publish/
  provision gets the full excerpt every time (#241).

## [8.3.2] - 2026-08-14

### Changed
- **Truncation markers are actionable, and a truncated read of a demanded note
  no longer satisfies the consult gate** (#239). The git-rules note's own
  recurrence log recorded three violations caused by an overriding exception
  living below the `recall-note` fold: the forced read "satisfied" the gate
  while the rule that mattered was cut off. The marker now names the note and
  the exact `recall-note {"name": …, "max_chars": …}` follow-up; a
  guard-demanded note that comes back truncated records as an incomplete
  consult that keeps the gate armed, with the fix printed verbatim.
  Deterministic un-wedge: a `truncated: false` read, a `section` drill-down, or
  a request at the 8,000-char API maximum always counts as complete, and
  ordinary reads of non-demanded notes are never touched.

## [8.3.1] - 2026-08-14

### Changed
- **Injected-memory framing no longer invites the model to discount it**
  (#242). The capsule header and the turn-preflight preamble both led with the
  "user instructions win" hedge, teaching the host model to read memory as an
  ignorable prior. Both now state what the content is first — standing operator
  instructions, to follow as if typed at session start — and keep the
  explicit-override clause with the clarification that silence is not an
  override. Text-only change; no behavior differences.

## [8.3.0] - 2026-08-14

### Changed
- **Priming notes are injected whole or not at all — the capsule no longer
  shreds them into preamble-only stubs** (#238). On the `economy` profile the
  4,000-char capsule was pro-rated across ~8 sections, so an 8k `Playbook.md`
  arrived as ~400 chars of "re-read these rules" with zero rules — the agent
  was then blamed for ignoring rules that were never in its context. The
  allocator now fits sections whole in priority order; an oversized note is
  replaced by a one-line stub naming the exact `recall-note` call (name and
  `max_chars`) to fetch it. `index.md` — a catalog, still useful partial — is
  the one section that may truncate mid-list.
- **The default expense profile is `balanced` (8k priming), not `economy`.**
  Two of three fleet machines were silently running 4k capsules because
  `economy` was the shipped default.

### Added
- **`Rules.md` as first-priority priming.** An optional operator-maintained
  note of imperative one-line rules, ordered before every other priming file so
  it is guaranteed to be injected whole on any profile (keep it under ~3,500
  chars).

## [8.2.7] - 2026-08-12

### Changed
- **A locked guard config reads as hardened, not broken.** 8.2.4 added a warning
  whenever `settings.json` or a managed hook carried `chattr +i`. Correct in
  substance, wrong as a permanent state: every properly-secured machine then
  showed a standing `[!]`, which is the always-on-about-nothing pattern that
  teaches people to skim past doctor output — the same failure as the 51% deny
  rate. The immutability of the config now appears as `[hardened: N config
  file(s) immutable]` on an otherwise-healthy check, and the clear/re-run/restore
  instructions are attached to a *real* finding instead, where they answer the
  question the reader actually has: the recommended `omind setup` cannot apply
  this repair until the flag is cleared.

## [8.2.6] - 2026-08-12

### Fixed
- **`omind setup` is idempotent when its guard entry is first in
  `settings.json`.** `ensure_guard_hook_installed` rebuilt the PreToolUse list
  as `kept + [desired]`, appending omind's entry, so with that entry already
  first — the shipped layout, guards ahead of the `*` matcher — the
  "did anything change?" comparison failed on ordering alone and setup always
  wanted to rewrite a file that was already correct. Harmless on an ordinary
  machine, where one write reorders and converges. On a hardened one it is not:
  `chattr +i` means that write can never land, so `omind setup` fails every time
  and every `self-update` reports a re-provision failure for a no-op change —
  an alarm that is always on, about nothing. The entry is now refreshed where it
  already sits, and is only appended when genuinely absent, so re-runs are true
  no-ops and a user's own PreToolUse hooks keep their positions.

## [8.2.5] - 2026-08-12

### Fixed
- **The immutable-file guidance now covers `settings.json`.** 8.2.4 wrapped only
  `_write_managed`, so managed hook scripts explained themselves while
  `settings.json` — written directly by the hook-installing steps, and the file
  a hardened machine actually locks — still died on a raw `PermissionError`.
  Locking a box down is what exposed it: setup failed with a traceback at the
  one file that matters most, which is exactly the silence 8.2.4 set out to end.
  Every provisioning write now goes through `write_or_explain`, and a test
  asserts no caller bypasses it, because fixing one call site is what caused
  this in the first place.

## [8.2.4] - 2026-08-11

### Fixed
- **The capability-question gate no longer stops legitimate work.** It counted
  every `Write`/`Edit`, every `cp`/`mv`/`touch`/`tee`, and any `>` redirect as a
  "side effect", so phrasing a request as "can you …" blocked ordinary tasks —
  `mkdir -p … && cp …` and a `sed -i` on a scratch HTML file were both denied on
  a real machine. It is now scoped to what a user cannot casually undo: reaching
  outside the box (`git push`, `gh pr/issue/release create`), restarting
  services (systemctl/service/kubectl/docker), destroying data (`rm`, `dd`,
  `truncate`), changing permissions (`chmod`, `chown`), and global agent-config
  edits. Local reversible work is the task itself, and it is still covered by
  the destructive deny-set and the consult gate. A gate that stops real work
  teaches people to route around it, which costs more safety than it buys.
- **`omind setup` explains an immutable file instead of dying on a traceback.**
  Hardened installs make the guard's own config root-owned + `chattr +i` so an
  agent cannot disable its own enforcement — a good control with one sharp edge:
  setup then failed with a raw `PermissionError` while `doctor` kept advising
  "run `omind setup`", a repair that could not possibly work. One machine ran
  months-stale hooks behind that silence. Setup now names the immutable file and
  prints the clear/re-run/restore sequence, and `doctor` warns that wiring
  cannot be repaired *before* recommending the command.

### Changed
- **The deny-rate warning counts refusals, not ceremonies.** `guard log` records
  a deny each time the consult gate or the fresh-base check asks the agent to do
  something first — prompts that are satisfied seconds later, after which the
  work proceeds. Counting them as blocked work put a real machine at "51%
  denied" when the true refusal rate was 5% (115 of 1120; the other 1005 were
  consult/fetch prompts). The two are now reported separately, so the headline
  number means "work the guard refused to let happen".

## [8.2.3] - 2026-08-11

### Fixed
- **The deny-rate warning no longer recommends a command that makes it worse.**
  8.2.1 added the warning and told the reader to "tune via `omind guard
  suggest`". That was wrong twice over: `guard suggest` is the hook's message
  generator, not a tuner, and the two commands that *are* the learning loop both
  tighten the gate — `guard learn` ADDS a deny rule, `guard escalate` promotes
  soft rules to hard. Anyone following that advice on an over-firing gate would
  have made it fire more. No single "tune it down" command exists, so the
  warning now stops pretending otherwise: inspect with `omind guard log`, review
  active rules with `omind guard policy`, and check semantic search is on, since
  the consult-gate share of denials is relevance-driven and the keyword path
  over-fires.

## [8.2.2] - 2026-08-11

### Fixed
- **`self-update` no longer drops installed extras.** `uv tool install --force
  --from <git ref> omind` installs the BARE package, so a machine running
  `omind[embed]` lost it on every update: semantic relevance silently reverted to
  the keyword path — no error, no failure, just ~20pp of recall@1 gone and a
  doctor warning nobody was watching for. The extras are now read back from uv's
  own receipt and reinstated via the PEP 508 `omind[embed] @ git+…` form.
  Fail-open: no receipt or no extras leaves the previous behaviour untouched.

### Changed
- **`guard suggest` says what it is.** It is the hook's message *generator*: it
  reads a hook event from stdin and prints `BLOCKED by omi-gate: …` to stdout for
  the adapter to emit. Run bare in a terminal it prints that same line as its
  normal output, which reads exactly as though the command had been refused —
  costing two wrong diagnoses before the mistake was spotted. The `--help` text
  and docstring now name it a generator and point at `guard learn` /
  `guard escalate` for the learning loop.

## [8.2.1] - 2026-08-11

### Fixed
- **Hooks are pinned to a canonical omind** (#229). Hook commands baked
  `shutil.which("omind")` into `settings.json` as an absolute path frozen at
  setup time, so whichever install happened to sit first on PATH captured the
  wiring permanently. On a dev box that was an editable checkout's venv:
  `omind self-update` upgraded `~/.local/bin` while all five hooks kept running
  a months-old build, silently, because the wiring still looked correct. They
  now resolve `~/.local/bin/omind` — on a `uv tool install` box a symlink uv
  retargets on every upgrade, so the pin is absolute (fires in a shell without
  `~/.local/bin` on PATH) *and* stable (an update never strands it). Applied to
  every harness, not just Claude Code, and `doctor` now fails on a
  non-canonical pin.
- **`recall-note` accepts a note title containing `/`** (#229). The guard names
  notes by title in its block messages, but `filename_for_title` strips `/`
  when writing, so the literal title was rejected as a path separator — the
  guard would block an action, demand a recall of
  "NEVER offer to end/pause the session …", and then refuse it. An impossible
  remediation loop affecting 73 of 831 notes on the vault that surfaced it.
  `safe_name` now falls back to the sanitized title when the note exists;
  traversal stays impossible and creates still fail loudly.
- **`self-update` re-provisions the wiring and warms the index** (#229). A
  release that changes a hook script, the MCP entry, or the skill previously
  landed only on machines where someone re-ran `omind setup` by hand. The index
  step is not a rebuild — opening it runs the existing `SCHEMA_VERSION`/model
  check, so a format migration is paid during the update the user is already
  waiting on instead of ambushing the next search. Both fail-open; opt out with
  the existing `OMIND_NO_AUTOHEAL`.
- **`guard pause` is capped at 4h** (#229). A pause is a work-burst window;
  past a few hours it is indistinguishable from disabling the gate and it
  silently masks doctor's enforcement check. One machine was found paused for
  185h. The paused state is now also banner-ed in every session's priming
  rather than living only in `guard status` output.

### Changed
- **`doctor` reports the compliance deny *rate*** (#229), warning above 25%.
  Raw counts hid the thing that matters: a gate denying one action in two has
  stopped carrying signal, and no amount of totals says so.

### Added
- **`docs/install-verification.md`** (#229) — an agent-executable acceptance
  matrix for a new install: ~70 rows across binary, wiring, hook behavior,
  guard policy, MCP surface, write path, retrieval, mesh, and scheduled work,
  each with a machine-checkable pass criterion. Behavioral, not by inspection —
  every deny-set row dry-runs through `guard explain`, so no destructive
  command ever executes and write tests go to a throwaway vault.

## [8.2.0] - 2026-08-11

### Added
- **Retrieval budget and score separation** (#224). `Hit.separation` surfaces the
  score gap to the next hit — a margin the ranker already computed and then
  discarded, leaving a caller unable to tell a clear winner from a coin flip
  between near-duplicates. Carried through to the `search-vault` payload.
  `SearchIndex.search_page(max_tokens=...)` bounds a page by estimated cost and
  emits it edge-first (best first, second-best last, weakest in the middle),
  and `SearchPage.next_cursor` makes continuing a deliberate act rather than
  something the caller has to remember. All opt-in: `search()` is unchanged.
- **Unwritten-work detector** (#221). Notices when a session did real work and
  recorded none of it, and says so on stderr at `Stop`. Reads omind's own
  journal — never a transcript — so it adds no ingest path. Deliberately hard to
  trigger: silent if anything was written, below 12 actions, or if the session
  only read. `OMIND_NO_UNWRITTEN=1` disables it.
- **Optional note scope** (#222). A `Scope:` metadata field plus a `scope=`
  filter on `OmiStore.search`, for narrowing retrieval in a flat namespace that
  `omind mesh` replicates to every peer. **Not a security boundary** — the note
  is still plain Markdown on disk. Unscoped notes always survive a filtered
  query, so an existing vault never goes invisible.

## [8.1.1] - 2026-08-02

### Fixed
- `omind doctor` printed the `pip install 'omind[embed]'` hint **twice** in the
  semantic-search warning: `embed.status()`'s reason already carries the install
  command for the common cause, and 8.1.0 appended it unconditionally. Found by
  running `doctor` on a real Windows install rather than reading the code.

## [8.1.0] - 2026-08-02

### Changed
- **`omind doctor` no longer reports a degraded search as healthy.**
  `semantic search: off (keyword path)` was severity `ok` — a green tick. On a
  real 784-note vault, turning the semantic leg on moved **recall@1 from 40% to
  60% and MRR from 0.42 to 0.64**, so the tick was reporting "materially worse
  recall than you could have" as fine. It is now a warning that names the fix
  (`pip install 'omind[embed]'`). Same failure shape as an index that silently
  stopped updating: the honest signal existed and did not read as a problem.
- **The retrieval eval set went from 5 labelled cases to 30.** Five sounds
  adequate until you notice each case is worth 20 percentage points: a change
  that genuinely improved recall by 10% could not register at all — and did not.
  The contextual-prefix experiment ([#193](https://github.com/CryptoJones/omind/issues/193))
  scored *identically* on five cases while individual ranks moved underneath.
  Five cases cannot distinguish "no effect" from "an effect this instrument
  cannot see."

  Queries are phrased the way an agent actually asks and deliberately avoid
  echoing their target's title words, so no case is winnable by literal title
  matching. They were authored from note contents *before* anything was
  measured. Baseline on the reference vault: **recall@1 60.0%, recall@5 83.3%,
  MRR 0.704** — note recall@5 is far higher than the 5-case set implied (60%),
  which is the underpowering made visible.

  Two known misses are kept rather than relabelled: one where a near-duplicate
  note outranks the target (a *vault* problem, which `consolidate` and
  `graph frontier` exist to find), and one genuine retrieval gap where the note
  says "production-grade, hardened, fault-tolerant" and the query says "quality
  bar" — no lexical overlap, and the semantic leg does not bridge it.

### Fixed
- **`compliance.py` leaves a breadcrumb when it swallows an error.** Every
  failure path returned silently so the guard hook can never raise into the
  agent — correct, but it made "the compliance log is being written" and "every
  write has failed for a week" look identical from outside. That is exactly how
  the Windows rotation bug ([#202](https://github.com/CryptoJones/omind/issues/202))
  hid for a full release: a `PermissionError` absorbed by a bare
  `except OSError: return`, with nothing anywhere to read. Failures now route to
  the size-capped hook failure log that `omind doctor` already reads. A missing
  log on a fresh machine is still silent, because that one is not a failure.

### Added
- **`Transaction.remove()` — journaled, recoverable deletion.** The journal
  could only express writes, so a multi-note operation that *moves* notes could
  journal half of what it did. (The `_Entry` docstring claimed `None` meant
  "delete on rollback"; the field was typed `str` and nothing implemented it.
  The docstring is now true rather than deleted.)

### Fixed
- **`omind migrate` no longer loses a day of journal entries to a crash**
  ([#194](https://github.com/CryptoJones/omind/issues/194) follow-up).
  `migrate_journals` appended a stray journal's bullets to the relocated note
  and then unlinked the stray. Between those two steps the entries existed in
  exactly one place, and a crash there lost them outright with no way back. The
  whole migration is now one journaled transaction.
- **The git merge driver writes atomically.** It used `write_text`, which
  truncates in place, so an interrupted merge left a **torn note** *and* an exit
  code git reads as success — the note is then committed and syncs to every
  peer. It is deliberately *not* a transaction: git hands the driver exactly one
  file (`%A`), so there is no multi-note window to roll back, and saying so in
  the code is more useful than wrapping it in machinery it doesn't need.
- **Notes are written with LF on every platform.** `store._atomic_write` and
  `paths.atomic_write_text` opened in text mode with the default newline
  translation, so the same note was written as LF on POSIX and CRLF on Windows —
  and nothing in the code could see the difference, because reads translate
  back. **Four bugs came out of that one property**, every one of them passing a
  green Linux run and failing only on the Windows legs: the compliance log's
  rotation ([#202](https://github.com/CryptoJones/omind/issues/202)), and both
  halves of the transaction journal — identity hashes that never matched what
  had just been written, and pre-image restores that grew a blank line on each
  rollback.

  An explicit `newline="\n"` makes the bytes identical everywhere, which also
  makes note digests, mesh merges, and git diffs platform-stable. It matters
  most in `paths.atomic_write_text`, which writes `omi-guard.sh` — a shell
  script whose shebang ends `\r\n` is not a shell script. Existing CRLF files
  keep their bytes until something rewrites them.

## [8.0.0] - 2026-08-02

### Added
- **Journaled multi-note transactions and `omind recover`**
  ([#194](https://github.com/CryptoJones/omind/issues/194)). Multi-file updates
  cannot be truly atomic on the filesystems omind runs on, and this does not
  pretend otherwise. It provides the contract that *can* be kept: every target's
  pre-image is captured and fsynced before the first write, the writes go
  through the store's existing atomic per-file replace, a commit record marks
  the point of no return, and an interrupted run is rolled back deterministically.

  omind had the first half of this already — same-dir temp + `os.replace`, an
  advisory write lock, version preconditions — and no journal, so an interrupted
  multi-note operation left partial state with no recovery path.
  `store.create_and_disable_sources` (the `omind consolidate --apply` write path)
  conceded it in its own docstring: *"a process crash can still leave extra
  recoverable copies."* That fails toward keeping data, but a human still had to
  notice and reconcile by hand.

  `omind recover` rolls back anything that did not reach its commit record, and
  is a no-op on a clean journal. `--dry-run` reports without touching the vault.

  **Recovery refuses to clobber a later edit.** A pre-image is restored only when
  the file still holds either that pre-image (nothing to do) or exactly the bytes
  the interrupted run intended to write (ours to undo). Anything else means
  someone edited the note after the crash — newer information than the pre-image
  — so it is reported as a conflict, left alone, and its journal is kept for
  inspection. `omind recover` exits 1 when that happens. Blind rollback would be
  data loss wearing recovery's clothes.

  An in-process failure rolls itself back, so `create_and_disable_sources` needs
  no manual `recover` at all; the journal is for the case where the process dies.

  Pre-images are restored **byte for byte**, through a binary atomic write
  rather than the store's text-mode one. Routing them through a text writer
  re-translates line endings: on Windows a `b"old A\r\n"` pre-image came back as
  `b"old A\r\r\n"`, so every rollback silently grew a blank line in the note it
  was restoring.

  Content identity is hashed over line-ending-normalized text, not raw bytes.
  `_atomic_write` writes in text mode, so on Windows every `\n` reaches the disk
  as `\r\n` — hashing bytes meant a file never matched what had just been written
  to it, every note read as a foreign edit, and recovery rolled back *nothing*.
  Both Windows CI legs caught it before merge.

  Journals live in the state dir, never the vault: they describe this machine's
  interrupted filesystem work, are meaningless to a mesh peer, and must not
  replicate (invariant 1).

  Deliberately not copied from the source design: its `approved_plan_sha256`
  handshake, which would put a hash-copying step in front of routine memory
  writes. `consolidate` keeps plan/apply; everything else just gets the journal.

### Changed
- `AGENTS.md` gains invariant 3: any new operation writing several notes must
  journal through `txn.Transaction` under `store.write_lock()`, or it
  reintroduces the gap `omind recover` exists to close.

## [7.0.0] - 2026-08-02

_The last of the 2026-08-01 review and 2026-08-02 comparison backlogs, released
together rather than as another run of point versions._

### Changed
- The FTS5 `snippet()` call names its column through `_FTS_TEXT_COLUMN` instead
  of a bare `3`. `snippet()` takes a column *number*, so inserting any column
  before `text` silently re-points every excerpt at the wrong column rather than
  erroring — which is exactly what happened while evaluating
  [#193](https://github.com/CryptoJones/omind/issues/193) (declined; see
  `BACKLOG.md`). The experiment was reverted; this guardrail is worth keeping.

### Fixed
- **A `SCHEMA_VERSION` bump that adds a column no longer wedges an existing
  search index** ([#210](https://github.com/CryptoJones/omind/issues/210)).
  `_wipe` cleared the index with `DELETE FROM`, rows only — but `_SCHEMA` is
  entirely `CREATE TABLE IF NOT EXISTS` and runs *before* the wipe, so on an
  existing index file the **old column shape survived**. 6.6.0 added two columns
  to `notes` and bumped the schema 4 → 5, after which every ingest INSERT failed
  with `no such column: confidence`, `refresh()` and `search()` returned `None`
  on every call, and the only repair was a manual `omind reindex --rebuild`.

  Quiet by construction: retrieval fell back to the pre-index substring scan
  (invariant 2 held), so the symptom was silently worse recall rather than an
  error. Measured on a live 784-note vault: **recall@1 0% wedged → 60% rebuilt**,
  MRR **0.00 → 0.64**. `_wipe` now drops the tables and re-runs `_SCHEMA`.

  Latent since `SCHEMA_VERSION` was introduced — earlier bumps happened to be
  shape-compatible. `SCHEMA_VERSION` promised a migration it never performed,
  and nothing tested the upgrade path from a previous shape; now something does.
- **One failing `PostToolUse` side effect no longer cancels the rest**
  ([#204](https://github.com/CryptoJones/omind/issues/204), found while writing
  the #189 test). `hooks.run_hook` ran four independent subsystems — the loop
  guard, token accounting, the Layer E violation detector, and the Layer C
  consult verifier — inside a **single** `try/except`. A failure in the first,
  which is token accounting, the most fragile and least important of the four,
  silently skipped the enforcement detector and the verifier behind it. The hook
  still returned 0, by design, so the only trace was an unlabelled breadcrumb.

  Each side effect now runs isolated through `hooks._best_effort`, which records
  a breadcrumb naming *which* one failed — so `hook-failures.log` distinguishes
  "it ran and failed" from "it never ran". The `Stop` branch had the same shape,
  where a transcript-parsing failure meant the loop guard was never consulted;
  it is isolated too.

## [6.6.0] - 2026-08-02

### Added
- **Two optional provenance fields on a note: `Confidence:` and
  `Conflicts with:`** ([#195](https://github.com/CryptoJones/omind/issues/195)).
  Until now a note could express exactly one provenance fact — "this replaced
  that", via `Supersedes:`. That is a *clean ordered replacement*. Real recall
  failures are messier: two notes that disagree, neither reviewed, and the agent
  trusts whichever one the ranker happened to surface first. There was no way to
  say "these disagree" or "this was never verified".

  - `Confidence: high|medium|low` — absent means unknown, which is every note
    that already exists. An unrecognised value is dropped rather than raising:
    it arrives from hand-edited Markdown and from mesh peers running older code,
    and a typo in one note must never make that note unreadable.
  - `Conflicts with: [[Other]]` — **symmetric in effect even when only one side
    declares it.** The point of the field is that the agent sees the
    disagreement, so whichever note retrieval surfaces carries the warning.

  Both round-trip through Markdown, the CLI (`omind note --confidence`,
  `--conflicts-with`), MCP (`create-note`, `edit-note`), and the mesh merge
  driver, exactly as `Supersedes:` does. A partial edit no longer clears them.

- `recall-note` returns `confidence`, `conflicts_with`, and a `warning` naming
  the other note — emitted **only** when the note declares them, so a note
  without these fields costs the same tokens it did before. `search-vault` hits
  carry both fields.

- `omind lint` reports `conflict-broken` (a conflict pointing at no note) and
  `conflict-one-sided` (the other side never acknowledged it) — retrieval treats
  a one-sided claim as binding on both notes, so lint says so out loud.

### Changed
- Ranking: `Confidence: low` applies a gentle 0.8 penalty, so a comparable
  verified note wins a tie. Deliberately nothing like the 0.35 superseded
  penalty — low confidence is not obsolescence, and a hedged memory is still
  worth recalling. Conflicts do **not** affect ranking at all: the point is to
  show the disagreement, not to pick a winner.
- Search index schema → v5 (the two new columns). The index rebuilds itself
  automatically on first use; no action needed.

## [6.5.0] - 2026-08-02

### Added
- **Frontier scoring: `omind graph frontier` and `graph(op="frontier")`**
  ([#197](https://github.com/CryptoJones/omind/issues/197)). Every existing graph
  op answers a structural yes/no question — is this note connected, is that link
  broken, how big is the graph. None answered the *ranking* question: of
  everything in the vault, what should be worked on next?

  `(out_degree - in_degree) * 0.5 ** (days_since_updated / 30)`. A high score
  means the note points at many things, few point at it, and it was touched
  recently — memory is accumulating there and consolidation has not caught up. A
  negative score is a hub the vault has already absorbed. An *orphan* is
  disconnected; a *frontier* note is connected but **unabsorbed**, which is the
  more actionable state.

  Complements `omind consolidate`, which finds merge candidates by similarity:
  this finds them by structure, catching "this note has sprawled outward for
  weeks" rather than "these two notes say the same thing". Read-only, with no
  write path by design. Machine-written notes (journals, worklogs, checkpoints)
  are excluded by default — they link outward at everything by construction and
  would otherwise fill the entire ranking — with `--include-generated` to see
  them. Costs no new scan or state: the `links` table was already built.

### Changed
- The search index's note rows carry `mtime_ns` (already stored in the `notes`
  table, previously not surfaced), which is what the recency decay reads.

## [6.4.0] - 2026-08-02

### Added
- **`docs/serve.md` — the `omind serve` risk model**
  ([#190](https://github.com/CryptoJones/omind/issues/190)). The fact that the
  web API is unauthenticated and destructive was stated only in a transient
  stderr warning printed for a *non-localhost* bind — which the default, correct,
  localhost user never sees. The person who needs it is the one about to move
  the port. The page enumerates every route an unauthenticated caller can reach,
  what already protects you (localhost bind, `Host` allowlist and why DNS
  rebinding makes it matter, `safe_name`, no CORS), how to expose the port
  safely if you must, and what to check if it was exposed — including that a
  poisoned note replicates to the rest of the mesh on the next sync.
- `omind serve --help` now carries the same warning, as does the subcommand
  listing, the `omind.web.app` module docstring, and the README entry. A
  startup line points at the doc on every run, not just on a risky bind.

### Changed
- Two tests keep this honest: one asserts the risk statement is present in
  `--help`, and one fails if a new destructive `/api/` route is added to
  `web/app.py` without being documented in `docs/serve.md`.

## [6.3.0] - 2026-08-02

### Added
- **A regression test pinning the `PostToolUse` hook's wiring**
  ([#189](https://github.com/CryptoJones/omind/issues/189)). `run_hook` swallows
  everything so the agent is never blocked, which means a dropped call in that
  branch fails *silently* — enforcement and accounting just stop happening, with
  no exception and exit code 0. The compliance detector's wiring was covered only
  indirectly, through a test that depends on a seed policy rule still matching;
  `ai_usage.record_mcp_response` and `verify.verify_consult` were not covered at
  all. One spy test now pins all four side effects independently of policy content.
- A second test documents — and marks `KNOWN` against
  [#204](https://github.com/CryptoJones/omind/issues/204) — that those four side
  effects share one `try/except`, so a failure in the first silently cancels the
  rest, including the violation detector.

## [6.2.0] - 2026-08-02

### Security
- **The append-only hot-path writers no longer follow a symlink at their target
  path** ([#187](https://github.com/CryptoJones/omind/issues/187)). The journal
  (`hooks.append_entry`), the compliance log (`compliance.log_event`), and the
  AI-usage log (`ai_usage.log_event`) each resolved their path and *then* locked
  the resulting fd, leaving a window in which a symlink swapped in at that path
  would redirect the append. They now open with `O_NOFOLLOW`, which closes it —
  the same property the store already had from its lockfile discipline. Not
  exploitable on a single-user box (these paths live under the user's own state
  dir and vault); this is defense-in-depth parity.

### Changed
- The three writers above shared one hand-copied open → lock → write → unlock →
  close sequence. That is now a single `filelock.append_locked` context manager,
  so the discipline has one definition instead of three. Log files it creates
  are `0o600`, matching what `tempfile.mkstemp` already gave every note the
  store writes; the journal's were `0o644` before.

## [6.1.0] - 2026-08-02

### Performance
- **The compliance log is parsed once per change instead of once per caller**
  ([#188](https://github.com/CryptoJones/omind/issues/188)). `read_events()`
  re-read and re-parsed the entire append-only log on every call, and several
  callers ask for the same events inside one command — `summary()` parsed twice
  (totals, then per-rule counts) and `omind doctor` parsed again to print recent
  entries. The parse is now memoized against the log's `(mtime_ns, size)`, so
  any writer — this process or another — invalidates it, and
  `recidivism_counts()` accepts an already-read list.

### Added
- **The compliance log rotates at 8 MiB** (`compliance.jsonl.1`), which it never
  did before, unlike `hook-failures.log`. Rotation must not lose history —
  recidivism counts drive rule escalation — so readers span the archive and the
  live file, and the rename happens under the same write lock, meaning a
  concurrent writer holding the old inode appends into the archive rather than
  losing its record.

## [6.0.0] - 2026-08-02

### Performance
- **The search weighting passes no longer re-scan the whole index on every
  query** ([#186](https://github.com/CryptoJones/omind/issues/186)). `_owners`,
  `_weight_generated`, and `_weight_superseded` each rebuilt their maps from a
  full `chunks`/`notes` scan per call, so query latency grew with vault size
  rather than with the fused candidate set. They now share one map built once
  per index `generation` and cached per process — the same invalidation contract
  the packed vector matrix already used, so an external write still takes effect
  on the next refresh.

### Changed
- **Adopt MCP revision `2026-07-28` (the stateless revision) by moving to the
  `mcp` 2.x SDK** (`mcp>=2.0.0,<3.0`; the previous `<2.0` cap did its job and
  held the fleet at 1.x until this was reviewed). `FastMCP` is now `MCPServer`;
  the tool decorators and every tool's behaviour are unchanged, and a v2 server
  still serves 2025-era clients from the same process, so existing MCP clients
  keep working. Verified green against `mcp-conformance` 0.2.0 (17 contracts).

### Fixed
- **The `omind node` stdio transport went silent under the 2.x SDK.** Our
  fd-readiness transport parsed lines with
  `mcp.types.JSONRPCMessage.model_validate_json`, but in 2.x `JSONRPCMessage` is
  a plain union alias with no such method; the resulting `AttributeError` was
  swallowed into the read stream and every request hung until timeout. It now
  parses through the SDK's `jsonrpc_message_adapter`, matching the SDK's own
  stdio transport.
- The same transport serialized replies with `exclude_none=True`; switched to
  `exclude_unset=True` (what the SDK's transport uses), which is what keeps the
  2026-07-28 envelope fields — `resultType`, `ttlMs`, `cacheScope` — on the wire.

### Removed
- Remove the deprecated `graph-path`, `graph-orphans`, `graph-dangling`, and
  `graph-stats` MCP compatibility aliases after the 5.0 bridge release. Use the
  unified `graph(op=path|orphans|dangling|stats)` tool; `graph-neighbors` stays.

### Changed
- `omind bench` now reports the exposed MCP tool count and serialized schema
  token estimate so future surface changes remain measurable.
- **A genuine preflight miss auto-clears the per-turn gate instead of forcing a
  manual consult.** Previously, when `retrieve.relevant_titles` found nothing
  relevant to the turn's task, the gate stayed armed and demanded a
  `search-vault` + `recall-note` round trip anyway — reading a note that is, by
  construction, not relevant to the task, purely to satisfy the gate. That's
  the "read any note to dodge the gate" failure the relevance mapping was built
  to prevent, reappearing one layer up whenever the vault has nothing on-topic.
  A miss (vault searched, task non-empty, nothing scored) now clears the gate
  for that turn instead, saving the forced round trip; the auto-clear is always
  logged to the compliance log (`rule_id=omi-gate-no-match`), never silent. An
  *empty* task (nothing captured to search with) still leaves the gate armed —
  that's "we never looked," not "we looked and found nothing." Opt back into
  the old strict behavior with `OMI_GATE_MISS_STRICT=1`.

## [5.0.0] - 2026-07-27

### Added
- **A derived hybrid search index (`omind.searchindex`).** One SQLite file per
  vault, in the state dir, holding FTS5/BM25 over heading-split chunks, quantized
  int8 chunk embeddings, and the resolved `[[wikilink]]` graph. Queries fuse
  a keyword leg, a semantic leg, and a weak recency leg with Reciprocal Rank
  Fusion. Notes remain the source of truth; the index is disposable, machine-local,
  never committed and never mesh-synced, and refreshes only the notes whose bytes
  changed. On a 744-note vault: search 268 ms → 18 ms, full build 1.5 s,
  incremental refresh 5 ms. See `docs/retrieval.md`.
- `omind bench` — measures index build/refresh, search latency (indexed *and*
  pre-index scan), capsule size, and the token cost of the listing payload, so
  retrieval performance is observed rather than asserted.
- `omind bench --quality` evaluates a labelled query set and reports recall@1,
  recall@5, and mean reciprocal rank (MRR), including skipped targets and misses.
- `omind search --explain` prints the fused score and per-leg ranks behind each
  hit; `omind reindex` gained `--index-only` and `--rebuild`.
- `OMI_INDEX_DISABLE=1` turns the index off and restores the scanning search path.
- `omind doctor` reports FTS5 and semantic-search availability, the search
  index's size and age, and stale, corrupt, or incompatible index files with the
  `omind reindex --rebuild` repair command.
- `omind consolidate` writes near-duplicate merge proposals and editable drafts
  to machine-local state without changing the vault. `--apply PLAN_ID` creates
  the reviewed note through OmiStore and archives both sources only after their
  versions are revalidated.
- The unified MCP `graph` tool selects `path`, `orphans`, `dangling`, or `stats`
  with an `op` argument; list operations retain bounded pagination.

### Changed
- `graph-path`, `graph-orphans`, `graph-dangling`, and `graph-stats` remain as
  deprecated compatibility aliases for one release while fleet clients migrate
  to `graph`; their removal is tracked in #181.
- Hybrid-index reads within the same one-second burst reuse the last successful
  refresh instead of statting every note again. OmiStore writes invalidate the
  throttle immediately through the vault's write signal.
- Auto-generated journal, worklog, checkpoint, and rollup notes receive a modest
  retrieval-score penalty, so equally relevant hand-curated memories rank first
  without hiding the generated record.
- The fused retrieval top 20 are locally reranked against the whole matched
  chunk body, reducing weak metadata/one-word matches in the result tail. The
  bounded pass uses the existing embedding backend and fails open to RRF.
- Retrieval scope now follows query complexity: one-word lookups use fewer
  candidates, hits, and excerpt characters; multi-hop questions receive a
  larger search and context budget.
- Stored chunk embeddings are symmetrically quantized to int8 with per-vector
  scales, shrinking the derived index; residual quantization error breaks ties
  between effectively equal cosine scores.
- Notes can declare `Supersedes:` and `Superseded by:` metadata through
  Markdown, CLI, or MCP. Superseded facts remain searchable history but rank
  below current notes; mesh merges preserve the validity relationship.
- `omind lint` now reads top-level note/link state from the search index,
  including a fence-stripped link view that preserves the no-false-code-link
  rule. Near-duplicate detection uses mean chunk-vector similarity, with the
  original title-Jaccard pass retained as the no-embedding fallback.
- Actual note reads update machine-local access frequency/recency state.
  SessionStart promotes at most three recently/frequently recalled notes into a
  bounded dynamic core and ages them out after 90 days. Generated, archived,
  credential-looking, missing, and unsafe notes are excluded.
- **Search is relevance-ranked, not substring-filtered.** `store.search` (and so
  `search-vault`, the web UI, and `omind search`) previously read and parsed every
  note on every query to run `needle in haystack`, then sorted the hits by *date*.
  A natural-language question with no literal substring returned nothing at all.
  Results now come back best-first with the matched excerpt attached, and a
  multi-term query ranks partial matches instead of dropping them.
- **Every list-shaped MCP tool is paged** (`limit`, `offset`, `total`,
  `has_more`): `list-notes`, `backlinks`, `list-tags`, `graph-neighbors`,
  `graph-orphans`, `graph-dangling`. `list-notes` was unbounded and returned
  ~90,800 tokens in a single tool result on a 744-note vault; one page is ~3,100.
- **`read-note` returns one representation, not two.** It sent every note body
  through the context twice (`raw` *and* `fields`); it now takes
  `representation="fields"|"raw"` and defaults to parsed fields.
- `store.backlinks` and `omind.graph` are served from the index's link table
  instead of each running their own full-vault scan.
- The gate/nudge suggestion path (`retrieve.relevant_titles`, called on every
  user prompt) queries the index instead of building two full vault listings.

### Removed
- `omind.vectorindex`. Its metadata-only embeddings (title + summary + tags, so a
  fact in `## Details` was unreachable), JSON float-list storage, refresh-on-every-
  query, and pure-Python cosine loop are superseded by the chunk vectors in
  `omind.searchindex`; `nearest()` (the create-note dedup hint) moved across.

### Fixed
- Restore note parsing and strict typing in the hybrid search index after the
  cyclic-import remediation removed required runtime references.

## [4.2.3] - 2026-07-21

### Fixed
- Upgrade both CodeQL workflow actions together to 4.37.1, avoiding the
  incompatible split-version runs produced by separate Dependabot pull requests.
- Group GitHub Actions updates in Dependabot so coupled action components remain
  on the same version in future upgrades.

## [4.2.2] - 2026-07-20

### Changed
- **Narrowed the repository freshness gate to `git commit` only.** Previously any
  repo-sensitive action (edit, test, push, review-read) demanded a same-turn
  fetch; now only a commit does — that is the moment a stale local base is
  actually recorded. Edits, tests, pushes, and reads still require the git-rules
  consult, but no longer a fetch. (`repo-work-fresh-base` now fires solely on a
  `git commit`.)

### Fixed
- Corrected the git-freshness block message. Its worked example
  (`git fetch … && git commit …`) could never satisfy the check: a command that
  also contains the commit is not a freshness command, so it records nothing and
  the commit stays blocked. The message now tells the agent to run a standalone
  literal-path fetch as its own command first, then commit as a separate command,
  and spells out that any non-git-read step (even `&& echo`) disqualifies the
  fetch and that freshness resets each turn.

## [4.2.1] - 2026-07-19

### Fixed
- Explicitly waive the repository freshness check when neither the working directory nor the action target is inside a Git repository.

## [4.2.0] - 2026-07-18

### Added
- **Live `/omind help` backed by the installed command tree.** The `omi` MCP
  server now exposes a `help` tool generated directly from argparse, while the
  CLI provides the same source through `omind help [command path]`. A packaged,
  validated `omind` skill is installed for Claude Code and Codex and routes
  `/omind help`/`$omind` requests to that live tool instead of embedding syntax
  that can drift.
- **Token-efficient MCP recall.** `recall-note` returns one bounded memory
  representation (optionally one Markdown section) instead of the raw-plus-
  parsed duplication required for editing. `search-vault` defaults to five
  results and supports bounded pagination; `read-note` remains the raw editing
  contract.
- **Proactive turn-time memory injection.** Claude `UserPromptSubmit` and Hermes
  `pre_llm_call` now deterministically recall one relevant compact memory before
  the model acts, satisfying the ordinary consult gate without requiring a
  lower-capability model to recover from a `PreToolUse` error. Unchanged notes
  are deduplicated to their summary for the rest of the session.

### Changed
- **Economy is now the safe default.** Profiles are named `economy`, `balanced`,
  and `full`, with hard SessionStart/preflight limits of 4k/1.5k, 8k/2.5k, and
  24k/4k characters. Economy and balanced use deterministic verification;
  optional verifier/checkpoint model calls are full-only. Legacy
  `high`/`medium`/`low` settings map to economy/balanced/full.
- **SessionStart is a compact capsule, not a vault dump.** It keeps standing
  directives, recent-memory titles, concise identity/workflow/operator rules,
  and only a cwd-matched project handoff. Full notes and auto-journal trails are
  recalled on demand and every profile is hard-bounded.
- **Actionable guard failures.** Soft-gate and repo-rule blocks now identify the
  exact MCP operation and arguments to call next. The ordinary gate is normally
  satisfied by proactive preflight; rule-specific hard prerequisites remain
  independent and cannot be bypassed by a general recall.
- **Codex receives the complete help/accounting integration.** Setup installs
  the packaged skill plus a trusted `PostToolUse` hook alongside MCP, guard,
  SessionStart, and AGENTS bootstrap wiring; doctor verifies both additions.

### Fixed
- **OMI attribution includes the traffic users actually see.** The privacy-safe
  ledger now counts compact recalls and serialized OMI MCP responses, snapshots
  numeric Claude session usage at Stop, includes cache reads/writes in both
  provider traffic and the OMI-share denominator, and reports average priming.
  No prompt, response, note body, message ID, or credential is retained.
- Add the HTTPX2 development dependency preferred by Starlette 1.2's TestClient,
  keeping the web test suite on its supported client implementation.

### Security
- Refresh the locked MCP, Starlette, cryptography, msgpack, and
  pydantic-settings dependency set to advisory-fixed compatible releases; the
  4.2.0 release environment passes `pip-audit` with no known vulnerabilities.

## [4.0.0] - 2026-07-16

### Added
- **OMI-attributable AI token accounting and expense profiles.** A privacy-safe,
  per-vault JSONL ledger records session-priming estimates and provider-reported
  verifier/checkpoint usage without storing prompts or responses. `omind ai
  profile low|medium|high` applies hard context budgets and progressively disables
  optional model work; `omind ai usage` reports exact, estimated, cached, and
  avoided tokens in text or JSON. The local web app adds the same profile control
  and 24-hour/7-day/30-day/all-time usage dashboard through `/api/ai/*` endpoints.

### Security
- Parse AI-usage reporting windows with a bounded direct grammar rather than a
  regular expression over public API input, eliminating the polynomial-runtime
  pattern identified by CodeQL during the 4.0.0 release review.

### Fixed
- Preserve backslashes when resolving `git -C` targets on Windows, and keep
  POSIX permission-bit assertions scoped to platforms that implement them.

## [3.8.6] - 2026-07-06

### Changed
- **Guard: the freshness-block message now hands over the exact remediation instead of a riddle.** `GIT_FRESHNESS_MESSAGE` used to say *"run `git fetch --all --prune` … then inspect branch status"*, which left agents guessing — they would use a `$VAR` path (not resolved by the static parser) or a fetch that errored on an unreachable mirror, and burn many turns flailing. The message now spells out the working form verbatim: a **literal-path** fetch chained in the **same command** as the write (`git -C "/abs" fetch --all --prune && git -C "/abs" commit …`), and names the silent-failure gotchas (`$VAR` path not resolved; pipe/redirect in the fetch part; a fetch that exits non-zero because `--all` hit a keyless mirror — use `fetch origin --prune`). No behavior change; message text only.

## [3.8.5] - 2026-07-05

### Fixed
- **Guard: a brand-new `git init` repo with no remote no longer locks the agent out** (#149): the same-turn freshness gate demanded a `git fetch`/`git pull` before any review/edit/test/commit in a repo — but a freshly initialised repo has no remote, so `git fetch` errors (*No remote repository specified*) and `git pull --ff-only` errors (*no tracking information*); the freshness check was unsatisfiable and the agent could not work in its own new repo. A repo with **zero configured remotes has no upstream to be stale against**, so freshness is now waived for it (`repo-work-fresh-base` no longer fires) while the rules-note consult still applies. Detection (`_repo_has_remote`) is subprocess-free — it reads `<repo>/.git/config` for a `[remote "…"]` stanza — and deliberately conservative: a `.git` pointer file (linked worktree/submodule), an unreadable config, or any resolution error is treated as *has a remote*, so freshness is only ever waived when we positively confirm zero remotes. A repo that has a remote is completely unaffected.

### Fixed
- **Verifier: reading the note a guard block demanded is no longer punished** (#148): the deny-log sampling under #147 found 16 cases where the guard blocked repo work demanding `Operational Rules - Git Repos and Secrets` be read, the agent obeyed, and the verifier scored that read off-topic and re-closed the gate. The guard now records the demanded note (per-turn marker, cleared at turn start by both `begin_turn` and the bash reset), and the verifier treats a consult of it as relevant by definition. A ritual read on a turn where nothing demanded it is still judged normally.
- **Verifier: vault writes are no longer scored as consults** (#148): `create-note`/`edit-note`/`delete-note`/`restore-note` used to clear the consult-gate at PreToolUse and then get relevance-scored (and denied — 17 events) at PostToolUse. Writes are acts, not consults: the Claude and Hermes adapters now gate them like any ordinary action, and the verifier never classifies them. The Hermes adapter also gains the navigation-tool exclusion (`list-notes`/`list-tags`/`graph-*`/`backlinks`) the Claude adapter already had.

### Changed
- **Off-topic denials are now auditable** (#148): the `off-topic-consult` violation record carries a `detail` field with the deterministic relevance score and the (truncated) task/activity/pending signals the consult was judged against — without it, the 437-deny log could not distinguish verifier false positives from real gate-dodges. `compliance.log_event` gained an optional `detail` parameter (written only when non-empty; existing readers unaffected). Verifier thresholds remain untouched pending a sampling pass over the enriched log.

## [3.8.3] - 2026-07-02

### Fixed
- **Guard: `git -C <dir>` is now honored for freshness *attribution*, not just recognition** (#147): `git -C <repo> fetch` records freshness for the `-C` target repo instead of the shell's cwd repo, so cross-repo work is satisfiable from a cwd-pinned session. The same parsing tightens the check side — `git -C <repo> commit` now checks the target repo's freshness, not the cwd's. Scoped to commands whose first token is literally `git` (`make -C`/`tar -C` are never misread); relative and repeated `-C` resolve with git's own cumulative semantics; any parse trouble falls back to cwd (fail-open, never a crash).
- **Guard: `git -C <repo> commit/push/...` is now classified as repo work at all** (#147, found while verifying the above end-to-end): the write-verb and side-effect regexes required the verb immediately after `git`, so any `-C`/`-c` form sailed past the rules-note, freshness, and capability-side-effect checks entirely.
- **Guard: the per-turn freshness marker is now a set of repos** (#147): fetching repo B no longer evicts repo A's same-turn freshness, so a turn that legitimately touches two repos doesn't ping-pong between re-fetches. The pre-3.8.3 single-slot marker payload is still read (mid-upgrade sessions).

### Changed
- **Guard: a tight allowlist of provably-inert inspection commands skips the consult-gate** (#147): a bare `pwd`, `whoami`, `id`, `date` (read forms), `uname`, `hostname` (bare), `which`/`command -v`, `git --version`, `true`/`false` no longer requires an OMI consult — no filesystem, repo, network, or side-effect surface, so no consult could inform them. Any shell metacharacter (chain, pipe, redirect, substitution, glob) disqualifies the command, `echo` is excluded by design (arbitrary arguments), and the exemption does not satisfy the gate — the turn's first real action still requires its consult. Deliberately unchanged: bare `git pull` still does not establish freshness (an auto-allowed silent merge commit stays off the table), and the off-topic verifier thresholds are untouched pending a sampling pass over the deny log.

## [3.8.2] - 2026-07-02

### Docs
- Regenerated the README hero graph (`docs/graph.png`) so its nodes are coloured by OKF `type` (with a legend), matching the web graph view. The demo renderer (`docs/graph-demo/render_graph.py`) is now a self-contained `networkx` + `matplotlib` script (no Graphviz dependency); `make_demo_vault.py` assigns each demo note an illustrative `type`.

## [3.8.1] - 2026-07-02

### Fixed
- **Web UI rendered the OKF frontmatter block as body text**: after 3.8.0 gave every note a leading YAML frontmatter block, the note view ran `marked` over the raw note, so the `---` block surfaced as a horizontal rule followed by the frontmatter keys at the top of every note. `renderMarkdown` now strips the leading frontmatter block before rendering — it's already surfaced in the structured header, not body prose.

### Changed
- **The knowledge graph is now coloured by OKF `type`** (web view + `omind graph export`): each distinct `type` present gets a stable colour with a legend built from it; node *size* still encodes link degree. The Graphviz/DOT export fills nodes by type, and the graph JSON (`/api/graph`, `graph export --json`) now carries a `type` per node.

## [3.8.0] - 2026-07-01

### Added
- **Open Knowledge Format (OKF) support**: omind now reads and writes notes as a conformant [OKF v0.1](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf) bundle — Google Cloud's vendor-neutral, Apache-2.0 Markdown-plus-YAML-frontmatter spec for sharing knowledge with agents and tools. Every note omind writes now leads with a YAML frontmatter block carrying the one field OKF requires (`type` — derived from the note's kind, e.g. `#feedback` → `Feedback`, when not declared) plus the recommended `title` / `description` / `tags` / `timestamp`; the `index.md` is the OKF directory listing. Producer-defined frontmatter keys are round-tripped (the spec requires preserving unknown keys).
- **`omind convert`**: migrate a pre-OKF vault to OKF in place — idempotent (a note already in OKF form is skipped, no mesh revision bump), with `--check` to validate the three conformance rules and `--dry-run` to preview. Also exposed programmatically as `omind.okf.convert_vault` / `omind.okf.check_conformance`.

### Changed
- Note parsing is now **dual-format and backward-compatible**: metadata is read from either the legacy `## Metadata` section (which still wins for shared fields, so un-upgraded mesh peers keep working) or the OKF frontmatter. Existing vaults keep working with no migration required; the `## Metadata` block is retained in every rendered note alongside the new frontmatter. The mesh merge driver carries the new `type` through three-way merges.

## [3.7.8] - 2026-07-01

### Fixed
- Provision every managed hook script atomically at `0o755`: the writers wrote the file at `mkstemp`'s 0600 default and set the exec bit in a *separate* `chmod` step (and `omi-enforce.py` never got the chmod at all). When a re-provision runs as root and the B2 guard-config hardening then `chown`s the hook to `root`, that 0600 window — or the never-widened enforce hook — is unreadable by the agent user, so `python3 omi-enforce.py` fails with EACCES mid-reprovision (the transient "the guard hook is dead" blip). `_write_managed`/`_write_if_absent` now thread `mode=` into the atomic write, so the mode is set on the temp file *before* the rename and the destination is never briefly at 0600. Adds a regression test asserting every provisioned hook is `0o755` (world-readable, so a `chown root` can't hide it).

## [3.7.7] - 2026-07-01

The follow-up batch to 3.7.6: the deferred findings from the 2026-07-01
adversarial code review (tracked as #125–#131).

### Security
- Sanitize rendered note HTML and add a Host allowlist to the web UI ([#125](https://github.com/CryptoJones/omind/issues/125)): note markdown (authored by agents, synced from mesh peers — untrusted) is now run through DOMPurify before it reaches `innerHTML`, closing a stored-XSS vector where a prompt-injected note could execute JS against the CRUD API when opened. The API also gets a `TrustedHostMiddleware` Host allowlist (localhost by default) as a DNS-rebinding defence, and `omind serve` warns when binding to a non-localhost / all-interfaces address.

### Changed
- CI now tests on macOS and builds + smoke-tests the wheel ([#126](https://github.com/CryptoJones/omind/issues/126)): a `macos-latest` matrix leg (oldest + newest Python) so BSD-userland / case-insensitive-FS / PATH breakage can't ship green, and a `wheel` job that builds the real wheel, installs it non-editable, and asserts the packaged hook scripts and `web/static` assets are present (the editable install never exercised the wheel's file-selection).
- Pin dependency upper bounds and install the fleet by release tag ([#131](https://github.com/CryptoJones/omind/issues/131)): runtime deps are capped below the next major (`fastapi<1.0`, `mcp<2.0`, …) so a breaking upstream major can't land fleet-wide overnight through `uv tool install` (which ignores `uv.lock`), and `scripts/bootstrap.sh` now installs the latest published release tag by default instead of the moving `main` HEAD (override with `--ref`/`$OMIND_REF`).

### Fixed
- Graph view no longer freezes the tab or leaks loops ([#129](https://github.com/CryptoJones/omind/issues/129)): the synchronous pre-settle is bounded by a work budget (a large vault no longer triggers "page unresponsive" before first paint), the O(n²) all-pairs repulsion is skipped above a node threshold so frames stay cheap at scale, and `destroy()` now removes the leaked `window` mouseup listener. The web app also tracks and tears down the graph's render loop when the pane switches away, instead of discarding the handle and leaking a `requestAnimationFrame` loop per open.
- Web UI no longer 500s under its own poll ([#130](https://github.com/CryptoJones/omind/issues/130)): `OmiStore`'s summary cache is guarded by a lock, so concurrent `list_notes()` calls from FastAPI's threadpool can't hit "dictionary changed size during iteration". The MCP server also caches the `[[wikilink]]` graph build (invalidated by a cheap vault signature), so a burst of graph-tool queries costs one full-vault parse instead of one per tool.
- Expire purge tombstones after a TTL ([#127](https://github.com/CryptoJones/omind/issues/127)): a note re-created with a previously-purged filename is no longer silently deleted fleet-wide forever. New tombstones carry a timestamp and stop deleting after `TOMBSTONE_TTL_DAYS` (90); every node converges on the same expiry under the union merge, and expired lines are garbage-collected. Legacy undated tombstones stay permanent (they can't be safely dated under `merge=union`).
- Scope the autonomous-loop guard to one owner session ([#128](https://github.com/CryptoJones/omind/issues/128)): arming a `/loop` no longer refuses stops for every other concurrent session on the machine, and a concurrent session's work no longer resets the owner's no-work backstop counter. The owner is set from `omind loop arm --session` / `$CLAUDE_SESSION_ID`, or claimed by the first session to hit a Stop.

## [3.7.6] - 2026-07-01

Hardening release from an adversarial code review — data-integrity, guard
false-positives, enforcement fail-open holes, and crash/availability fixes. No
API breaks; `NoteFields` gains backward-compatible `frontmatter`/`lead` fields.

### Fixed

- **Note data loss:** the parse/render round-trip no longer drops YAML
  frontmatter (Obsidian Properties) or lead prose before the first `##`; section
  splitting is now fence-aware so a `##` inside a code block is body text, not a
  new section. Applies to the local edit path and the mesh merge driver.
- **Mesh convergence:** equal-rev/different-content now resolves by a symmetric
  content tiebreak, so `merge(A,B)` == `merge(B,A)` and the fleet converges
  instead of ping-ponging; the index-description migration stamps a rev on mesh
  nodes so it no longer creates equal-rev divergence.
- **Mesh replication stalls silently:** `.obsidian/workspace.json` (and friends)
  are now gitignored so their per-machine churn can't abort every peer merge;
  `omind doctor` surfaces recorded per-peer sync errors instead of always
  reporting "ok"; a push timeout records the error and continues to the next
  peer (and still writes sync state) instead of aborting the whole pass; network
  git runs with `GIT_TERMINAL_PROMPT=0` + ssh `BatchMode` so a prompt can't hang.
- **One bad byte no longer downs the vault:** all note/index/log reads decode
  with `errors="replace"` (and strip a BOM), and `search`/`backlinks` skip a note
  deleted mid-scan — a single non-UTF-8 note can't break listing/search/writes.
- **Guard false-positive interruptions:**
  - Freshness now recognizes `git -C <repo> fetch` and compound read forms
    (`git fetch && git status`) — the exact remediation the block message tells
    you to run — instead of only a bare `git fetch`.
  - Forge/destructive seed rules (`gh repo delete`, `gh auth setup-git`, …) are
    command-anchored, so a grep pattern or commit message no longer blocks.
  - A bare `>` (as in `pytest 2>&1`) is no longer treated as a file-writing side
    effect; only real stdout redirects count.
  - The global-config-mutation gate resolves the path against `$HOME`, so a
    project-local `<repo>/.claude/settings.json` is not treated as global config.
  - Global-authorization detection is negation-aware ("don't change" no longer
    authorizes) and covers more imperatives (fix/add/create/…).
- **Guard crash-hardening:** a learned rule whose regex fails to compile or
  matches the empty string is rejected at load and skipped at match time, so one
  bad rule can no longer brick every tool call on the machine. The command-
  position anchor now covers shell keywords/wrappers (`then`, `exec`, `xargs`,
  absolute paths) and `sudoedit`, closing sudo-rule bypasses.
- **Enforcement fail-open holes:** the guard adapter fails **closed** on an
  unparseable event and accepts array-shaped `args`; a contentless
  `list-notes`/`graph-*` call no longer clears the gate or auto-scores relevant;
  the secret-output guard no longer treats `pass show X 2>/dev/null | head` as
  safe (a real leak) and no longer false-blocks `pass` inside another word / a
  grep pattern; the turn-reset clears pending-intent and git-freshness (freshness
  is per-turn again, not per-session).
- **Cron/timer safety:** `checkpoint run` degrades cleanly instead of raising a
  traceback into the timer; `install-timer` writes an absolute `ExecStart` (or
  fails loudly) instead of a silently-broken unit; a malformed journal bullet or
  tz-aware log timestamp no longer crashes a checkpoint, and boundary-minute
  actions are no longer dropped from every window.
- **Self-update:** `OMIND_NO_UPDATE_CHECK` no longer disables an explicit
  `omind self-update`; the install subprocess and the version check have
  timeouts sized for a user-invoked update.
- **`omind lint` false failures:** a dated note series (daily Worklogs) is no
  longer flagged as near-duplicates; links to archived or `Journal/`-subfolder
  notes and `[[wikilinks]]` quoted in code fences are no longer broken-link
  errors — so `lint --strict` passes on a healthy vault.
- **Config/hook write corruption:** every managed settings/config/hook/backup
  write is now atomic (temp file + `os.replace` + directory fsync) so a crash
  mid-write can't brick a harness config or the guard hook; store atomic writes
  fsync the directory too.
- **Filenames:** the reserved-name check is case-insensitive (so a note titled
  "Index" can't destroy `index.md` on a case-insensitive filesystem); dot-prefixed
  and over-long titles raise a clean `NoteError` instead of creating an invisible
  note or an `ENAMETOOLONG` crash; `create_note` closes a concurrent-create race.
- **Enforcement migrate hook:** no longer deletes a memory file on a fuzzy
  filename match or a missing `name:` slug — it migrates (with a timeout and
  permission-safe unlinks) before deleting, and leaves the file if migration
  fails.

## [3.7.5] - 2026-07-01

### Changed
- Treat `send it` as explicit current-turn authorization for guarded global
  config/hook/bootstrap mutations.

### Fixed
- Allow explicit global config/hook/bootstrap authorization to come from the
  current action payload when the captured turn-task file is missing or stale.
- Block side-effect tool calls prompted only by capability questions such as
  `Can you ...?` unless the current turn includes explicit imperative
  authorization.

## [3.7.4] - 2026-07-01

### Fixed
- Allow read-only shell inspection of global agent config and hook paths while
  still requiring explicit current-turn authorization for shell mutations.

## [3.7.3] - 2026-07-01

### Fixed

- **Repo work now requires the git operational OMI note plus a fresh-base check.**
  The guard no longer treats an arbitrary OMI consult as enough before repo review,
  edits, tests, commits, pushes, or releases. In a git repo, repo-sensitive actions
  require reading `Operational Rules - Git Repos and Secrets` during the turn and
  running a same-turn `git fetch --all --prune` or `git pull --ff-only` freshness
  command first.
- **Global config/hook/bootstrap writes now require explicit current-turn user
  authorization.** The guard blocks installed agent config/hook/bootstrap mutation
  when the user asked a question rather than clearly authorizing the change.
- **Codex AGENTS bootstrap now spells out the repo freshness and global-config
  authorization rules.** `omind setup --agent codex` updates the managed block so
  fresh Codex sessions see the rule before acting.

## [3.7.2] - 2026-07-01

### Fixed

- **Codex setup now fully bootstraps OMI memory and trusts omind-owned hooks.**
  `omind setup --agent codex` now installs the `SessionStart` OMI priming hook,
  writes a managed global `~/.codex/AGENTS.md` pointer back to OMI, and persists
  Codex `[hooks.state]` trust hashes for the omind-owned guard and priming hooks.
  The trust hash is computed per machine from the exact hook definition (including
  the local `omind` path), with known-vector tests to catch upstream Codex hash
  changes before a release ships.

## [3.7.1] - 2026-07-01

### Fixed

- **Codex hook installs now use Codex's root `hooks` object.** `omind setup --agent
  codex` writes `~/.codex/hooks.json` as `{"hooks": {...}}`, matching current Codex
  CLI parsing. It also migrates the brief 3.7.0-era Claude-style root event map
  (`PreToolUse`, `PermissionRequest`, etc.) into the new object while preserving
  user-authored hook groups and remaining idempotent.

## [3.7.0] - 2026-07-01

### Added

- **Codex CLI now gets the `omi` MCP server registered, not just the guard (#114).**
  `omind setup --agent codex` merges `[mcp_servers.omi]` into `~/.codex/config.toml`
  (the same table `codex mcp add` writes), so Codex CLI can call the OMI memory
  tools (search-vault, create-note, etc.) directly instead of only having the
  guard's block/deny behavior. `config.toml` is TOML, unlike every other agent
  config omind touches, so the merge uses `tomlkit` for round-trip-safe editing —
  idempotent, preserves unrelated tables/comments/formatting, refuses to overwrite
  unparseable TOML. `omind doctor --agent codex` now reports `codex_mcp_registration`
  alongside the existing `codex_guard` check.

## [3.6.0] - 2026-06-28

### Changed

- **Forge policy reversed — GitHub is now authoritative; Codeberg is a live mirror.** The guard's
  four forge deny-rules — `gh-pr-create-merge`, `gh-api-pr-create`, `github-https-push`, and
  `github-push-discretionary` — are removed from `SEED_RULES`. PRs, merges, and pushes to
  CryptoJones-owned GitHub repos are now allowed (previously hard-blocked, or gated behind
  `OMI_PUSH_GITHUB=1`, under the old Codeberg-authoritative policy). The six destructive /
  privilege-escalation safety rules (`gh-repo-delete`, `gh-api-repo-delete`, `curl-api-repo-delete`,
  `gh-auth-setup-git`, `sudo-use-fleet-sudo`, `privesc-alternatives`) are unchanged. Rationale:
  Codeberg's 100-repo account cap demoted it to a mirror; GitHub natively hosts Dependabot, CodeQL,
  and push secret-scanning, and Dependabot / GitHub-only PRs had no merge path under the old guard.

## [3.5.4] - 2026-06-28

### Fixed

- **`omind setup` no longer wedges the agent on a machine without `jq` (#107).** The OMI-compliance
  guard is a `PreToolUse` `"*"` matcher whose hook parsed events with `jq` and **failed closed** when
  `jq` was absent — blocking every subsequent tool call, including the `Bash` call needed to install
  `jq` (a bootstrap deadlock). The hook now routes the raw event through `omind guard adapter` (the
  pure-Python core) when `jq` is missing, applying the same hard-blocks + gate, so a jq-less host stays
  enforced instead of wedged. `jq` is now a fast-path optimization, not a hard dependency; `omind
  doctor` reports a **warning** (not a failure) when it is absent. Only if `jq` *and* a working `omind`
  core are both missing does the hook fall back to the old fail-open-non-Bash / fail-closed-Bash last
  resort. (Earlier docs claimed setup *checked* for `jq` — it never did; `jq` is intentionally not in
  `REQUIRED_TOOLS` so setup can't refuse on a jq-less box.)
- **Guard no longer false-positives on an escalation keyword that isn't the command being run
  (#98 / #108).** The `sudo-use-fleet-sudo` and `privesc-alternatives` policy rules matched
  `sudo`/`su`/`pkexec`/`doas`/`run0` as a word-bounded token *anywhere* in the command, so benign
  commands were blocked — `grep -rn "sudo" src/`, `cat /var/log/sudo.log`, `git commit -m "fix sudo"`,
  `pass show sudo/akclark`, and even the sanctioned `fleet-sudo --entry akclark/sudo`. Both rules now
  use a new `Rule.match="command"` mode that anchors the token to **command position** (command start
  or after a shell separator `; & | newline ( \``, skipping leading `VAR=val` assignments) via the
  shared `policy._CMD_POSITION` prefix. Real escalation in command position still blocks — `sudo …`,
  `; sudo …`, `a && sudo …`, `a | sudo …`, `$(sudo …)`, `FOO=1 sudo …`, and the `pkexec/doas/run0/su`
  set — and the `OMI_SUDO_OK=1` opt-in is unchanged. Accepted tradeoff: an escalation keyword passed
  as an *argument* to another command (e.g. `ssh host sudo …`) is no longer caught — consistent with
  this guard being a cooperative seatbelt, not a security boundary.

## [3.5.3] - 2026-06-28

### Fixed

- **`LICENSE` was a paraphrased (non-canonical) Apache 2.0 — replaced with the verbatim text.** The
  repo declared `Apache-2.0` (`pyproject.toml` + the OSI classifier) but the `LICENSE` body was a
  reworded rendering missing the entire `1. Definitions` section and all formal term definitions
  (150 lines vs. the canonical ~201). A reworded license is technically not the Apache 2.0 license and
  breaks the SPDX `Apache-2.0` identifier and license scanners (GitHub, FOSSA, etc.). Swapped in the
  verbatim canonical Apache License 2.0, preserving `Copyright 2026 Aaron K. Clark` in the appendix
  notice. (Codeberg #91, GitHub #113)

## [3.5.2] - 2026-06-28

### Fixed

- **Consult-gate dodge: reading the vault index (`index.md`) no longer clears the gate.** The per-turn
  consult gate cleared on *any* Read under the OMI folder, including the auto-generated `index.md`
  ("Recent Memories" table-of-contents), `MEMORY.md`, and the note template. Because the index is
  "relevant to everything", an agent could satisfy the gate every turn by re-reading it without ever
  consulting a task-relevant note — the relevance verifier flagged these as `off-topic-consult` but
  only WARNED, never blocking. A Read of one of those scaffolding files is now allowed through but does
  **not** clear the gate (like `ToolSearch`); a real content note (or an `mcp__omi__*` search/read)
  must be consulted. Fixed in both bash adapters (`omi-guard.sh`, `omi-guard-hermes.sh`) on the
  PreToolUse hot path AND in `verify.consult_target`, since the PostToolUse verifier's
  `record_consult` would otherwise re-create the sentinel and re-clear the gate. The excluded basenames
  live in the new `paths.NON_CONSULT_FILENAMES` (superset of `RESERVED_FILENAMES`).

## [3.5.1] - 2026-06-27

### Fixed

- **Windows CI: `test_mcp_only_setup_errors_when_not_installed` no longer fails on `windows-latest`.**
  The suite-wide home isolation pinned `HOME`/`USERPROFILE` but not `%APPDATA%`/`%LOCALAPPDATA%`,
  where Windows GUI apps store config. Because the `windows-latest` runner ships VS Code, the MCP-only
  provisioners resolved to the real `%APPDATA%\Code\User` and the "errors when not installed" tests saw
  the prereq satisfied and never raised. The isolation fixture now pins both Windows app-data vars at
  the per-test temp home. POSIX is unaffected.
- **CI conformance job degrades gracefully when its token is expired.** The `MCP conformance` job
  installs the private `mcp-conformance` repo via the `MCP_CONFORMANCE_TOKEN` secret; the guard only
  skipped when the token was *unset*, so an expired/invalid token authenticated and failed the clone,
  reddening the build. A failed private-repo install now emits a `::warning::` and skips, honoring the
  job's "graceful no-op until a working token" intent. A valid token still runs the full suite.

## [3.5.0] - 2026-06-26

### Added

- **New `secret-output-guard.sh` PreToolUse(Bash) hook — stop credential VALUES reaching the
  transcript.** `omind setup` now installs and wires a portable bash guard that exits 2 to BLOCK a
  Bash command when a secret value would flow to stdout/the conversation — e.g. `pass show X | head`,
  bare `pass show X`, `pass <user>/<entry>`, `gh auth token`, `echo $(pass show X)`, or a literal
  `ghp_…`/`glpat-…`/`xoxb-…`/`AKIA…`/`BEGIN PRIVATE KEY` token pasted into the command. It ALLOWS the
  safe forms (`TOK=$(pass show X)` captured into a var, `pass show X >/dev/null` or `> file`
  redirected off the transcript, `pass insert`/`pass ls`, and a token piped into a `curl`
  `Authorization` header), with an audited `OMI_SECRET_OK=1` override. The hook is registered FIRST
  in the existing PreToolUse `Bash` matcher (ahead of `git-fresh-base.sh`) and ships verbatim — no
  install-time path substitution. Closes the leak class that `git add`-style secret guards miss (the
  exact mistake that printed a GitHub PAT into a conversation). The guard exempts git one-shot
  credential helpers (`credential.helper='!f(){ echo "password=$(pass X)"; }'`) — that echo feeds
  git's credential protocol on stdin, not the transcript — while still blocking a literal token even
  inside a `credential.helper` command (the literal-token check runs first).

### Changed

- **GitHub-PR hard-block is now owner-aware — third-party OSS PRs are allowed.** The
  `gh-pr-create-merge` and `gh-api-pr-create` guard rules previously blocked *every* GitHub PR (the
  owner's own repos must get PRs on Codeberg, not GitHub). They now BLOCK only when the target repo
  owner is `CryptoJones` (case-insensitive) and ALLOW a PR to a third-party repo the owner doesn't
  control. A third-party PR must name the target explicitly: `gh pr create|merge --repo
  <owner>/<repo>` or `gh api repos/<owner>/<repo>/pulls -f …`. A BARE `gh pr create`/`gh pr merge`
  (no `--repo`) stays BLOCKED — it defaults to the upstream, which may be a CryptoJones repo, so
  blocking is the safe default. All existing red-team protections (the `gh api`/`curl` DELETE rules
  and the GitHub-push rules) are unchanged.

## [3.4.0] - 2026-06-25

### Added

- **Interactive `[[wikilink]]` graph view in the `omind serve` web UI.** A new **Graph**
  button (and a `#graph` deep-link) renders the whole vault as a force-directed graph on a
  canvas — click a node to open that note, hover to highlight its neighbors, drag/zoom/pan,
  and "reset view" to re-fit. Hubs are labelled and nodes are coloured by connectivity
  (orphans stand out). Backed by a new `GET /api/graph` endpoint that reuses
  `graph.to_json`; the renderer is dependency-free (a small canvas force layout, no d3 / no
  graph library) and reads the active theme's CSS variables so it re-skins with the UI.
  Closes #101.

### Fixed

- **Sidebar tag bar no longer pushes the note list off-screen on large vaults.** The
  `#tag-bar` rendered every tag with no height limit, so a vault with hundreds of tags filled
  the entire sidebar and shoved the note list below the fold (notes appeared only at the very
  bottom, cut off by the tags). It's now capped (`max-height: 28vh`) and scrolls. Closes #102.

## [3.3.0] - 2026-06-25

### Added

- **Four more `omind setup --agent` targets: Claude Desktop, Kiro, VS Code, and Amazon Q.**
  `omind setup --agent claude-desktop|kiro|vscode|q` registers omind's own node server (`omind
  node`, the `omi` MCP server) into each tool's config so the OMI memory tools are one command (or
  one copy-paste) away — no hand-editing JSON. Targets and config files: Claude Desktop
  (`claude_desktop_config.json` under the OS application-support dir), Kiro
  (`~/.kiro/settings/mcp.json`), VS Code (user-level `mcp.json`, a `servers` block with `type:
  stdio`), and Amazon Q (`~/.aws/amazonq/mcp.json`). These are MCP-registration only — no guard
  hook and no skill file — and merge idempotently, touching only the `omi` entry they own and
  refusing to overwrite config they cannot parse. `omind quickstart --agent <x>` prints the same
  wiring as copy-paste steps, and `omind doctor --agent <x>` verifies it.

### Added

- **Knowledge graph over the vault's `[[wikilinks]]` (`omind graph`, MCP `graph-*` tools).** Every
  note is a node and every `[[wikilink]]` a directed edge; the store already answered the inbound
  question (`backlinks`) and `lint` already flagged orphans/broken links one note at a time — this
  adds the whole-graph view they leave out. New `omind graph` subcommands: `neighbors <note>
  [--depth N] [--direction out|in|both]` (multi-hop BFS), `path <a> <b>` (shortest link path),
  `orphans` (fully disconnected notes), `dangling` (wikilinks resolving to no note), `stats`, and
  `export [--format json|dot]` (Graphviz-renderable). The same surface is exposed to agents as MCP
  tools `graph-neighbors`, `graph-path`, `graph-orphans`, `graph-dangling`, and `graph-stats`.
  Resolution mirrors `backlinks`/`lint` (a link resolves by note stem or title, case-insensitive);
  self-links and disabled notes are ignored. New module `omind/graph.py` — pure standard library,
  no graph dependency; read-only throughout. Closes #99.

## [3.1.0] - 2026-06-24

### Added

- **Autonomous-loop guard (`omind loop arm|disarm|status`).** While *armed*, the Claude Code `Stop`
  hook refuses to stop — it emits `{"decision": "block", "reason": ...}` so the agent keeps working
  instead of halting at a self-declared "natural stopping point" or pausing to ask. Advisory memory
  notes weren't enough; this is the enforcement. An operator switch, like the guard pause. Bounded
  three ways so a runaway no-stop hook can't trap the agent or burn tokens: real work
  (`PostToolUse`) resets a consecutive-block counter; exceeding `--max-blocks` (default 25)
  consecutive *no-work* stops auto-disarms and allows the stop; and an `--hours` expiry (default 24)
  self-clears a forgotten flag. Like the rest of the hook layer it fails **open** — to *allowing*
  the stop — on any error. New module `omind/loopguard.py`; the `Stop`/`PostToolUse` paths in
  `omind/hooks.py` consult it; `omind loop` CLI added.

## [3.0.2] - 2026-06-22

### Fixed

- **Opt-in env assignment is now recognized on a newline-led line in a multi-line
  command** (regression from the 2.46.0 #2 hardening). The leading-assignment check
  treated only `^` / `;` / `&` / `|` as command boundaries, so a legitimate
  `OMI_PUSH_GITHUB=1 git push … github` (or `OMI_SUDO_OK=1 …`) at the start of a
  *line* inside a multi-line script was not seen as a leading assignment and got
  blocked. A newline **is** a shell command boundary, so it's now in the separator
  class (`[;&|]` → `[;&|\n]`). A plain space still isn't a separator, so the
  forgery guard (`echo "OMI_SUDO_OK=1"`, trailing-comment tokens) is unchanged. +1
  regression test.

## [3.0.1] - 2026-06-22

### Fixed

- **CI: the `omi-guard.sh` fail-closed tests now skip on Windows.** They shell out to
  `bash omi-guard.sh` (a POSIX bash+jq deployment artifact); GitHub's Windows runners
  *have* `jq`, so the old `jq`-only skip let them run under Git Bash, where CRLF/path
  quirks make the script exit 1 and redded the `windows-latest` matrix legs (since
  2.46.0). They're now gated on a real POSIX bash+jq (`sys.platform != "win32"`).
  Test-only; no shipped behavior change.
- **Test suite is now deterministic w.r.t. the `[embed]` extra.** A conftest autouse
  fixture pins the semantic backend OFF by default, so the keyword-path tests (recall,
  relevance, dedup — written before 3.0.0) pass whether or not `[embed]` is installed;
  the semantic tests opt back in. Without this, running `pytest` in an env that has
  `[embed]` failed five keyword-assuming tests.

### Documentation

- Documented the **versioning convention** in `CONTRIBUTING.md` (a new `## Versioning`
  section): SemVer, and a fix/CI/docs change starts at the **patch** bump, never the
  minor — `pyproject.toml` / `__init__.py` / `uv.lock` stay in lockstep.

## [3.0.0] - 2026-06-22

### Added

- **Semantic relevance layer (the 3.0.0 flagship).** A pluggable static-embedding
  backend (`omind.embed`, model2vec — numpy-only, no torch/onnxruntime) measures
  relevance by *meaning* instead of shared tokens, fixing the keyword false-positives
  the 2.45.0 graduated gate had to work *around*. Wired into three places:
  - **Recall** — `store.search` (and so the `search-vault` MCP tool) now *augments*
    substring hits with notes close in meaning, so a natural-language query no longer
    returns `[]`. `retrieve.relevant_titles` (the gate's note suggestions) ranks
    semantically too, with the credential de-prioritization preserved.
  - **Verifier** — `judge` blends semantic cosine into its `max(...)`, so an on-topic
    but keyword-poor consult is no longer flagged off-topic. (`guard verify --explain`
    now reports `semantic_score`.) This reduces friction; it is **not** anti-gaming —
    an echo of the task is similar on both axes.
  - **Dedup** — `omind note` hints (non-blocking) when a new note is close in meaning
    to an existing one, so the same insight updates in place instead of duplicating.
  - A new `omind.vectorindex` embeds note *metadata* (title + summary + tags),
    persists machine-locally, and re-embeds **incrementally** (only changed notes).
  - Optional `[embed]` extra (`pip install 'omind[embed]'`). **Everything fails open**
    to the exact 2.x keyword path when the extra is absent, the model can't load, or
    an encode raises. `OMI_EMBED_DISABLE=1` forces the keyword path; `OMI_EMBED_MODEL`
    overrides the model. `omind guard status` reports whether semantics are on.

### Changed — red-team hardenings folded in (#B1, #B2)

- **Widened the destructive deny-set** to close the regex gaps the red-team found
  (#B1): the `gh api` repo-delete rule is now argument-order-independent; raw
  `curl -X DELETE …api.github.com/repos/…` is blocked; opening a PR via
  `gh api …/pulls` is blocked (reads still pass); and `pkexec` / `doas` / `run0` /
  `su` join `sudo` in the privilege-escalation tier (same `OMI_SUDO_OK=1` opt-in).
  *Framing: this catches honest mistakes — string-matching is never a boundary
  against a determined agent; that requires controls outside the agent.*
- **Self-protection awareness** (#B2): `omind guard status` now flags when the
  guard's own config (hook, learned policy, Claude settings) is agent-writable — the
  kill-shot surface (clear the gate once, then edit the hook to disable it). The real
  mitigation (root-owned + immutable config, server-side branch protection) lives
  outside the agent and is out of scope for code.

## [2.46.0] - 2026-06-22

### Added

- **Operator pause switch for mission-critical speed — `omind guard pause [--for 30m]`
  / `omind guard resume`.** Time-boxes OFF the consult-gate and the PostToolUse verifier
  (the friction + the verifier's `claude -p` tiebreaks — the real latency/token cost; the
  gate itself calls no model), while the **hard destructive blocks stay fully on** — the
  pause is checked *after* the hard-rule layer in `guard.decide`, so a paused window can
  never green-light a repo-delete / discretionary push / raw sudo. Stores an expiry epoch
  so it **auto-resumes** (a fast window can't silently become permanent) and **fails safe**
  (an expired/missing sentinel re-arms the gate). Engagement is logged (`gate-paused`) and
  surfaced by `omind guard status`. Lives in `decide`, so every harness honours it; the
  bash hook adds a zero-subprocess fast-path for non-Bash tools.

### Changed

- **The guard now fails CLOSED on its own errors (#1).** Previously a Bash command ran
  *unchecked* whenever the adapter couldn't evaluate it — missing `jq` (`exit 0`), an
  unset `$HOME` tripping `set -u` (`exit 1`), or an unresolvable/ crashing `omind` core
  (`exit 127`) all read as non-blocking in Claude Code, silently disabling the destructive
  blocks. Now: `$HOME` is defaulted so it can't crash; missing `jq` fails **closed** for
  anything that looks like a Bash command (open, but loud, for non-destructive tools so a
  misconfigured host isn't wedged); and the Bash delegation trusts **only** a clean
  allow(0)/deny(2) from the core — any other exit code BLOCKS. A guard that fails open
  grants false confidence; the destructive path now errs toward blocking.
- **Opt-in tokens must be a real leading env assignment, not a substring (#2).**
  `OMI_PUSH_GITHUB=1` / `OMI_SUDO_OK=1` previously bypassed their hard rule if the token
  appeared *anywhere* in the command — including a comment (`sudo rm -rf / # OMI_SUDO_OK=1`)
  or a quoted string — without ever setting the variable. The opt-in is now honoured only
  when it appears as a genuine leading assignment (command start, after a `;`/`&&`/`|`
  separator, or via `env`), so a forged token can't silently skip a deny.

## [2.45.0] - 2026-06-22

### Changed

- **Graduated consult-gate: relevance is now warn-then-enforce, not block-every-time
  (#98).** The compliance log showed REQUIRE-mode's relevance re-close was near-pure
  friction on a cooperative operator — 112 `off-topic-consult` + 16
  `verify-reclose-floor` events, *every one a legitimate on-topic note* flagged by
  keyword overlap, vs **zero** bypasses caught (all 7 real denies were hard rules). So
  an off-topic consult is now a **warning** until a session's *consecutive* off-topic
  streak crosses `OMI_VERIFY_OFFTOPIC_ESCALATE` (default **5**); only then does REQUIRE
  re-close. A **relevant** consult resets the streak, so honest work — even with the
  odd keyword false-positive — never accrues to enforcement, while a sustained
  off-topic streak (the gaming pattern) still earns it. The first crossing logs
  `verify-offtopic-escalated`, so warning→enforcing is visible, not silent.
  `OMI_VERIFY_OFFTOPIC_ESCALATE=0` keeps the legacy enforce-from-first behavior; the
  per-turn re-close cap is unchanged (never a wedge). Hard-rule denials are untouched —
  that's the real guardrail, and it keeps working. (Semantic relevance — embeddings to
  cut the keyword false-positives at the source — is the planned follow-on.)

## [2.44.2] - 2026-06-22

### Fixed

- **Verifier: path noise no longer keeps a path-heavy blocked command out of a
  clean gate-clear (#97).** Follow-up to #96 (pending-intent). `overlap_score`
  divides by ALL of the pending command's tokens, so the many path components of
  a path-heavy blocked command (`prototype`, `corpus`, `bin`, `elf`, …) diluted
  the meaningful overlap into the model-tiebreaker band instead of a clean
  deterministic clear. The pending intent is now normalized before scoring
  (`retrieve.normalize_intent`): a leading `cd <dir> &&|;` is dropped and each
  path-like token is reduced to its basename, so directory components stop
  padding the denominator and a path-heavy command clears as cleanly as a
  keyword-rich one. Deterministic, no model — the recorded pending stays raw,
  only the scoring view is normalized.

### Fixed

- **Verifier no longer burns re-closes at a work-transition (#96).** #95's
  activity-blend fixed *sustained* delegated work, but the first consult of a NEW
  work-thread still re-closed: the captured task is terse/stale and the recent
  journal activity is still the *previous* thread's, so both signals are cold. The
  verifier now scores the consult against a third signal — the action the
  consult-gate just BLOCKED (the agent's freshest intent, recorded as the turn's
  "pending intent") — and judges relevant on `max(task, activity, pending)`. At a
  transition the blocked action is the new-thread work that tripped the gate, so the
  first consult clears. Zero extra cost: no model call, no extra consult — it reuses
  the blocked-action text the guard already has plus the existing overlap score. It's
  recorded on both block paths (Bash via `decide()`, non-Bash via `guard suggest`),
  reset at turn start, and surfaced as `pending_score` in `guard verify --explain`.
  It cannot weaken the gate — matching the agent's own real pending action *is*
  "consult about what you're doing", and a consult off-topic to all three is still
  irrelevant.

## [2.44.0] - 2026-06-22

### Added

- **Cross-harness: Google Gemini CLI guard (#90).** `omind setup --agent gemini`
  now wires the OMI guard into the Gemini CLI via its `BeforeTool` hook (the
  PreToolUse analog) under the `hooks` key in `~/.gemini/settings.json`, matching
  every tool (`matcher: ".*"`). On a deny the `gemini` adapter emits Gemini's
  `{"decision":"deny","reason":…}` shape on stdout (exit 0), which the CLI
  enforces as a hard tool block. `omind doctor --agent gemini` reports the guard
  wiring; the consult-gate recognizes Gemini's single-underscore MCP tool names
  (`mcp_<server>_<tool>`). Guard-only — MCP-memory registration is a separate
  concern, intentionally not bundled.
- **Cross-harness: OpenClaw guard (#88), detect-only.** `OpenClawProvisioner` now
  installs a gateway hook (`omind guard adapter --harness openclaw`) into
  `openclaw.json`; the adapter renders an `{allow,reason,rule_id}` verdict the
  POST `/hooks/agent` gateway reads. Because OpenClaw's deny-enforcement could not
  be verified against a live gateway, the harness is registered **detect-only**
  (the verdict is advisory, exit 0) until hard-block is proven — then it can be
  promoted to `hard-block` in a follow-up. `omind doctor --agent openclaw` now
  also reports the guard hook.

### Changed

- **Verifier scores relevance against what the agent is *doing*, not only the last
  user prompt (#95).** The verifier captured `turn_task` from the most recent user
  message and scored every consult against it, so when the user delegated
  background/parallel work ("build X *while* I do Y") the agent's genuinely
  on-topic consults scored off-topic against the stale user line and (under
  `OMI_VERIFY_REQUIRE=1`) re-closed the gate. The verifier now also blends in the
  agent's recent **non-OMI** journal activity for the same session and judges a
  consult relevant if it overlaps *either* signal (`max` of the two overlaps, so
  neither dilutes the other). Prior OMI consults are excluded from the activity
  blob so an agent can't bootstrap relevance by reading an arbitrary note. This is
  a distinct root cause from the 2.43.2 stemming fix (topic mismatch, not word-form
  mismatch); the activity window is tunable via `OMI_VERIFY_ACTIVITY` (default 8
  bullets). `omind guard verify --explain` now reports `task_score` and
  `activity_score` separately.

## [2.43.2] - 2026-06-22

### Fixed

- **Verifier relevance scoring no longer mis-scores a real consult as off-topic
  on word-form mismatch.** The deterministic prefilter (`retrieve.overlap_score`)
  tokenized with exact word matching and no stemming, so a consult that *was*
  about the task scored near zero purely because the task said `relevance` /
  `scoring` / `verifier` while the note said `relevant` / `scores` / `verified` —
  landing at/below the `LOW` band, judged irrelevant, and (under
  `OMI_VERIFY_REQUIRE=1`) re-closing the gate. Compounding it, instruction filler
  ("please fix … before we move any further") inflated the task's term count and
  dragged the recall-based score down. The tokenizer now folds morphological
  variants onto a shared stem (`consult`/`consults`/`consulted`,
  `score`/`scored`/`scoring`, `relevance`/`relevant`) and drops generic
  instruction filler from the task. Credential detection runs against the same
  stemmed terms, so the secrets-note de-prioritization is unaffected. The cap +
  escape hatch from 2.43.x already bounded this to *friction*; this removes the
  friction at its source so a relevant consult clears the gate on the first try.

## [2.43.1] - 2026-06-22

### Fixed

- **Consult-gate no longer deadlocks subagents whose OMI tools are deferred.**
  The per-turn gate exempted `mcp__omi__*` consults and OMI-folder Reads but not
  `ToolSearch` — yet where the OMI MCP tools are deferred (e.g. inside a Claude
  Code subagent), `ToolSearch` is the only way to load their schemas so a consult
  can happen at all. Gating it left no tool call able to clear the gate: a true
  deadlock. `ToolSearch` is now allowed through both bash adapters
  (`omi-guard.sh`, `omi-guard-hermes.sh`) and the core `decide()`, WITHOUT
  satisfying the gate (loading a schema is not a consult).

## [2.43.0] - 2026-06-22

### Added

- **The Playbook — always-on operator rules.** A curated priming file
  (`Playbook.md`) injected verbatim into every session's SessionStart context, so
  cross-cutting operating rules (sudo, secrets, forges, pull-before-you-work,
  do-it-yourself) reach a fresh instance without relying on per-turn relevance
  matching. Documented in the README under "The Playbook".
- **`fleet-sudo` wrapper**, installed by `omind setup` to `~/.local/bin`. Runs a
  command under sudo using the fleet sudo password from `pass`, resolving the
  per-host entry itself — so no agent guesses a `pass` entry or hands the user a
  command to run. Works over ssh (`ssh <host> fleet-sudo <cmd>`).
- **Guard rule `sudo-use-fleet-sudo`.** Raw `sudo` in a command is now a hard block
  that points to `fleet-sudo`; a deliberate raw sudo opts in with `OMI_SUDO_OK=1`
  (mirrors the `OMI_PUSH_GITHUB=1` Codeberg-mirror tier).

## [2.42.1] - 2026-06-21

### Fixed

- **The consult gate could permanently wedge under `OMI_VERIFY_REQUIRE=1`.** A
  terse or abstract turn task (e.g. "start picking off backlog items") scores
  near-zero keyword overlap against every note, so the verifier judged *every*
  consult off-topic and re-closed the gate after each one — an unbreakable loop,
  since no note the agent reads can raise the score. The verifier now caps
  re-closes per turn (`OMI_VERIFY_MAX_RECLOSE`, default 2); past the cap it
  degrades to WARN and lets the agent proceed, logging a `verify-reclose-floor`
  event so the blind spot stays visible rather than silent. The lazy
  single-arbitrary-read shortcut is still re-closed and logged — only a
  genuinely-stuck agent reaches the floor. A verifier must never deadlock the
  agent.
- **`omind guard reset` hung when run by hand.** It read the action payload from
  stdin unconditionally, so a bare invocation at a terminal blocked forever on a
  TTY read (Ctrl-D was the only escape). It now treats an interactive stdin as
  empty, so a by-hand recovery run returns immediately.
- **`omind guard reset` with no session id now clears every gate.** Run by hand to
  recover a wedge, it previously cleared only the `nosid` sentinel — never the
  live session's — so manual recovery silently did nothing. It now clears all
  per-turn sentinels and re-close counters. The hook path, which always carries a
  session id, is unchanged.

## [2.42.0] - 2026-06-20

### Added

- **`omind checkpoint` — scheduled recent-work recorder.** You can't reliably
  *force* a running agent to act on a wall clock (agents are turn-driven and idle
  between messages), so the robust way to "record recent work every N minutes" is
  a **scheduled job that mines the trails the hooks already capture** — not asking
  the agent. `omind checkpoint` reads the **journal** (per-action work trail) and
  the **compliance log** (cross-harness guard events), filters them to a recent
  window, and upserts a per-day **`Worklog <date>`** note with a timestamped
  section per run (one note/day — a single recent-memory slot, not a flood).
  - `omind checkpoint --since 15m` runs one checkpoint now (deterministic
    summary: action counts by tool + guard denies/violations). `--llm` adds a
    headless `claude -p` narrative, fail-open to the deterministic summary.
  - `omind checkpoint install-timer --every 15m` wires a **systemd user timer**
    (the same mechanism `omind backup`/`omind mesh` use) so it runs unattended —
    the agent's cooperation is never required, which is what makes it a real
    *force*; `uninstall-timer` removes it. `Type=oneshot`, so a failing checkpoint
    never blocks anything.

## [2.41.3] - 2026-06-20

### Added

- **Cross-harness guard: OpenAI Codex CLI (closes #59).** Codex (>= 0.117)
  adopted the Claude-Code hook schema, so the harness-agnostic guard now
  hard-blocks under Codex too. `omind setup --agent codex` writes a
  `~/.codex/hooks.json` mounting `omind guard adapter --harness codex` on both
  **`PreToolUse`** (blocks at the tool call) and **`PermissionRequest`** (the
  approval-path backstop). On a hard-rule deny the adapter emits Codex's exact
  contract — `{"hookSpecificOutput":{"permissionDecision":"deny",…}}` for
  PreToolUse and `{… "decision":{"behavior":"deny",…}}` for PermissionRequest;
  an allow is empty stdout + exit 0. Verified live against Codex 0.136.
  - A new `codex` `HarnessSpec` (`CAP_HARD_BLOCK`, `FMT_CODEX_HOOK`) + renderer;
    `omind guard selftest` now covers Codex. The adapter reuses the existing
    normalizer (Codex sends Claude-shaped snake_case `tool_name`/`tool_input`).
  - Guard-only wiring — Codex's MCP-memory registration is a separate concern.
    Codex records hooks by hash and skips untrusted ones, so the provisioner
    points the user at `/hooks` to review + trust the omind hook once.
  - `omind doctor --agent codex` reports the hooks.json guard wiring; tests
    isolate `CODEX_HOME` so they never touch a real `~/.codex`.

## [2.41.2] - 2026-06-20

### Added

- **`omind lint` — a vault health check (closes #64).** The store enforces
  structure on the *write* path, but notes also arrive by hand (Obsidian, an
  editor, a botched `--connections` split) and drift in ways no single read
  surfaces. `omind lint` walks the vault once and reports four classes of problem:
  - **broken-link** (`error`) — a `[[wikilink]]` whose target resolves to no note
    by stem or title (the exact breakage the 2.41.0 comma-split fix prevented
    going forward; this finds the ones already on disk). Resolution is
    case-insensitive and understands `[[Note|alias]]` / `[[Note#heading]]` forms.
  - **missing-title** (`warn`) — a note with no `# Title` heading.
  - **isolated** (`info`) — a note with neither inbound nor outbound links
    (orphaned from the graph; a leaf with *any* link is fine).
  - **near-duplicate** (`info`) — two notes whose titles overlap heavily.

  Reserved (`index.md`, `Memory Template.md`) and soft-deleted notes are skipped;
  links *to* reserved notes are not flagged. `--json` emits machine-readable
  issues; `--strict` exits non-zero on any issue (default: only on an `error`).
  It is read-only — it never edits a note.

## [2.41.1] - 2026-06-20

### Added

- **Verifier friction fixes + past-mistakes priming (closes #62).** The Layer-C
  relevance verifier got too strict on terse prompts under `OMI_VERIFY_REQUIRE`
  (a short task string shares few keywords with a relevant note's body, scoring
  low → re-closing the gate). Mitigations:
  - **`omind guard verify --explain`** prints the relevance score, the thresholds,
    which band it lands in, the verdict, and the notes it would suggest — so a
    false negative is debuggable instead of opaque.
  - **Tunable thresholds** — `OMI_VERIFY_HIGH` / `OMI_VERIFY_LOW` override the
    deterministic-relevant / -irrelevant cutoffs (widen the model band or the
    relevant band for short-prompt workflows).
  - **Always-relevant allowlist** — `OMI_VERIFY_ALWAYS_RELEVANT` (comma-separated
    substrings): a consult whose target matches is always relevant (never
    re-closes the gate), e.g. release/project notes you always consult.
  - **Past-mistakes priming** — the `claude -p` relevance prompt now includes this
    agent's recent off-topic consults (from the compliance log) as context.

### Fixed

- **Tests isolate the `OMI_VERIFY_*` env**, so a machine running with
  `OMI_VERIFY_REQUIRE=1` in settings.json can't leak it into the test process.

## [2.41.0] - 2026-06-20

### Added

- **Cross-harness guard — Hermes + OpenCode.** The harness-agnostic guard core now
  enforces under two more agents, not just Claude Code. A declarative
  `HarnessSpec` (`omind.harness`) describes each harness as data — capability
  (`hard-block`/`detect-only`, with graceful degradation) + block-output format —
  and a renderer emits a verdict in each harness's contract. `omind guard selftest`
  validates all three against canned events without a live harness.
  - **Hermes**: a `pre_tool_call` adapter (`omi-guard-hermes.sh`) that blocks with
    Claude-Code-style `{"decision":"block"}`; the per-turn gate resets on the
    existing `pre_llm_call` hook (Hermes' turn boundary).
  - **OpenCode**: a `@opencode-ai/plugin` (`omi-guard.opencode.js`) that throws in
    `tool.execute.before` on a hard-rule deny; installed via a new
    `OpenCodeProvisioner` (`omind setup --agent opencode`). The consult gate is not
    enforced there (its signals are unverified) — only the absolute hard blocks.
- **Guard observability + recovery (QoL).**
  - `omind guard repair` — re-provision a wedged guard hook-set (clobbered/stale
    settings hook path, `OMI_DIR` mismatch).
  - `omind guard log` / `policy` / `status` — view the compliance log, the active
    deny set, and the guardable harnesses.
  - `omind guard explain --command "<cmd>"` — dry-run a command through the policy
    (which rules it hits + the verdict) without touching the gate.
- **`omind search "<query>"`** — search the vault from the terminal.
- **`omind note --connection TITLE`** (repeatable) — comma-safe connection titles
  (the CSV `--connections` wrongly split titles containing commas).
- **`scripts/test.sh`** — run the suite in a sandboxed `HOME`/`CLAUDE_CONFIG_DIR`,
  a harness-level belt to the in-code test-isolation guard.

## [2.40.1] - 2026-06-20

### Added

- **Update nudge surfaces every session.** The "omind X.Y.Z available" notice is
  now injected into the SessionStart priming context (on top of the existing
  `omind node` stderr nudge + `omind doctor` line), so a pending update is visible
  every session instead of only once at MCP-server startup. Reuses the same
  once-a-day cached check — no extra network calls, fully fail-open.

### Fixed

- **Tests can no longer clobber the real `~/.claude`.** A provisioning test that
  didn't isolate `HOME`/`CLAUDE_CONFIG_DIR` could rewrite the developer's live
  `settings.json` to point its guard hook at a pytest temp path, wedging the OMI
  consult gate. The test suite now isolates `HOME` **and** `CLAUDE_CONFIG_DIR`
  (and disables the update-check network call), and the provisioner refuses to
  write a config/hook file outside the temp dir during a `pytest` run — so a
  mis-isolated test fails loudly instead of silently clobbering live config.
- **`omind setup` prunes stale temp-dir `Read(...)` allow-rules** that such test
  runs accumulated in `settings.json` (a real OMI vault never lives under the temp
  dir; this only removes litter).

## [2.40.0] - 2026-06-20

### Added

- **OMI-compliance enforcement: roadmap Phases 2–4.** The guard graduates from a
  blunt per-turn consult gate to a learning, relevance-aware enforcement system.
  - **Policy-as-data (Phase 2).** The deny set is now a data-driven policy
    (`omind.policy`): a `Rule` table with the destructive/forge seed rules kept
    in code (cold-start safe) and *learned* rules persisted to
    `state_dir()/policy.json`. `omind setup` scaffolds `seed-policy.json` for
    inspection. `guard.decide()` enforces the merged policy with identical
    behavior (hard blocks, github-push `OMI_PUSH_GITHUB=1` opt-in).
  - **Compliance log + violation detector (Phase 2 / Layer E).** Every policy
    deny and every post-hoc rule match is recorded to
    `state_dir()/compliance.jsonl`; the PostToolUse hook re-scans the command
    that actually ran and logs hard-rule escapes / soft-rule observations.
  - **Learning loop (Phase 2).** `omind guard learn` compiles a violation into a
    soft learned rule **and** a structured OMI note; `omind guard escalate`
    walks the soft→hard→verifier ladder by recidivism. Seed rules are immutable.
  - **Verifier — Layer C (Phase 3).** `omind.verify` judges whether the note an
    agent consulted was relevant to the turn's task, in the PostToolUse hook
    (off the PreToolUse hot path): a deterministic overlap prefilter decides the
    clear cases and only the ambiguous middle calls headless `claude -p`, failing
    open on any error/timeout/missing binary. WARN by default (logs + a stderr
    nudge naming better notes); `OMI_VERIFY_REQUIRE=1` re-closes the gate when no
    relevant consult exists. The gate sentinel now carries the turn's consults as
    JSON and `omi-gate-reset.sh` captures the prompt as the turn's task.
  - **Just-in-time relevance retrieval (Phase 3).** A gate deny now names the
    notes relevant to the turn's task (`omind guard suggest`,
    `omind.retrieve`) instead of "read any note", de-prioritizing credential/auth
    notes.
  - **Cross-harness groundwork (Phase 4).** `omind.adapters` normalizes any
    harness's pre-action event into the one `omind guard check` schema
    (`omind guard adapter`), and `omind guard export-corpus` emits the compliance
    log as fine-tuning JSONL. Wiring the adapter into the live Hermes/OpenClaw/
    OpenCode hooks, and the fine-tune run itself, remain follow-ups.
  - **Doctor.** `omind doctor` now reports policy rule counts, a compliance-log
    rollup, and whether the verifier's `claude` backend is on PATH (a `warn`, not
    a fail — the verifier fails open to deterministic-only).

## [2.39.0] - 2026-06-19

### Added

- **OMI-guard self-heal + doctor block-path check (closes #86, #87).** A machine
  running a newer omind binary than its installed guard hook-set is no longer
  silently left unprotected:
  - `omind node` self-heals on startup — when the installed OMI-compliance guard
    hook-set has drifted from what the running binary ships, it idempotently
    re-provisions the adapters (preserving the user's own hooks). Fail-open and
    stderr-only (never touches the MCP stdout channel); opt out with
    `OMIND_NO_AUTOHEAL=1`. (#87)
  - A provision manifest (`~/.claude/hooks/.omind-provision.json`) stamps the
    installed hook-set's omind version + shipped hook shas so drift is detectable
    cheaply and offline.
  - `omind doctor` gains an OMI-compliance guard block-path check: it now **fails**
    (instead of a false green) when the `omi-guard.sh` PreToolUse `*` adapter or
    the `omi-gate-reset.sh` UserPromptSubmit gate-reset is missing/unwired, and
    runs a live deny smoke test of the policy engine. (#86)

### Fixed

- **Guard gate sentinel hygiene.** `omind setup` now retires the legacy
  hand-rolled `omi-git-guard.sh` prototype (deregistered from settings.json and
  deleted from disk) so a prototype machine converges onto the shipped
  `omi-guard.sh`. The turn-start gate reset also reaps stale `/tmp/omi-gate-*`
  sentinels left by that prototype — the canonical guard uses the state dir, never
  `/tmp`.

## [2.38.0] - 2026-06-19

### Added

- **Version check + `omind self-update`.** omind now checks the running version
  against the latest on GitHub (newest Release, falling back to the highest git
  *tag* — taking the max, since tag-only releases otherwise look stale), cached
  once a day in `state_dir` and fail-open (`OMIND_NO_UPDATE_CHECK=1` disables it).
  `omind doctor` reports when you're behind, and `omind node` prints a one-line
  **stderr** nudge on start (never blocks, never touches the stdio MCP channel).
  `omind self-update` is the explicit updater: it detects the install method
  (`uv tool` / pip / editable) and reinstalls the latest tag from the public
  GitHub repo (`--check` to only report, `--force` to reinstall regardless).
  Notify-first by design — never silent auto-apply, since omind backs every
  agent's memory. Closes the gap where a pinned `uv tool` install kept serving an
  old version after a release. See `docs/self-update.md`.

## [2.37.0] - 2026-06-19

### Fixed

- **Repeated `edit-note` no longer duplicates a note's body sections.** The note
  format delimits fields with `## H2`, but the only multi-section field the
  MCP/CLI API exposes is `details` — so a structured body goes in there, its
  `## H2`s read back as `extras`, and every subsequent edit rendered *both* the
  re-supplied body and the inherited extras, stacking a duplicate of each section
  on every save (this is what corrupted a long roadmap note into three
  contradictory copies of its sections). The write path (`store.create_note` /
  `update_note`, hence every surface: MCP, web, `omind note`, Hermes upsert) now
  hoists any `## H2` out of `summary`/`details` into `extras` before render, so a
  re-supplied section *replaces* its same-named extra instead of accumulating.
  Round-trip is now stable; genuine unrelated extras are still preserved.

## [2.36.0] - 2026-06-19

### Changed

- **GitHub push relaxed from a hard block to a deliberate opt-in.** `omind.guard`
  no longer hard-denies a GitHub push; a `git push` / HTTPS-remote-set to
  github.com is allowed when the command opts in with `OMI_PUSH_GITHUB=1` — a
  deliberate mirror of Codeberg's exact commit. Impulsive/accidental github-first
  pushes are still blocked, and `gh pr create`/`merge`, `gh auth setup-git`, and
  repo-deletes stay hard. The `omi-guard.sh` adapter delegates Bash commands to
  the core, so it inherits this unchanged. Codeberg remains the source of truth.

## [2.35.0] - 2026-06-19

### Added

- **OMI-compliance enforcement guard (cross-agent core).** A new harness-agnostic
  decision engine, `omind guard check`/`reset` (`omind.guard`), is the single
  place every agent asks "may I run this action?": it hard-blocks the known
  git/forge mistakes (`gh auth setup-git`, HTTPS-GitHub pushes, `gh pr
  create`/`merge`, discretionary `git push …github`, repo deletes) and enforces
  a per-turn "consult OMI before acting" gate — with the policy in one place so a
  rule enforces identically across Claude Code, Hermes, OpenClaw, and OpenCode.
  `omind setup` installs two thin Claude Code adapters — a PreToolUse(`*`)
  `omi-guard.sh` (the per-turn gate runs in bash for speed; Bash commands
  delegate the hard-block policy to the core) and a UserPromptSubmit
  `omi-gate-reset.sh` — preserving existing user hooks, and allow-lists OMI reads
  so the gate's clear-path can never be permission-denied. Fail-open on adapter
  errors; the destructive blocks fail-closed. (First phase of a phased
  enforcement + self-learning subsystem.)

## [2.34.0] - 2026-06-18

### Added

- **`omind` Claude Code skill.** `omind setup` now installs a skill at
  `~/.claude/skills/omind/SKILL.md` (honoring `CLAUDE_CONFIG_DIR`) alongside the
  MCP server registration. The MCP server provides the memory *tools*; the skill
  teaches Claude the *procedure* — search-before-save, the single-writer `omind
  note` write path, and managing the omind CLI (`setup`/`doctor`/`node`/`mesh`).
  It's a managed file (refreshed when omind's guidance drifts, like the hook
  scripts), and `omind doctor` reports whether it's installed. The Hermes/OpenClaw
  `omind-omi-memory` skill is unchanged.

## [2.33.0] - 2026-06-18

### Added

- **Cross-agent OMI session-priming.** `omind setup` now wires session-start OMI
  priming for **Hermes Agent** (a `pre_llm_call` hook + consent-allowlist
  pre-approval) and **OpenClaw** (an omind-owned bootstrap file), not just Claude
  Code. Priming runs once per session (markers in `$XDG_STATE_HOME/omind/session-primed/`)
  and never raises — a broken priming hook must not wedge the agent.
- **Fresh-base git guard hook.** `omind setup` installs a Claude Code
  PreToolUse(Bash) guard (`~/.claude/hooks/git-fresh-base.sh`, shipped as
  package data) and registers it in `settings.json`. Before creating a branch
  off a local `main`/`master`/`develop`, it fetches and blocks the command when
  that local base is behind its `origin/*` counterpart — pushing you to
  `git checkout -b <name> origin/<branch>` instead. Idempotent, fails open on any
  error, and preserves existing user PreToolUse Bash hooks. The fetch is
  `timeout`-portable (uses `timeout`/`gtimeout` when present, else fetches
  directly), so it works on macOS where `timeout` isn't installed.

### Fixed

- **`edit-note` no longer drops non-template `##` sections.** `NoteFields` gains
  an `extras` dict so `parse_note` captures non-template sections and
  `render_fields` re-emits them after the template body, matching the mesh merge
  driver. `update_note`/upsert inherit existing extras; `TEMPLATE_SECTIONS` is
  now the single source of truth in `store`, imported by both `parse_note` and
  `merge`.

## [2.32.0] - 2026-06-14

### Added

- **Enforcement hook — OMI is now the exclusive memory system.** `omind setup`
  now writes `~/.claude/hooks/omi-enforce.py` from package data (`omind._omi_enforce`)
  and adds it to the `PostToolUse` hook entry in `settings.json`, immediately
  after the journal hook. On every tool call, any `.md` file Claude's built-in
  memory system writes to `~/.claude/projects/*/memory/` is intercepted: if a
  matching OMI note already exists (checked by title/filename in the vault), the
  built-in file is deleted; if not, the note is migrated via `omind note` first,
  then deleted. No data loss — `omind doctor` now also verifies the enforcement
  hook is wired and the script file is present. The reference copy lives in
  `extras/omi_enforce.py`.

## [2.31.0] - 2026-06-12

### Added

- **`e2e/` — a real-world testing harness on disposable VMs.** Provisions
  tiny hosts (local podman containers, or RunPod CPU pods via
  `OMIND_E2E_PROVIDER=runpod`), installs a wheel built from the working tree,
  and drives the mesh over *real node-to-node ssh*: fresh-box bootstrap,
  two-node convergence, and concurrent field-level merge. Live-validated on
  RunPod (full suite green in ~8 min, zero leaked pods). The API key is read
  via a configurable variable name (`OMIND_E2E_RUNPOD_KEY_VAR`, default
  `RUNPOD_API_KEY`); every test skips unless a provider is selected, so CI
  and plain `pytest` are untouched. See [e2e/README.md](e2e/README.md).

### Changed

- **Documentation realigned with the code** after the 2.1.0–2.30.0 train:
  mesh.md's lock-scope, list-merge, and peers-as-remotes wording;
  manual-setup.md hook examples (quoted `--folder`); troubleshooting.md's
  obsidian-mcp section rewritten as shipped history; CONTRIBUTING.md's four
  quality gates and the e2e suite in the project layout.

## [2.30.0] - 2026-06-12

### Fixed

- **transfer: bundles never carry `.omi.lock` or `.tmp-*` runtime artifacts,
  and imports skip them in old bundles.** The tar.gz export snapshotted the
  lock file; importing such a bundle while (correctly, since 2.10.0) holding
  the destination's lock made Windows raise `PermissionError` mid-import —
  caught by the Windows CI matrix on the first run of this release train.

## [2.29.0] - 2026-06-12

### Changed

- **store: listings re-parse only changed notes.** `list_notes` (and through
  it `all_tags` and every post-write index regeneration) read and parsed
  every `.md` file in the vault on every call — a 2,000-note vault paid
  2,000 reads per save and per sidebar refresh. A per-store summary cache
  keyed by `(mtime_ns, size)` makes those calls O(changed files) parses +
  O(N) stats, self-invalidating, with deleted notes pruned on each listing.
  Content search still reads file contents (it has to).

## [2.28.0] - 2026-06-12

### Changed

- **mesh: `sync()` regenerates and commits once after all peer merges**
  instead of re-applying tombstones, re-parsing the whole vault for the
  index, and running a `git status/add/commit` round per peer (all under the
  write lock). Pushes now also always carry tombstone-applied state.

## [2.27.0] - 2026-06-12

### Fixed

- **store: every write surface now nudges the mesh daemon's debounced sync.**
  The write-signal touch lived only in the MCP server's tool wrappers, so
  edits made through `omind serve`, `omind note`, or `omind import` sat
  uncommitted and unreplicated for up to the full sync interval (default
  300s) instead of debounce-syncing in ~10s — invisible until a machine dies
  holding five minutes of unsynced memories. The touch now happens in
  `OmiStore`'s write paths (mesh folders only), so new write surfaces get it
  for free.

## [2.26.0] - 2026-06-12

### Changed

- **cli: the `--vault`/`--folder` pair is defined once** (`_add_vault_args`)
  and applied to all 14 vault-touching subcommands, instead of being
  hand-copied onto each — changing the default vault path or help text was a
  13-place edit where missing one gave a subcommand silently different
  defaults.

## [2.25.0] - 2026-06-12

### Changed

- **journal: weekly rollups render through `store.render_fields`** instead of
  a third hand-built copy of the note template — when the template grows a
  field, rollups now grow it automatically instead of drifting out of the
  shape `parse_note` and the merge driver expect. (Daily journals keep their
  bespoke header on purpose: the trailing `## Actions` section is the
  O_APPEND hot path and deliberately bypasses the store.)

## [2.24.0] - 2026-06-12

### Changed

- **store/merge: one section splitter.** The merge driver's extra-section
  pass re-implemented `parse_note`'s `## heading` splitter with its own regex
  and its own top-level-`#` handling; if the two ever disagreed on what
  counts as a heading, template-owned content would be classified as "extra"
  and emitted twice in every merged note mesh-wide. Both now use a shared
  `store.split_sections` — which also stops the merge driver from silently
  dropping extra-section content that followed a stray top-level `#` line.

## [2.23.0] - 2026-06-12

### Fixed

- **hooks: one `action_bullets()` extractor for both SessionStart priming and
  rollups — and the two copies had already drifted.** `hooks._journal_tail`
  never reset at the next `## ` heading, so bullets in any section *after*
  `## Actions` were wrongly primed into SessionStart context; `journal.py`'s
  copy reset correctly. The shared helper (owned by hooks, next to the writer
  that defines the format) uses the correct reset semantics.

## [2.22.0] - 2026-06-12

### Changed

- **paths: the session-journal filename convention is defined once.**
  `JOURNAL_PREFIX`/`JOURNAL_GLOB` in `paths.py` now feed the writer
  (`hooks.journal_name`), the rollup/migration globs and regex in
  `journal.py`, and the index-exclusion regex in `store.py` — previously the
  pattern was hand-encoded in five places, so renaming it would have left
  rollups never matching new dailies and journals flooding the index.

## [2.21.0] - 2026-06-12

### Changed

- **store/web/server: single read + single parse on the hot single-note
  paths.** The web `GET /api/notes/{name}` and MCP `read-note` read the same
  file twice (`read_note` then `read_fields`); `search()` parsed every
  matching note twice (filter pass, then `_summarize` re-parse); and
  `_summarize` hand-rolled the whitespace-collapse + truncation that
  `_collapse` already implements. One read, one parse, one snippet rule.

## [2.20.0] - 2026-06-12

### Fixed

- **cli: `omind backup verify` uses the shared doctor symbol map** (with its
  ASCII degrade) instead of a hardcoded `✓/!/✗` dict — on the cp1252 Windows
  consoles the degrade exists for, `backup verify` crashed with
  `UnicodeEncodeError` while printing its checklist.

### Changed

- **hooks: `failure_log_path` derives from `paths.state_dir()`** instead of
  re-implementing the XDG_STATE_HOME resolution — doctor reads this log to
  surface swallowed hook errors, and a drift between writer and reader would
  make those failures invisible again.

## [2.19.0] - 2026-06-12

### Changed

- **provision: one shared `_read_mcp_servers()` reader** replaces the
  copy-pasted read-config/parse-JSON/get-`mcpServers` blocks in
  `registered_server` and `_legacy_server` — error-handling fixes were bound
  to land in one copy and not the other, making doctor and the legacy
  retirement path disagree about what is registered.
- **provision: removed the dead `run_setup()` wrapper** — nothing referenced
  it (the CLI goes through `agents.run_setup_for`, which constructs the
  `Provisioner` itself, including agent dispatch the wrapper bypassed).

## [2.18.0] - 2026-06-12

### Changed

- **mesh: `_commit_locked` no longer takes an unused `node_id` parameter** —
  it implied the commit identity depended on it (it actually comes from the
  `user.name` git config set in `mesh_init`) and forced every call site to
  thread a value that did nothing.

## [2.17.0] - 2026-06-12

### Changed

- **mesh: removed a duplicated `merge.ours.driver` config block in
  `mesh_init`** — the same git-config line (and its 3-line comment) appeared
  twice back-to-back; a future edit would likely have touched only one copy.

## [2.16.0] - 2026-06-12

### Changed

- **mesh: `peers()` reads all remotes in one `git config --get-regexp` call**
  instead of `git remote` plus one `get-url` subprocess per remote — the
  daemon runs this at the top of every sync tick, so with N peers that was
  N+1 forked processes per cycle, forever.

## [2.15.0] - 2026-06-12

### Fixed

- **store: the optimistic-concurrency token is now content-based.** It was
  `mtime_ns + size`, which collides when two same-size writes land within one
  filesystem timestamp tick (1–2s granularity on FAT/exFAT and some network
  mounts — places Obsidian vaults actually live), letting a stale save pass
  the conflict check and destroy the concurrent edit. The token is now
  `size + BLAKE2 content digest`: two tokens can only match when the bytes
  are identical, in which case there is nothing to lose.

## [2.14.0] - 2026-06-12

### Fixed

- **store: `backlinks` now matches aliased and heading wikilinks.** The raw
  `[[...]]` capture was compared whole against the target's title/stem, so
  `[[Note A|the project]]` and `[[Note A#Details]]` — both backlinks in
  Obsidian — were silently missed. Only the part before `|` or `#` names the
  target note, and that's what gets compared now.

## [2.13.0] - 2026-06-12

### Fixed

- **provision/mesh/backup: `--folder` is quoted everywhere a command string is
  serialized, and launchd plist arguments are XML-escaped.** The hook command
  in `settings.json`, the systemd `ExecStart` lines (mesh daemon + backup
  timer), and the printed `schtasks` one-liner all quoted `--vault` but left
  `--folder` bare — `omind setup --folder "My Memory"` produced hooks and
  services that word-split into a stray positional and silently never worked.
  The macOS plist interpolated arguments into XML unescaped, so a vault path
  containing `&` or `<` yielded an invalid plist.

## [2.12.0] - 2026-06-12

### Fixed

- **bootstrap: check the dependencies omind actually has.** The script
  hard-required node/npm — which omind doesn't use (its own header says so) —
  so a machine with `claude` installed via the native installer aborted the
  documented one-line install for no reason. And it never checked `git`, the
  one tool `omind setup` and the mesh genuinely require (and that `uv tool
  install` of a git URL needs). It now checks git + claude, treats npm purely
  as install guidance for claude, and fails fast with a clear message when
  git is absent.

## [2.11.0] - 2026-06-12

### Fixed

- **cli: a corrupt `node.json` no longer crashes `omind node` at startup.**
  `_run_node` called `load_node_config` unguarded, so invalid JSON (partial
  write, manual edit) made every Claude session's MCP server die with a
  traceback — all OMI memory tools gone behind an opaque "server failed to
  start". It now warns on stderr and serves without a mesh identity
  (unstamped writes), matching how `_run_mesh` already degrades.

## [2.10.0] - 2026-06-12

### Fixed

- **transfer: `omind import` honors the single-writer contract.** The import
  write phase now runs under the store's `.omi.lock` (so the mesh daemon's
  `git add -A` can never stage a half-applied import), every file lands via
  atomic same-dir temp + `os.replace` instead of in-place `write_bytes`, and
  on a mesh node imported top-level notes get a Lamport rev stamp — an
  imported note carrying a stale rev would otherwise lose the next merge.

## [2.9.0] - 2026-06-12

### Fixed

- **journal: re-rolling a week no longer destroys the earlier aggregate.**
  `rollup_journals` recomputed a week's stats only from dailies still in
  `Journal/`, then overwrote the existing rollup note — so a late daily for an
  already-archived week (e.g. union-merged in from an offline peer) replaced a
  five-day aggregate with a one-day one. The recompute now includes that
  week's dailies in `Journal/Archive/`, so rewriting the rollup is always a
  superset of what it replaces.

## [2.8.0] - 2026-06-12

### Fixed

- **store: a stale save can no longer resurrect a purged note.** The
  optimistic-concurrency check was skipped when the target file was missing
  (`expected_version is not None and path.is_file()`), so a client holding a
  pre-purge version token silently recreated the note — which then replicated
  back out across the mesh until each peer's next tombstone pass. A missing
  file now counts as a token mismatch (`note_version` returns `""`) and
  raises `NoteConflictError`.

## [2.7.0] - 2026-06-12

### Fixed

- **mesh: `sync()` no longer holds the vault's exclusive write lock across
  network I/O.** `git fetch`/`git push` (up to 120s each per peer) ran inside
  the lock, and POSIX flock has no timeout — with unreachable peers, every
  note writer (MCP `edit-note`, the web UI) blocked for minutes per sync
  tick. Fetch/push only move refs and objects, so they now run unlocked; the
  lock covers exactly the working-tree steps (commit, merge, tombstones,
  index regeneration), re-committing any local write that lands between the
  locked sections so merges never see a dirty tree.

## [2.6.0] - 2026-06-12

### Fixed

- **store: the write paths now reject reserved filenames.** Only
  `disable_note`/`purge_note` guarded against them, so a note titled `index`
  (via `omind note`, the MCP `create-note`/`edit-note` tools, or the web UI)
  mapped to `index.md`, overwrote the vault index, and the next index
  regeneration adopted the rendered note body as the hand-written intro —
  permanently. `write_note`/`create_note`/`update_note` raise `NoteError`
  for `index.md` and `Memory Template.md` instead.

## [2.5.0] - 2026-06-12

### Fixed

- **mesh: `.omi-tombstones` and `node.json` are written atomically** (same-dir
  temp file + `os.replace`, the store's own `_atomic_write`) instead of
  in-place `write_text`. A crash mid-write previously truncated the tombstone
  list — and the truncation merged out to every peer as clean line deletions,
  resurrecting previously hard-purged notes mesh-wide. A torn `node.json`
  either broke every subsequent mesh command or silently minted a fresh
  `node_id`, breaking the never-regenerated Lamport identity invariant.

## [2.4.0] - 2026-06-12

### Fixed

- **store: `disable_note`, `restore_note`, and `update_note` are now atomic
  read-modify-writes.** They previously read the note *before* `write_note`
  took the inter-process lock and wrote the transformed snapshot back with no
  version check — any edit landing in that window (another Claude session, the
  web UI) was silently reverted. The whole cycle now runs under one
  `write_lock()` via a shared `_mutate_note` helper (the flock is not
  reentrant, so nesting through `write_note` was never an option).

## [2.3.0] - 2026-06-12

### Fixed

- **store/notes: updating a note no longer resets its `Created:` date or wipes
  fields the caller didn't pass.** `update_note` back-fills an empty `created`
  from the existing note (an empty value was silently rewritten to today by the
  renderer), and `upsert_note` — the path behind `omind note`, Hermes, and the
  backup failure note — now keeps the existing summary/details/tags/
  connections/action-items/references when the incoming fields leave them
  empty, instead of erasing whatever the CLI flags couldn't express.

## [2.2.0] - 2026-06-12

### Fixed

- **store: Lamport rev-stamping no longer depends on each caller passing
  `node_id`.** `OmiStore` now derives the node identity from the mesh node
  config on first use when the caller doesn't supply one. Previously only the
  MCP server (`omind node`) passed it, so on a mesh node, edits made through
  the web UI (`omind serve`), `omind note`, or `omind import` were written
  unstamped — and the field-level merge driver's last-writer-wins rule handed
  those fields to an *older* stamped peer edit on the next sync, silently
  discarding the newer local change. A corrupt node config degrades to
  unstamped writes instead of breaking note CRUD.

## [2.1.0] - 2026-06-12

### Fixed

- **mesh: a timed-out `git merge` is now aborted** instead of leaving
  `MERGE_HEAD` and a half-merged tree behind. Previously `_merge_ref` only ran
  `git merge --abort` on a non-zero exit; a merge that hit the 120s git
  timeout raised before that check, and the next sync's `git add -A && git
  commit` completed the abandoned merge — conflict markers included — and
  pushed it to every peer. `_commit_locked` now also aborts any leftover
  in-progress merge before staging, so no crashed sync can ever be committed
  as a merge commit.

## [2.0.1] - 2026-06-11

### Added

- **`omind mesh add-seed <name> <url> [--mirror <git-url>]`** — provision a
  passive bare "seed" repo (at a local path or over ssh) and register it as
  a peer, in one repeatable command. It creates the bare repo, installs a
  post-receive hook that points `main` at the freshest node outbox ref (a
  bare seed never grows a branch on its own, which left `doctor`'s peer
  check reading "never fetched" forever and the seed unfetchable as a
  relay), and — with `--mirror` — mirror-pushes the whole seed to a hosted
  git repo (e.g. a private GitHub repository) after every received push.
  Every step converges on re-run. Docs: a new "Add a seed" runbook section
  in [docs/mesh-ops.md](docs/mesh-ops.md).

## [2.0.0] - 2026-06-11

**The memory mesh.** omind goes from a single-machine memory tool to a
peer-to-peer mesh: every machine runs a full local node and nodes replicate
over git+ssh — no central server, full offline operation. Design:
[docs/mesh.md](docs/mesh.md); operation: [docs/mesh-ops.md](docs/mesh-ops.md).

### Added

- **`omind node`** — omind's own MCP server over stdio (official `mcp` SDK),
  exposing the store as nine tools (`read-note`, `create-note`, `edit-note`
  with optimistic concurrency, `search-vault`, `list-notes`, `delete-note`,
  `restore-note`, `backlinks`, `list-tags`). Exits cleanly on stdin EOF by
  construction — the entire obsidian-mcp hang class (#49) is structurally
  gone, held by a subprocess regression test.
- **`omind mesh`** — `init` (git repo + field-level merge driver + node
  identity), `add-peer`/`remove-peer` (peers are plain git remotes), `sync`
  (commit, fetch/merge each reachable peer, push to a per-node
  `refs/omind/<id>` outbox — never a peer's checked-out branch), `daemon`
  (interval + on-write debounce), `install-service` (systemd user unit /
  launchd agent), `clone` (seed a new machine), `purge` (the rare
  hard-delete-everywhere, via replicated tombstone).
- **Per-note Lamport revisions** (`- Rev: <n>@<node-id>` in `## Metadata`) —
  the cross-node ordering truth; wall clocks are never trusted.
- **Field-level 3-way merge driver** (`merge=omi`): set-union lists,
  rev-LWW scalars, line-merged details where disjoint edits both apply and
  same-point additions concatenate; a truly diverging region keeps both
  sides under conflict markers plus a `#merge-conflict` tag. Every rule is
  side-symmetric, so two nodes merging each other's work converge
  byte-identically — even on conflict. Unknown `## Sections` are preserved.
- **Archive instead of delete**: deleting a note on a mesh node sets
  `Disabled: true` — hidden from listings/search/index but on disk and
  restorable (web UI "archived" toggle + Restore button; `restore-note`
  tool). Hard removal exists only as `omind mesh purge`.
- **Doctor mesh checks**: node identity, merge-driver health, `.gitattributes`
  routing, folder permissions, per-peer ahead/behind, last-sync age,
  unresolved conflict markers, archived-note count.
- **Privacy hardening**: `mesh init`/`clone` lock the OMI folder to owner-only
  (0700) on POSIX — meshes never interact unless explicitly peered over
  authenticated ssh (no discovery, no listener), and a traversable folder on
  a shared host would leak the memory history to local users via `file://`.
- Web UI: `GET /api/meta` (delete semantics), `include_disabled` listing,
  `POST /api/notes/{name}/restore`, archived badges, six-language strings.

### Changed (breaking)

- **The MCP server is omind itself.** `omind setup` registers `omi` →
  `omind node ...` and removes the retired `obsidian` (obsidian-mcp)
  registration from Claude Code, Hermes, and OpenClaw configs. The default
  `--server-name` is now `omi` — workflow notes referencing
  `mcp__obsidian__*` tools need the new prefix.
- **Deleting archives** (mesh nodes): `OmiStore.delete_note`, the web DELETE,
  and the MCP `delete-note` soft-delete on a folder that replicates; plain
  folders keep 1.x unlink behavior (`omind setup --no-mesh`).
- **Dependencies**: Node.js and npm are no longer required at all; `git` is.
  New Python dependency: the official `mcp` SDK.
- `omind setup` initializes the mesh by default (`--no-mesh` opts out).

### Removed

- obsidian-mcp install machinery, the npx/direct-node registration forms, and
  the entire stdin-EOF-guard apparatus (preload, managed-file refresh, doctor
  checks, real-node tests). The 1.x troubleshooting saga is preserved in
  [docs/troubleshooting.md](docs/troubleshooting.md) as history.

### Fixed

- **obsidian-mcp going silently deaf after idle** (#49) — fixed twice over:
  the 1.x eof-guard gained a transport watchdog (shipped unreleased), and
  2.0 then deleted the failure mode outright by replacing the server.

### Migration (1.x → 2.0)

```bash
uv tool upgrade omind        # or: pipx upgrade omind
omind setup                  # re-registers omi, removes obsidian, mesh init
omind doctor                 # should be green
# optional, per extra machine:
omind mesh add-peer <name> <ssh-url>
omind mesh install-service
```

Notes are untouched: legacy notes carry no Rev line and round-trip
byte-identical until their first mesh-mode edit.

## [1.3.0] - 2026-06-10

### Fixed

- External commands (`npm`, `claude`, `restic`, `rsync`, `systemctl`, …) now
  run with a timeout (10 minutes by default; 1 hour for the snapshot-producing
  backup calls), so a stalled npm install or a restic hung on a dead SFTP link
  fails loudly instead of wedging `omind setup` or the unattended backup timer
  forever. The subprocess plumbing previously duplicated between provisioning
  and backup (Windows `.cmd`-shim resolution, output capture, error mapping)
  now lives in one shared module, `omind.proc`. With tests.

- Windows part 3, courtesy of the new windows-latest CI legs:
  `omind setup` re-runs no longer duplicate the auto-memory hooks on Windows —
  `shutil.which` resolves the hook command to `omind.EXE`, which the literal
  `"omind hook"` marker match didn't recognize as omind's own entry (doctor
  reported the hooks missing for the same reason). Re-importing a bundle over
  a vault written through Windows text mode no longer flags every note as a
  conflict (newline-insensitive comparison). The journal hot path and the
  backup password file now open with `O_BINARY`/`newline="\n"` so CRT text
  mode can't rewrite their bytes. With tests; the suite now runs on
  windows-latest (Python 3.10 and 3.14) in CI.

- Hook errors are no longer invisible: the hook handlers still never block or
  fail the agent, but every swallowed error now leaves a one-line breadcrumb
  in `~/.local/state/omind/hook-failures.log` (size-capped, best-effort), and
  `omind doctor` warns when that log has entries from the last 7 days.
  Previously a full disk or a permissions change meant the session journal
  just silently stopped existing. With tests.

### Changed

- The canonical OMI filenames (`INDEX_FILENAME`, `MEMORY_TEMPLATE_FILENAME`,
  `RESERVED_FILENAMES`, `EOF_GUARD_FILENAME`, `AGENT_SKILL_FILENAME`) moved
  from `omind.seeds` to the new `omind.paths` module; `omind.seeds` no longer
  exports them. Embedders importing those names must update their imports —
  the CLI is unaffected.
- CI now runs the full suite on Windows (Python 3.10 and 3.14) alongside
  Linux 3.10–3.14, and the CLI subcommand wiring (serve/export/import/doctor/
  backup/setup) gained end-to-end integration tests.

## [1.2.0] - 2026-06-10

### Fixed

- `omind doctor` no longer crashes on consoles that can't encode `✓`/`✗`
  (Windows cp1252): the check markers degrade to ASCII (`+`/`!`/`x`) when
  stdout's encoding can't represent them.

- Windows part 2: subprocess calls (`npm`, `claude`, `restic`, …) now resolve
  the executable via `shutil.which` on Windows before spawning, so `.cmd`
  shims like `npm.cmd` run — `CreateProcess` does not resolve them from a bare
  name, which broke `omind setup` at the obsidian-mcp install step on the
  win11-openclaw box. POSIX path untouched.

- omind now runs on Windows: the POSIX-only `fcntl.flock` imports in the store
  and the journal hot path crashed every command at import time
  (`ModuleNotFoundError: No module named 'fcntl'`). New `omind.filelock` shim
  locks via `fcntl.flock` on POSIX and `msvcrt.locking` on Windows, preserving
  the single-writer guarantees on both. Found live while provisioning OpenClaw
  on a Windows 11 VM. With tests.

- `index.md` regeneration no longer wipes descriptions: each Recent Memories
  line now renders as `- [[note]] — {summary}` from the note's own `## Summary`
  (collapsed, ≤100 chars), with a one-time lock-protected migration that copies
  existing hand-written index descriptions into notes whose Summary was empty.
  The list is capped at the 25 newest notes (with an `*(N notes total)*`
  footer) so the SessionStart priming payload stops growing unbounded, and
  top-level `Session Journal *.md` strays are excluded. With tests.

- Daily auto-journal notes now live in a `Journal/` subfolder instead of the
  vault root, so they no longer pollute note listings, the regenerated index,
  or SessionStart priming. `omind setup` and `omind reindex` migrate existing
  `Session Journal *.md` from the root (and the legacy `logs/` location) under
  the write lock, idempotently. With tests.

- `omind hook` journaling no longer marks a tool action as `(error)` just because
  its response carries a `stderr` field — git, curl, npm and friends write
  progress there on success. Only explicit failure signals count now:
  `is_error`, `success: false`, a non-empty `error` field, or a nonzero
  `exit_code`/`returncode`. With tests.

### Added

- `omind rollup [--week]` — compact a week of daily session journals into one
  summary note each, then archive (default, to `Journal/Archive/`) or delete
  the raw dailies; default retention 30 days. With tests.

- `omind backup` — encrypted, unattended off-machine backup of the OMI folder,
  wrapping restic: `init` (generates `~/.config/omind/backup.pass`, 0600,
  refuses overwrite), `run` (snapshot + 7d/4w/6m retention; 3 consecutive
  failures upsert a `BACKUP FAILING` note through the single-writer path so it
  surfaces in priming, success clears it), `verify` (restic check + restore the
  latest index.md to a temp dir and diff), and `install-timer` (daily systemd
  user timer). Degrades to rsync `--link-dest` dated snapshots when restic is
  absent. `omind doctor` reports backup health for every agent (unconfigured /
  last-success age / failing). New module `src/omind/backup.py`; the password
  never reaches a command line or log. With tests (all subprocess calls
  mocked).

- SessionStart priming now injects the newest `Session State YYYY-MM-DD` handoff
  note and the last 20 action bullets of the newest auto-journal (labeled
  "recent actions (auto-journal)"), after the static priming files. A 48k-char
  total payload cap keeps the static files whole and truncates the dynamic
  sections first, so a restarted session picks up "where we left off" without
  reading anything by hand. With tests.

- `omind setup --agent hermes|openclaw` — provision **Hermes Agent** and
  **OpenClaw** against the same OMI folder and the same obsidian-mcp install as
  Claude Code. Registers the stdio MCP server in the agent's own config
  (`mcp_servers` in `~/.hermes/config.yaml`, `mcp.servers` in
  `~/.openclaw/openclaw.json` — legacy `~/.clawdbot`/`~/.moltbot` roots and
  config names detected), merging only omind's entry and refusing to overwrite
  a config it cannot parse, and installs an `omind-omi-memory` skill that
  routes the agent's memory writes through the single-writer `omind note`
  path. `omind doctor --agent ...` and `omind quickstart --agent ...` gain the
  matching diagnosis and manual steps. New module `src/omind/agents.py`; new
  runtime dependency PyYAML. With tests.
- `omind note` — create or update a single OMI note from the command line through
  the safe write path (the `.omi.lock` flock + atomic `os.replace` + `note_version`
  re-check), rendering the canonical note format. Upserts by title (creates, or
  updates in place); body is read from stdin so multi-line content pipes cleanly.
  New module `src/omind/notes.py` (`upsert_note`) is the single write entry point
  reused by external writers — e.g. Hermes' `hermes-omi-memory-sync` skill — so no
  one writes OMI raw. See `docs/mesh.md` → "Node types & the single-writer rule".
  With tests.
- `extras/omi_write.py` — a tracked, standalone reference helper that writes one
  OMI note through the safe path (`omind.notes.upsert_note`), with env-based vault
  resolution (`OMIND_OMI_DIR` / `OBSIDIAN_VAULT_PATH`) and a source-tree import
  fallback. Equivalent to `omind note`, but as a single file embedders (e.g.
  Hermes' `hermes-omi-memory-sync` skill) can drop in. Excluded from the wheel.

- Inter-process write safety so concurrent Claude Code sessions (and the web UI
  and cron) can read and write the same OMI folder at once without corrupting
  it. `OmiStore` now serializes every write under an advisory `flock` on a
  shared `.omi.lock`, and all note/index writes go through an atomic same-dir
  temp-file + `os.replace`, so a reader never sees a half-written file and two
  saves can't interleave a note write with another save's `index.md`
  regeneration. The optimistic-concurrency check (`note_version`) is now
  re-validated inside the lock. Reads stay lock-free (atomic renames keep them
  consistent). The lock and temp files are dotfiles, excluded from listings,
  exports, and imports. Verified with a 24-process concurrency test.
- `omind reindex` — regenerate `index.md`'s Recent Memories list under the same
  write lock. Lets a session that wrote a note file directly (the reliable path
  when the Obsidian MCP stalls on permission prompts) refresh the index safely
  instead of hand-editing the shared `index.md` and racing other sessions.
- SessionStart hook now injects the OMI priming notes' *content* (`index.md`,
  `Memory Workflow.md`, `CLAUDE CODE PERSONALITY.md`) directly into context
  instead of only emitting a "go read OMI" reminder — so the vault is present
  at session start whether or not the agent issues reads. Per-file 16K cap
  guards context; falls back to the read-the-vault reminder if no note is
  readable.
- Auto-memory hooks: `omind setup` now idempotently installs Claude Code hooks
  (PostToolUse, Stop, SessionStart) into `~/.claude/settings.json` so every
  agent action is recorded into a per-day OMI journal note
  (`Session Journal YYYY-MM-DD.md`, tagged `#session-journal`) — complementing
  hand-authored curated notes. The hook handler is a new internal subcommand
  `omind hook <event>` (new module `src/omind/hooks.py`): it reads the hook's
  stdin JSON and appends one bullet under an `O_APPEND`+`flock` write (never
  blocks or fails the agent), while SessionStart injects a "read OMI" reminder.
  The merge preserves existing settings keys and user-authored hooks, replaces
  only omind's own entries (matched by an `omind hook` marker), and updates on
  vault-path drift. `omind doctor` verifies the hooks are installed. With tests.
- `omind export` / `omind import` to store and load the entire OMI dataset on
  request. Two formats via `--format`: `json` (a human-readable, diffable
  bundle of every note's raw Markdown + parsed fields; the derived `index.md`
  is omitted and regenerated on import) and `targz` (a byte-for-byte snapshot
  of the whole OMI folder, including `.obsidian/`, for full-fidelity
  migration). `import` auto-detects the format by extension. Import identity is
  the filename and is content-aware: new notes are added, byte-identical ones
  are no-ops, and notes whose content differs are skipped (on-disk copy kept)
  unless `--force` is given. Imports never delete; archive members are
  path-traversal guarded. New module `src/omind/transfer.py` with tests.
- `docs/mesh.md` — design for the 2.0.0 **git-backed memory mesh**: full
  peer-to-peer replication of the OMI folder over git (no central server, full
  offline operation), building on the existing per-node write safety with
  cross-node Lamport versioning, a field-level conflict merge over `NoteFields`,
  and **soft-delete** (disable / restore) instead of tombstoned hard deletes.
  Design only — not yet implemented. Linked from the README roadmap.

### Fixed

- `claude_config_path()` pointed at `~/.claude/.claude.json`, which never
  exists — Claude Code stores `mcpServers` in `~/.claude.json`. As a result
  `registered_server()` always returned `None`, so `omind doctor` reported a
  false `[✗] MCP server 'obsidian' not registered at user scope` even when
  `claude mcp get obsidian` showed it Connected, and `omind setup` re-runs hit
  `claude mcp add` → `already exists` (exit 1) instead of being idempotent. Now
  reads `~/.claude.json`, falling back to the legacy path only if the canonical
  file is absent. Added regression tests in `tests/test_provision.py`.

### Changed

- CI now runs `mypy src`. The project was already `strict = true` in
  `pyproject.toml`, but neither the GitHub Actions nor the Woodpecker
  pipeline actually invoked the type checker.
- CI now runs `pip-audit`. Both pipelines scan the resolved dependency
  tree for known CVEs after the `mypy src` step; `pip-audit>=2.10.0` is
  in the `dev` extra so the scan reproduces locally.
- Internal: `OmindProvisioner.check_prereqs()` is now `-> None`. It only
  ever raises or logs — nothing consumed the missing-tools list it used to
  return.

### Removed

- Dead `.prose-omi li.task` CSS rule. The bundled `marked` renders task
  list items as plain `<li>`, so the selector never matched anything.
- Stale `store.SECTIONS` reference in the `seeds.py` template comment —
  no such symbol exists; the actual parse contract is `store.parse_note`.

## [1.1.0] - 2026-06-04

Fixes a process leak in the provisioned MCP server: `obsidian-mcp` instances
piled up as orphans, one per Claude Code session, and tool calls could appear to
hang. See [docs/troubleshooting.md](docs/troubleshooting.md) for the full
diagnosis.

### Fixed

- `obsidian-mcp` no longer orphans when Claude Code exits. The root cause was
  two-fold: the server never exits on stdin EOF (its file watcher keeps Node
  alive), and the `npx -y obsidian-mcp` wrapper chain swallowed the termination
  signal before it reached Node.

### Changed

- `omind setup` now registers the server as a direct
  `node --require <eof-guard> <obsidian-mcp> <vault>/OMI` command instead of
  `npx -y obsidian-mcp`. `obsidian-mcp` is installed to a stable prefix
  (`~/.claude/mcp-servers/obsidian`) rather than relying on the
  garbage-collectable npx cache, and a small stdin-EOF guard preload makes the
  server exit cleanly on disconnect. Existing `npx`-form registrations are
  migrated automatically on the next `omind setup`.
- Prerequisite check now requires `npm` (used to install the pinned server)
  rather than `npx`.

### Added

- `omind doctor` flags a registration still using the leak-prone `npx` form and
  a missing stdin-EOF guard, and points to `omind setup` to repair them.

## [1.0.0] - 2026-06-03

First stable release. The web UI now runs fully offline and tolerates the OMI
folder being written by Claude Code's MCP and Hermes' cron at the same time.

### Added

- Offline asset vendoring: the SPA no longer loads Tailwind, fonts, or the
  Markdown renderer from a CDN. Tailwind is compiled to a committed stylesheet,
  fonts are served as local `woff2`, and `marked` is bundled. Build inputs live
  under `src/omind/web/tailwind/` and are excluded from the wheel.
- External-change guard: each note carries an opaque version token (mtime +
  size). Saves send the token they last read; if the file changed underneath
  them the API answers `409 Conflict` and the UI offers to overwrite.
- Live list refresh: the sidebar polls for changes every few seconds so notes
  written by other tools appear without a manual reload. Polling pauses while an
  editor is open or the tab is hidden.
- Keyboard shortcuts: `/` focuses search, `n` opens a new note, `Esc` cancels an
  edit, `Ctrl`/`Cmd`+`S` saves, and `j`/`k` move through the list.
- Backlinks panel: the note view lists other notes that `[[wikilink]]` to it.
- `omind doctor`: diagnoses the setup — Node/npx availability, MCP registration
  at user scope, and OMI folder/`.obsidian` config readability.

## [0.3.0] - 2026-06-03

### Added

- Switchable UI in six languages — English, Spanish, French, Arabic, Russian,
  and Chinese — with right-to-left layout for Arabic. The choice persists and
  auto-detects from the browser on first visit.

## [0.2.0] - 2026-06-03

### Changed

- Redesigned the web UI as a themeable, modern interface with five colour
  themes (midnight, carbon, dusk, paper, mint).

### Added

- README screenshot of the web UI.

## [0.1.0] - 2026-06-03

### Added

- `omind setup`: idempotent provisioning of the `obsidian-mcp` server for the
  Claude Code CLI at user scope, over an OMI folder in an Obsidian vault.
- `omind serve`: a localhost FastAPI + Tailwind web app to view, edit, and add
  OMI memory notes, with structured-form and raw-Markdown editing.
- End-user install methods and a `CONTRIBUTING` guide.

[9.5.0]: https://github.com/CryptoJones/omind/releases/tag/v9.5.0
[9.4.0]: https://github.com/CryptoJones/omind/releases/tag/v9.4.0
[9.3.0]: https://github.com/CryptoJones/omind/releases/tag/v9.3.0
[9.2.1]: https://github.com/CryptoJones/omind/releases/tag/v9.2.1
[9.2.0]: https://github.com/CryptoJones/omind/releases/tag/v9.2.0
[9.1.3]: https://github.com/CryptoJones/omind/releases/tag/v9.1.3
[1.1.0]: https://github.com/CryptoJones/omind/releases/tag/v1.1.0
[1.0.0]: https://github.com/CryptoJones/omind/releases/tag/v1.0.0
[0.3.0]: https://github.com/CryptoJones/omind/releases/tag/v0.3.0
[0.2.0]: https://github.com/CryptoJones/omind/releases/tag/v0.2.0
[0.1.0]: https://github.com/CryptoJones/omind/releases/tag/v0.1.0

*Proudly Made in Nebraska. Go Big Red! 🌽 <https://xkcd.com/2347/>*

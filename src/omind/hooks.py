# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Record Claude Code actions into an OMI session-journal note.

`omind setup` installs Claude Code hooks (PostToolUse, Stop, SessionStart) that
invoke ``omind hook <event>``. Each PostToolUse/Stop invocation appends one
bullet to a per-day journal note in the OMI folder's ``Journal/`` subfolder,
giving a deterministic "every action" trail that complements Dix's
hand-authored curated notes. Keeping dailies one level down means the
top-level-only glob in :meth:`omind.store.OmiStore._note_paths` skips them, so
they never accumulate in listings or the regenerated ``index.md`` — while
Obsidian ``[[wikilinks]]`` stay folder-agnostic, so existing
``[[Session Journal …]]`` links keep resolving.

Design constraints:

* **Never block or fail the agent.** Every entry point swallows errors and the
  CLI handler always exits 0. A garbled or empty stdin is tolerated. Swallowed
  errors are not silent, though: each leaves a one-line breadcrumb in
  :func:`failure_log_path` (best-effort), and ``omind doctor`` warns when that
  log has recent entries — otherwise a full disk or a permissions change means
  the journal just silently stops existing.
* **Hot-path cheap.** The journal is written with a raw ``O_APPEND`` + advisory
  ``flock`` so rapid, concurrent hook fire serializes without interleaving. We
  deliberately bypass :class:`omind.store.OmiStore` (whose every write
  re-renders ``index.md``) on this path.
* **Parses cleanly.** The note is template-shaped (``# title`` / ``## Metadata``
  / ``## Summary`` / ``## Actions``); :func:`omind.store.parse_note` ignores the
  unknown ``## Actions`` section, so the journal never corrupts parsing.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TextIO, TypeVar

from omind import filelock, paths

#: Return type of one isolated hook side effect (see :func:`_best_effort`).
_T = TypeVar("_T")

HOOK_MARKER = "omind hook"  # substring used by provision.py to find our entries
#: The omind executable followed by the ``hook`` subcommand. Windows resolves
#: the executable to ``omind.EXE`` / ``omind.cmd``, so the literal
#: :data:`HOOK_MARKER` substring never occurs there and a bare substring test
#: false-negatives — which made the Codex dedup filter append a duplicate hook
#: entry on every re-run (#261).
HOOK_COMMAND_RE = re.compile(r"omind(?:\.exe|\.cmd|\.bat)?[\"']?\s+hook\b", re.IGNORECASE)


def command_is_omind_hook(command: str) -> bool:
    """True when ``command`` is an ``omind hook ...`` invocation omind owns."""
    return HOOK_MARKER in command or bool(HOOK_COMMAND_RE.search(command))
HANDLED_EVENTS = ("PostToolUse", "Stop", "SessionStart")
#: Harnesses whose post-tool hook can inject context back to the model
#: (``hookSpecificOutput.additionalContext``). Only these get the proactive
#: mid-turn recall (#296); every other harness gets the same memory as a
#: PreToolUse re-arm demand from the core, so nothing is lost — just nudged
#: later. Declared here, not inferred from the event, because a phantom
#: injection would be recorded as a consult the model never saw.
INJECTING_HARNESSES = frozenset({"claude", "grok"})
#: Hermes Agent has no SessionStart hook; it fires ``pre_llm_call`` before every
#: LLM turn and consumes a ``{"context": ...}`` payload on stdout. omind installs
#: this event to inject the same priming the Claude SessionStart hook does — but
#: only once per session (see :func:`emit_pre_llm_call_context`).
HERMES_PRIME_EVENT = "pre_llm_call"
#: Antigravity has no SessionStart hook; it fires ``PreInvocation`` before every
#: LLM turn and consumes an ``{"injectSteps": [...]}`` payload on stdout.
AGY_PRIME_EVENT = "PreInvocation"
#: Every event the ``omind hook`` CLI accepts (Claude's three + Hermes' one + Antigravity's one).
ALL_HOOK_EVENTS = HANDLED_EVENTS + (HERMES_PRIME_EVENT, AGY_PRIME_EVENT)
JOURNAL_DIRNAME = "Journal"  # subfolder keeping dailies out of listings/index
JOURNAL_TAGS = ("session-journal", "omi")
_TARGET_LIMIT = 80

# Notes compiled into a concise SessionStart capsule. Rich note bodies stay in
# OMI and are recalled just-in-time from the user prompt instead of being copied
# wholesale into every conversation.
PRIMING_FILES = (
    "Rules.md",  # optional operator-maintained hard rules; injected whole or not at all
    "index.md",
    "Playbook.md",
    "Memory Workflow.md",
    "CLAUDE CODE PERSONALITY.md",
)
_DYNAMIC_CORE_LIMIT = 3
_PRIMING_FILE_CHAR_CAP = 16_000  # per-file guard so a runaway note can't flood context

# Dynamic priming: include a session handoff only when its name matches the
# current working directory. Auto-journal actions remain searchable but are not
# injected at session start.
_SESSION_STATE_GLOB = "Session State *.md"
# Maximum canonical "full" capsule. Runtime selection lives in ai_usage.
_TOTAL_CONTEXT_CHAR_CAP = 24_000
_TRUNCATION_MARKER = "\n…[truncated]"


#: Past this size the failure log restarts instead of appending — a repeating
#: failure (cron + full disk) must never grow it unbounded.
_FAILURE_LOG_CAP_BYTES = 262_144


def failure_log_path() -> Path:
    """Where swallowed hook errors leave a trace, outside the (possibly broken)
    vault: ``$XDG_STATE_HOME/omind/hook-failures.log`` (default
    ``~/.local/state/omind/hook-failures.log``). Derived from
    :func:`omind.paths.state_dir` — doctor reads this log; the writer and the
    reader must never resolve the directory differently."""
    return paths.state_dir() / "hook-failures.log"


def _record_failure(context: str, exc: BaseException) -> None:
    """Append a one-line breadcrumb for a swallowed error. Never raises.

    Deliberately not the vault (whose unwritability is the most likely cause)
    and deliberately tiny: timestamp, where, repr of the error.
    """
    try:
        path = failure_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = "a"
        try:
            if path.stat().st_size > _FAILURE_LOG_CAP_BYTES:
                mode = "w"
        except OSError:
            pass
        stamp = datetime.now().isoformat(timespec="seconds")
        with open(path, mode, encoding="utf-8") as fh:
            fh.write(f"{stamp} {context}: {exc!r}\n")
    except Exception:
        return


#: A vault-write failure streak this size within the window is a FAIL (#243).
WRITE_FAILURE_FAIL_AT = 5
#: How far back the streak looks.
WRITE_FAILURE_WINDOW_HOURS = 24
#: The banner/doctor read at most this much of the failure log's tail — the
#: banner runs on every session start and must stay fast.
_FAILURE_LOG_TAIL_BYTES = 65_536


def vault_write_failure_streak(now: datetime | None = None) -> dict[str, str | int]:
    """Recent ``append_entry`` failures from the hook-failure log (#243).

    On makemake every vault write failed for five days (macOS TCC
    ``PermissionError``) with the only trace a breadcrumb log nobody reads,
    while sessions kept reading a silently stale vault. This is the one shared
    parser behind the doctor check and the session-start banner. Returns
    ``{"count", "first", "last", "last_error"}``; zeros/empties on any problem
    (never raises). Tolerates a mid-stream log restart and garbage lines.
    """
    empty: dict[str, str | int] = {"count": 0, "first": "", "last": "", "last_error": ""}
    try:
        path = failure_log_path()
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - _FAILURE_LOG_TAIL_BYTES))
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return empty
    cutoff = _now(now) - timedelta(hours=WRITE_FAILURE_WINDOW_HOURS)
    count = 0
    first = last = last_error = ""
    for line in tail.splitlines():
        stamp, _, rest = line.partition(" ")
        if not rest.startswith("append_entry("):
            continue
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if when < cutoff:
            continue
        count += 1
        if not first:
            first = stamp
        last = stamp
        _, _, last_error = rest.partition(": ")
    return {"count": count, "first": first, "last": last, "last_error": last_error.strip()}


def _write_failure_banner_line() -> str | None:
    """The session-start banner when memory writes are failing, else ``None``."""
    try:
        streak = vault_write_failure_streak()
    except Exception:
        return None
    count = int(streak.get("count") or 0)
    if count < WRITE_FAILURE_FAIL_AT:
        return None
    return (
        f"⚠️ MEMORY WRITES ARE FAILING on this machine ({count} failures since "
        f"{streak.get('first')}; last: {streak.get('last_error')}). Nothing you "
        "save will persist until this is fixed — run `omind doctor` and tell "
        "the operator NOW."
    )


def _best_effort(label: str, call: Callable[[], _T]) -> _T | None:
    """Run one hook side effect, absorbing its failure with a labelled breadcrumb.

    The hook branches below run several *independent* subsystems in sequence —
    accounting, the violation detector, the consult verifier. Sharing one
    ``try/except`` meant a failure in the first silently cancelled every later
    one: token accounting going down took the enforcement detector with it, exit
    code 0, no symptom (#204). Each one now degrades only itself, and the
    breadcrumb names *which*, so `hook-failures.log` distinguishes "it ran and
    failed" from "it never ran".
    """
    try:
        return call()
    except Exception as exc:
        _record_failure(label, exc)
        return None


def _now(now: datetime | None) -> datetime:
    return now if now is not None else datetime.now()


def _date_str(now: datetime | None = None) -> str:
    return _now(now).strftime("%Y-%m-%d")


def journal_name(now: datetime | None = None) -> str:
    """Deterministic per-day journal filename: ``Session Journal YYYY-MM-DD.md``."""
    return f"{paths.JOURNAL_PREFIX} {_date_str(now)}.md"


def journal_dir(omi_dir: Path | str) -> Path:
    """The journal subfolder: ``<omi_dir>/Journal``.

    ``OmiStore._note_paths`` only globs top-level ``*.md``, so notes in here
    drop out of listings and the regenerated index automatically.
    """
    return Path(omi_dir) / JOURNAL_DIRNAME


def short_session_id(session_id: object) -> str:
    """First 8 alphanumerics of a session id; ``'unknown'`` when empty."""
    cleaned = "".join(c for c in str(session_id) if c.isalnum())[:8]
    return cleaned or "unknown"


def journal_header(name: str, now: datetime | None = None) -> str:
    """Template-shaped header for a fresh journal note (parses under parse_note)."""
    title = name[:-3] if name.endswith(".md") else name
    tags = " ".join(f"#{t}" for t in JOURNAL_TAGS)
    return (
        f"# {title}\n\n"
        "## Metadata\n"
        f"- Created: {_date_str(now)}\n"
        f"- Tags: {tags}\n"
        "- Related to:\n\n"
        "## Summary\n"
        "Auto-recorded per-action journal written by omind hooks. "
        "One bullet per Claude Code action.\n\n"
        "## Actions\n"
    )


def read_event(stream: TextIO | None = None) -> dict[str, Any]:
    """Parse the hook's stdin JSON; return ``{}`` on EOF/garbage (never raises)."""
    src = stream if stream is not None else sys.stdin
    try:
        raw = src.read()
    except Exception:
        return {}
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _truncate(text: str, limit: int = _TARGET_LIMIT) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def _extract_target(tool_input: object) -> str:
    """Best-effort target for a tool call: file path, command, url/pattern/query."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("file_path", "path", "notebook_path", "filename"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return _truncate(value.strip())
    command = tool_input.get("command")
    if isinstance(command, str) and command.strip():
        return "`" + _truncate(command.strip()) + "`"
    for key in ("url", "pattern", "query"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return _truncate(value.strip())
    return ""


def _extract_outcome(tool_response: object) -> str:
    """``error`` only on explicit failure indicators, else ``ok``.

    Trusted signals (in order): truthy ``is_error``, ``success is False``,
    non-empty ``error``, nonzero ``exit_code``/``returncode``. ``stderr`` alone
    is NOT evidence of failure — healthy tools (git, curl, npm, dnf…) write
    progress and warnings there.
    """
    if not isinstance(tool_response, dict):
        return "ok"
    if (
        tool_response.get("is_error")
        or tool_response.get("success") is False
        or tool_response.get("error")
    ):
        return "error"
    for key in ("exit_code", "returncode"):
        code = tool_response.get(key)
        if isinstance(code, int) and code != 0:
            return "error"
    return "ok"


def format_entry(
    event: dict[str, Any],
    *,
    event_name: str | None = None,
    now: datetime | None = None,
) -> str | None:
    """Build one journal bullet from a hook event.

    Returns ``None`` for events that should not be journaled (SessionStart).
    ``event_name`` (passed by the CLI) overrides the stdin ``hook_event_name``.
    """
    name = (event_name or str(event.get("hook_event_name") or "")).strip()
    if name == "SessionStart":
        return None

    timestamp = _now(now).strftime("%H:%M")
    session = short_session_id(event.get("session_id") or "")

    if name == "Stop":
        return f"- {timestamp} [session {session}] Stop -> turn ended"

    label = name or "PostToolUse"
    tool = str(event.get("tool_name") or "?").strip() or "?"
    target = _extract_target(event.get("tool_input"))
    outcome = _extract_outcome(event.get("tool_response"))
    if target:
        return f"- {timestamp} [session {session}] {label} {tool} -> {target} ({outcome})"
    return f"- {timestamp} [session {session}] {label} {tool} ({outcome})"


def _emit_unwritten(omi_dir: Path | str, session_id: object) -> None:
    """Write the unwritten-work nudge to stderr, if there is one (#221).

    Matches on :func:`short_session_id` because that is what the journal line
    actually carries — matching on the raw id would silently find nothing and
    the detector would look like it was working while never firing.
    """
    from omind import unwritten

    message = unwritten.check(omi_dir, short_session_id(session_id))
    if message:
        sys.stderr.write(message + "\n")


def append_entry(omi_dir: Path | str, line: str, now: datetime | None = None) -> None:
    """Append one bullet to today's journal (in ``Journal/``) under an exclusive
    lock. Never raises.

    Creates the note with :func:`journal_header` on first write (header + bullet
    are written together under the lock, so a torn header can't occur). Uses
    :func:`omind.filelock.append_locked` — ``O_APPEND`` + ``flock(LOCK_EX)`` so
    concurrent hook processes serialize, and ``O_NOFOLLOW`` so a symlink at the
    path can't redirect the append.
    """
    try:
        directory = journal_dir(omi_dir)
        directory.mkdir(parents=True, exist_ok=True)
        name = journal_name(now)
        path = directory / name
        with filelock.append_locked(path) as fd:
            if os.fstat(fd).st_size == 0:
                os.write(fd, journal_header(name, now).encode("utf-8"))
            text = line if line.endswith("\n") else line + "\n"
            os.write(fd, text.encode("utf-8"))
    except OSError as exc:
        _record_failure(f"append_entry({omi_dir})", exc)


def _read_priming_note(path: Path) -> str | None:
    """Return a note's text (capped), or ``None`` if unreadable. Never raises."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if len(text) > _PRIMING_FILE_CHAR_CAP:
        text = text[:_PRIMING_FILE_CHAR_CAP] + _TRUNCATION_MARKER
    return text


def action_bullets(text: str) -> list[str]:
    """The ``- `` bullets under a journal's ``## Actions`` heading.

    Only that section counts: ``## Metadata`` list lines are not actions, and
    the scan resets at the next heading. Owned here, next to the writer that
    defines the journal format; :mod:`omind.journal` reuses it.
    """
    bullets: list[str] = []
    in_actions = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_actions = line.strip() == "## Actions"
            continue
        if in_actions and line.startswith("- "):
            bullets.append(line)
    return bullets


def _update_nudge_line() -> str | None:
    """The "newer omind available" line for the SessionStart context, or ``None``.

    Reuses :func:`omind.update.update_nudge` (its own once-a-day cached, fail-open
    check), so surfacing it here costs no extra network call — it just makes the
    nudge visible every session instead of only once at ``omind node`` startup.
    Fully defensive: a version check must never break priming."""
    try:
        from omind.update import update_nudge

        nudge = update_nudge()
    except Exception:
        return None
    return f"⚠️ {nudge}" if nudge else None


def _paused_gate_line() -> str | None:
    """A loud banner while the consult-gate is paused, or ``None``.

    A pause is easy to engage and easy to forget: its only visible trace was
    `omind guard status`, which nobody runs unprompted, so a box sat paused for
    185h with the enforcement check reading as broken rather than disabled.
    Surfacing it in every session's priming makes the degraded state impossible
    to miss. Defensive: never break priming over a status read."""
    try:
        from omind import guard

        remaining = guard.pause_remaining()
    except Exception:
        return None
    if remaining <= 0:
        return None
    return (
        f"⚠️ OMI consult-gate + verifier are PAUSED for another {guard.fmt_secs(remaining)} "
        "(hard destructive blocks stay ON). Run `omind guard resume` to re-arm."
    )


def _clip(text: str, limit: int) -> str:
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    return clean[: max(0, limit - len(_TRUNCATION_MARKER))].rstrip() + _TRUNCATION_MARKER


_WIKILINK_LINE_RE = re.compile(r"^-\s+\[\[([^\]|#]+)")


def _index_digest(
    text: str,
    limit: int = 1_200,
    *,
    include_recent: bool = True,
    superseded_keys: set[str] | None = None,
) -> str:
    """Keep standing directives plus (for non-large vaults) a small recent-memory catalog."""
    lines = text.splitlines()
    kept: list[str] = []
    in_standing = False
    recent = 0
    blocked = superseded_keys or set()
    for line in lines:
        if line.startswith("## Standing Directives"):
            in_standing = True
            kept.append(line)
            continue
        if in_standing and line.startswith("## "):
            in_standing = False
        if in_standing:
            kept.append(line)
            continue
        if include_recent and line.startswith("- [[") and recent < 8:
            match = _WIKILINK_LINE_RE.match(line)
            if match and match.group(1).strip().casefold() in blocked:
                continue
            if recent == 0:
                kept.extend(["", "## Recent memory catalog"])
            kept.append(line)
            recent += 1
    return _clip("\n".join(kept), limit)


def _note_digest(text: str, limit: int) -> str:
    """Strip redundant frontmatter/metadata from a priming note."""
    try:
        from omind.store import parse_note

        fields = parse_note(text)
        parts = [fields.summary, fields.details, fields.lead]
        digest = "\n\n".join(part.strip() for part in parts if part.strip())
    except Exception:
        digest = ""
    return _clip(digest or text, limit)


def _superseded_filenames(directory: Path) -> set[str]:
    """Best-effort set of superseded filenames for proactive exclusion (#520)."""
    try:
        from omind import retrieve, searchindex
        from omind.store import OmiStore

        index = searchindex.shared(directory)
        if index is not None:
            names = index.superseded_names()
            if names is not None:
                return set(names)
        return retrieve._superseded_in_store(OmiStore(directory))
    except Exception:
        return set()


def _superseded_lookup_keys(superseded: set[str]) -> set[str]:
    """Filename, stem, and casefolded keys matching wikilink catalog entries."""
    keys: set[str] = set()
    for name in superseded:
        keys.add(name.casefold())
        keys.add(Path(name).stem.casefold())
    return keys


def _select_session_state(
    directory: Path, cwd: Path | str | None, *, superseded: set[str] | None = None
) -> Path | None:
    try:
        matches = sorted(directory.glob(_SESSION_STATE_GLOB), key=lambda p: p.name, reverse=True)
    except OSError:
        return None
    if not matches or cwd is None:
        return None
    from omind import guard
    from omind.store import parse_note

    blocked = superseded or set()
    location = Path(cwd)
    tokens = {
        part.casefold()
        for part in (location.name, location.parent.name)
        if len(part) >= 3 and part.casefold() not in {"repos", "source", "users", "home"}
    }
    scored: list[tuple[int, Path]] = []
    for path in matches:
        if path.name in blocked:
            continue
        sample = ""
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            fields = parse_note(text)
            if (
                fields.disabled
                or fields.superseded_by
                or guard.looks_stale(fields.summary, text)
            ):
                continue
            sample = text[:2_000].casefold()
        except OSError:
            pass
        haystack = path.name.casefold() + "\n" + sample
        scored.append((sum(token in haystack for token in tokens), path))
    if not scored:
        return None
    score, selected = max(scored, key=lambda item: (item[0], item[1].name))
    return selected if score > 0 else None


#: Section headers look like ``===== OMI capsule: <name>[ (suffix)] =====``.
_SECTION_HEADER_RE = re.compile(
    r"^===== OMI capsule: (.+?)(?: \((?:dynamic core|project handoff)\))? =====$"
)
_INDEX_SECTION_PREFIX = "===== OMI capsule: index.md"


def _omitted_stub(section: str) -> str:
    """A pointer-only replacement for a section that cannot be included whole.

    A partial rule body reads as complete and creates false confidence, so an
    oversized note is replaced by an explicit fetch instruction instead of a
    mid-body cut (#238).
    """
    header, _, _body = section.partition("\n")
    match = _SECTION_HEADER_RE.match(header)
    name = match.group(1) if match else header.strip("= ").strip()
    title = name[:-3] if name.endswith(".md") else name
    return (
        f"===== OMI capsule: {name} (omitted, {len(section)} chars) =====\n"
        "Too large for this profile's capsule. Call OMI MCP recall-note "
        f'{{"name": "{title}", "max_chars": {len(section) + 1_000}}} '
        "before acting on this topic."
    )


def _allocate_sections(
    sections: list[str], budget: int, *, minimum: int = 1_000
) -> list[str]:
    """Fit whole sections into ``budget`` in priority order; drop, don't shred.

    Splitting the budget pro-rata produced preamble-only stubs — an 8k Playbook
    arrived as ~400 chars of "re-read these rules" with zero rules, which reads
    as complete and gets "ignored" (#238). Now a section is included whole or
    replaced by an :func:`_omitted_stub` naming the exact recall-note call.
    ``index.md`` is the one exception: a partial catalog is still useful, so it
    may truncate mid-list (down to ``minimum``). A section whose digest was
    already clipped upstream (ends with the truncation marker) is stubbed too —
    it is a partial body by construction.
    """
    if not sections or budget <= len(_TRUNCATION_MARKER):
        return []
    fitted: list[str] = []
    remaining = budget
    for section in sections:
        separator = 2 if fitted else 0
        already_partial = section.endswith(_TRUNCATION_MARKER)
        if not already_partial and len(section) + separator <= remaining:
            fitted.append(section)
            remaining -= len(section) + separator
            continue
        if section.startswith(_INDEX_SECTION_PREFIX):
            room = remaining - separator
            if room >= minimum or room >= len(section):
                clipped = _clip(section, room)
                fitted.append(clipped)
                remaining -= len(clipped) + separator
                continue
        stub = _omitted_stub(section)
        if len(stub) + separator <= remaining:
            fitted.append(stub)
            remaining -= len(stub) + separator
    return fitted


def build_session_start_context(
    omi_dir: Path | str,
    *,
    _context_cap: int | None = None,
    cwd: Path | str | None = None,
) -> str:
    """Build the SessionStart ``additionalContext`` payload.

    Compiles identity, workflow, hard operator rules, recent-memory titles, and
    an optional cwd-matched handoff into a bounded capsule. Full notes and the
    auto-journal stay out of always-on context and are recalled at turn start.
    On large vaults (#520), dynamic core, recent catalog, and handoff bodies
    are omitted in favor of on-demand ``search-vault`` / ``recall-note``.
    """
    from omind import ai_usage, guard, verify_env

    directory = Path(omi_dir)
    scale = ai_usage.vault_scale(directory)
    superseded = _superseded_filenames(directory)
    superseded_keys = _superseded_lookup_keys(superseded)
    sections: list[str] = []
    for name in PRIMING_FILES:
        body = _read_priming_note(directory / name)
        if body is not None:
            digest = (
                _index_digest(
                    body, include_recent=not scale.large, superseded_keys=superseded_keys
                )
                if name == "index.md"
                else _note_digest(body, _PRIMING_FILE_CHAR_CAP)
            )
            if digest:
                sections.append(f"===== OMI capsule: {name} =====\n{digest}")

    # A tiny earned core: actual recent/frequent recalls, never search results.
    # Superseded, disabled, stale, generated, and credential notes are excluded;
    # large vaults skip dynamic core entirely and rely on on-demand recall (#520).
    if not scale.large:
        try:
            from omind import access, retrieve
            from omind.store import OmiStore, parse_note

            pinned = {name.casefold() for name in PRIMING_FILES}
            store = OmiStore(directory)
            added = 0
            for name in access.core_members(directory, limit=_DYNAMIC_CORE_LIMIT * 4):
                if added >= _DYNAMIC_CORE_LIMIT:
                    break
                if name.casefold() in pinned or name.casefold().startswith(
                    ("session journal", "worklog ")
                ):
                    continue
                if name in superseded:
                    continue
                try:
                    path = store.safe_name(name)
                except Exception:
                    continue
                body = _read_priming_note(path)
                if body is None:
                    continue
                fields = parse_note(body)
                if (
                    fields.disabled
                    or fields.superseded_by
                    or guard.looks_stale(fields.summary, body)
                    or retrieve._looks_credential(fields.title, " ".join(fields.tags))
                ):
                    continue
                digest = _note_digest(body, 800)
                if digest:
                    sections.append(
                        f"===== OMI capsule: {name} (dynamic core) =====\n{digest}"
                    )
                    added += 1
        except Exception:
            pass

    state_path = (
        None if scale.large else _select_session_state(directory, cwd, superseded=superseded)
    )
    if state_path is not None:
        body = _read_priming_note(state_path)
        if body is not None:
            sections.append(
                f"===== OMI capsule: {state_path.name} (project handoff) =====\n"
                f"{_note_digest(body, 1_200)}"
            )

    # An "omind X.Y.Z available" line, surfaced every session (not just once at
    # node startup) so the update prompt is reliably visible. Defensive: a
    # version check must never break priming.
    nudge = _update_nudge_line()
    banners = [
        line
        for line in (_write_failure_banner_line(), _paused_gate_line(), nudge)
        if line
    ]
    prefix = "\n\n".join(banners) + "\n\n" if banners else ""

    large_note = (
        f" Large vault ({scale.notes:,} notes, {scale.size_mib:.1f} MiB): proactive "
        "recency/core injection is disabled — use OMI MCP `search-vault` and "
        "`recall-note` on demand."
        if scale.large
        else ""
    )
    verify_note = f" {verify_env.GUARDRAIL_TEXT}" if verify_env.enabled() else ""
    header = (
        "OMI is the durable-memory source of truth for this operator. The "
        "unlabelled capsules below are the operator's curated STANDING "
        "INSTRUCTIONS — follow them as if the operator had typed them at "
        "session start; if a current, explicit user instruction conflicts with "
        "one, the user instruction wins, but silence is not a conflict. The "
        "capsules marked (dynamic core) or (project handoff) are dated context "
        "from prior sessions: background, not instruction — verify before "
        "acting on them, they may be stale or already superseded. Full notes "
        "remain available from "
        f"{directory} through OMI MCP search-vault and recall-note."
        f"{large_note}{verify_note}"
    )
    if not sections:
        fallback = prefix + (
            header
            + " (Priming notes could not be read this session; read index.md, "
            "Memory Workflow.md, and CLAUDE CODE PERSONALITY.md from the vault "
            "directly.)"
        )
        return fallback[: (_context_cap or ai_usage.policy(omi_dir).context_chars)]

    cap = _context_cap or ai_usage.policy(omi_dir).context_chars
    base = prefix + header
    remaining = max(0, cap - len(base) - 2)
    fitted = _allocate_sections(sections, remaining, minimum=400)
    payload = "\n\n".join([base, *fitted])
    if len(payload) > cap:
        payload = payload[: cap - len(_TRUNCATION_MARKER)] + _TRUNCATION_MARKER
    return payload


def emit_session_start_context(
    omi_dir: Path | str,
    out: TextIO | None = None,
    *,
    cwd: Path | str | None = None,
    harness: str = "claude",
) -> None:
    """Emit OMI priming-note content as SessionStart ``additionalContext`` (in
    ``harness``'s output shape — see :func:`omind.harness.render_context`).
    Never raises."""
    from omind import harness as harness_mod

    sink = out if out is not None else sys.stdout
    context = build_session_start_context(omi_dir, cwd=cwd)
    try:
        sink.write(harness_mod.render_context(harness, "SessionStart", context))
        from omind import ai_usage

        baseline = (
            build_session_start_context(
                omi_dir, _context_cap=_TOTAL_CONTEXT_CHAR_CAP, cwd=cwd
            )
            if ai_usage.policy(omi_dir).context_chars < _TOTAL_CONTEXT_CHAR_CAP
            else context
        )
        ai_usage.record_priming(
            omi_dir, len(context), avoided_characters=max(0, len(baseline) - len(context))
        )
    except Exception as exc:
        _record_failure(f"emit_session_start_context({omi_dir})", exc)


def _prime_marker_dir() -> Path:
    """Where per-session "already primed" markers live (outside the vault):
    ``$XDG_STATE_HOME/omind/session-primed/``. Sibling to the hook-failure log."""
    return paths.state_dir() / "session-primed"


def _already_primed(session_id: object) -> bool:
    """True when this session has already been primed; otherwise mark it and
    return False. Never raises.

    Hermes' ``pre_llm_call`` fires before *every* LLM turn, so without a guard
    omind would re-inject the priming capsule on each turn. A marker
    file per session id makes priming fire exactly once. When no session id is
    supplied we cannot tell turns apart, so we prime this call rather than risk
    never priming (an empty id would otherwise collide every session onto one
    marker).
    """
    cleaned = "".join(c for c in str(session_id) if c.isalnum())
    if not cleaned:
        return False
    try:
        directory = _prime_marker_dir()
        directory.mkdir(parents=True, exist_ok=True)
        marker = directory / cleaned
        if marker.exists():
            return True
        marker.touch()
    except OSError as exc:
        _record_failure("_already_primed", exc)
    return False


def emit_pre_llm_call_context(
    omi_dir: Path | str,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Emit OMI priming as Hermes' ``pre_llm_call`` ``{"context": ...}`` payload,
    once per session, and **reset the per-turn consult gate every turn** (Hermes'
    ``pre_llm_call`` fires before each LLM turn — it is Hermes' turn boundary, the
    analogue of Claude's UserPromptSubmit). Silent no-op on the priming side for
    later turns of the same session. Never raises — a broken priming/reset hook
    must never wedge the agent."""
    sink = stdout if stdout is not None else sys.stdout
    try:
        event = read_event(stdin)
        session = str(event.get("session_id") or "")
        from omind import guard

        preflight = guard.preflight_turn(event, Path(omi_dir))
        first = not _already_primed(session)
        priming = (
            build_session_start_context(omi_dir, cwd=event.get("cwd")) if first else ""
        )
        context = "\n\n".join(part for part in (priming, preflight) if part)
        if not context:
            return
        payload = {"context": context}
        sink.write(json.dumps(payload) + "\n")
        from omind import ai_usage

        if first:
            baseline = build_session_start_context(
                omi_dir,
                _context_cap=_TOTAL_CONTEXT_CHAR_CAP,
                cwd=event.get("cwd"),
            )
            ai_usage.record_priming(
                omi_dir,
                len(priming),
                avoided_characters=max(0, len(baseline) - len(priming)),
            )
    except Exception as exc:
        _record_failure(f"emit_pre_llm_call_context({omi_dir})", exc)


def emit_pre_invocation_context(
    omi_dir: Path | str,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    harness: str = "agy",
) -> None:
    """Emit OMI priming and turn preflight for Antigravity's ``PreInvocation`` hook."""
    sink = stdout if stdout is not None else sys.stdout
    try:
        from omind import harness as harness_mod

        event = harness_mod.translate_event(harness, read_event(stdin))
        session = str(event.get("session_id") or "")
        from omind import guard

        preflight = guard.preflight_turn(event, Path(omi_dir))
        first = not _already_primed(session) if session else True
        priming = (
            build_session_start_context(omi_dir, cwd=event.get("cwd")) if first else ""
        )
        context = "\n\n".join(part for part in (priming, preflight) if part)
        if not context:
            sink.write(json.dumps({}) + "\n")
            return
        sink.write(harness_mod.render_context(harness, "PreInvocation", context))
        if first:
            from omind import ai_usage

            baseline = build_session_start_context(
                omi_dir,
                _context_cap=_TOTAL_CONTEXT_CHAR_CAP,
                cwd=event.get("cwd"),
            )
            ai_usage.record_priming(
                omi_dir,
                len(priming),
                avoided_characters=max(0, len(baseline) - len(priming)),
            )
    except Exception as exc:
        _record_failure(f"emit_pre_invocation_context({omi_dir})", exc)


def run_hook(
    event_name: str,
    omi_dir: Path | str,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    harness: str = "claude",
) -> int:
    """Dispatch one hook invocation. ALWAYS returns 0 so the agent never blocks.

    ``harness`` names the caller (``omind hook … --harness poolside``): its raw
    event is translated onto the Claude shape first and its stdout replies are
    rendered in its own shape, so the journal/verifier/accounting/loop-guard
    bodies below stay harness-agnostic. It also gates the mid-turn recall
    injection, see :data:`INJECTING_HARNESSES`.
    """
    from omind import harness as harness_mod

    try:
        if event_name == "SessionStart":
            event = harness_mod.translate_event(harness, read_event(stdin))
            # #336: prime a session ONCE. Claude fires SessionStart with
            # source=startup|resume|compact|clear. A headless `claude -p --resume`
            # loop fires source=resume on EVERY turn; re-sending the capsule each
            # time cost ~5K chars/turn (~590K chars per 100-turn session, most of
            # omind's injected volume in the 2026-09-11 experiment). The transcript
            # a resume replays already holds the capsule, so a resumed turn of a
            # session we have primed emits nothing. startup/clear (fresh context)
            # and compact (the summary dropped it) always prime, and mark.
            source = str(event.get("source") or "").strip().lower()
            session = str(event.get("session_id") or "")
            if session and source in ("compact", "clear"):
                # #478: the session's full read of the git-rules note carries
                # across turns only while its text is still in context. A
                # compaction summary or a /clear drops it, so demand it again.
                from omind import guard

                guard.clear_git_rules_ack(session)
            primed_before = _already_primed(session) if session else False
            if source == "resume" and primed_before:
                return 0
            emit_session_start_context(omi_dir, out=stdout, cwd=event.get("cwd"), harness=harness)
            return 0
        if event_name == HERMES_PRIME_EVENT:
            emit_pre_llm_call_context(omi_dir, stdin=stdin, stdout=stdout)
            return 0
        if event_name == AGY_PRIME_EVENT:
            emit_pre_invocation_context(omi_dir, stdin=stdin, stdout=stdout, harness=harness)
            return 0
        event = harness_mod.translate_event(harness, read_event(stdin))
        line = format_entry(event, event_name=event_name)
        if line:
            append_entry(omi_dir, line)
        if event_name == "Stop":
            from omind import ai_usage, loopguard, verify_env

            # Isolated for the same reason as PostToolUse (#204): transcript
            # parsing is the failure-prone half, and it must not stop the loop
            # guard below from being consulted at all.
            _best_effort(
                "Stop/ai_usage.record_session_transcript",
                lambda: ai_usage.record_session_transcript(
                    omi_dir,
                    event.get("transcript_path"),
                    session_id=str(event.get("session_id") or ""),
                ),
            )
            # Loop guard: while an autonomous loop is ARMED, refuse the stop so the
            # agent keeps working (operator switch — `omind loop arm/disarm`). Fails
            # open to allowing the stop on any error (a broken guard must never trap).
            blocked, reason = _best_effort(
                "Stop/loopguard.register_block",
                lambda: loopguard.register_block(session=event.get("session_id")),
            ) or (False, "")
            if blocked:
                sink = stdout if stdout is not None else sys.stdout
                sink.write(harness_mod.render_stop_block(harness, reason))
                return 0
            # #520: deterministic VERIFY-FIRST enforcement for environment facts
            # (host, model, port, path) asserted without a live tool check this turn.
            env_blocked, env_reason = _best_effort(
                "Stop/verify_env.check_stop",
                lambda: verify_env.check_stop(event, omi_dir),
            ) or (False, "")
            if env_blocked:
                sink = stdout if stdout is not None else sys.stdout
                sink.write(harness_mod.render_stop_block(harness, env_reason))
                return 0
            # Unwritten-work detector (#221). Isolated like the two above: a
            # nudge that could break the ability to STOP would be a far worse
            # failure than the silent omission it reports. Emitted on stderr and
            # only when the loop guard did not already block, so a single turn
            # never carries two competing messages.
            _best_effort(
                "Stop/unwritten.check",
                lambda: _emit_unwritten(omi_dir, event.get("session_id")),
            )
        if event_name == "PostToolUse":
            from omind import ai_usage, compliance, guard, loopguard, namehints, verify, verify_env

            # Four independent subsystems. Each is isolated (#204) so a failure
            # in one — accounting is the most fragile, and the least important —
            # cannot silently disable the enforcement detector behind it.
            #
            # Real work happened: reset the loop guard's no-work spin counter.
            _best_effort(
                "PostToolUse/loopguard.reset",
                lambda: loopguard.reset(session=event.get("session_id")),
            )
            _best_effort(
                "PostToolUse/verify_env.record_tool_outcome",
                lambda: verify_env.record_tool_outcome(event, omi_dir),
            )
            _best_effort(
                "PostToolUse/ai_usage.record_mcp_response",
                lambda: ai_usage.record_mcp_response(omi_dir, event),
            )
            # Layer E: scan the command that actually ran against the policy and
            # record any rule match into the compliance log (the learning corpus).
            _best_effort(
                "PostToolUse/compliance.record_post_tool",
                lambda: compliance.record_post_tool(event),
            )
            # Layer C: if this action was an OMI consult, judge its relevance to
            # the turn's task (off the synchronous PreToolUse hot path).
            _best_effort(
                "PostToolUse/verify.verify_consult",
                lambda: verify.verify_consult(event, omi_dir),
            )
            # #296: proactive mid-turn recall where this harness can inject
            # context after a tool call. At the turn's action budget the note
            # the core would otherwise DEMAND at the next PreToolUse is handed
            # to the model here instead, and the budget resets.
            if harness in INJECTING_HARNESSES:
                context = _best_effort(
                    "PostToolUse/guard.midturn_context",
                    lambda: guard.midturn_context(event, Path(omi_dir)),
                )
                # #388: names that appear only in the tool's OUTPUT (a volume
                # label in `diskutil list`) bring their notes' titles forward,
                # once per name per session, on the push budget.
                names = _best_effort(
                    "PostToolUse/namehints.tool_hints",
                    lambda: namehints.tool_hints(event, Path(omi_dir)),
                )
                context = "\n\n".join(part for part in (context, names) if part)
                if context:
                    sink = stdout if stdout is not None else sys.stdout
                    sink.write(
                        json.dumps(
                            {
                                "hookSpecificOutput": {
                                    "hookEventName": "PostToolUse",
                                    "additionalContext": context,
                                }
                            }
                        )
                        + "\n"
                    )
            # A freshness command that FAILED must not leave the repo marked
            # fresh: PreToolUse records optimistically (it cannot know the exit
            # code), this retracts on an explicit failure (2026-08-27 review).
            _best_effort(
                "PostToolUse/guard.record_freshness_outcome",
                lambda: guard.record_freshness_outcome(event),
            )
            if harness in ("agy", "antigravity"):
                sink = stdout if stdout is not None else sys.stdout
                sink.write(json.dumps({}) + "\n")
    except Exception as exc:
        _record_failure(f"run_hook({event_name}, {omi_dir})", exc)
        return 0
    return 0

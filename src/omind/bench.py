# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""``omind bench`` — measure this vault's retrieval cost, in time and in tokens.

Every performance fix in omind's history so far was reactive: someone noticed a
slow path, it got a cache, the CHANGELOG recorded it, and nothing measured it
again. This module makes the two numbers that actually matter observable on a
real vault:

* **latency** — build the index, refresh it incrementally, and run queries both
  through the index and through the pre-index full-vault scan, so the speedup is
  a measurement rather than a claim.
* **tokens** — the size of what a session actually pays for: the MCP tool schema,
  SessionStart capsule, one bounded recall, and the paged-versus-unpaged listing
  payload that used to be ~87k tokens in a single MCP tool result.

Read-only: it never writes a note. It does build/refresh the derived index, which
is disposable by design.
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: Queries used when the caller names none. Deliberately mixed: an exact term, a
#: natural-language question (the case that returned [] before the index), and a
#: multi-word phrase.
SAMPLE_QUERIES = (
    "nebraska",
    "how should I handle a release that fails signing",
    "mesh sync conflict",
)

#: Labelled query→note pairs scored by ``--quality``, drawn from the durable
#: (non-generated) notes in CryptoJones's reference vault. Version-controlled
#: and human-readable on purpose: ranking changes should move these numbers,
#: not merely "look better."
#:
#: **Thirty cases, not five.** The original set was five, which sounds fine
#: until you notice each case is worth 20 percentage points — a change that
#: genuinely improved recall by 10% could not register at all, and did not:
#: the contextual-prefix experiment (#193) scored *identically* on five cases
#: while two of them moved several ranks underneath. Five cases cannot tell
#: "no effect" from "an effect this instrument cannot see."
#:
#: Queries are written the way an agent actually asks — "may I stop when I
#: reach a natural stopping point" — and deliberately avoid echoing their
#: target's title words, so a case cannot be won by literal title matching
#: alone. They were authored from note *contents* before anything was measured,
#: so the set is not tuned to what already ranks well.
#:
#: Two cases are known misses and are kept on purpose:
#:   * "sign in to Claude Code with a Max subscription" — a near-duplicate note
#:     outranks the labelled target. That is a *vault* problem (one fact in two
#:     notes), which is what ``consolidate`` and ``graph frontier`` are for.
#:   * "what quality bar must the code I write meet" — the note says
#:     "production-grade by default, hardened, fault-tolerant" and the query
#:     says "quality bar". No lexical overlap, and the semantic leg does not
#:     bridge it. A real retrieval gap, left visible rather than relabelled.
QUALITY_CASES = (
    (
        'where does long-term assistant memory live',
        'Omi Is The Memory.md',
    ),
    (
        'how does CryptoJones want the assistant to work',
        'Working Preferences - How CryptoJones Wants Me to Operate.md',
    ),
    (
        'what voice and persona should Dix use',
        'Voice and Persona - Dix and Shelly.md',
    ),
    (
        'rules for working in git repos and handling secrets',
        'Operational Rules - Git Repos and Secrets.md',
    ),
    (
        'how should durable memory notes be created',
        'Memory Workflow.md',
    ),
    (
        'how do I sign in to Claude Code with a Max subscription',
        'Claude Code auth Claude Max Pro subscriptions require OAuth.md',
    ),
    (
        'what colour theme did we build for the terminal CLI',
        'Cyberdeck — Claude Code custom theme (~ .claude themes cyberdeck.json).md',
    ),
    (
        'which repo do I clone to start a new MCP server',
        'mcp-server-baseline — private consulting repo for building MCP servers 2026-06-14.md',
    ),
    (
        'how many pull requests before Codeberg throttles me',
        'project-codeberg-rate-limit.md',
    ),
    (
        'what is GayHydra',
        'project-gayhydra.md',
    ),
    (
        'should I hand over commands or run them myself',
        "CJ preference — run commands yourself, don't hand them off 2026-06-13.md",
    ),
    (
        'who starts the Windows test virtual machine',
        'Win11 QEMU VM on pluto — Claude launches it (standing procedure).md',
    ),
    (
        'what quality bar must the code I write meet',
        'Engineering Standards - Scripts and Code.md',
    ),
    (
        'may I stop when I reach a natural stopping point',
        "CryptoJones operating mode — never stop at 'natural stopping points'; standing full "
        'pre-authorization to act.md',
    ),
    (
        'what should I do immediately after bouncing audio',
        'CJ music production ALWAYS auto-open renders in VLC + DRIVE the work (proactive, '
        "don't offload). 2026-07-04 (dix).md",
    ),
    (
        'is adding tests unprompted considered scope creep',
        'feedback-proactive-ci-testing.md',
    ),
    (
        'what art direction was locked for the sequel',
        'Flatline Sessions sequel art style LOCKED — heavy rotoscope plus retro 35mm sci-fi '
        'grammar (2026-07-02).md',
    ),
    (
        'how do I derive scales by dividing the octave equally',
        'Slonimsky — Thesaurus of Scales and Melodic Patterns (systematic-composition '
        'distillation).md',
    ),
    (
        'how does human memory map onto musical time scales',
        'Bob Snyder — Music and Memory An Introduction (psychoacoustics distillation).md',
    ),
    (
        'what decides whether a downbeat feels early or late',
        'Christopher Hasty — Meter as Rhythm (distillation).md',
    ),
    (
        'where is the public website hosted',
        'Web presence — www.cryptojones.dev cryptojones.dev.md',
    ),
    (
        'which machine runs the dedicated game server',
        'XSpaceWar-AI dedicated server — running it on makemake.md',
    ),
    (
        'do the course pipelines share one virtualenv',
        "Course render pipelines SHARE one venv assets models via symlinks — don't delete the "
        'anchor (2026-06-19).md',
    ),
    (
        'which local coding model won the benchmark',
        'MacminiM2Pro_ModelShowdown — benchmark matrix run + dedicated-machine protocol '
        '(2026-07-01).md',
    ),
    (
        'are there better uncensored models for the V620 yet',
        'Model re-sweep 2026-06-27 — late-June uncensored ≤32GB V620 candidates; incumbents '
        'still hold.md',
    ),
    (
        'which old game are we remaking in Godot',
        'Neuromancer Godot remake — contributors to credit + project basics.md',
    ),
    (
        'is the lora explainer translated into other languages',
        'lora-for-hackers-scope.md',
    ),
    (
        'when did the consult gate become graduated',
        'omind 2.45.0 — graduated consult-gate (warn-then-enforce, #98); fleet converged '
        '(2026-06-22).md',
    ),
    (
        'what visual style did UNSDF move to',
        'UNSDF — modern 2D JRPG art overhaul shipped to main (2026-06-30).md',
    ),
    (
        'how is rhythm modelled as interference of periodicities',
        'Schillinger — The Schillinger System of Musical Composition (systematic-composition '
        'distillation).md',
    ),
)



@dataclass
class Measurement:
    """One measured number, with the unit it is measured in."""

    name: str
    value: float
    unit: str
    detail: str = ""

    def format(self) -> str:
        shown = f"{self.value:,.2f}" if self.unit != "count" else f"{int(self.value):,}"
        tail = f"  ({self.detail})" if self.detail else ""
        return f"  {self.name:<34} {shown:>12} {self.unit}{tail}"


@dataclass
class Report:
    vault: str
    measurements: list[Measurement] = field(default_factory=list)

    def add(self, name: str, value: float, unit: str, detail: str = "") -> None:
        self.measurements.append(Measurement(name, value, unit, detail))

    def to_dict(self) -> dict[str, Any]:
        return {
            "vault": self.vault,
            "measurements": [
                {"name": m.name, "value": m.value, "unit": m.unit, "detail": m.detail}
                for m in self.measurements
            ],
        }

    def format(self) -> str:
        lines = [f"omind bench: {self.vault}", ""]
        lines.extend(m.format() for m in self.measurements)
        return "\n".join(lines)


def _number(value: object) -> int:
    """An int from a loosely-typed stats value (0 for anything unusable)."""
    return value if isinstance(value, int) else 0


def _timed(call: Any) -> tuple[float, Any]:
    """``(milliseconds, result)`` for one call."""
    started = time.perf_counter()
    result = call()
    return (time.perf_counter() - started) * 1000.0, result


def run(omi_dir: Path | str, *, queries: tuple[str, ...] = SAMPLE_QUERIES) -> Report:
    """Measure retrieval on ``omi_dir`` and return the report."""
    from omind import ai_usage, embed, hooks, recall, searchindex
    from omind.server import build_server
    from omind.store import OmiStore

    omi = Path(omi_dir).expanduser()
    report = Report(vault=str(omi))
    store = OmiStore(omi)

    notes = store.list_notes()
    report.add("notes in vault", len(notes), "count")
    report.add(
        "semantic leg",
        1 if embed.available() else 0,
        "count",
        str(embed.status()["reason"] or "on"),
    )
    tools = asyncio.run(build_server(omi).list_tools())
    tool_schemas = json.dumps(
        [tool.model_dump(mode="json", exclude_none=True) for tool in tools],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    report.add("MCP tools exposed", len(tools), "count")
    report.add("MCP tool schemas", ai_usage.estimate_tokens(tool_schemas), "tokens")

    if not searchindex.available():
        report.add("search index", 0, "count", "unavailable — search scans the vault")
    else:
        index = searchindex.SearchIndex(omi)
        index.drop()
        cold_ms, built = _timed(index.refresh)
        report.add(
            "index build (from scratch)",
            cold_ms,
            "ms",
            f"{getattr(built, 'reindexed', 0)} notes, {getattr(built, 'embedded', 0)} embedded",
        )
        warm_ms, _ = _timed(index.refresh)
        report.add("index refresh (no changes)", warm_ms, "ms")
        stats = index.stats() or {}
        report.add(
            "index size", _number(stats.get("bytes")) / 1024.0, "KiB",
            f"{_number(stats.get('chunks'))} chunks",
        )

        for query in queries:
            # Bound each lambda to this iteration's values (ruff B023).
            fresh = searchindex.SearchIndex(omi)  # cold: no packed matrix cached
            cold, hits = _timed(lambda q=query, ix=fresh: ix.search(q, limit=10))
            warm, _ = _timed(lambda q=query: index.search(q, limit=10))
            report.add(
                f"search {query[:22]!r}",
                warm,
                "ms",
                f"cold {cold:.1f} ms, {len(hits or [])} hit(s)",
            )
            scan, scanned = _timed(lambda q=query: store._scan_search(q))
            report.add("  same query, pre-index scan", scan, "ms", f"{len(scanned)} hit(s)")

    # Token cost of what a session actually pays for.
    capsule_ms, capsule = _timed(lambda: hooks.build_session_start_context(omi))
    report.add(
        "SessionStart capsule", ai_usage.estimate_tokens(capsule or ""), "tokens",
        f"{len(capsule or '')} chars in {capsule_ms:.0f} ms",
    )
    if notes:
        payload = recall.compact_recall(omi, notes[0].filename, organic=False)
        text = str(payload.get("content", "")) if isinstance(payload, dict) else ""
        report.add("one bounded recall", ai_usage.estimate_tokens(text), "tokens")
        listing = _listing_tokens(notes)
        report.add("list-notes, one page", listing[0], "tokens", "limit 25")
        report.add("list-notes, unpaged (was)", listing[1], "tokens", f"all {len(notes)} notes")
    return report


def run_quality(
    omi_dir: Path | str,
    *,
    cases: tuple[tuple[str, str], ...] = QUALITY_CASES,
) -> Report:
    """Evaluate labelled query→expected-note pairs with recall@k and MRR."""
    from omind import searchindex

    omi = Path(omi_dir).expanduser()
    report = Report(vault=str(omi))
    index = searchindex.SearchIndex(omi)
    available = {path.name for path in omi.glob("*.md")}
    evaluable = [(query, expected) for query, expected in cases if expected in available]
    report.add("quality cases", len(evaluable), "count", f"{len(cases) - len(evaluable)} skipped")
    if not evaluable:
        report.add("recall@1", 0.0, "%", "no labelled target notes found")
        report.add("recall@5", 0.0, "%", "no labelled target notes found")
        report.add("MRR", 0.0, "score", "no labelled target notes found")
        return report

    at_one = 0
    at_five = 0
    reciprocal = 0.0
    misses: list[str] = []
    for query, expected in evaluable:
        hits = index.search(query, limit=50) or []
        ranked = [hit.filename for hit in hits]
        try:
            rank = ranked.index(expected) + 1
        except ValueError:
            rank = 0
        at_one += rank == 1
        at_five += 0 < rank <= 5
        reciprocal += 1.0 / rank if rank else 0.0
        if not rank or rank > 5:
            misses.append(f"{query!r}→{rank or 'miss'}")

    total = len(evaluable)
    detail = "; ".join(misses[:3])
    report.add("recall@1", at_one * 100.0 / total, "%")
    report.add("recall@5", at_five * 100.0 / total, "%", detail)
    report.add("MRR", reciprocal / total, "score")
    return report


#: Fixed text around a hint / an injection, measured from the strings in
#: :func:`omind.guard.preflight_turn` so the sizes below are the real payload,
#: not the note body alone.
_HINT_OVERHEAD = 180
_INJECT_OVERHEAD = 200


@dataclass(frozen=True)
class PreflightPick:
    """What the per-turn preflight would speak about for one prompt."""

    filename: str
    titles: list[str]
    raw: str
    summary: str
    hard_rule: bool
    #: #386: rare identifiers that cleared the term threshold on their own. A
    #: pick made only on them is always a hint, never a full injection.
    rare: tuple[str, ...] = ()
    #: #390: the rendered dated history of those names, when their facts changed.
    timelines: str = ""


def preflight_pick(
    omi: Path,
    query: str,
    *,
    store: Any = None,
    min_terms: int | None = None,
    hard_rules: set[str] | None = None,
) -> PreflightPick | None:
    """The note preflight would surface for ``query``, or ``None`` if it abstains.

    A READ-ONLY replica of the live path's choice (``guard.preflight_turn``):
    same retrieval, same minimum-overlap (with its #386 rare-identifier clear)
    and stale-note abstain rules, but no
    access recorded, no consult, no compliance event, no usage row. Shared by
    ``--precision`` and the ``--needle`` replay so the two instruments cannot
    drift apart on what "preflight would have said" means.
    """
    from omind import guard, recall, retrieve
    from omind.store import OmiStore, parse_note

    store = store if store is not None else OmiStore(omi)
    min_terms = retrieve.preflight_min_terms() if min_terms is None else min_terms
    hard_rules = guard.hard_rule_notes(omi) if hard_rules is None else hard_rules
    titles = retrieve.relevant_titles(query, omi, limit=2)
    filename = recall.filename_for_title(omi, titles[0]) if titles else None
    if filename is None:
        return None
    try:
        raw = store.read_note(filename)
    except Exception:
        return None
    fields = parse_note(raw)
    haystack = f"{fields.title} {fields.summary} {raw}"
    rare: tuple[str, ...] = ()
    if min_terms and retrieve.matched_terms(query, haystack) < min_terms:
        rare = tuple(retrieve.rare_identifier_hits(query, omi, filename))
        if not rare:
            return None
    hard_rule = filename in hard_rules
    # #390: a name timeline is exempt from the stale-note abstain (topic matches
    # are not), exactly as in the live path.
    timelines = guard._name_timelines(omi, list(rare))
    if not hard_rule and not timelines and guard.looks_stale(fields.summary, raw):
        return None
    from omind import timeline

    return PreflightPick(
        filename,
        [str(t) for t in titles],
        raw,
        fields.summary,
        hard_rule,
        rare,
        timeline.lines(timelines) if timelines else "",
    )


def run_precision(
    omi_dir: Path | str,
    *,
    cases: tuple[tuple[str, str], ...] = QUALITY_CASES,
) -> Report:
    """What the per-turn preflight would put in the context window (#321).

    ``--quality`` asks whether the ranking can FIND the right note when the
    agent goes looking. This asks the different question that #321 turned on:
    of the turns where preflight speaks unbidden, how often is it right, and
    what does being wrong cost. The same labelled set answers both, and the
    same abstain rules the live path uses are applied here — a case preflight
    would decline is scored as an abstain, not as a miss.

    Read-only: it resolves and reads notes, but never records an access, a
    consult, a compliance event, or a usage row.
    """
    from omind import ai_usage, guard, retrieve
    from omind.store import OmiStore

    omi = Path(omi_dir).expanduser()
    report = Report(vault=str(omi))
    available = {path.name for path in omi.glob("*.md")}
    evaluable = [(query, expected) for query, expected in cases if expected in available]
    report.add(
        "precision cases", len(evaluable), "count", f"{len(cases) - len(evaluable)} skipped"
    )
    if not evaluable:
        return report

    min_terms = retrieve.preflight_min_terms()
    cap = ai_usage.policy(omi).preflight_chars
    hard_rules = guard.hard_rule_notes(omi)
    store = OmiStore(omi)

    spoke = 0
    correct = 0
    abstained = 0
    hint_sizes: list[int] = []
    inject_sizes: list[int] = []
    wrong: list[str] = []
    for query, expected in evaluable:
        pick = preflight_pick(omi, query, store=store, min_terms=min_terms, hard_rules=hard_rules)
        if pick is None:
            abstained += 1
            continue
        filename, titles, raw = pick.filename, pick.titles, pick.raw
        spoke += 1
        if filename == expected:
            correct += 1
        else:
            wrong.append(f"{query[:28]!r}→{Path(filename).stem[:28]}")
        names = [titles[0]]
        if len(titles) > 1 and titles[1] and titles[1] != titles[0]:
            names.append(titles[1])
        hint_size = min(
            guard.PREFLIGHT_HINT_CHARS,
            _HINT_OVERHEAD + sum(len(name) + 6 for name in names),
        )
        if pick.timelines:
            hint_size += 1 + len(pick.timelines)
        hint_sizes.append(hint_size)
        # #386: a pick cleared only by a rare identifier is a hint in either mode.
        inject_sizes.append(hint_size if pick.rare else _INJECT_OVERHEAD + min(cap, len(raw)))

    total = len(evaluable)
    report.add("preflight speaks", spoke * 100.0 / total, "%", f"{abstained} abstained")
    report.add(
        "injection precision",
        (correct * 100.0 / spoke) if spoke else 0.0,
        "%",
        "; ".join(wrong[:3]),
    )
    report.add("hint payload, median", _median(hint_sizes), "chars", "shipped default")
    report.add("inject payload, median", _median(inject_sizes), "chars", "OMIND_PREFLIGHT=inject")
    report.add("inject payload, max", max(inject_sizes) if inject_sizes else 0, "chars")
    saved = sum(inject_sizes) - sum(hint_sizes)
    report.add(
        f"context saved per {total} turns",
        saved,
        "chars",
        f"~{ai_usage.estimate_tokens(saved):,} tokens",
    )
    return report


def transcripts_in(source: Path | str, *, days: float = 0.0) -> list[Path]:
    """The ``.jsonl`` transcripts under ``source`` (a file, or a directory
    searched recursively), oldest first; ``days`` keeps only recently written
    ones. Raises ``OSError`` when there are none."""
    root = Path(source).expanduser()
    found = [root] if root.is_file() else sorted(root.rglob("*.jsonl"))
    if days > 0:
        cutoff = time.time() - days * 86400
        found = [path for path in found if path.stat().st_mtime >= cutoff]
    if not found:
        raise OSError(f"no .jsonl transcripts under {root}")
    return sorted(found, key=lambda path: path.stat().st_mtime)


def run_tool_hints(
    omi_dir: Path | str, source: Path | str, *, days: float = 0.0
) -> Report:
    """Replay real sessions through the PostToolUse name hints (#388).

    Every tool result in every transcript is fed, in order, to the same
    read-only picker the live hook uses (``namehints.pick_hints``), with the
    same once-per-name and per-session caps, and ``as_of`` the result's date so
    notes written later cannot help. Read-only: no state, no ledger.

    Precision has no label set here, so it is measured by what the session did
    next: a hint is **on target** when the agent itself named it later in the
    session (in its text or in a tool call), and **consulted** when it later
    read OMI about it. Both undercount — the agent never saw these hints.
    """
    from omind import namehints

    omi = Path(omi_dir).expanduser()
    report = Report(vault=str(omi))
    paths = transcripts_in(source, days=days)
    replays = []
    for path in paths:
        try:
            replays.append(namehints.replay_transcript(path, omi))
        except (OSError, ValueError):
            continue
    results = sum(r.tool_results for r in replays)
    pull = sum(r.pull_skipped for r in replays)
    hints = [h for r in replays for h in r.hints]
    latencies = sorted(ms for r in replays for ms in r.latencies_ms)
    hinted_calls = sum(len({h.line for h in r.hints}) for r in replays)
    sessions = [r.chars for r in replays if r.chars]
    report.add("transcripts", len(replays), "count", f"{len(paths) - len(replays)} unreadable")
    report.add("tool results replayed", results, "count", f"{pull:,} OMI reads skipped (pull)")
    eligible = len(latencies)  # not pull, not a file tool: what the hook considers
    report.add(
        "tool results with a hint",
        (hinted_calls * 100.0 / results) if results else 0.0,
        "%",
        f"{len(hints):,} hints; "
        + (f"{hinted_calls * 100.0 / eligible:.1f}% of {eligible:,} eligible" if eligible else ""),
    )
    if hints:
        used = sum(h.used_later for h in hints)
        consulted = sum(h.consulted_later for h in hints)
        report.add("hint precision (named later)", used * 100.0 / len(hints), "%")
        report.add("hint consulted later", consulted * 100.0 / len(hints), "%")
    dated = [h for h in hints if h.hint.timeline is not None]
    if dated:
        # #390: hints for names whose facts changed carry the dated history.
        report.add(
            "hints with a name timeline",
            len(dated) * 100.0 / len(hints),
            "%",
            f"{len(dated):,} of {len(hints):,}; "
            f"{_median([len(h.hint.line()) for h in dated]):,} chars median",
        )
        report.add(
            "timeline precision (named later)",
            sum(h.used_later for h in dated) * 100.0 / len(dated),
            "%",
        )
    if latencies:
        p95 = latencies[max(0, min(len(latencies) - 1, int(0.95 * len(latencies))))]
        report.add("added latency, median", latencies[len(latencies) // 2], "ms")
        report.add("added latency, p95", p95, "ms", f"max {latencies[-1]:.1f} ms")
    if sessions:
        report.add(
            "hint chars per hinted session",
            _median(sessions),
            "chars",
            f"median; max {max(sessions):,} (cap {namehints.SESSION_BUDGET_CHARS:,})",
        )
    if len(replays) == 1:
        for item in hints[:5]:
            report.add(
                f"hint @ line {item.line}",
                item.hint.df,
                "count",
                f"{item.hint.name}: {'; '.join(t[:60] for t in item.hint.titles)}",
            )
    return report


def run_write_context(
    omi_dir: Path | str, source: Path | str, *, days: float = 0.0
) -> Report:
    """Replay real create-note/edit-note calls through write-time context (#389).

    Every write in every transcript goes through the same picker the MCP tools
    use (``writecontext.pick``), ``as_of`` the day of the call so notes written
    later cannot help. Read-only.

    There is no label set, so the proxy for precision is what the session did:
    a listed note counts as **used** when the session read it through OMI (at
    any point) or the written note links to it. It undercounts — the agent
    never saw the list — so judge a sample by hand before trusting it.
    """
    from omind import writecontext

    omi = Path(omi_dir).expanduser()
    report = Report(vault=str(omi))
    paths = transcripts_in(source, days=days)
    writes = []
    unreadable = 0
    for path in paths:
        try:
            writes.extend(writecontext.replay_transcript(path, omi))
        except (OSError, ValueError):
            unreadable += 1
    report.add("transcripts", len(paths) - unreadable, "count", f"{unreadable} unreadable")
    creates = sum(1 for w in writes if w.tool == "create")
    edits = len(writes) - creates
    report.add("writes replayed", len(writes), "count", f"{creates:,} create, {edits:,} edit")
    fired = [w for w in writes if w.related]
    entries = sum(len(w.related) for w in fired)
    report.add(
        "writes with related_by_entity",
        (len(fired) * 100.0 / len(writes)) if writes else 0.0,
        "%",
        f"{entries:,} notes listed",
    )
    if fired:
        report.add("notes listed per write (when any)", entries / len(fired), "count")
        sizes = sorted(w.chars for w in fired)
        p95 = sizes[max(0, min(len(sizes) - 1, int(0.95 * len(sizes))))]
        report.add(
            "chars per write (when any)",
            _median(sizes),
            "chars",
            f"median; p95 {p95:,}, max {sizes[-1]:,} (cap {writecontext.MAX_CHARS:,})",
        )
        used = sum(len(w.consulted | w.linked) for w in fired)
        report.add("listed notes read or linked", used * 100.0 / entries, "%")
    latencies = sorted(w.milliseconds for w in writes)
    if latencies:
        p95_ms = latencies[max(0, min(len(latencies) - 1, int(0.95 * len(latencies))))]
        report.add("added latency, median", latencies[len(latencies) // 2], "ms")
        report.add("added latency, p95", p95_ms, "ms", f"max {latencies[-1]:.1f} ms")
    if len(paths) == 1:
        for write in fired[:5]:
            report.add(
                f"{write.tool} @ line {write.line}",
                len(write.related),
                "count",
                "; ".join(f"{r.name}: {r.title[:50]}" for r in write.related[:3]),
            )
    return report


def _cli_cases(omi: Path) -> list[tuple[str, list[str], dict[str, Any] | None]]:
    """``(label, argv, stdin event)`` for each hot CLI path an agent pays per call."""
    session = "omind-bench"
    return [
        ("--version", ["--version"], None),
        (
            "guard check",
            ["guard", "check", "--omi-dir", str(omi)],
            {"tool": "Bash", "command": "ls", "session": session, "is_omi_consult": False},
        ),
        ("guard reset", ["guard", "reset"], {"session": session, "prompt": "bench"}),
        (
            "hook PostToolUse",
            ["hook", "PostToolUse", "--omi-dir", str(omi)],
            {
                "hook_event_name": "PostToolUse",
                "session_id": session,
                "tool_name": "Bash",
                "tool_input": {"command": "ls"},
                "tool_response": {"success": True},
            },
        ),
    ]


def run_cli_latency(*, runs: int = 5) -> Report:
    """Median wall time of ``python -m omind`` on the per-tool-call hot paths.

    Each case is a fresh subprocess, so interpreter start-up and import cost are
    included — that is what a hook pays. Everything runs against a throwaway
    HOME, vault, state and temp dir, so the real gate, journal and compliance log
    are never touched. (``guard reset`` still reaps the prototype guard's stale
    ``omi-gate-*`` files from the hardcoded ``/tmp``, as every real reset does.)
    """
    runs = max(1, runs)
    with tempfile.TemporaryDirectory(prefix="omind-bench-") as tmp:
        root = Path(tmp)
        omi = root / "home" / "Documents" / "Obsidian Vault" / "OMI"
        omi.mkdir(parents=True)
        env = {
            **os.environ,
            "HOME": str(root / "home"),
            "USERPROFILE": str(root / "home"),
            "XDG_STATE_HOME": str(root / "state"),
            **{name: str(root) for name in ("TMPDIR", "TEMP", "TMP")},
        }
        report = Report(vault=f"CLI latency, {runs} run(s) each, temp sandbox")
        for label, argv, event in _cli_cases(omi):
            stdin = json.dumps(event) if event is not None else ""
            times: list[float] = []
            codes: set[int] = set()
            for i in range(runs + 1):  # the first run warms the bytecode cache
                elapsed, proc = _timed(
                    lambda argv=argv, stdin=stdin: subprocess.run(
                        [sys.executable, "-m", "omind", *argv],
                        input=stdin,
                        capture_output=True,
                        text=True,
                        env=env,
                        cwd=root,
                        timeout=120,
                    )
                )
                if i:
                    times.append(elapsed)
                    codes.add(proc.returncode)
            report.add(
                f"omind {label}",
                statistics.median(times),
                "ms",
                "exit " + "/".join(str(c) for c in sorted(codes)),
            )
    return report


def _median(values: list[int]) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _listing_tokens(notes: list[Any]) -> tuple[int, int]:
    """``(paged, unpaged)`` token estimate for the listing payload — the tool
    result that was ~87k tokens on a 744-note vault before it was paged."""
    from omind import ai_usage
    from omind.server import DEFAULT_PAGE

    rows = [n.__dict__ for n in notes]
    paged = ai_usage.estimate_tokens(json.dumps(rows[:DEFAULT_PAGE], ensure_ascii=False))
    unpaged = ai_usage.estimate_tokens(json.dumps(rows, ensure_ascii=False))
    return paged, unpaged

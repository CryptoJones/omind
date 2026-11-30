# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Just-in-time relevance retrieval (Phase 3.2 of the enforcement roadmap).

When the gate denies an unconsulted action, "read any note" is exactly the
failure the roadmap set out to fix — the agent reads an arbitrary note to clear
the gate. Instead, this module maps the turn's task to the OMI notes most
relevant to it (a deterministic keyword/tag overlap over
:meth:`omind.store.OmiStore.list_notes`) so the block message can name them:
``consult OMI — relevant to your task: [[A]], [[B]], [[C]]``.

The same :func:`overlap_score` is the verifier's deterministic prefilter
(:mod:`omind.verify`), so "relevant" means the same thing in both places.

Credential/auth notes are de-prioritized unless the task itself is about
credentials — a load-bearing lesson: the gate must never coerce the agent toward
opening the secrets notes.
"""

from __future__ import annotations

import importlib
import json
import os
import re
from pathlib import Path
from typing import Any

#: Stopword set — common function words plus the *instruction filler* that wraps
#: a request ("please fix … before we move any further") and otherwise inflates
#: the task's term count, dragging the recall-based overlap score down so a
#: genuinely-relevant consult reads as off-topic.
_STOPWORDS = frozenset(
    {
        # function words
        "and",
        "are",
        "but",
        "for",
        "from",
        "has",
        "have",
        "how",
        "into",
        "its",
        "that",
        "the",
        "their",
        "then",
        "there",
        "these",
        "this",
        "was",
        "were",
        "what",
        "when",
        "which",
        "who",
        "why",
        "with",
        "you",
        "your",
        "our",
        "does",
        "than",
        "them",
        "they",
        "here",
        "over",
        "out",
        # instruction filler / generic verbs that never carry the task's topic
        "please",
        "before",
        "after",
        "again",
        "also",
        "just",
        "now",
        "more",
        "most",
        "want",
        "wants",
        "need",
        "needs",
        "make",
        "makes",
        "made",
        "let",
        "lets",
        "use",
        "uses",
        "used",
        "using",
        "can",
        "will",
        "would",
        "should",
        "could",
        "must",
        "may",
        "might",
        "get",
        "gets",
        "got",
        "about",
        "any",
        "all",
        "further",
    }
)

#: Inflectional + light derivational suffixes, folded (longest match first, one
#: per word) onto a shared stem so the overlap score treats morphological
#: variants as the same term — consult/consults/consulted, score/scored/scoring,
#: relevance/relevant, gate/gating. Without this, an on-topic consult scores near
#: zero purely from word-form mismatch and the verifier re-closes the gate. It is
#: deliberately conservative (never strips below a 3-char root); an occasional
#: over-merge of two unrelated words only clears the gate more easily — the safe
#: failure direction, since what we are fixing is a *real* consult judged off-topic.
_SUFFIXES: tuple[str, ...] = tuple(
    sorted(
        {
            "ization",
            "isation",
            "ational",
            "fulness",
            "iveness",
            "ousness",
            "ation",
            "ition",
            "ement",
            "ance",
            "ence",
            "able",
            "ible",
            "ingly",
            "edly",
            "fully",
            "tion",
            "sion",
            "ness",
            "ment",
            "ical",
            "ing",
            "ies",
            "ied",
            "ity",
            "ive",
            "ous",
            "ant",
            "ent",
            "er",
            "or",
            "al",
            "ed",
            "es",
            "ly",
            "s",
        },
        key=len,
        reverse=True,
    )
)

#: Single-token terms that mark a note as credential/auth material (the tokenizer
#: drops hyphens, so terms here are single tokens). A note matching these is
#: heavily de-ranked unless the task is itself about credentials.
_CREDENTIAL_TERMS = frozenset(
    {
        "credential",
        "credentials",
        "secret",
        "secrets",
        "token",
        "tokens",
        "password",
        "passwords",
        "passphrase",
        "auth",
        "apikey",
        "keyfile",
        "keyring",
        "gpg",
        "pass",
    }
)

_WORD_RE = re.compile(r"[a-z0-9]+")
#: A leading ``cd <dir> &&|;|||`` on a blocked command — pure scaffolding, stripped
#: from the pending intent (#97) so the directory never enters the score.
_CD_PREFIX_RE = re.compile(r"^\s*cd\s+\S+\s*(?:&&|\|\||;)\s*", re.IGNORECASE)
#: How far below a normal note a credential note is ranked when off-topic.
_CREDENTIAL_PENALTY = 0.1


def _stem(word: str) -> str:
    """Fold a word onto a shared stem by stripping one inflectional/derivational
    suffix (longest first) and a trailing ``e``. Conservative: a ≤3-char word is
    untouched, no strip leaves a <3-char root, and the ``s`` of a double-``s``
    ending is kept (``pass``/``address`` stay whole)."""
    if len(word) <= 3:
        return word
    for suf in _SUFFIXES:
        if not word.endswith(suf):
            continue
        if suf == "s" and word.endswith("ss"):
            continue  # plural-vs-"ss": keep "pass", "address"
        if len(word) - len(suf) >= 3:
            word = word[: -len(suf)]
            break
    if len(word) > 3 and word.endswith("e"):
        word = word[:-1]  # score/scoring/scored -> "scor"; gate/gating -> "gat"
    return word


#: ``_CREDENTIAL_TERMS`` run through the same stemmer the tokenizer applies, so
#: credential detection still fires once tokens are stemmed (``credentials`` ->
#: ``credential``, ``credential`` -> ``credenti``). Comparing raw terms against
#: stemmed tokens would silently miss, re-opening the "gate steers toward the
#: secrets notes" failure the de-prioritization exists to prevent.
_CREDENTIAL_STEMS = frozenset(_stem(t) for t in _CREDENTIAL_TERMS)


def _tokens(text: str) -> set[str]:
    return {_stem(w) for w in _WORD_RE.findall(text.lower()) if w not in _STOPWORDS and len(w) > 2}


def term_count(text: str) -> int:
    """How many distinct meaningful terms ``text`` carries (stopwords and short
    tokens dropped, stemmed) — the guard's "is this prompt a continuation"
    signal shares retrieval's definition of a meaningful term."""
    return len(_tokens(text))


def overlap_score(task: str, text: str) -> float:
    """Fraction of the task's meaningful terms covered by ``text`` (0..1).

    The verifier's deterministic prefilter and note ranking share this so a
    "relevant" consult means the same thing everywhere. Empty task → 0.0 (we
    can't judge relevance without knowing the task; callers fail open).
    """
    task_terms = _tokens(task)
    if not task_terms:
        return 0.0
    return len(task_terms & _tokens(text)) / len(task_terms)


#: Minimum DISTINCT meaningful task terms a note must share with the turn's
#: task before the proactive preflight injects it (``0`` disables the filter).
#: The ranking paths surface the best candidate even when "best" is one shared
#: word — a bare "retry" turn matching an unrelated note's title — which is the
#: right behavior for gate-deny *suggestions* but far too eager for unsolicited
#: per-turn injection. Ratio scores can't gate this (a one-term task trivially
#: scores 1.0), so the preflight requires an absolute match count instead.
PREFLIGHT_MIN_TERMS_ENV = "OMIND_PREFLIGHT_MIN_TERMS"
#: Raised 2 → 3 in 9.2.0 on measurement, not taste (#321). `omind bench
#: --precision` over the 30 labelled cases on the reference vault:
#:
#:   min_terms   preflight speaks   injection precision
#:       2            93.3%              60.7%
#:       3            76.7%              69.6%
#:       4            33.3%              50.0%
#:
#: 3 is the knee: it buys nine points of precision by declining the turns where
#: a single vocabulary coincidence was carrying the match. 4 abstains so often
#: that the surviving hits are no better than chance.
_PREFLIGHT_MIN_TERMS_DEFAULT = 3


def matched_terms(task: str, text: str) -> int:
    """How many distinct meaningful task terms appear in ``text``.

    Shares :func:`_tokens` (stopwords + stemming) with :func:`overlap_score`,
    so "matched" means the same thing as everywhere else in retrieval.
    """
    return len(_tokens(task) & _tokens(text))


def preflight_min_terms() -> int:
    """The preflight injection threshold (env-overridable, never negative)."""
    raw = os.environ.get(PREFLIGHT_MIN_TERMS_ENV, "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return _PREFLIGHT_MIN_TERMS_DEFAULT


#: #386 (epic #384): a rare identifier shared by the prompt and the candidate
#: note clears the preflight's term threshold on its own. ``As30p`` in "is As30p
#: mounted?" is one shared term, so the 3-term floor used to call it a weak match
#: and stay silent — penalising exactly the precise matches that matter most.
#: Plain-word overlap keeps the 3-term floor; only a token from the name index
#: (:mod:`omind.entities`) under its rarity ceiling (``OMI_ENTITY_MAX_DF``) counts
#: as the full threshold. ``0``/``off`` restores the plain threshold.
PREFLIGHT_RARE_TERMS_ENV = "OMIND_PREFLIGHT_RARE_TERMS"
_OFF = frozenset({"0", "off", "false", "no"})
#: The most identifiers a prompt contributes to one rare-term check, so a prompt
#: that pastes a log full of names costs a bounded number of index lookups.
_MAX_PROMPT_ENTITIES = 8


def preflight_rare_terms() -> bool:
    """Whether a rare identifier hit clears the preflight threshold (#386)."""
    return os.environ.get(PREFLIGHT_RARE_TERMS_ENV, "").strip().lower() not in _OFF


def rare_identifier_hits(task: str, omi_dir: Path | str, filename: str) -> list[str]:
    """Rare identifiers in ``task`` that the note ``filename`` mentions (#386).

    An identifier is rare when the name index lists it in at most
    :func:`omind.entities.df_ceiling` live notes. Exact-token match on the index's
    normalised key — no embeddings, no ranking. Fails open to ``[]``: the flag is
    off, the name index is off or unavailable, or anything goes wrong — the
    caller then applies the plain term threshold, exactly as before.
    """
    if not task or not filename or not preflight_rare_terms():
        return []
    try:
        entities = importlib.import_module("omind.entities")
        if not entities.enabled():
            return []
        found = entities.extract(task)
        if not found:
            return []
        searchindex = importlib.import_module("omind.searchindex")
        index = searchindex.shared(omi_dir)
        if index is None:
            return []
        hits: list[str] = []
        for spelling in list(found.values())[:_MAX_PROMPT_ENTITIES]:
            lookup = index.entity_lookup(spelling)
            if lookup is None:
                return []
            if lookup.common:
                continue
            if any(note.filename == filename for note in lookup.notes):
                hits.append(str(spelling))
        return hits
    except Exception:
        return []


def normalize_intent(text: str) -> str:
    """Strip command scaffolding from a gate-blocked action before it is scored
    as the turn's *pending intent* (#97). Drops a leading ``cd <dir> &&|;`` and
    reduces each path-like token to its basename, so directory components
    (``prototype/corpus/bin``) stop padding the overlap-score denominator and a
    path-heavy command (``…/mathlib.elf …/mathlib.elf | grep bsim``) clears the
    gate as cleanly as a keyword-rich one. Deterministic; no model."""
    if not text:
        return text
    text = _CD_PREFIX_RE.sub("", text)
    return " ".join(tok.rsplit("/", 1)[-1] or tok for tok in text.split())


def _looks_credential(*texts: str) -> bool:
    blob = _tokens(" ".join(texts))  # stemmed -> compare against stemmed terms
    return bool(blob & _CREDENTIAL_STEMS)


def _score_note(
    task: str, *, title: str, summary: str, tags: list[str], stem: str, task_is_cred: bool
) -> float:
    """Weighted relevance of one note to the task. Title + tags count double."""
    task_terms = _tokens(task)
    if not task_terms:
        return 0.0
    strong = _tokens(title) | {t.lower() for t in tags} | _tokens(stem)
    weak = _tokens(summary)
    score = 2.0 * len(task_terms & strong) + len(task_terms & weak)
    if score and _looks_credential(title, summary, " ".join(tags)) and not task_is_cred:
        score *= _CREDENTIAL_PENALTY
    return score


def _superseded_from_rows(rows: list[Any]) -> set[str]:
    """Filenames superseded by ``Superseded by:`` or another note's ``Supersedes:``."""
    aliases: dict[str, str] = {}
    superseded: set[str] = set()
    targets: list[str] = []
    for row in rows:
        filename = str(getattr(row, "filename", "") or "")
        if not filename:
            continue
        title = str(getattr(row, "title", "") or "")
        aliases[filename.lower()] = filename
        aliases[Path(filename).stem.lower()] = filename
        if title.strip():
            aliases[title.strip().lower()] = filename
        if str(getattr(row, "superseded_by", "") or "").strip():
            superseded.add(filename)
        if target := str(getattr(row, "supersedes", "") or "").strip():
            targets.append(target)
    for target in targets:
        clean = target.strip("[]").split("|", 1)[0].split("#", 1)[0].strip().lower()
        if resolved := aliases.get(clean):
            superseded.add(resolved)
    return superseded


def _superseded_in_store(store: Any) -> set[str]:
    """Fallback supersession scan when the search index is unavailable."""
    from omind.store import parse_note

    parsed: list[Any] = []
    for summary in store.list_notes():
        try:
            fields = store.read_fields(summary.filename)
        except Exception:
            try:
                raw = store.read_note(summary.filename)
                fields = parse_note(raw)
            except Exception:
                continue
        parsed.append(
            type(
                "_Row",
                (),
                {
                    "filename": summary.filename,
                    "title": fields.title or _filename_stem(summary.filename),
                    "supersedes": fields.supersedes,
                    "superseded_by": fields.superseded_by,
                },
            )()
        )
    return _superseded_from_rows(parsed)


def _indexed_notes(
    task: str,
    omi_dir: Path | str,
    *,
    task_is_cred: bool,
    limit: int,
    exclude_superseded: bool = False,
) -> list[tuple[str, str]] | None:
    """Hybrid-index ranking of notes against the task — the gate/nudge suggestion
    path (5.0.0). Better than keyword overlap alone, and it replaces the two full
    vault listings this used to cost on **every user prompt**: the index answers
    from SQLite. Preserves the credential de-prioritization (never steer to
    secrets unless the task is about them). ``None`` when the index is
    unavailable, so the caller falls back to keyword scoring."""
    try:
        # Keep this edge dynamic: searchindex lazily imports the token helpers
        # in this module, so a static import here would recreate the cycle that
        # the retrieval integration deliberately removed.
        searchindex = importlib.import_module("omind.searchindex")
        index = searchindex.shared(omi_dir)
        if index is None:
            return None
        rows = index.notes()
        fetch_limit = limit * 6 + 6 if exclude_superseded else limit * 3 + 3
        hits = index.search(task, limit=fetch_limit)
        if rows is None or hits is None:
            return None
        title_by_file = {row.filename: row.title or _filename_stem(row.filename) for row in rows}
        superseded_files = _superseded_from_rows(rows) if exclude_superseded else set()
        cred_files = set()
        if not task_is_cred:
            cred_files = {
                row.filename for row in rows if _looks_credential(row.title, " ".join(row.tags))
            }
        found = [
            (title_by_file[hit.filename], hit.filename)
            for hit in hits
            if hit.filename in title_by_file
            and hit.filename not in cred_files
            and hit.filename not in superseded_files
        ]
        return found[:limit]
    except Exception:
        return None


def _filename_stem(filename: str) -> str:
    """A note's stored filename without ``.md`` -- the display fallback for an
    untitled note. Never a ``recall-note`` name: a note titled ``X.md`` is
    stored as ``X.md.md`` and its stem ``X.md`` names a different file."""
    return filename[:-3] if filename.endswith(".md") else filename


def relevant_titles(
    task: str, omi_dir: Path | str, *, limit: int = 3, exclude_superseded: bool = False
) -> list[str]:
    """Titles of the notes most relevant to ``task`` (best first), or ``[]``.

    Best-effort: any read/parse failure yields ``[]`` so the gate falls back to
    its generic message rather than wedging.
    """
    return [
        title
        for title, _name in _relevant_notes(
            task, omi_dir, limit=limit, exclude_superseded=exclude_superseded
        )
    ]


def relevant_notes(
    task: str, omi_dir: Path | str, *, limit: int = 3, exclude_superseded: bool = False
) -> list[tuple[str, str]]:
    """``(title, stored filename)`` of the notes most relevant to ``task``,
    best first, or ``[]``. The filename is what a ``recall-note`` call should
    carry (#393, #416). Fails open to ``[]``."""
    return _relevant_notes(task, omi_dir, limit=limit, exclude_superseded=exclude_superseded)


def _relevant_notes(
    task: str, omi_dir: Path | str, *, limit: int = 3, exclude_superseded: bool = False
) -> list[tuple[str, str]]:
    """``(title, stored filename)`` of the notes most relevant to ``task``.

    The title is for display; the full stored filename (with ``.md``) is what a
    ``recall-note`` call should carry: ``safe_name`` takes a name ending in
    ``.md`` as-is, so it opens exactly that file. A title may hold stripped
    characters or be stale after a retitle, and a stem is ambiguous for a title
    ending in ``.md`` (issue #393). Fails open to ``[]``.
    """
    task_terms = _tokens(task)
    if not task_terms:
        return []
    task_is_cred = bool(task_terms & _CREDENTIAL_STEMS)
    indexed = _indexed_notes(
        task, omi_dir, task_is_cred=task_is_cred, limit=limit, exclude_superseded=exclude_superseded
    )
    if indexed is not None:
        return indexed
    try:
        from omind.store import OmiStore

        store = OmiStore(omi_dir)
        notes = store.list_notes()
    except Exception:
        return []
    superseded_files = _superseded_in_store(store) if exclude_superseded else set()
    scored: list[tuple[float, str, str]] = []
    for note in notes:
        if note.filename in superseded_files:
            continue
        stem = _filename_stem(note.filename)
        score = _score_note(
            task,
            title=note.title,
            summary=note.summary,
            tags=note.tags,
            stem=stem,
            task_is_cred=task_is_cred,
        )
        if score > 0:
            scored.append((score, note.title or stem, note.filename))
    scored.sort(key=lambda s: (-s[0], s[1].lower()))
    return [(title, filename) for _score, title, filename in scored[:limit]]


def suggest_message(task: str, omi_dir: Path | str, *, limit: int = 3) -> str:
    """The gate-deny message, naming the notes relevant to the turn's task.

    Falls back to the generic consult prompt when there is no captured task or
    nothing scores — never invents a note or steers toward credentials.
    """
    from omind.guard import GATE_MESSAGE

    notes = (
        _relevant_notes(task, omi_dir, limit=limit, exclude_superseded=True) if task else []
    )
    if not notes:
        return GATE_MESSAGE
    titles = [title for title, _name in notes]
    # The call carries the full stored filename, not the title or the stem: a
    # title may hold stripped characters or be stale after a retitle, and the
    # stem of ``X.md.md`` (a note titled ``X.md``) is ``X.md``, a different
    # file (issue #393). The title stays in the [[...]] display for the reader.
    call = json.dumps({"name": notes[0][1]}, ensure_ascii=False, separators=(",", ":"))
    alternatives = ", ".join(f"[[{title}]]" for title in titles[1:])
    extra = f" Other candidates: {alternatives}." if alternatives else ""
    return (
        f"ACTION BLOCKED. Relevant memory: [[{titles[0]}]]. "
        f"Next call OMI MCP `recall-note` with `{call}`, then retry."
        f"{extra} Do not open credential/auth notes unless the task is explicitly "
        "about credentials."
    )

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Derived hybrid search index over an OMI folder (omind 5.0.0).

The notes on disk stay the single source of truth; **this file is disposable**
and rebuildable from them at any time. That separation — storage in Markdown,
search in a derived index — is the one design choice every current
open-source memory layer (memvid, Cognee, Graphiti, the SQLite/FTS5 Obsidian
retrievers) converged on, and the thing omind was missing: ``store.search``
read and parsed *every* note on *every* query only to run ``needle in haystack``,
then ordered the hits by date rather than relevance.

What replaces it, in one SQLite file:

* **Chunks, not documents.** Notes are split at ``## headings`` (via the same
  fence-aware :func:`omind.store.split_sections` the parser and merge driver
  use), so a fact stated only in ``## Details`` is retrievable — the old
  :mod:`omind.vectorindex` embedded title+summary+tags and could never find it.
* **BM25** through SQLite's stdlib FTS5 module, over title/heading/tags/text
  plus a *stems* column fed by :func:`omind.retrieve._stem`, so the existing
  stemmer still earns its keep and ``scoring``/``scored`` match ``score``.
* **Dense vectors** — quantized ``int8`` BLOBs scored with one numpy matmul,
  replacing the old JSON-float-list store and its pure-Python ``sum(x*y)``
  loop over every entry. Written only when :func:`omind.embed.available`.
* **Reciprocal Rank Fusion** of the keyword, vector, and recency rankings.
  RRF needs no score calibration between legs, which is exactly why it is the
  fusion everyone reaches for; recency enters as a weak *leg* instead of being
  the sort key that used to bury relevant old notes.
* **The link graph**, so ``store.backlinks``, :mod:`omind.graph` and
  :mod:`omind.lint` stop being three independent full-vault scanners.

Incremental: a note is re-read only when its ``(mtime_ns, size)`` differs and
its content hash actually changed — the persisted form of the ``(mtime_ns,
size)`` trick :meth:`omind.store.OmiStore._cached_summary` already plays
in-process.

FAILS OPEN, like the rest of the retrieval layer: every public method returns
``None`` when the index is unavailable, unbuildable, locked by another process,
or corrupt, and the caller keeps its pre-index behaviour. The index lives in the
state dir (never the vault): it is derivable, machine-local, and specific to the
embedding model, so it is neither mesh-synced nor committed.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Concatenate, ParamSpec, TypeVar, cast

from omind import access, paths

#: Bumped whenever the schema below changes shape; a mismatch rebuilds from scratch.
SCHEMA_VERSION = 6


#: RRF constant. 60 is the value from the original TREC paper and what every
#: hybrid-retrieval implementation in the survey uses; it damps the difference
#: between rank 1 and rank 2 enough that no single leg dictates the fusion.
RRF_K = 60
#: Per-leg weights. Keyword leads (it is the precise leg on identifiers and
#: names), semantics is a near-equal partner, and recency is deliberately weak:
#: a tie-breaker and freshness nudge, never the ordering.
_W_KEYWORD = 1.0
_W_VECTOR = 0.9
_W_RECENCY = 0.25
#: Auto-generated journals/worklogs are useful evidence but broad and numerous.
#: A modest multiplier lets a hand-curated note with comparable content win.
_GENERATED_WEIGHT = 0.75
#: Superseded notes remain searchable history, but should not present as current.
_SUPERSEDED_WEIGHT = 0.35
#: A note that declares ``Confidence: low`` is still a memory worth having; it
#: just should not outrank a comparable one that was actually verified. Much
#: gentler than the superseded penalty — low confidence is not obsolescence.
_LOW_CONFIDENCE_WEIGHT = 0.8
#: 0-based position of `text` in ``chunks_fts`` — FTS5's snippet() takes a
#: column NUMBER, not a name, so inserting any column before `text` silently
#: re-points every excerpt at the wrong column instead of erroring. That is not
#: hypothetical: the #193 experiment added a column ahead of it and excerpts
#: started returning the note's title line. Keep in step with the CREATE VIRTUAL
#: TABLE below.
_FTS_TEXT_COLUMN = 3
#: Only the fused head pays the extra local embedding pass.
_RERANK_DEPTH = 20
#: How many candidates each leg contributes before fusion.
_LEG_DEPTH = 60
#: Soft cap on one indexed chunk. Long ``## Details`` bodies are split further so
#: an excerpt stays excerpt-sized and one huge section can't swamp BM25 lengths.
_MAX_CHUNK_CHARS = 1_200
#: Characters of matched text returned per hit — the payload the agent actually
#: reads. Bounded here because "return excerpts, not documents" is where the
#: token savings in the literature (Memori, SimpleMem) come from.
EXCERPT_CHARS = 180
#: A burst of reads should pay the full-vault stat sweep once. Direct writes
#: invalidate immediately through ``sync_signal_path``; edits made outside
#: OmiStore are still discovered after this short bound.
_REFRESH_THROTTLE_SECONDS = 1.0

_MODEL_ENV = "OMI_EMBED_MODEL"
#: Set to disable the index entirely and fall back to the scanning search paths.
DISABLE_ENV = "OMI_INDEX_DISABLE"

_fts5_ok: bool | None = None


def _fts5_available() -> bool:
    """Whether this interpreter's sqlite3 was built with FTS5 (cached)."""
    global _fts5_ok
    if _fts5_ok is None:
        try:
            with contextlib.closing(sqlite3.connect(":memory:")) as probe:
                probe.execute("CREATE VIRTUAL TABLE probe USING fts5(x)")
            _fts5_ok = True
        except sqlite3.Error:
            _fts5_ok = False
    return _fts5_ok


def available() -> bool:
    """True when a hybrid index can be used at all on this machine."""
    return not os.environ.get(DISABLE_ENV) and _fts5_available()


@dataclass
class Hit:
    """One ranked chunk. ``excerpt`` is the matched text, not the whole note."""

    filename: str
    heading: str
    excerpt: str
    score: float
    #: Per-leg 1-based ranks, 0 when the leg did not return this chunk. Surfaced
    #: by ``omind search --explain`` so a bad ranking is diagnosable, not magic.
    keyword_rank: int = 0
    vector_rank: int = 0
    recency_rank: int = 0
    #: The note this one declares (or is declared to be) in conflict with, if
    #: any. Surfaced so an agent sees a disagreement instead of silently
    #: trusting whichever side the ranker happened to put first (#195).
    conflicts_with: str = ""
    #: "high" | "medium" | "low"; "" when the note declares none.
    confidence: str = ""
    #: Self-declared last-writer identity, echoed verbatim from the note's
    #: ``Agent:`` line. Advisory only (roundtable 2026-08-27): never consumed
    #: for ranking, access, or trust.
    agent: str = ""
    #: Score gap to the NEXT hit (0.0 on the last one). The ranker already
    #: computes these scores and then throws the margin away, leaving the caller
    #: unable to tell a clear winner from a coin-flip between near-duplicates —
    #: which is exactly when a plausible-but-wrong passage does its damage. A
    #: large gap means "trust the top hit"; a gap near zero means "these are
    #: interchangeable, consider asking a narrower question".
    separation: float = 0.0
    #: Rough token cost of this hit's excerpt, ``len // 4``. Deliberately an
    #: estimate and not a tokenizer: the point is a budget the caller can sum
    #: and act on, and a real tokenizer would add a dependency for accuracy
    #: nobody needs when deciding whether to fetch a fourth chunk.
    tokens: int = 0
    #: Usefulness demotion actually applied to this hit's score (item #2):
    #: ``1.0`` means untouched, below it means an organically-read note that has
    #: since gone stale was nudged down. Surfaced by ``search --explain``.
    usefulness_weight: float = 1.0
    #: Organic, per-session-deduped reads behind the usefulness weight (the
    #: *counted* signal), and the reads it *filtered* out (non-organic or a
    #: same-session re-read). Both shown by ``--explain`` so the weight is
    #: never magic.
    useful_reads: int = 0
    filtered_reads: int = 0


@dataclass
class Refresh:
    """What a :meth:`SearchIndex.refresh` actually did."""

    notes: int = 0
    reindexed: int = 0
    removed: int = 0
    embedded: int = 0
    seconds: float = 0.0


@dataclass
class Health:
    """Read-only diagnostic snapshot for one derived search index."""

    fts5: bool
    disabled: bool
    path: Path
    exists: bool = False
    size_bytes: int = 0
    age_seconds: float | None = None
    notes: int = 0
    vectors: int = 0
    stale: int = 0
    corrupt: str = ""


@dataclass(frozen=True)
class _Scope:
    depth: int
    limit: int
    excerpt_chars: int


@dataclass
class _Chunk:
    heading: str
    ordinal: int
    text: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class _Weights:
    """Per-generation derived maps the weighting passes need on every query.

    Building these costs a full scan of ``chunks`` (and ``notes``), so they are
    computed once per index generation instead of once per query — the same
    caching contract the packed vector matrix uses.
    """

    owners: dict[int, str]
    generated: frozenset[int]
    superseded: frozenset[str]
    low_confidence: frozenset[str]
    #: filename -> the filename it declares a conflict with, resolved through
    #: the same alias map ``superseded`` uses. Symmetric: both sides are keyed.
    conflicts: dict[str, str]


@dataclass(frozen=True)
class EntityNote:
    """One note that mentions a name, as the name index reports it."""

    filename: str
    title: str
    #: The note's date (``Created``, else its mtime) — what "newest first" sorts on.
    last_seen: str
    #: The note this one is superseded by, if any (``Superseded by:``). Name
    #: timelines (#390) mark such a note instead of hiding it.
    superseded_by: str = ""
    #: The note(s) this one supersedes, if any (``Supersedes:``).
    supersedes: str = ""


@dataclass
class EntityLookup:
    """The answer to "which notes mention this name?" plus why, if none."""

    token: str
    #: Live (non-archived) notes that mention the token.
    df: int
    #: Live notes in the vault.
    total: int
    #: The most notes a token may appear in and still be an entity.
    ceiling: int
    #: Newest first. Empty when the token is too common (``df > ceiling``).
    notes: list[EntityNote] = field(default_factory=list)

    @property
    def common(self) -> bool:
        return self.df > self.ceiling


@dataclass
class _NoteRow:
    filename: str
    title: str
    created: str
    okf_type: str = ""
    supersedes: str = ""
    superseded_by: str = ""
    confidence: str = ""
    conflicts_with: str = ""
    agent: str = ""
    has_title: bool = True
    tags: list[str] = field(default_factory=list)
    disabled: bool = False
    #: Last write time recorded at ingest. Only the graph's frontier scoring
    #: reads it; retrieval ranks on content and the `created` field.
    mtime_ns: int = 0


_SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    filename TEXT PRIMARY KEY,
    title    TEXT NOT NULL DEFAULT '',
    created  TEXT NOT NULL DEFAULT '',
    okf_type TEXT NOT NULL DEFAULT '',
    supersedes TEXT NOT NULL DEFAULT '',
    superseded_by TEXT NOT NULL DEFAULT '',
    confidence TEXT NOT NULL DEFAULT '',
    conflicts_with TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL DEFAULT '',
    has_title INTEGER NOT NULL DEFAULT 1,
    disabled INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    size     INTEGER NOT NULL DEFAULT 0,
    sha      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS note_tags (
    filename TEXT NOT NULL,
    tag      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS note_tags_tag ON note_tags(tag);
CREATE INDEX IF NOT EXISTS note_tags_file ON note_tags(filename);
CREATE TABLE IF NOT EXISTS chunks (
    id         INTEGER PRIMARY KEY,
    filename   TEXT NOT NULL,
    heading    TEXT NOT NULL DEFAULT '',
    ord        INTEGER NOT NULL DEFAULT 0,
    start_line INTEGER NOT NULL DEFAULT 0,
    end_line   INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS chunks_file ON chunks(filename);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    title, heading, tags, text, stems,
    tokenize = "unicode61 remove_diacritics 2"
);
CREATE TABLE IF NOT EXISTS vectors (
    chunk_id INTEGER PRIMARY KEY,
    vec      BLOB NOT NULL,
    scale    REAL NOT NULL,
    residual REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS links (
    src    TEXT NOT NULL,
    target TEXT NOT NULL,   -- lowercased, for resolution
    raw    TEXT NOT NULL,   -- as written, for reporting a dangling link
    lint   INTEGER NOT NULL DEFAULT 1 -- false when the link occurs only in code
);
CREATE INDEX IF NOT EXISTS links_src ON links(src);
CREATE INDEX IF NOT EXISTS links_target ON links(target);
-- The name index (#385): identifier-shaped tokens -> the notes that mention
-- them. Added without a SCHEMA_VERSION bump on purpose: CREATE IF NOT EXISTS
-- adds it to an existing index, and the 'entities' meta key backfills it from
-- the notes on disk, so upgrading never forces a full re-embed.
-- Filenames are interned: they average ~100 bytes and a note has ~15 names,
-- so storing them per row (twice, with the delete index) cost 6.6 MiB on a
-- 1,400-note vault. INTEGER PRIMARY KEY so VACUUM can't renumber the ids.
CREATE TABLE IF NOT EXISTS entity_notes (
    id       INTEGER PRIMARY KEY,
    filename TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS entities (
    token     TEXT NOT NULL,     -- lookup key: NFC + casefold (entities.normalize)
    note      INTEGER NOT NULL,  -- entity_notes.id
    last_seen TEXT NOT NULL DEFAULT '',  -- the note's date: Created, else mtime
    PRIMARY KEY (token, note)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS entities_note ON entities(note);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _locked(
    method: Callable[Concatenate[SearchIndex, _P], _R],
) -> Callable[Concatenate[SearchIndex, _P], _R]:
    """Serialize a public entry point on the index's re-entrant lock.

    One sqlite3 connection is shared per :class:`SearchIndex`, and the web app
    answers requests on a thread pool — without this, two concurrent reads on the
    same connection raise or interleave. Re-entrant because the query paths call
    :meth:`SearchIndex.refresh` from inside an already-held lock.
    """

    @functools.wraps(method)
    def wrapper(self: SearchIndex, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        with self._lock:
            return method(self, *args, **kwargs)

    return cast("Callable[Concatenate[SearchIndex, _P], _R]", wrapper)


def _vault_id(omi_dir: Path | str) -> str:
    raw = str(Path(omi_dir).expanduser())
    return hashlib.blake2s(raw.encode("utf-8"), digest_size=8).hexdigest()


def index_path(omi_dir: Path | str) -> Path:
    """Where this vault's derived index lives (state dir, never the vault)."""
    return paths.state_dir() / f"searchindex-{_vault_id(omi_dir)}.sqlite3"


def health(omi_dir: Path | str) -> Health:
    """Inspect an index without creating, refreshing, or repairing it.

    Doctor must be able to diagnose a corrupt cache without going through
    :meth:`SearchIndex._connect`, whose normal query-path behaviour deliberately
    hides errors and fails open.
    """
    omi = Path(omi_dir)
    path = index_path(omi)
    result = Health(
        fts5=_fts5_available(),
        disabled=bool(os.environ.get(DISABLE_ENV)),
        path=path,
        exists=path.is_file(),
    )
    if not result.exists:
        return result

    files = [candidate for candidate in (path, Path(f"{path}-wal")) if candidate.is_file()]
    try:
        stats = [candidate.stat() for candidate in files]
        result.size_bytes = sum(item.st_size for item in stats)
        result.age_seconds = max(0.0, time.time() - max(item.st_mtime for item in stats))
    except OSError as exc:
        result.corrupt = f"cannot stat index: {exc}"
        return result

    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as db:
            db.row_factory = sqlite3.Row
            check = db.execute("PRAGMA quick_check").fetchone()
            if check is None or str(check[0]).lower() != "ok":
                result.corrupt = f"SQLite quick_check: {check[0] if check else 'no result'}"
                return result
            schema = db.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
            model = db.execute("SELECT value FROM meta WHERE key = 'model'").fetchone()
            if schema is None or str(schema[0]) != str(SCHEMA_VERSION):
                result.corrupt = "search-index schema is missing or obsolete"
                return result
            from omind import embed

            # The index stores the encoder IDENTITY (``name:digest``) whenever a
            # backend loads, and the bare name otherwise. Match on the name: loading
            # the model here just to compare digests would make doctor slow, and a
            # digest from another snapshot is wiped by ``_connect`` on the next open.
            expected_model = os.environ.get(_MODEL_ENV) or embed._DEFAULT_MODEL
            stored_model = "" if model is None else str(model[0])
            if stored_model != expected_model and not stored_model.startswith(
                f"{expected_model}:"
            ):
                result.corrupt = "search-index embedding model does not match configuration"
                return result
            rows = {
                str(row["filename"]): (int(row["mtime_ns"]), int(row["size"]))
                for row in db.execute("SELECT filename, mtime_ns, size FROM notes")
            }
            result.notes = len(rows)
            result.vectors = int(db.execute("SELECT count(*) FROM vectors").fetchone()[0])
    except (sqlite3.Error, OSError, ValueError) as exc:
        result.corrupt = str(exc)
        return result

    seen: set[str] = set()
    if omi.is_dir():
        from omind.store import _is_reserved

        for note in omi.glob("*.md"):
            if _is_reserved(note.name) or note.name.startswith("."):
                continue
            try:
                stat = note.stat()
            except OSError:
                continue
            seen.add(note.name)
            if rows.get(note.name) != (stat.st_mtime_ns, stat.st_size):
                result.stale += 1
    result.stale += len(set(rows) - seen)
    return result


def _stems_of(text: str) -> str:
    """The stem bag indexed alongside raw text, from omind's own stemmer."""
    from omind import retrieve

    return " ".join(sorted(retrieve._tokens(text)))


def _query_words(query: str) -> list[list[str]]:
    """The query's meaningful words, each as its own ``[word, stem]`` group.

    Grouping matters: matching must be *all words*, but any spelling of a word —
    ``colorblindness`` and its stem ``colorblind`` are one requirement, not two.
    """
    from omind import retrieve

    groups: list[list[str]] = []
    seen: set[str] = set()
    for word in retrieve._WORD_RE.findall(query.lower()):
        if len(word) < 2 or word in retrieve._STOPWORDS or word in seen:
            continue
        seen.add(word)
        stem = retrieve._stem(word)
        groups.append([word] if stem == word else [word, stem])
    return groups


def _fts_query(query: str, *, require_all: bool = False) -> str:
    """A safe FTS5 MATCH expression for free-text ``query``, or ``""``.

    Every term is double-quoted (so ``NEAR``, ``-``, ``:`` and quotes in user text
    can never be read as FTS5 operators — the injection/syntax-error class that
    makes naive MATCH building fail) and prefix-matched, so the *stems* column can
    answer inflected queries.

    ``require_all`` ANDs the word groups instead of ORing them. The keyword leg
    runs both: chunks matching *every* word rank above chunks matching only some.
    That grading is what keeps a filler word from dragging in noise — in "how do I
    handle colorblindness", a chunk about ``handle`` alone lands strictly below
    every chunk mentioning both — and unlike a document-frequency cutoff it needs
    no threshold, so it behaves the same on a 10-note vault and a 10,000-note one.
    """
    groups = _query_words(query)
    if not groups:
        return ""
    joined = [" OR ".join(f'"{term}"*' for term in group) for group in groups]
    if not require_all:
        return " OR ".join(joined)
    return " AND ".join(f"({part})" for part in joined)


def _scope(query: str, requested_limit: int) -> _Scope:
    """Retrieval depth/output budget derived from query complexity."""
    word_count = len(_query_words(query))
    low = query.lower()
    multi_hop = word_count >= 3 and any(
        marker in low for marker in ("why ", "how ", "compare ", "relationship", "because")
    )
    if word_count <= 1:
        return _Scope(depth=20, limit=min(requested_limit, 5), excerpt_chars=120)
    if word_count >= 5 or multi_hop:
        return _Scope(depth=90, limit=min(requested_limit, 25), excerpt_chars=240)
    return _Scope(depth=_LEG_DEPTH, limit=min(requested_limit, 10), excerpt_chars=EXCERPT_CHARS)


def _quantize(vec: Sequence[float]) -> tuple[bytes, float, float]:
    """Symmetric int8 vector plus per-row scale and quantization residual."""
    import numpy as np

    source = np.asarray(vec, dtype="float32")
    peak = float(np.max(np.abs(source))) if source.size else 0.0
    scale = peak / 127.0 if peak else 1.0
    packed = np.clip(np.rint(source / scale), -127, 127).astype("int8")
    restored = packed.astype("float32") * scale
    residual = float(np.linalg.norm(source - restored))
    return bytes(packed.tobytes()), scale, residual


def _query_vector(text: str) -> Any:
    """Embed one query as a 1-D float32 row, or ``None``.

    Coerces whatever the backend returned (ndarray, list of lists) rather than
    assuming ndarray, so a substitute backend can't crash a query path.
    """
    from omind import embed

    try:
        import numpy as np

        vecs = embed.encode([text])
        if vecs is None:
            return None
        row = np.asarray(vecs, dtype="float32")
        if row.ndim == 1:
            row = row.reshape(1, -1)
        return row[0] if row.shape[0] else None
    except (ImportError, ValueError, TypeError):
        return None


class SearchIndex:
    """A vault's derived hybrid index. Cheap to construct; opens lazily."""

    def __init__(self, omi_dir: Path | str, *, model: str | None = None) -> None:
        from omind import embed

        self.omi_dir = Path(omi_dir)
        self.model = model or os.environ.get(_MODEL_ENV) or embed._DEFAULT_MODEL
        self._db: sqlite3.Connection | None = None
        # Per-process cache of the packed vector matrix, keyed by the index
        # generation so a refresh (here or in another process) invalidates it.
        self._matrix: tuple[str, list[int], Any, Any] | None = None
        # Same contract for the chunk-owner map and the weighting-pass sets.
        self._weights: tuple[str, _Weights] | None = None
        self._last_refresh_at = 0.0
        self._last_signature: tuple[int, int] | None = None
        # One connection shared across threads (the web app serves requests on a
        # thread pool), so every public entry point serializes on this lock —
        # sqlite3 connections are not safe to use concurrently.
        self._lock = threading.RLock()

    # -- plumbing -----------------------------------------------------------

    def path(self) -> Path:
        return index_path(self.omi_dir)

    def _connect(self) -> sqlite3.Connection | None:
        if self._db is not None:
            return self._db
        if not available():
            return None
        try:
            path = self.path()
            path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(
                path, timeout=5.0, isolation_level=None, check_same_thread=False
            )
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA busy_timeout=5000")
            db.executescript(_SCHEMA)
            from omind import embed

            identity = embed.model_identity(self.model)
            if self._meta(db, "schema") != str(SCHEMA_VERSION) or self._meta(db, "model") != (
                identity
            ):
                self._wipe(db)
            self._db = db
            return db
        except (sqlite3.Error, OSError):
            return None

    @staticmethod
    def _meta(db: sqlite3.Connection, key: str) -> str:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else ""

    def _wipe(self, db: sqlite3.Connection) -> None:
        """Drop and recreate everything: the schema or the embedding model
        changed, so every stored vector and every FTS row is suspect.

        This must ``DROP``, not ``DELETE``. ``_SCHEMA`` is all
        ``CREATE TABLE IF NOT EXISTS``, so deleting rows leaves the *old column
        shape* in place — and a ``SCHEMA_VERSION`` bump that adds a column then
        made every INSERT fail with "no such column" forever. The index stayed
        empty, `refresh()` and `search()` returned ``None`` on every call, and
        the only repair was a manual `omind reindex --rebuild`. Retrieval fell
        back to the pre-index substring scan (invariant 2 held), so the symptom
        was silently worse results rather than an error.
        """
        for table in (
            "notes",
            "note_tags",
            "chunks",
            "chunks_fts",
            "vectors",
            "links",
            "entities",
            "entity_notes",
            "meta",
        ):
            with contextlib.suppress(sqlite3.Error):
                db.execute(f"DROP TABLE IF EXISTS {table}")
        db.executescript(_SCHEMA)
        # Store the encoder IDENTITY (name + embedding-space digest), not just
        # the name: the same name with a different cached snapshot is a
        # different vector space, and the old name-only check let vectors from
        # two spaces coexist silently (2026-08-27 review).
        from omind import embed

        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema', ?), ('model', ?)",
            (str(SCHEMA_VERSION), embed.model_identity(self.model)),
        )
        # Every note is about to be re-ingested, and ingest writes entities, so
        # an empty index is already "built" for the current extractor.
        self._set_entity_meta(db)
        self._bump(db)

    @staticmethod
    def _set_entity_meta(db: sqlite3.Connection) -> None:
        from omind import entities

        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('entities', ?)",
            (entities.EXTRACTOR_VERSION if entities.enabled() else "",),
        )

    @staticmethod
    def _bump(db: sqlite3.Connection) -> None:
        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('generation', ?)",
            (f"{time.time_ns()}",),
        )

    @_locked
    def close(self) -> None:
        if self._db is not None:
            with contextlib.suppress(sqlite3.Error):
                self._db.close()
            self._db = None

    @_locked
    def drop(self) -> None:
        """Delete the index file (``omind reindex --rebuild``)."""
        self.close()
        for suffix in ("", "-wal", "-shm"):
            with contextlib.suppress(OSError):
                Path(f"{self.path()}{suffix}").unlink()

    # -- ingest -------------------------------------------------------------

    def _note_paths(self) -> Iterator[Path]:
        from omind.store import _is_reserved

        if not self.omi_dir.is_dir():
            return
        # Sorted, not raw directory order: ext4 lists a directory by a
        # per-filesystem hash seed, so an unsorted glob gave every machine its
        # own rowids and therefore its own BM25 tie-breaks (#506).
        for path in sorted(self.omi_dir.glob("*.md")):
            if _is_reserved(path.name) or path.name.startswith("."):
                continue
            yield path

    def _cheap_signature(self) -> tuple[int, int]:
        """Directory/write-signal mtimes that cheaply catch normal vault writes."""
        signal = paths.sync_signal_path(self.omi_dir)
        values: list[int] = []
        for path in (self.omi_dir, signal):
            try:
                values.append(path.stat().st_mtime_ns)
            except OSError:
                values.append(-1)
        return values[0], values[1]

    def _refresh_if_needed(self) -> Refresh | None:
        """Refresh once per burst, or immediately after an OmiStore write."""
        now = time.monotonic()
        signature = self._cheap_signature()
        if (
            self._last_signature == signature
            and now - self._last_refresh_at < _REFRESH_THROTTLE_SECONDS
        ):
            return Refresh()
        return self.refresh()

    @_locked
    def refresh(self, *, vectors: bool = True) -> Refresh | None:
        """Bring the index in line with the notes on disk.

        Only notes whose ``(mtime_ns, size)`` moved *and* whose content hash
        changed are re-read, so the steady-state cost is one ``stat()`` per note.
        ``None`` when the index is unavailable or another process holds the write
        lock — the caller falls back to scanning rather than blocking a query.
        """
        db = self._connect()
        if db is None:
            return None
        started = time.perf_counter()
        try:
            known = {
                str(row["filename"]): (int(row["mtime_ns"]), int(row["size"]), str(row["sha"]))
                for row in db.execute("SELECT filename, mtime_ns, size, sha FROM notes")
            }
            stats = Refresh()
            db.execute("BEGIN IMMEDIATE")
            seen: set[str] = set()
            pending_embed: list[tuple[int, str]] = []
            for path in self._note_paths():
                try:
                    st = path.stat()
                except OSError:
                    continue  # deleted mid-scan
                seen.add(path.name)
                stats.notes += 1
                prior = known.get(path.name)
                if prior is not None and prior[0] == st.st_mtime_ns and prior[1] == st.st_size:
                    continue
                ingested = self._ingest(db, path, prior_sha=prior[2] if prior else "")
                if ingested is None:
                    continue
                stats.reindexed += 1
                pending_embed.extend(ingested)
            for stale in [name for name in known if name not in seen]:
                self._forget(db, stale)
                stats.removed += 1
            self._sync_entities(db)
            if vectors:
                if pending_embed:
                    stats.embedded = self._embed_chunks(db, pending_embed)
                # Backfill: notes ingested while the embed backend was down (or
                # before it was installed) kept FTS-only rows forever — the
                # mtime/size skip never revisited them, so installing the
                # backend later silently left the semantic leg half-empty
                # (2026-08-27 review). Embed whatever is still missing.
                missing = self._chunks_without_vectors(db)
                if missing:
                    stats.embedded += self._embed_chunks(db, missing)
            self._bump(db)
            db.execute("COMMIT")
            stats.seconds = time.perf_counter() - started
            self._matrix = None
            self._weights = None
            self._last_signature = self._cheap_signature()
            self._last_refresh_at = time.monotonic()
            return stats
        except sqlite3.Error:
            with contextlib.suppress(sqlite3.Error):
                db.execute("ROLLBACK")
            return None

    def _ingest(
        self, db: sqlite3.Connection, path: Path, *, prior_sha: str
    ) -> list[tuple[int, str]] | None:
        """(Re-)index one note. Returns ``(chunk_id, text)`` pairs needing an
        embedding, or ``None`` when the note's bytes are unchanged (a touch)."""
        from omind.store import _read_text, derive_okf_type, parse_note

        try:
            text = _read_text(path)
        except OSError:
            return None
        sha = hashlib.blake2s(text.encode("utf-8", "replace"), digest_size=16).hexdigest()
        st = path.stat()
        if sha == prior_sha:  # mtime moved but content didn't — just re-stamp
            db.execute(
                "UPDATE notes SET mtime_ns = ?, size = ? WHERE filename = ?",
                (st.st_mtime_ns, st.st_size, path.name),
            )
            return None
        fields = parse_note(text)
        row = _NoteRow(
            filename=path.name,
            title=fields.title or path.stem,
            created=fields.created,
            # Derived when undeclared, the same rule render_fields applies, so a
            # graph node built from the index always carries a non-empty type.
            okf_type=fields.okf_type.strip() or derive_okf_type(fields.tags),
            supersedes=fields.supersedes,
            superseded_by=fields.superseded_by,
            confidence=fields.confidence,
            conflicts_with=fields.conflicts_with,
            agent=fields.agent,
            has_title=bool(fields.title),
            tags=fields.tags,
            disabled=fields.disabled,
        )
        self._forget(db, path.name)
        db.execute(
            "INSERT INTO notes(filename, title, created, okf_type, supersedes, superseded_by,"
            " confidence, conflicts_with, agent, has_title, disabled, mtime_ns, size, sha)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row.filename,
                row.title,
                row.created,
                row.okf_type,
                row.supersedes,
                row.superseded_by,
                row.confidence,
                row.conflicts_with,
                row.agent,
                int(row.has_title),
                int(row.disabled),
                st.st_mtime_ns,
                st.st_size,
                sha,
            ),
        )
        db.executemany(
            "INSERT INTO note_tags(filename, tag) VALUES (?, ?)",
            [(row.filename, tag.lower()) for tag in row.tags],
        )
        lint_targets = {target.lower() for target in lint_link_targets(text)}
        db.executemany(
            "INSERT INTO links(src, target, raw, lint) VALUES (?, ?, ?, ?)",
            [
                (row.filename, raw.lower(), raw, int(raw.lower() in lint_targets))
                for raw in link_targets(text)
            ],
        )
        self._index_entities(db, row, text, st.st_mtime_ns)
        tag_text = " ".join(row.tags)
        pending: list[tuple[int, str]] = []
        for chunk in chunk_note(text, path.stem):
            cursor = db.execute(
                "INSERT INTO chunks(filename, heading, ord, start_line, end_line)"
                " VALUES (?, ?, ?, ?, ?)",
                (row.filename, chunk.heading, chunk.ordinal, chunk.start_line, chunk.end_line),
            )
            chunk_id = int(cursor.lastrowid or 0)
            embed_text = "\n".join([row.title, chunk.heading, tag_text, chunk.text]).strip()
            db.execute(
                "INSERT INTO chunks_fts(rowid, title, heading, tags, text, stems)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    chunk_id,
                    row.title,
                    chunk.heading,
                    tag_text,
                    chunk.text,
                    _stems_of(f"{row.title} {chunk.heading} {tag_text} {chunk.text}"),
                ),
            )
            pending.append((chunk_id, embed_text))
        return pending

    def _forget(self, db: sqlite3.Connection, filename: str) -> None:
        rows = db.execute("SELECT id FROM chunks WHERE filename = ?", (filename,))
        ids = [int(r["id"]) for r in rows]
        db.executemany("DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in ids])
        db.executemany("DELETE FROM vectors WHERE chunk_id = ?", [(i,) for i in ids])
        db.execute("DELETE FROM chunks WHERE filename = ?", (filename,))
        db.execute("DELETE FROM note_tags WHERE filename = ?", (filename,))
        db.execute("DELETE FROM links WHERE src = ?", (filename,))
        db.execute(
            "DELETE FROM entities WHERE note IN (SELECT id FROM entity_notes WHERE filename = ?)",
            (filename,),
        )
        db.execute("DELETE FROM entity_notes WHERE filename = ?", (filename,))
        db.execute("DELETE FROM notes WHERE filename = ?", (filename,))

    # -- name index (#385) ----------------------------------------------------

    @staticmethod
    def _index_entities(
        db: sqlite3.Connection, row: _NoteRow, text: str, mtime_ns: int
    ) -> None:
        """Write one note's identifier tokens (no-op when the flag is off)."""
        from omind import entities

        if not entities.enabled():
            return
        last_seen = row.created.strip() or time.strftime(
            "%Y-%m-%d", time.localtime(mtime_ns / 1e9)
        )
        found = entities.extract(text, title=row.title, tags=row.tags)
        if not found:
            return
        db.execute("INSERT OR IGNORE INTO entity_notes(filename) VALUES (?)", (row.filename,))
        id_row = db.execute(
            "SELECT id FROM entity_notes WHERE filename = ?", (row.filename,)
        ).fetchone()
        note_id = int(id_row["id"])
        db.executemany(
            "INSERT OR IGNORE INTO entities(token, note, last_seen) VALUES (?, ?, ?)",
            [(key, note_id, last_seen) for key in found],
        )

    def _sync_entities(self, db: sqlite3.Connection) -> None:
        """Keep the name index in step with the flag and the extractor version.

        Turning ``OMI_ENTITY_INDEX`` off drops the rows; turning it back on, or
        shipping a new extractor, re-extracts every note from disk. Neither
        touches chunks or vectors, so it never costs a re-embed.
        """
        from omind import entities
        from omind.store import _read_text

        want = entities.EXTRACTOR_VERSION if entities.enabled() else ""
        if self._meta(db, "entities") == want:
            return
        db.execute("DELETE FROM entities")
        db.execute("DELETE FROM entity_notes")
        if want:
            rows = {
                str(r["filename"]): r
                for r in db.execute("SELECT filename, title, created, mtime_ns FROM notes")
            }
            tags: dict[str, list[str]] = {}
            for tag_row in db.execute("SELECT filename, tag FROM note_tags"):
                tags.setdefault(str(tag_row["filename"]), []).append(str(tag_row["tag"]))
            for filename, r in rows.items():
                try:
                    text = _read_text(self.omi_dir / filename)
                except OSError:
                    continue
                note = _NoteRow(
                    filename=filename,
                    title=str(r["title"]),
                    created=str(r["created"]),
                    tags=tags.get(filename, []),
                )
                self._index_entities(db, note, text, int(r["mtime_ns"]))
        self._set_entity_meta(db)

    def _chunks_without_vectors(
        self, db: sqlite3.Connection, cap: int = 2000
    ) -> list[tuple[int, str]]:
        """``(chunk_id, embed_text)`` pairs with no vector row yet, oldest first.

        The chunk body lives in ``chunks_fts`` (rowid = chunk id), so the embed
        text is reassembled exactly as :meth:`_ingest` built it — title,
        heading, tags, then body — so backfilled vectors live in the same space
        as freshly-ingested ones. Capped so one backfill pass is bounded; the
        next refresh continues."""
        rows = db.execute(
            "SELECT c.id AS cid, n.title AS title, f.heading AS heading, "
            "f.tags AS tags, f.text AS body "
            "FROM chunks c "
            "JOIN notes n ON n.filename = c.filename "
            "JOIN chunks_fts f ON f.rowid = c.id "
            "LEFT JOIN vectors v ON v.chunk_id = c.id "
            "WHERE v.chunk_id IS NULL ORDER BY c.id LIMIT ?",
            (cap,),
        ).fetchall()
        return [
            (
                int(r["cid"]),
                "\n".join(
                    [str(r["title"]), str(r["heading"]), str(r["tags"]), str(r["body"])]
                ).strip(),
            )
            for r in rows
        ]

    def _embed_chunks(self, db: sqlite3.Connection, pending: list[tuple[int, str]]) -> int:
        """Embed the given chunks in one batch. 0 when there is no backend."""
        from omind import embed

        if not embed.available():
            return 0
        vecs = embed.encode([text for _id, text in pending])
        if vecs is None:
            return 0
        try:
            rows = [
                (cid, *_quantize(row))
                for (cid, _text), row in zip(pending, vecs, strict=True)
            ]
            db.executemany(
                "INSERT OR REPLACE INTO vectors(chunk_id, vec, scale, residual)"
                " VALUES (?, ?, ?, ?)",
                rows,
            )
        except (sqlite3.Error, ValueError, ImportError):
            return 0
        return len(pending)

    # -- query --------------------------------------------------------------

    @_locked
    def search(
        self,
        query: str,
        *,
        tag: str | None = None,
        limit: int = 25,
        include_disabled: bool = False,
    ) -> list[Hit] | None:
        """Ranked chunks for ``query``, best first, or ``None`` (caller falls back).

        An empty ``query`` is a *listing* (optionally tag-filtered) in date order,
        which is what the tag-only search surface has always meant.

        Under the index lock like every other public entry point: ``search()``
        was the one path that shared the single sqlite connection across
        threads unlocked, so concurrent in-process searches could interleave
        statements and silently degrade to the scan fallback (2026-08-27
        review). Re-entrant: the inner refresh re-acquires on the same thread.
        """
        db = self._connect()
        if db is None:
            return None
        try:
            # Inside the try: refresh() only caught sqlite3.Error, so a stat()
            # race or a parse surprise escaped into the caller — invariant 2
            # says retrieval degrades, never raises (2026-08-27 review).
            if self._refresh_if_needed() is None and not self._has_rows(db):
                return None  # nothing indexed and we couldn't build it
            allowed = self._candidates(db, tag=tag, include_disabled=include_disabled)
            if allowed is not None and not allowed:
                return []
            if not query.strip():
                return self._listing(db, allowed, limit)
            scope = _scope(query, limit)
            expr = _fts_query(query)  # the OR form; also snips the excerpts
            keyword, all_words = self._keyword_leg(db, query, allowed, scope.depth)
            vector = self._vector_leg(db, query, allowed, scope.depth)
            matched = set(keyword) | set(vector)
            if not matched:
                return []
            # Recency re-ranks what the content legs matched; it never *adds* a
            # note. Left unrestricted it made every query return the whole vault
            # newest-first — the exact failure this index exists to end.
            recency = [
                cid
                for cid in self._recency_leg(
                    db,
                    allowed,
                    scope.depth,
                    keyword=keyword,
                    vector=vector,
                    all_words=all_words,
                )
                if cid in matched
            ]
            fused = _fuse(
                [(_W_KEYWORD, keyword), (_W_VECTOR, vector), (_W_RECENCY, recency)]
            )
            fused = self._rerank(db, query, fused)
            fused = self._weight_generated(db, fused)
            fused = self._weight_superseded(db, fused)
            fused = self._weight_confidence(db, fused)
            useful = self._usefulness_map(db, fused)
            fused = self._weight_usefulness(fused, useful, self._weighting(db).owners)
            if not fused:
                return []
            ranks = {
                "keyword": {cid: i + 1 for i, cid in enumerate(keyword)},
                "vector": {cid: i + 1 for i, cid in enumerate(vector)},
                "recency": {cid: i + 1 for i, cid in enumerate(recency)},
            }
            return self._materialize(
                db, query, expr, fused, ranks, scope.limit, scope.excerpt_chars, useful
            )
        except Exception:  # noqa: BLE001 — invariant 2: degrade to the fallback, never raise
            return None

    @staticmethod
    def _has_rows(db: sqlite3.Connection) -> bool:
        row = db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone()
        return row is not None

    def _candidates(
        self, db: sqlite3.Connection, *, tag: str | None, include_disabled: bool
    ) -> set[str] | None:
        """Filenames passing the tag/archived filters, or ``None`` for "no filter"."""
        clean = (tag or "").lstrip("#").strip().lower()
        if not clean and include_disabled:
            return None
        sql = "SELECT filename FROM notes WHERE 1=1"
        args: list[object] = []
        if not include_disabled:
            sql += " AND disabled = 0"
        if clean:
            sql += " AND filename IN (SELECT filename FROM note_tags WHERE tag = ?)"
            args.append(clean)
        return {str(r["filename"]) for r in db.execute(sql, args)}

    def _keyword_leg(
        self, db: sqlite3.Connection, query: str, allowed: set[str] | None, depth: int
    ) -> tuple[list[int], set[int]]:
        """BM25 over the FTS index, graded: chunks matching every query word
        first, then chunks matching any of them.

        Returns the ranked chunk ids and, separately, the ids of the top grade
        (every query word matched). The recency leg uses that set as its gate
        (#507), so it is returned from here rather than computed twice."""
        ranked: list[int] = []
        seen: set[int] = set()
        all_words: set[int] = set()
        for require_all in (True, False):
            expr = _fts_query(query, require_all=require_all)
            if not expr:
                break
            for chunk_id in self._bm25(db, expr, allowed, depth):
                if chunk_id not in seen:
                    seen.add(chunk_id)
                    ranked.append(chunk_id)
            if require_all:
                all_words = set(ranked)
            if len(ranked) >= depth:
                break
        head = ranked[:depth]
        return head, all_words & set(head)

    @staticmethod
    def _bm25(
        db: sqlite3.Connection, expr: str, allowed: set[str] | None, depth: int
    ) -> list[int]:
        """Chunk ids for one MATCH expression, best BM25 first. Column weights put
        a title/tag match well above a body mention of the same word.

        Exact BM25 ties (two notes with the same title, say) break on
        ``(filename, ord)`` rather than on rowid, so the ranking no longer
        depends on the order the notes happened to be indexed in. Being in the
        SQL, this applies to indexes built before the change too (#506)."""
        try:
            rows = db.execute(
                "SELECT f.rowid AS id, c.filename AS filename FROM chunks_fts f"
                " JOIN chunks c ON c.id = f.rowid"
                " WHERE chunks_fts MATCH ?"
                " ORDER BY bm25(chunks_fts, 5.0, 2.0, 4.0, 1.0, 1.0), c.filename, c.ord"
                " LIMIT ?",
                (expr, depth * 3),
            )
        except sqlite3.Error:
            return []  # an unparseable expression is no matches, never a crash
        return [
            int(r["id"]) for r in rows if allowed is None or str(r["filename"]) in allowed
        ]

    def _vector_leg(
        self, db: sqlite3.Connection, query: str, allowed: set[str] | None, depth: int
    ) -> list[int]:
        from omind import embed

        if not embed.available():
            return []
        try:
            import numpy as np

            packed = self._vector_matrix(db)
            if packed is None:
                return []
            ids, matrix, residuals = packed
            qv = _query_vector(query)
            if qv is None or int(qv.shape[0]) != int(matrix.shape[1]):
                return []
            scores = matrix @ qv
            # Residual error only decides effectively-equal cosine scores.
            order = np.lexsort((residuals, -np.round(scores, 6)))[: depth * 3]
            owner = self._owners(db)
            ranked = [ids[int(i)] for i in order]
            return [
                cid
                for cid in ranked
                if allowed is None or owner.get(cid, "") in allowed
            ][:depth]
        except (ImportError, ValueError, sqlite3.Error):
            return []

    def _vector_matrix(self, db: sqlite3.Connection) -> tuple[list[int], Any, Any] | None:
        """Chunk ids, dequantized float32 matrix, and per-row residuals.

        One matmul beats the per-entry Python dot product the old vector index
        did; the matrix is cached per process and invalidated by the generation.
        """
        import numpy as np

        generation = self._meta(db, "generation")
        if self._matrix is not None and self._matrix[0] == generation:
            return self._matrix[1], self._matrix[2], self._matrix[3]
        ids: list[int] = []
        rows: list[Any] = []
        residuals: list[float] = []
        width = 0
        for row in db.execute(
            "SELECT chunk_id, vec, scale, residual FROM vectors ORDER BY chunk_id"
        ):
            vec = np.frombuffer(row["vec"], dtype="int8").astype("float32")
            vec *= float(row["scale"])
            if width and vec.size != width:
                continue  # a stale/corrupt row rather than a wrong score
            width = width or int(vec.size)
            ids.append(int(row["chunk_id"]))
            rows.append(vec)
            residuals.append(float(row["residual"]))
        if not rows:
            return None
        matrix = np.vstack(rows)
        residual_array = np.asarray(residuals, dtype="float32")
        self._matrix = (generation, ids, matrix, residual_array)
        return ids, matrix, residual_array

    @staticmethod
    def _rerank(
        db: sqlite3.Connection, query: str, fused: list[tuple[int, float]]
    ) -> list[tuple[int, float]]:
        """Locally rerank the fused head against each whole matched chunk.

        The stored vectors include title/tags to improve broad recall. This
        second, bounded pass deliberately embeds only the chunk body so a weak
        metadata or one-word match cannot dominate the result tail.
        """
        from omind import embed

        if not embed.available() or not fused:
            return fused
        head = fused[:_RERANK_DEPTH]
        placeholders = ", ".join("?" for _ in head)
        try:
            rows = db.execute(
                f"SELECT rowid, text FROM chunks_fts WHERE rowid IN ({placeholders})",
                [chunk_id for chunk_id, _score in head],
            )
            texts = {int(row["rowid"]): str(row["text"]) for row in rows}
            ordered = [(chunk_id, score, texts.get(chunk_id, "")) for chunk_id, score in head]
            vectors = embed.encode([query, *(text for _chunk_id, _score, text in ordered)])
            if vectors is None:
                return fused
            import numpy as np

            matrix = np.asarray(vectors, dtype="float32")
            if matrix.ndim != 2 or matrix.shape[0] != len(ordered) + 1:
                return fused
            query_vector = matrix[0]
            query_norm = float(np.linalg.norm(query_vector))
            if not query_norm:
                return fused
            rescored: list[tuple[int, float]] = []
            for (chunk_id, score, _text), vector in zip(ordered, matrix[1:], strict=True):
                denominator = query_norm * float(np.linalg.norm(vector))
                cosine = float(np.dot(query_vector, vector) / denominator) if denominator else 0.0
                rescored.append((chunk_id, score * (0.5 + max(0.0, cosine))))
            rescored.sort(key=lambda item: (-item[1], item[0]))
            return [*rescored, *fused[_RERANK_DEPTH:]]
        except (ImportError, sqlite3.Error, TypeError, ValueError):
            return fused

    def _owners(self, db: sqlite3.Connection) -> dict[int, str]:
        return self._weighting(db).owners

    def _weighting(self, db: sqlite3.Connection) -> _Weights:
        """Chunk owners plus the generated/superseded sets, cached per generation.

        One pass over ``chunks``/``notes`` serves the vector leg's owner filter
        and both weighting passes, instead of three full scans per query.
        """
        generation = self._meta(db, "generation")
        if self._weights is not None and self._weights[0] == generation:
            return self._weights[1]
        owners: dict[int, str] = {}
        generated: set[int] = set()
        aliases: dict[str, str] = {}
        superseded: set[str] = set()
        note_rows = list(
            db.execute(
                "SELECT filename, title, okf_type, supersedes, superseded_by,"
                " confidence, conflicts_with FROM notes"
            )
        )
        low_confidence: set[str] = set()
        conflict_claims: list[tuple[str, str]] = []
        generated_notes: set[str] = set()
        for row in note_rows:
            filename = str(row["filename"])
            aliases[filename.lower()] = filename
            aliases[Path(filename).stem.lower()] = filename
            aliases[str(row["title"]).strip().lower()] = filename
            if str(row["superseded_by"]).strip():
                superseded.add(filename)
            if str(row["confidence"]).strip().lower() == "low":
                low_confidence.add(filename)
            if claim := str(row["conflicts_with"]).strip():
                conflict_claims.append((filename, claim))
            name = Path(filename).stem.lower()
            if (
                str(row["okf_type"]).strip().lower()
                in {"journal", "worklog", "checkpoint", "rollup"}
                or name.startswith("session journal")
                or name.startswith("worklog ")
            ):
                generated_notes.add(filename)
        for row in note_rows:
            target = str(row["supersedes"]).strip()
            if not target:
                continue
            clean = target.strip("[]").split("|", 1)[0].split("#", 1)[0].strip().lower()
            if resolved := aliases.get(clean):
                superseded.add(resolved)
        # A conflict is symmetric even when only one side declares it: the
        # point of the field is that the agent sees the disagreement, and
        # whichever note the ranker surfaced must carry the warning.
        conflicts: dict[str, str] = {}
        for filename, claim in conflict_claims:
            clean = claim.strip("[]").split("|", 1)[0].split("#", 1)[0].strip().lower()
            other = aliases.get(clean)
            if other is None or other == filename:
                continue  # dangling or self-referential; lint reports it
            conflicts.setdefault(filename, other)
            conflicts.setdefault(other, filename)
        for row in db.execute("SELECT id, filename FROM chunks"):
            chunk_id = int(row["id"])
            filename = str(row["filename"])
            owners[chunk_id] = filename
            if filename in generated_notes:
                generated.add(chunk_id)
        weights = _Weights(
            owners=owners,
            generated=frozenset(generated),
            superseded=frozenset(superseded),
            low_confidence=frozenset(low_confidence),
            conflicts=conflicts,
        )
        self._weights = (generation, weights)
        return weights

    def _recency_leg(
        self,
        db: sqlite3.Connection,
        allowed: set[str] | None,
        depth: int,
        *,
        keyword: list[int],
        vector: list[int],
        all_words: set[int],
    ) -> list[int]:
        """Newest-first over the notes whose *name* the content legs matched,
        credited to each note's best content chunk.

        Recency is a note-level signal, but RRF fuses chunks. The boost used to
        land on a note's ``ord = 0`` title chunk whatever chunk had actually
        matched, so a newer note whose *title alone* shared the query could
        outrank an older note whose body matched every word (#507). Now:

        - a note is a candidate when its title chunk was returned by a content
          leg, exactly as before: recency breaks ties among notes that are
          *about* the query, it does not reward every passing mention. (Letting
          every matched note in — epic #505 decision 4 — cost one bench case:
          a day-old note at keyword rank 88 took the rank-1 boost.)
        - when any candidate also holds a chunk matching *every* query word
          (``all_words``), only those candidates receive the boost. That is what
          drops the title-only decoy.
        - the boost goes to the note's best-ranked content chunk — its first
          chunk in the keyword list, otherwise in the vector list — so a note's
          keyword credit and recency credit are no longer split across two
          chunks.
        - it still only reorders. A note no content leg returned has no best
          chunk and cannot be added here.
        """
        matched = set(keyword) | set(vector)
        owners = self._owners(db)
        best: dict[str, int] = {}
        for chunk_id in (*keyword, *vector):
            name = owners.get(chunk_id)
            if name is not None:
                best.setdefault(name, chunk_id)
        if not best:
            return []
        rows = db.execute(
            "SELECT c.id AS id, c.filename AS filename FROM chunks c"
            " JOIN notes n ON n.filename = c.filename"
            " WHERE c.ord = 0 ORDER BY n.created DESC, n.filename LIMIT ?",
            (depth * 3,),
        )
        newest = [
            (int(r["id"]), str(r["filename"]))
            for r in rows
            if allowed is None or str(r["filename"]) in allowed
        ][:depth]
        candidates = [name for title_id, name in newest if title_id in matched and name in best]
        strong = {owners[cid] for cid in all_words if cid in owners}
        graded = [name for name in candidates if name in strong]
        return [best[name] for name in (graded or candidates)]

    def _weight_generated(
        self, db: sqlite3.Connection, fused: list[tuple[int, float]]
    ) -> list[tuple[int, float]]:
        """De-prioritise broad machine-written journals without excluding them."""
        generated = self._weighting(db).generated
        weighted = [
            (chunk_id, score * _GENERATED_WEIGHT if chunk_id in generated else score)
            for chunk_id, score in fused
        ]
        return sorted(weighted, key=lambda item: (-item[1], item[0]))

    def _weight_superseded(
        self, db: sqlite3.Connection, fused: list[tuple[int, float]]
    ) -> list[tuple[int, float]]:
        """De-rank invalidated facts while preserving their searchable history."""
        weights = self._weighting(db)
        superseded = weights.superseded
        chunk_owner = weights.owners
        weighted = [
            (
                chunk_id,
                score * _SUPERSEDED_WEIGHT
                if chunk_owner.get(chunk_id) in superseded
                else score,
            )
            for chunk_id, score in fused
        ]
        return sorted(weighted, key=lambda item: (-item[1], item[0]))

    def _weight_confidence(
        self, db: sqlite3.Connection, fused: list[tuple[int, float]]
    ) -> list[tuple[int, float]]:
        """Nudge self-declared low-confidence notes below verified ones.

        Deliberately gentle: a low-confidence memory is still a memory worth
        recalling, it just should not beat a comparable one that was checked.
        Unlike superseded, this is not obsolescence.
        """
        weights = self._weighting(db)
        low, owners = weights.low_confidence, weights.owners
        if not low:
            return fused
        weighted = [
            (
                chunk_id,
                score * _LOW_CONFIDENCE_WEIGHT if owners.get(chunk_id) in low else score,
            )
            for chunk_id, score in fused
        ]
        return sorted(weighted, key=lambda item: (-item[1], item[0]))

    def _usefulness_map(
        self, db: sqlite3.Connection, fused: list[tuple[int, float]]
    ) -> dict[str, access.Usefulness]:
        """Usefulness signal for exactly the notes already fused (item #2).

        Restricted to matched filenames so the leg can only *reorder* the hits
        the content legs produced — it never reaches a note nothing matched
        (the reorder-never-add contract the recency leg established, which
        ``test_recency_only_reorders...`` guards and this extends)."""
        owners = self._weighting(db).owners
        matched = {owners[cid] for cid, _ in fused if cid in owners}
        if not matched:
            return {}
        return access.usefulness_weights(self.omi_dir, matched)

    def _weight_usefulness(
        self,
        fused: list[tuple[int, float]],
        useful: dict[str, access.Usefulness],
        owners: dict[int, str],
    ) -> list[tuple[int, float]]:
        """Decay-only demotion of organically-read notes that have gone stale.

        No boost: every weight is ``<= 1.0``, so a frequently-read note is never
        pushed up — a long-unread one is nudged down, floored (2026-08-27
        roundtable, item #2)."""
        if not useful:
            return fused
        weighted: list[tuple[int, float]] = []
        for chunk_id, score in fused:
            entry = useful.get(owners.get(chunk_id, ""))
            factor = entry.weight if entry is not None else 1.0
            weighted.append((chunk_id, score * factor if factor < 1.0 else score))
        return sorted(weighted, key=lambda item: (-item[1], item[0]))

    def _listing(
        self, db: sqlite3.Connection, allowed: set[str] | None, limit: int
    ) -> list[Hit]:
        rows = db.execute(
            "SELECT filename, title, created FROM notes"
            " ORDER BY created DESC, lower(title) DESC"
        )
        hits: list[Hit] = []
        for row in rows:
            name = str(row["filename"])
            if allowed is not None and name not in allowed:
                continue
            hits.append(Hit(filename=name, heading="", excerpt="", score=0.0))
            if len(hits) >= limit:
                break
        return hits

    def _materialize(
        self,
        db: sqlite3.Connection,
        query: str,
        expr: str,
        fused: list[tuple[int, float]],
        ranks: dict[str, dict[int, int]],
        limit: int,
        excerpt_chars: int,
        useful: dict[str, access.Usefulness] | None = None,
    ) -> list[Hit]:
        """Best chunk per note, credential-penalised, with a bounded excerpt."""
        from omind import retrieve

        useful = useful or {}

        task_is_cred = bool(retrieve._tokens(query) & retrieve._CREDENTIAL_STEMS)
        weights = self._weighting(db)
        hits: list[Hit] = []
        seen: set[str] = set()
        for chunk_id, score in fused:
            row = db.execute(
                "SELECT c.filename AS filename, c.heading AS heading, n.title AS title,"
                " n.confidence AS confidence, n.agent AS agent,"
                " (SELECT group_concat(tag, ' ') FROM note_tags t WHERE t.filename = c.filename)"
                " AS tags FROM chunks c JOIN notes n ON n.filename = c.filename WHERE c.id = ?",
                (chunk_id,),
            ).fetchone()
            if row is None:
                continue
            name = str(row["filename"])
            if name in seen:
                continue  # one hit per note: the agent recalls notes, not chunks
            seen.add(name)
            if not task_is_cred and retrieve._looks_credential(
                str(row["title"]), str(row["tags"] or "")
            ):
                score *= retrieve._CREDENTIAL_PENALTY
            use = useful.get(name)
            hits.append(
                Hit(
                    filename=name,
                    heading=str(row["heading"]),
                    excerpt=self._excerpt(
                        db, chunk_id, expr, filename=name, max_chars=excerpt_chars
                    ),
                    score=score,
                    conflicts_with=weights.conflicts.get(name, ""),
                    confidence=str(row["confidence"] or ""),
                    agent=str(row["agent"] or ""),
                    keyword_rank=ranks["keyword"].get(chunk_id, 0),
                    vector_rank=ranks["vector"].get(chunk_id, 0),
                    recency_rank=ranks.get("recency", {}).get(chunk_id, 0),
                    usefulness_weight=use.weight if use is not None else 1.0,
                    useful_reads=use.useful_reads if use is not None else 0,
                    filtered_reads=use.filtered_reads if use is not None else 0,
                )
            )
        # The credential penalty is applied after fusion, so re-sort before cutting.
        hits.sort(key=lambda h: (-h.score, h.filename))
        hits = hits[:limit]
        _annotate(hits)
        return hits

    def _excerpt(
        self,
        db: sqlite3.Connection,
        chunk_id: int,
        expr: str,
        *,
        filename: str,
        max_chars: int,
    ) -> str:
        """FTS5's own snippet around the match, or the chunk's head for a
        vector-only hit (which by definition shares no literal term).

        A hit on the identity chunk (heading ``""``) means the *name* matched, and
        echoing the name back teaches the agent nothing — so that case shows the
        note's Summary instead, which is what it wants to know.
        """
        row = db.execute(
            "SELECT f.text AS text, c.heading AS heading FROM chunks_fts f"
            " JOIN chunks c ON c.id = f.rowid WHERE f.rowid = ?",
            (chunk_id,),
        ).fetchone()
        if row is None:
            return ""
        if not str(row["heading"]):
            summary = db.execute(
                "SELECT f.text AS text FROM chunks c JOIN chunks_fts f ON f.rowid = c.id"
                " WHERE c.filename = ? AND c.heading = 'Summary' ORDER BY c.ord LIMIT 1",
                (filename,),
            ).fetchone()
            if summary is not None and str(summary["text"]).strip():
                return _collapse(str(summary["text"]), max_chars)
            return _collapse(str(row["text"]), max_chars)
        if expr:
            snippet = db.execute(
                f"SELECT snippet(chunks_fts, {_FTS_TEXT_COLUMN}, '', '', '…', 24) AS s"
                " FROM chunks_fts"
                " WHERE rowid = ? AND chunks_fts MATCH ?",
                (chunk_id, expr),
            ).fetchone()
            if snippet is not None and str(snippet["s"] or "").strip():
                return _collapse(str(snippet["s"]), max_chars)
        return _collapse(str(row["text"]), max_chars)

    # -- link graph ---------------------------------------------------------

    @_locked
    def backlinks(self, filename: str, *, title: str = "") -> list[str] | None:
        """Filenames whose ``[[wikilinks]]`` resolve to this note, or ``None``."""
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            stem = filename[:-3] if filename.endswith(".md") else filename
            wanted = {stem.strip().lower()}
            if title:
                wanted.add(title.strip().lower())
            placeholders = ", ".join("?" * len(wanted))
            rows = db.execute(
                f"SELECT DISTINCT src FROM links WHERE target IN ({placeholders}) ORDER BY src",
                sorted(wanted),
            )
            return [str(r["src"]) for r in rows if str(r["src"]) != filename]
        except sqlite3.Error:
            return None

    @_locked
    def entity_lookup(self, token: str, *, include_common: bool = False) -> EntityLookup | None:
        """Every live note that mentions ``token`` exactly, newest first.

        Exact-token match on the normalised key (NFC, case-folded) — no ranking,
        no embeddings. A token in more than :func:`omind.entities.df_ceiling`
        notes is too common to be informative: its ``notes`` come back empty
        (``common`` is true) unless ``include_common`` asks for them anyway.
        ``None`` when the index or the name index (``OMI_ENTITY_INDEX``) is off.
        """
        from omind import entities

        if not entities.enabled():
            return None
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        key = entities.normalize(token)
        found = _entity_lookups(db, [key], include_common=include_common)
        return None if found is None else found[key]

    def notes_for_entity(self, token: str) -> list[EntityNote] | None:
        """The notes that mention ``token``, newest first (``[]`` if too common)."""
        lookup = self.entity_lookup(token)
        return None if lookup is None else lookup.notes

    @_locked
    def notes(self) -> list[_NoteRow] | None:
        """Every indexed note's identity row (filename, title, created, tags)."""
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        return self._notes(db)

    @_locked
    def superseded_names(self) -> frozenset[str] | None:
        """Filenames marked superseded by ``Superseded by:`` or another note's ``Supersedes:``."""
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            return self._weighting(db).superseded
        except sqlite3.Error:
            return None

    @staticmethod
    def _notes(db: sqlite3.Connection) -> list[_NoteRow]:
        tags: dict[str, list[str]] = {}
        for row in db.execute("SELECT filename, tag FROM note_tags"):
            tags.setdefault(str(row["filename"]), []).append(str(row["tag"]))
        return [
            _NoteRow(
                filename=str(r["filename"]),
                title=str(r["title"]),
                created=str(r["created"]),
                okf_type=str(r["okf_type"]),
                supersedes=str(r["supersedes"]),
                confidence=str(r["confidence"]),
                conflicts_with=str(r["conflicts_with"]),
                superseded_by=str(r["superseded_by"]),
                has_title=bool(r["has_title"]),
                tags=tags.get(str(r["filename"]), []),
                disabled=bool(r["disabled"]),
                mtime_ns=int(r["mtime_ns"]),
            )
            for r in db.execute(
                "SELECT filename, title, created, okf_type, supersedes, superseded_by,"
                " confidence, conflicts_with, has_title, disabled, mtime_ns FROM notes"
            )
        ]

    @_locked
    def link_rows(self) -> tuple[list[_NoteRow], list[tuple[str, str]]] | None:
        """``(notes, (src, raw_target))`` for the whole vault — the single scan
        :mod:`omind.graph` and :mod:`omind.lint` share instead of doing their own.

        Targets come back **as written** so a dangling-link report names the link
        the way the author typed it; resolution lowercases at comparison time.
        """
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            notes = self._notes(db)
            links = [
                (str(r["src"]), str(r["raw"]))
                for r in db.execute("SELECT src, raw FROM links")
            ]
            return notes, links
        except sqlite3.Error:
            return None

    @_locked
    def lint_rows(self) -> tuple[list[_NoteRow], list[tuple[str, str]]] | None:
        """Top-level note identities and fence-stripped links for vault lint."""
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            return (
                self._notes(db),
                [
                    (str(row["src"]), str(row["raw"]))
                    for row in db.execute("SELECT src, raw FROM links WHERE lint = 1")
                ],
            )
        except sqlite3.Error:
            return None

    @_locked
    def duplicate_pairs(self, *, threshold: float = 0.92) -> list[tuple[str, str, float]] | None:
        """Semantically similar note pairs from mean chunk vectors."""
        from omind import embed

        if not embed.available():
            return None
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            import numpy as np

            packed = self._vector_matrix(db)
            if packed is None:
                return None
            ids, matrix, _residuals = packed
            owners = self._owners(db)
            grouped: dict[str, list[Any]] = {}
            for chunk_id, vector in zip(ids, matrix, strict=True):
                if owner := owners.get(chunk_id):
                    grouped.setdefault(owner, []).append(vector)
            names = sorted(grouped)
            if len(names) < 2:
                return []
            centroids = np.vstack([np.mean(grouped[name], axis=0) for name in names])
            norms = np.linalg.norm(centroids, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            centroids /= norms
            similarity = centroids @ centroids.T
            lefts, rights = np.where(np.triu(similarity, k=1) >= threshold)
            return [
                (names[int(left)], names[int(right)], float(similarity[left, right]))
                for left, right in zip(lefts, rights, strict=True)
            ]
        except (ImportError, sqlite3.Error, TypeError, ValueError):
            return None

    # -- dedup --------------------------------------------------------------

    @_locked
    def nearest(
        self, text: str, *, exclude: str | None = None, limit: int = 3
    ) -> list[tuple[str, float]] | None:
        """Existing notes most similar to ``text`` (for dedup), or ``None`` with
        no embedding backend — the API :mod:`omind.vectorindex` used to provide."""
        from omind import embed

        if not embed.available():
            return None
        db = self._connect()
        if db is None or self._refresh_if_needed() is None:
            return None
        try:
            import numpy as np

            packed = self._vector_matrix(db)
            qv = _query_vector(text)
            if packed is None or qv is None:
                return None
            ids, matrix, _residuals = packed
            if int(qv.shape[0]) != int(matrix.shape[1]):
                return None
            scores = matrix @ qv
            owner = self._owners(db)
            best: dict[str, float] = {}
            for idx in np.argsort(-scores):
                name = owner.get(ids[int(idx)], "")
                if not name or name == exclude:
                    continue
                best.setdefault(name, float(scores[int(idx)]))
                if len(best) >= limit:
                    break
            return sorted(best.items(), key=lambda kv: -kv[1])[:limit]
        except (ImportError, ValueError, sqlite3.Error):
            return None

    # -- diagnostics --------------------------------------------------------

    @_locked
    def stats(self) -> dict[str, object] | None:
        db = self._connect()
        if db is None:
            return None
        try:

            def count(table: str) -> int:
                row = db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()
                return int(row["n"]) if row else 0

            size = 0
            with contextlib.suppress(OSError):
                size = self.path().stat().st_size
            return {
                "path": str(self.path()),
                "notes": count("notes"),
                "chunks": count("chunks"),
                "vectors": count("vectors"),
                "links": count("links"),
                "entity_rows": count("entities"),
                "entities": int(
                    db.execute("SELECT count(DISTINCT token) AS n FROM entities").fetchone()["n"]
                ),
                "bytes": size,
                "model": self.model,
            }
        except sqlite3.Error:
            return None


_shared: dict[str, SearchIndex] = {}
_shared_lock = threading.Lock()


def _entity_lookups(
    db: sqlite3.Connection, keys: list[str], *, include_common: bool = False
) -> dict[str, EntityLookup] | None:
    """One :class:`EntityLookup` per normalised key, from a single query.

    Shared by :meth:`SearchIndex.entity_lookup` and :func:`entity_lookups_readonly`
    so the two cannot drift on what "the notes that mention X" means.
    ``None`` on any sqlite error (fail open).
    """
    from omind import entities

    keys = list(dict.fromkeys(keys))
    if not keys:
        return {}
    try:
        total_row = db.execute("SELECT count(*) AS n FROM notes WHERE disabled = 0").fetchone()
        total = int(total_row["n"]) if total_row else 0
        rows: list[sqlite3.Row] = []
        # Bounded IN lists: sqlite's default host-parameter limit is 999 on old builds.
        for start in range(0, len(keys), 500):
            chunk = keys[start : start + 500]
            placeholders = ", ".join("?" * len(chunk))
            rows.extend(
                db.execute(
                    "SELECT e.token AS token, n.filename AS filename, n.title AS title,"
                    " e.last_seen AS last_seen, n.superseded_by AS superseded_by,"
                    " n.supersedes AS supersedes"
                    " FROM entities e"
                    " JOIN entity_notes en ON en.id = e.note"
                    " JOIN notes n ON n.filename = en.filename"
                    f" WHERE e.token IN ({placeholders}) AND n.disabled = 0"
                    " ORDER BY e.last_seen DESC, n.mtime_ns DESC, n.filename",
                    chunk,
                ).fetchall()
            )
    except sqlite3.Error:
        return None
    ceiling = entities.df_ceiling(total)
    grouped: dict[str, list[sqlite3.Row]] = {key: [] for key in keys}
    for row in rows:
        grouped.setdefault(str(row["token"]), []).append(row)
    out: dict[str, EntityLookup] = {}
    for key in keys:
        hits = grouped[key]
        lookup = EntityLookup(token=key, df=len(hits), total=total, ceiling=ceiling)
        if not lookup.common or include_common:
            lookup.notes = [
                EntityNote(
                    filename=str(r["filename"]),
                    title=str(r["title"]),
                    last_seen=str(r["last_seen"]),
                    superseded_by=str(r["superseded_by"] or ""),
                    supersedes=str(r["supersedes"] or ""),
                )
                for r in hits
            ]
        out[key] = lookup
    return out


def entity_lookups_readonly(
    omi_dir: Path | str, tokens: Iterable[str]
) -> dict[str, EntityLookup] | None:
    """Name-index lookups for a hot path that must not pay for the index (#388).

    :meth:`SearchIndex.entity_lookup` connects through :meth:`SearchIndex._connect`,
    which loads the embedding model to check the index's encoder identity, and
    refreshes the index first — seconds, not milliseconds, in a fresh hook
    process. This opens the existing index file read-only, never creates,
    refreshes or repairs it, and answers every token in one query. Whatever the
    last refresh (the MCP server, the preflight) recorded is what it sees.

    Keys of the result are the tokens as :func:`omind.entities.normalize`
    returns them. ``None`` when the name index is off, the index file is
    missing, its schema or name index is not current, or anything goes wrong
    (fail open).
    """
    from omind import entities

    if not entities.enabled() or not available():
        return None
    path = index_path(omi_dir)
    if not path.is_file():
        return None
    keys = [key for key in (entities.normalize(token) for token in tokens) if key]
    try:
        uri = path.resolve().as_uri() + "?mode=ro"
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=0.5)) as db:
            db.row_factory = sqlite3.Row
            if SearchIndex._meta(db, "schema") != str(SCHEMA_VERSION):
                return None
            if SearchIndex._meta(db, "entities") != entities.EXTRACTOR_VERSION:
                return None
            return _entity_lookups(db, keys)
    except (sqlite3.Error, OSError, ValueError):
        return None


def shared(omi_dir: Path | str) -> SearchIndex | None:
    """The process-wide index for a vault, or ``None`` where unavailable.

    The per-turn guard, the hooks and the CLI each reach for the index from a
    different call site; without sharing they would each open their own sqlite
    connection and re-pack the vector matrix on every user prompt.
    """
    if not available():
        return None
    key = str(index_path(omi_dir))
    with _shared_lock:
        found = _shared.get(key)
        if found is None:
            if len(_shared) > 8:  # a long-lived process only ever has a few vaults
                for stale in list(_shared.values()):
                    stale.close()
                _shared.clear()
            found = _shared[key] = SearchIndex(omi_dir)
        return found


def chunk_note(md: str, stem: str) -> list[_Chunk]:
    """Split a note into indexable chunks at its ``## headings``.

    Chunk 0 is always the note's identity (stem + title + lead), so a note with
    an empty body is still findable by name; each ``## section`` follows, split
    again at :data:`_MAX_CHUNK_CHARS` on paragraph boundaries so one long
    ``## Details`` neither swamps BM25's length normalisation nor produces an
    excerpt nobody can read.
    """
    from omind.store import _scan_note

    _frontmatter, title, lead, sections = _scan_note(md)
    parts = (stem, title, lead)
    identity = "\n".join(dict.fromkeys(part for part in parts if part.strip()))
    chunks: list[_Chunk] = [
        _Chunk(heading="", ordinal=0, text=identity.strip(), start_line=1, end_line=1)
    ]
    lines = md.splitlines()
    ordinal = 1
    for heading, body in sections.items():
        text = "\n".join(body).strip()
        if not text:
            continue
        start = _first_line_of(lines, heading)
        for piece in _split_long(text):
            chunks.append(
                _Chunk(
                    heading=heading,
                    ordinal=ordinal,
                    text=piece,
                    start_line=start,
                    end_line=start + piece.count("\n"),
                )
            )
            ordinal += 1
    return chunks


def _first_line_of(lines: list[str], heading: str) -> int:
    wanted = f"## {heading}"
    for number, line in enumerate(lines, start=1):
        if line.strip() == wanted:
            return number
    return 1


def _split_long(text: str) -> list[str]:
    """Break text over the chunk cap at blank lines, never mid-paragraph."""
    if len(text) <= _MAX_CHUNK_CHARS:
        return [text]
    pieces: list[str] = []
    current = ""
    for para in text.split("\n\n"):
        if current and len(current) + len(para) + 2 > _MAX_CHUNK_CHARS:
            pieces.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
        while len(current) > _MAX_CHUNK_CHARS:  # a single giant paragraph
            pieces.append(current[:_MAX_CHUNK_CHARS])
            current = current[_MAX_CHUNK_CHARS:]
    if current:
        pieces.append(current)
    return pieces


def link_targets(md: str) -> list[str]:
    """The ``[[wikilink]]`` targets in a note, alias/heading stripped, **as written**.

    Case is preserved so a dangling-link report can quote the link the author
    typed; de-duplication and resolution are case-insensitive. Resolution against
    real filenames happens at query time, so a link written before its target
    exists starts working the moment the target is created.
    """
    from omind.store import _WIKILINK_RE

    targets: dict[str, str] = {}
    for raw in _WIKILINK_RE.findall(md):
        target = raw.split("|", 1)[0].split("#", 1)[0].strip()
        if target:
            targets.setdefault(target.lower(), target)
    return [targets[key] for key in sorted(targets)]


def lint_link_targets(md: str) -> list[str]:
    """Wikilinks excluding fenced/inline code, for lint's graph view."""
    from omind.store import _FENCE_RE

    lines: list[str] = []
    in_fence = False
    fence_ch = ""
    for line in md.splitlines():
        fence = _FENCE_RE.match(line.lstrip())
        if fence:
            ch = fence.group(1)[0]
            if not in_fence:
                in_fence, fence_ch = True, ch
            elif ch == fence_ch:
                in_fence = False
            continue
        lines.append("" if in_fence else re.sub(r"`[^`]*`", "", line))
    return link_targets("\n".join(lines))


def _estimate_tokens(text: str) -> int:
    """Rough token count, ``len // 4``.

    Deliberately not a tokenizer. The caller is deciding "can I afford another
    chunk", and a dependency-free estimate that is consistently within ~25% is
    enough for that; being exactly right would cost a model download.
    """
    return len(text) // 4


def _annotate(hits: list[Hit]) -> None:
    """Fill in ``separation`` and ``tokens`` on an already-sorted hit list."""
    for i, hit in enumerate(hits):
        hit.tokens = _estimate_tokens(hit.excerpt)
        hit.separation = hit.score - hits[i + 1].score if i + 1 < len(hits) else 0.0


def _fuse(legs: list[tuple[float, list[int]]]) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion over weighted ranked lists, best first."""
    scores: dict[int, float] = {}
    for weight, ranked in legs:
        for position, chunk_id in enumerate(ranked, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight / (RRF_K + position)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def _collapse(text: str, limit: int = EXCERPT_CHARS) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"

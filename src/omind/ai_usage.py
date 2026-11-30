# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""OMI-attributable AI token accounting and model-expense profiles.

The ledger deliberately stores counts and operational metadata only: never the
prompt, response, note body, or user text that produced those counts. Provider
usage is exact when ``claude -p --output-format json`` reports it; priming and
legacy/malformed responses use a clearly-labelled, provider-neutral estimate.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shlex
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from omind import filelock, paths

PROFILES = ("economy", "balanced", "full")
PROFILE_ALIASES = {"high": "economy", "medium": "balanced", "low": "full"}
ACCEPTED_PROFILES = (*PROFILES, *PROFILE_ALIASES)
PROFILE_ENV = "OMI_AI_EXPENSE"
# economy's 4k capsule shredded priming notes into preamble-only stubs (#238);
# balanced fits the standing rules whole while still bounding cost.
DEFAULT_PROFILE = "balanced"

#: Thresholds past which a vault is too large for safe proactive body injection
#: (#520: 1,420 notes / 142 MB caused stale host/model context-anchoring).
LARGE_VAULT_NOTES_ENV = "OMIND_LARGE_VAULT_NOTES"
LARGE_VAULT_MB_ENV = "OMIND_LARGE_VAULT_MB"
DEFAULT_LARGE_VAULT_NOTES = 500
DEFAULT_LARGE_VAULT_MB = 50


@dataclass(frozen=True)
class VaultScale:
    """Size summary of top-level vault notes, used to gate proactive injection."""

    notes: int
    total_bytes: int
    large: bool
    note_limit: int
    byte_limit: int

    @property
    def size_mib(self) -> float:
        return self.total_bytes / (1024 * 1024)


def _positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return default


def vault_scale(omi_dir: Path | str) -> VaultScale:
    """Measure top-level vault note count and byte size (#520). Fails open."""
    note_limit = _positive_int_env(LARGE_VAULT_NOTES_ENV, DEFAULT_LARGE_VAULT_NOTES)
    mb_limit = _positive_int_env(LARGE_VAULT_MB_ENV, DEFAULT_LARGE_VAULT_MB)
    byte_limit = mb_limit * 1024 * 1024
    notes = 0
    total_bytes = 0
    non_consult = {name.casefold() for name in paths.NON_CONSULT_FILENAMES}
    try:
        with os.scandir(Path(omi_dir).expanduser()) as entries:
            for entry in entries:
                if not entry.name.lower().endswith(".md"):
                    continue
                if entry.name.casefold() in non_consult:
                    continue
                try:
                    if not entry.is_file():
                        continue
                    total_bytes += entry.stat().st_size
                    notes += 1
                except OSError:
                    continue
    except OSError:
        return VaultScale(0, 0, False, note_limit, byte_limit)
    return VaultScale(
        notes=notes,
        total_bytes=total_bytes,
        large=notes >= note_limit or total_bytes >= byte_limit,
        note_limit=note_limit,
        byte_limit=byte_limit,
    )


@dataclass(frozen=True)
class ProfilePolicy:
    context_chars: int
    preflight_chars: int
    verifier_task_chars: int
    verifier_material_chars: int
    checkpoint_actions: int
    checkpoint_guard_events: int
    verifier_llm: bool
    checkpoint_llm: bool


PROFILE_POLICIES: dict[str, ProfilePolicy] = {
    "economy": ProfilePolicy(4_000, 1_500, 1_000, 2_000, 0, 0, False, False),
    "balanced": ProfilePolicy(8_000, 2_500, 1_000, 2_000, 30, 15, False, False),
    "full": ProfilePolicy(24_000, 4_000, 1_000, 2_000, 60, 30, True, True),
}


def normalize_profile(value: object) -> str | None:
    clean = str(value or "").strip().lower()
    if clean in PROFILES:
        return clean
    return PROFILE_ALIASES.get(clean)


def _vault_key(omi_dir: Path | str) -> str:
    import hashlib

    resolved = str(Path(omi_dir).expanduser().resolve())
    return hashlib.sha256(resolved.encode()).hexdigest()[:12]


def profile_path(omi_dir: Path | str) -> Path:
    return paths.state_dir() / f"ai-profile-{_vault_key(omi_dir)}.json"


def usage_path(omi_dir: Path | str) -> Path:
    return paths.state_dir() / f"ai-usage-{_vault_key(omi_dir)}.jsonl"


def saved_profile(omi_dir: Path | str) -> str:
    try:
        data = json.loads(profile_path(omi_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return DEFAULT_PROFILE
    value = data.get("profile") if isinstance(data, dict) else None
    return normalize_profile(value) or DEFAULT_PROFILE


def profile_info(omi_dir: Path | str) -> dict[str, str]:
    saved = saved_profile(omi_dir)
    override = normalize_profile(os.environ.get(PROFILE_ENV, ""))
    if override is not None:
        return {"saved": saved, "effective": override, "source": "environment"}
    return {
        "saved": saved,
        "effective": saved,
        "source": "saved" if profile_path(omi_dir).exists() else "default",
    }


def effective_profile(omi_dir: Path | str) -> str:
    return profile_info(omi_dir)["effective"]


def policy(omi_dir: Path | str) -> ProfilePolicy:
    return PROFILE_POLICIES[effective_profile(omi_dir)]


def set_profile(omi_dir: Path | str, profile: str) -> dict[str, str]:
    value = normalize_profile(profile)
    if value is None:
        raise ValueError(f"profile must be one of: {', '.join(ACCEPTED_PROFILES)}")
    path = profile_path(omi_dir)
    paths.atomic_write_text(path, json.dumps({"profile": value}, indent=2) + "\n", mode=0o600)
    return profile_info(omi_dir)


def estimate_tokens(text_or_chars: str | int) -> int:
    """Provider-neutral estimate used only when exact tokenizer usage is absent."""
    chars = text_or_chars if isinstance(text_or_chars, int) else len(text_or_chars)
    return math.ceil(max(0, chars) / 4)


#: Rotate the usage ledger at the same 8 MiB bound compliance.jsonl uses —
#: without it this sibling ledger grew unbounded, and every hook path in
#: every session appends to it (2026-08-27 review).
_LOG_CAP_BYTES = 8 * 1024 * 1024


def _rotate_if_oversized(path: Path) -> None:
    """One-generation rotation: the live ledger becomes ``<name>.1``. Usage
    summaries are windowed, so history dropping off the live file is the
    intended bound; the rotation happens BEFORE the append fd opens (Windows
    refuses renaming a file this process still holds open — lesson #202)."""
    try:
        if path.stat().st_size < _LOG_CAP_BYTES:
            return
    except OSError:
        return
    with contextlib.suppress(OSError):
        os.replace(path, path.with_suffix(path.suffix + ".1"))


#: Context omind decided to send (SessionStart priming, the per-turn preflight,
#: name hints). The session injection budget limits this channel only (#387).
PUSH = "push"
#: Context the agent asked for — the results of its own ``mcp__omi__*`` calls.
#: Reported by ``omind audit`` against its own threshold; never suppresses hints.
PULL = "pull"
#: ``0``/``off`` restores the pre-#387 budget: pull counts against it too.
SPLIT_BUDGET_ENV = "OMIND_SPLIT_BUDGET"
_OFF_VALUES = frozenset({"0", "off", "false", "no"})


def split_budget_enabled() -> bool:
    """Whether the session injection budget counts push only (#387). On by default."""
    return os.environ.get(SPLIT_BUDGET_ENV, "").strip().lower() not in _OFF_VALUES


def event_channel(event: dict[str, Any]) -> str:
    """:data:`PULL` or :data:`PUSH` for one ledger event.

    Only an explicit ``"channel": "pull"`` is pull. Events written before #387
    carry no channel and count as push — conservative: an old ledger can only
    make the budget stricter, never looser.
    """
    return PULL if event.get("channel") == PULL else PUSH


def log_event(
    omi_dir: Path | str,
    operation: str,
    *,
    status: str = "executed",
    measurement: str = "exact",
    model: str = "",
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    characters: int = 0,
    avoided_tokens: int = 0,
    reason: str = "",
    session_id: str = "",
    channel: str = "",
    now: datetime | None = None,
) -> None:
    """Append a privacy-safe usage record. Never raises into an agent hook.

    ``channel`` is :data:`PULL` for context the agent asked for (its own OMI MCP
    reads, #387). Anything else is written without the field and read as
    :data:`PUSH`, which is also how every pre-#387 event is classified.
    """
    record: dict[str, Any] = {
        "ts": (now or datetime.now()).isoformat(timespec="seconds"),
        "operation": operation,
        "profile": effective_profile(omi_dir),
        "status": status,
        "measurement": measurement,
        "input_tokens": max(0, int(input_tokens)),
        "output_tokens": max(0, int(output_tokens)),
        "cache_read_tokens": max(0, int(cache_read_tokens)),
        "cache_write_tokens": max(0, int(cache_write_tokens)),
        "characters": max(0, int(characters)),
        "avoided_tokens": max(0, int(avoided_tokens)),
    }
    if model:
        record["model"] = model[:120]
    if reason:
        record["reason"] = reason[:160]
    if session_id:
        record["session_id"] = session_id[:160]
    if channel == PULL:
        record["channel"] = PULL
    try:
        path = usage_path(omi_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_oversized(path)
        with filelock.append_locked(path) as fd:
            os.write(fd, (json.dumps(record, separators=(",", ":")) + "\n").encode())
    except (OSError, ValueError, TypeError):
        return


def record_priming(omi_dir: Path | str, characters: int, *, avoided_characters: int = 0) -> None:
    log_event(
        omi_dir,
        "priming",
        measurement="estimated",
        characters=characters,
        input_tokens=estimate_tokens(characters),
        avoided_tokens=estimate_tokens(avoided_characters),
    )


def record_context(
    omi_dir: Path | str,
    operation: str,
    characters: int,
    *,
    session_id: str = "",
    channel: str = "",
) -> None:
    """Record context inserted into the parent agent without retaining content."""
    log_event(
        omi_dir,
        operation,
        measurement="estimated",
        characters=characters,
        input_tokens=estimate_tokens(characters),
        session_id=session_id,
        channel=channel,
    )


def record_mcp_response(omi_dir: Path | str, event: dict[str, Any]) -> None:
    """Count an OMI MCP result visible to the parent agent, storing no payload."""
    tool = str(event.get("tool_name") or "")
    if not (tool.startswith("mcp__omi__") or tool.startswith("mcp_omi_")):
        return
    response = event.get("tool_response")
    if response is None:
        return
    try:
        characters = len(json.dumps(response, ensure_ascii=False, default=str))
    except (TypeError, ValueError):
        return
    record_context(
        omi_dir,
        "mcp",
        characters,
        session_id=str(event.get("session_id") or ""),
        # The agent called the tool: this is a read it asked for, not an
        # injection, so it never spends the push budget (#387).
        channel=PULL,
    )


def record_session_transcript(
    omi_dir: Path | str,
    transcript_path: object,
    *,
    session_id: str = "",
) -> None:
    """Snapshot provider usage from a Claude JSONL transcript, privacy-safely.

    Only numeric usage fields are retained. Repeated Stop hooks append newer
    snapshots; :func:`usage_summary` keeps the latest snapshot per session.
    """
    try:
        path = Path(str(transcript_path)).expanduser()
        stream = path.open(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return
    totals = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    seen: set[str] = set()
    try:
        with stream:
            for index, line in enumerate(stream):
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(item, dict) or item.get("type") != "assistant":
                    continue
                message = item.get("message")
                if not isinstance(message, dict):
                    continue
                usage = message.get("usage")
                if not isinstance(usage, dict):
                    continue
                identity = str(message.get("id") or item.get("uuid") or index)
                if identity in seen:
                    continue
                seen.add(identity)
                totals["input_tokens"] += _usage_int(usage, "input_tokens")
                totals["output_tokens"] += _usage_int(usage, "output_tokens")
                totals["cache_read_tokens"] += _usage_int(
                    usage, "cache_read_input_tokens", "cache_read_tokens"
                )
                totals["cache_write_tokens"] += _usage_int(
                    usage, "cache_creation_input_tokens", "cache_write_input_tokens"
                )
    except OSError:
        return
    if not any(totals.values()):
        return
    log_event(
        omi_dir,
        "session",
        measurement="exact",
        session_id=session_id or path.stem,
        input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"],
        cache_read_tokens=totals["cache_read_tokens"],
        cache_write_tokens=totals["cache_write_tokens"],
    )


def read_events(omi_dir: Path | str) -> list[dict[str, Any]]:
    try:
        lines = usage_path(omi_dir).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            value = json.loads(line)
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


#: Operations that put omind's own text into the parent agent's context window.
#: ``namehint`` is the PostToolUse name hint (#388), push like the preflight.
CONTEXT_OPERATIONS = ("priming", "recall", "mcp", "namehint")
#: Bytes of ledger tail scanned for a per-session total. The ledger is append
#: ordered and a session's events are contiguous at the end while it is live,
#: so a bounded tail read answers "how much have I pushed into THIS session"
#: without parsing megabytes on every turn.
_SESSION_SCAN_BYTES = 512 * 1024


def session_context_chars(
    omi_dir: Path | str,
    session_id: str,
    *,
    operations: tuple[str, ...] = CONTEXT_OPERATIONS,
    channel: str = "",
) -> int:
    """Characters of omind-generated context already sent into ``session_id``.

    This ledger has recorded every injection since the beginning and nothing
    ever consumed it (#321); the preflight budget does. ``channel`` limits the
    sum to :data:`PUSH` or :data:`PULL` events (#387); empty counts both.
    Never raises.
    """
    split = session_context_split(omi_dir, session_id, operations=operations)
    return split.get(channel, 0) if channel else sum(split.values())


def session_context_split(
    omi_dir: Path | str, session_id: str, *, operations: tuple[str, ...] = CONTEXT_OPERATIONS
) -> dict[str, int]:
    """``{"push": chars, "pull": chars}`` already sent into ``session_id`` (#387).

    One bounded tail read of the ledger. Never raises.
    """
    totals = {PUSH: 0, PULL: 0}
    if not session_id:
        return totals
    path = usage_path(omi_dir)
    try:
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - _SESSION_SCAN_BYTES))
            blob = handle.read()
    except OSError:
        return totals
    # A partial first line after the seek is simply unparseable and skipped.
    for line in blob.decode("utf-8", errors="replace").splitlines():
        if session_id not in line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(event, dict):
            continue
        if event.get("session_id") != session_id:
            continue
        if event.get("operation") not in operations:
            continue
        try:
            totals[event_channel(event)] += max(0, int(event.get("characters") or 0))
        except (ValueError, TypeError):
            continue
    return totals


def parse_window(value: str) -> timedelta | None:
    clean = (value or "").strip().lower()
    if clean == "all":
        return None
    # This is a tiny public-input grammar; parse it directly instead of using a
    # backtracking regex over attacker-controlled text (CodeQL py/redos).
    if (
        not 2 <= len(clean) <= 10
        or clean[-1] not in {"h", "d"}
        or any(char < "0" or char > "9" for char in clean[:-1])
    ):
        raise ValueError("--since must be 24h, 7d, 30d, or all")
    number = int(clean[:-1])
    return timedelta(hours=number) if clean[-1] == "h" else timedelta(days=number)


def usage_summary(
    omi_dir: Path | str, *, since: str = "7d", now: datetime | None = None
) -> dict[str, Any]:
    window = parse_window(since)
    current = now or datetime.now()
    cutoff = current - window if window is not None else None
    events: list[dict[str, Any]] = []
    for event in read_events(omi_dir):
        try:
            stamp = datetime.fromisoformat(str(event.get("ts") or ""))
        except ValueError:
            continue
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone().replace(tzinfo=None)
        if cutoff is None or stamp >= cutoff:
            events.append(event)

    numeric = (
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "avoided_tokens",
    )

    def totals(rows: list[dict[str, Any]]) -> dict[str, int]:
        result: dict[str, int] = {}
        for key in numeric:
            value = 0
            for row in rows:
                try:
                    value += max(0, int(row.get(key) or 0))
                except (ValueError, TypeError):
                    continue
            result[key] = value
        return result

    session_latest: dict[str, dict[str, Any]] = {}
    attributable = [event for event in events if event.get("operation") != "session"]
    for event in events:
        if event.get("operation") != "session":
            continue
        session = str(event.get("session_id") or "")
        if session:
            session_latest[session] = event

    operation_names = ("priming", "recall", "mcp", "namehint", "verifier", "checkpoint")
    operations = {
        operation: totals([e for e in attributable if e.get("operation") == operation])
        for operation in operation_names
    }
    attributed_totals = totals(attributable)
    session_totals = totals(list(session_latest.values()))
    subprocess_totals = totals(
        [e for e in attributable if e.get("operation") in {"verifier", "checkpoint"}]
    )

    def traffic(values: dict[str, int]) -> int:
        return sum(
            values[key]
            for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
        )

    attributable_traffic = traffic(attributed_totals)
    provider_traffic = traffic(session_totals) + traffic(subprocess_totals)
    # A percentage is meaningful only when the parent agent's transcript was
    # observed. Subprocess-only traffic is still reported, but using it alone as
    # the denominator can make OMI appear to exceed 100% of a session.
    share = (
        round(attributable_traffic * 100 / provider_traffic, 1)
        if session_latest and provider_traffic
        else None
    )
    priming_events = [e for e in attributable if e.get("operation") == "priming"]
    return {
        "injection": _injection_stats(attributable),
        "since": since,
        "profile": profile_info(omi_dir),
        "events": len(events),
        "totals": attributed_totals,
        "exact": totals([e for e in attributable if e.get("measurement") == "exact"]),
        "estimated": totals(
            [e for e in attributable if e.get("measurement") == "estimated"]
        ),
        "operations": operations,
        "session": {
            "count": len(session_latest),
            "totals": session_totals,
            "average_priming_tokens": (
                round(operations["priming"]["input_tokens"] / len(priming_events))
                if priming_events
                else 0
            ),
        },
        "traffic": {
            "omi_attributable_tokens": attributable_traffic,
            "provider_tokens": provider_traffic,
            "omi_share_percent": share,
        },
    }


def _percentile(values: list[int], fraction: float) -> int:
    """Nearest-rank percentile. No numpy for six numbers."""
    if not values:
        return 0
    index = max(0, min(len(values) - 1, math.ceil(fraction * len(values)) - 1))
    return values[index]


def _injection_stats(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-turn and per-session shape of omind's pushed context (#321).

    The regression this guards against is invisible in token totals — it shows
    up as a fat tail (a p99 turn carrying 16KB) and as single sessions
    accumulating six figures of recall — so both are reported.
    """
    sizes: list[int] = []
    per_session: dict[str, int] = {}
    per_session_pull: dict[str, int] = {}
    for event in events:
        if event.get("operation") not in CONTEXT_OPERATIONS:
            continue
        try:
            chars = max(0, int(event.get("characters") or 0))
        except (ValueError, TypeError):
            continue
        if event.get("operation") == "recall":
            sizes.append(chars)
        session = str(event.get("session_id") or "")
        if session:
            per_session[session] = per_session.get(session, 0) + chars
            if event_channel(event) == PULL:
                per_session_pull[session] = per_session_pull.get(session, 0) + chars
    sizes.sort()
    top = sorted(per_session.items(), key=lambda item: item[1], reverse=True)[:5]
    return {
        "per_turn_recall": {
            "turns": len(sizes),
            "mean_chars": round(sum(sizes) / len(sizes)) if sizes else 0,
            "median_chars": _percentile(sizes, 0.5),
            "p90_chars": _percentile(sizes, 0.9),
            "p99_chars": _percentile(sizes, 0.99),
            "max_chars": sizes[-1] if sizes else 0,
        },
        "top_sessions": [
            {
                "session_id": session,
                "chars": chars,
                "tokens": estimate_tokens(chars),
                # #387: the agent's own reads, and what omind chose to send.
                "pull_chars": per_session_pull.get(session, 0),
                "push_chars": chars - per_session_pull.get(session, 0),
            }
            for session, chars in top
        ],
    }


def _usage_int(usage: dict[str, Any], *names: str) -> int:
    for name in names:
        value = usage.get(name)
        if isinstance(value, (int, float)):
            return max(0, int(value))
    return 0


#: One-shot model backends, in preference order.
#:
#: omind guards SEVEN harnesses but this helper only ever spoke Claude, so on a
#: box running Codex/Gemini/DSH/opencode the model tier was simply dead and the
#: verifier silently degraded to deterministic-only. A harness-agnostic core with
#: a vendor-locked model call is not harness-agnostic.
#:
#: Each entry is (binary, argv-template, structured-json). ``{prompt}`` is
#: substituted; a backend needing stdin uses ``STDIN`` instead. Only ``claude``
#: returns structured usage, so it alone gets measured token accounting — the
#: rest are estimated.
#:
#: Invocations here are VERIFIED, not guessed (2026-08-25). Do not add an entry
#: without running it: the flags differ in ways that fail silently, e.g. some
#: CLIs consume the NEXT ARG as the prompt so flag order matters.
#: Deliberately absent: the standalone `gemini` CLI, which now returns
#: IneligibleTierError for individual accounts — Google migrated them to
#: Antigravity (`agy`), which is the entry below.
STDIN = "\x00stdin"
_MODEL_BACKENDS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("claude", ("-p", "--output-format", "json", "{prompt}"), True),
    ("agy", ("-p", "{prompt}"), False),
    ("codex", ("exec", "{prompt}"), False),
)
#: Pin one backend by name.
MODEL_CLI_ENV = "OMI_MODEL_CLI"
#: Full escape hatch for a CLI omind does not know: a command line containing
#: ``{prompt}``. Anything shell-quoted works, so a new harness needs no patch.
MODEL_CMD_ENV = "OMI_MODEL_CMD"


def resolve_model_backend() -> tuple[list[str], bool, str] | None:
    """(argv-template, structured-json, name) for the first usable backend.

    ``None`` when nothing is available — callers fail open.
    """
    custom = os.environ.get(MODEL_CMD_ENV)
    if custom:
        parts = shlex.split(custom)
        if parts and any("{prompt}" in p for p in parts):
            return parts, False, parts[0]
    pinned = os.environ.get(MODEL_CLI_ENV)
    for name, argv, as_json in _MODEL_BACKENDS:
        if pinned and name != pinned:
            continue
        found = _which(name)
        if found:
            return [found, *argv], as_json, name
    return None


#: Where user-level CLIs land when PATH has not been set up for a non-login
#: shell. Hooks run in exactly that context: a binary that is installed AND
#: authenticated is invisible to shutil.which, so omind reported "no backend"
#: on a host that had one. Observed on telesto 2026-08-25 -- claude was in
#: ~/.local/bin the whole time and doctor said none of the CLIs were present.
_EXTRA_BIN_DIRS = (
    "~/.local/bin",
    "~/.local/share/uv/tools",  # uv tool shims
    "~/bin",
    "/opt/homebrew/bin",
    "/usr/local/bin",
)


def _which(name: str) -> str | None:
    """``shutil.which`` plus the usual user-local bin dirs."""
    found = shutil.which(name)
    if found:
        return found
    for d in _EXTRA_BIN_DIRS:
        candidate = Path(d).expanduser() / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def run_model(
    omi_dir: Path | str,
    operation: str,
    prompt: str,
    *,
    timeout: int,
    allowed: bool = True,
) -> str | None:
    """Run a headless one-shot model call, account for it, return response text.

    Any failure preserves the historic fail-open contract by returning ``None``.
    """
    if not allowed:
        log_event(
            omi_dir,
            operation,
            status="skipped",
            measurement="estimated",
            characters=len(prompt),
            avoided_tokens=estimate_tokens(prompt),
            reason="disabled by expense profile",
        )
        return None
    resolved = resolve_model_backend()
    if resolved is None:
        return None
    template, as_json, _name = resolved
    argv = [prompt if part == "{prompt}" else part.replace("{prompt}", prompt) for part in template]
    stdin_text = prompt if STDIN in template else None
    if stdin_text is not None:
        argv = [p for p in argv if p != STDIN]
    try:
        result = subprocess.run(
            argv,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    stdout = (result.stdout or "").strip()
    if not stdout:
        return None
    if not as_json:
        # Backends without structured usage: estimate, so spend is still tracked.
        log_event(
            omi_dir,
            operation,
            measurement="estimated",
            characters=len(prompt) + len(stdout),
            input_tokens=estimate_tokens(prompt),
            output_tokens=estimate_tokens(stdout),
        )
        return stdout
    try:
        payload = json.loads(stdout)
    except ValueError:
        log_event(
            omi_dir,
            operation,
            measurement="estimated",
            characters=len(prompt) + len(stdout),
            input_tokens=estimate_tokens(prompt),
            output_tokens=estimate_tokens(stdout),
        )
        return stdout
    if not isinstance(payload, dict):
        return None
    text = payload.get("result")
    if not isinstance(text, str) or not text.strip():
        return None
    usage = payload.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    has_usage = any(isinstance(v, (int, float)) for v in usage.values())
    log_event(
        omi_dir,
        operation,
        measurement="exact" if has_usage else "estimated",
        model=str(payload.get("model") or ""),
        characters=len(prompt) + len(text),
        input_tokens=(_usage_int(usage, "input_tokens") if has_usage else estimate_tokens(prompt)),
        output_tokens=(_usage_int(usage, "output_tokens") if has_usage else estimate_tokens(text)),
        cache_read_tokens=_usage_int(usage, "cache_read_input_tokens", "cache_read_tokens"),
        cache_write_tokens=_usage_int(
            usage, "cache_creation_input_tokens", "cache_write_input_tokens"
        ),
    )
    return text.strip()


def profile_payload(omi_dir: Path | str) -> dict[str, Any]:
    info: dict[str, Any] = profile_info(omi_dir)
    info["policies"] = {name: asdict(value) for name, value in PROFILE_POLICIES.items()}
    info["aliases"] = dict(PROFILE_ALIASES)
    return info


#: Historic name. Kept so existing callers and tests keep working; the call is no
#: longer Claude-specific.
run_claude = run_model

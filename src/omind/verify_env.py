# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Harness-level VERIFY-FIRST enforcement for live environment facts (#520).

Large OMI vaults often carry stale hostnames, model names, ports, and paths
from past sessions. Prompting alone fails under context-anchoring; this module
enforces VERIFY-FIRST deterministically across the harness lifecycle:

1. **Injection guardrail** (:data:`GUARDRAIL_TEXT`, :func:`prompt_mentions_env_fact`):
   tags injected memory context and environment-fact prompts so historical notes
   are never treated as live environment truth.
2. **Turn verification tracking** (:func:`record_tool_outcome`,
   :func:`env_verified_this_turn`): PostToolUse marks the turn verified when a
   non-OMI live check (shell command or non-vault read) succeeds. OMI MCP reads
   and vault-file reads never count as live environment verification.
3. **Stop-hook enforcement** (:func:`check_stop`): if the assistant tries to end
   a turn while asserting a host, model, port, or path without a live tool check
   in the current turn, ``Stop`` blocks once (bounded by :data:`MAX_STOP_BLOCKS`
   so it never wedges) and requires a live tool check first.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path
from typing import Any

from omind import compliance, filelock, paths

ENABLE_ENV = "OMI_VERIFY_FIRST"
MAX_STOP_BLOCKS_ENV = "OMI_VERIFY_FIRST_MAX_BLOCKS"
DEFAULT_MAX_STOP_BLOCKS = 1
RULE_ID = "verify-first-env-fact"

GUARDRAIL_TEXT = (
    "VERIFY-FIRST: Any host, model, port, or path mentioned in OMI notes is "
    "historical. Run a live tool check (e.g. Bash: hostname/env/curl/ls or Read "
    "outside the vault) in this turn before stating any current environment fact."
)

_OFF = frozenset({"0", "off", "false", "no"})
_OMI_TOOL_PREFIXES = ("mcp__omi__", "mcp_omi_")
_OMIND_CMD_RE = re.compile(r"(?:^|[\s;&|(/])omind\s+[a-z]", re.IGNORECASE)
_SHELL_TOOLS = frozenset(
    {
        "Bash",
        "bash",
        "shell",
        "run_command",
        "run_terminal_command",
        "run_shell_command",
        "execute",
        "send_command_input",
    }
)
_FILE_INSPECT_TOOLS = frozenset(
    {
        "Read",
        "Grep",
        "Glob",
        "LS",
        "list_dir",
        "read_file",
        "grep",
        "grep_search",
        "find_by_name",
        "view_file",
        "NotebookRead",
    }
)
_ENV_QUERY_RE = re.compile(
    r"\b(?:host|hostname|machine|server|node|model|llm|quantization|port|"
    r"endpoint|localhost|path|directory|folder|mounted|mount|running on|"
    r"which box|what box)\b",
    re.IGNORECASE,
)

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_GENERIC_HOSTS = frozenset(
    {
        "a",
        "an",
        "the",
        "this",
        "that",
        "it",
        "my",
        "your",
        "our",
        "linux",
        "windows",
        "macos",
        "darwin",
        "ubuntu",
        "debian",
        "fedora",
        "python",
        "node",
        "docker",
        "podman",
        "cpu",
        "gpu",
        "ram",
        "disk",
        "port",
        "host",
        "local",
        "main",
        "remote",
    }
)
_GENERIC_MODELS = frozenset(
    {
        "a",
        "an",
        "the",
        "this",
        "that",
        "it",
        "unknown",
        "unset",
        "none",
        "available",
        "ready",
        "loaded",
    }
)

_HOST_ASSERT_PATTERNS = (
    re.compile(
        r"\b(?:I(?:'m| am)|we(?:'re| are)|currently|actually|now|still)\s+running\s+on\s+"
        r"(?:host\s+|machine\s+|server\s+|node\s+)?`?([A-Za-z0-9][A-Za-z0-9._-]{1,40})`?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:this|the|current|actual|active|local)\s+(?:host|hostname|machine|server|box|node)\s+"
        r"(?:is|name\s+is)\s+`?([A-Za-z0-9][A-Za-z0-9._-]{1,40})`?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:hostname|host)\s*[:=]\s*`?([A-Za-z0-9][A-Za-z0-9._-]{1,40})`?",
        re.IGNORECASE,
    ),
)
_MODEL_ASSERT_PATTERNS = (
    re.compile(
        r"\b(?:the\s+)?(?:active|current|loaded|served|serving|running|default)\s+model\s+"
        r"(?:is|:)\s*`?([A-Za-z0-9][A-Za-z0-9._:/-]{1,60})`?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:I(?:'m| am)|we(?:'re| are)|it(?:'s| is))\s+(?:running|using|serving)\s+"
        r"(?:the\s+)?model\s+`?([A-Za-z0-9][A-Za-z0-9._:/-]{1,60})`?",
        re.IGNORECASE,
    ),
)
_PORT_ASSERT_PATTERNS = (
    re.compile(
        r"\b(?:listening|running|serving|bound|available|exposed)\s+(?:on|at)\s+"
        r"(?:port\s+)?(\d{2,5})\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bport\s+(?:is\s+)?(\d{2,5})\b", re.IGNORECASE),
    re.compile(r"\bhttps?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0):(\d{2,5})\b", re.IGNORECASE),
)
_PATH_LITERAL = (
    r"(?:/(?:Users|home|srv|opt|var|etc|Volumes|mnt|tmp|root|usr)/[^\s`'\"),;]+"
    r"|[A-Za-z]:\\[^\s`'\"),;]+"
    r"|~/[^\s`'\"),;]+)"
)
_PATH_ASSERT_PATTERNS = (
    re.compile(
        r"\b(?:located|stored|installed|mounted|lives|found)\s+(?:at|in|on)\s+`?("
        + _PATH_LITERAL
        + r")`?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:the\s+)?(?:vault|repo|config|model|binary|file|directory)\s+path\s+is\s+`?("
        + _PATH_LITERAL
        + r")`?",
        re.IGNORECASE,
    ),
)

_TRANSCRIPT_TAIL_BYTES = 512 * 1024


def enabled() -> bool:
    """Whether harness-level VERIFY-FIRST enforcement is enabled (default on)."""
    return os.environ.get(ENABLE_ENV, "").strip().lower() not in _OFF


def _max_stop_blocks() -> int:
    raw = os.environ.get(MAX_STOP_BLOCKS_ENV, "").strip()
    if raw:
        try:
            return max(0, int(raw))
        except ValueError:
            pass
    return DEFAULT_MAX_STOP_BLOCKS


def prompt_mentions_env_fact(text: str) -> bool:
    """True when ``text`` references environment-state concepts (host/model/port/path)."""
    return bool(text and _ENV_QUERY_RE.search(text))


def _safe_sid(session: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "", session) or "nosid"


def _verified_path(session: str) -> Path:
    return paths.state_dir() / f"env-verified-{_safe_sid(session)}"


def _blocks_path(session: str) -> Path:
    return paths.state_dir() / f"env-blocks-{_safe_sid(session)}"


def _lock_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".lock")


def clear_turn_state(session: str) -> None:
    """Reset per-turn environment-verification state at turn start."""
    if not session:
        return
    for path in (_verified_path(session), _blocks_path(session)):
        with contextlib.suppress(OSError):
            path.unlink()


def env_verified_this_turn(session: str) -> bool:
    """Whether a live environment-check tool call succeeded in this turn."""
    if not session:
        return False
    return _verified_path(session).is_file()


def mark_env_verified(session: str) -> None:
    """Record that a live environment-check tool succeeded in this turn."""
    if not session:
        return
    with contextlib.suppress(OSError):
        path = _verified_path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write_text(path, "1\n", mode=0o600)


def _block_count(session: str) -> int:
    try:
        return max(0, int(_blocks_path(session).read_text(encoding="utf-8").strip() or "0"))
    except (OSError, ValueError):
        return 0


def _bump_block_count(session: str) -> int:
    path = _blocks_path(session)
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(_lock_path(path)):
            count = _block_count(session) + 1
            paths.atomic_write_text(path, f"{count}\n", mode=0o600)
            return count
    return 1


def _path_inside_vault(target: object, omi_dir: Path | str | None) -> bool:
    if not isinstance(target, str) or not target.strip() or omi_dir is None:
        return False
    with contextlib.suppress(OSError, ValueError, RuntimeError):
        vault = Path(omi_dir).expanduser().resolve()
        candidate = Path(target).expanduser().resolve()
        return candidate == vault or vault in candidate.parents
    return False


def _tool_failed(response: object) -> bool:
    if not isinstance(response, dict):
        return False
    if response.get("is_error") or response.get("success") is False or response.get("error"):
        return True
    for key in ("exit_code", "returncode"):
        code = response.get(key)
        if isinstance(code, int) and code != 0:
            return True
    return False


def is_env_check_tool(event: dict[str, Any], omi_dir: Path | str | None = None) -> bool:
    """True when ``event`` is a non-OMI live tool inspection that did not fail."""
    tool = str(event.get("tool_name") or event.get("tool") or "").strip()
    if not tool or tool.startswith(_OMI_TOOL_PREFIXES):
        return False
    if _tool_failed(event.get("tool_response")):
        return False
    tool_input = event.get("tool_input")
    if tool in _SHELL_TOOLS:
        if isinstance(tool_input, dict):
            cmd = str(tool_input.get("command") or tool_input.get("cmd") or "")
            if cmd and _OMIND_CMD_RE.search(cmd):
                return False
        return True
    if tool in _FILE_INSPECT_TOOLS:
        if isinstance(tool_input, dict):
            for key in ("file_path", "path", "notebook_path", "directory"):
                if _path_inside_vault(tool_input.get(key), omi_dir):
                    return False
        return True
    return False


def record_tool_outcome(event: dict[str, Any], omi_dir: Path | str | None = None) -> None:
    """Mark this turn's environment verified when a live check tool succeeds."""
    session = str(event.get("session_id") or event.get("session") or "")
    if session and is_env_check_tool(event, omi_dir):
        mark_env_verified(session)


def claims_environment_fact(text: str) -> list[str]:
    """Return environment-fact categories (``host``, ``model``, ``port``, ``path``)
    asserted as current fact in ``text``. Questions and fenced code blocks are ignored.
    """
    if not text or not text.strip():
        return []
    scrubbed = _FENCED_CODE_RE.sub("", text)
    found: list[str] = []

    def add(label: str) -> None:
        if label not in found:
            found.append(label)

    for line in scrubbed.splitlines():
        stripped = line.strip()
        if not stripped or stripped.endswith("?"):
            continue
        for pat in _HOST_ASSERT_PATTERNS:
            for m in pat.finditer(stripped):
                raw = m.group(1).strip("`'\" ").rstrip(".,:;!?")
                token = raw.lower()
                if token and token not in _GENERIC_HOSTS:
                    add(f"host:{raw}")
                    break
        for pat in _MODEL_ASSERT_PATTERNS:
            for m in pat.finditer(stripped):
                raw = m.group(1).strip("`'\" ").rstrip(".,:;!?")
                token = raw.lower()
                if token and token not in _GENERIC_MODELS:
                    add(f"model:{raw}")
                    break
        for pat in _PORT_ASSERT_PATTERNS:
            for m in pat.finditer(stripped):
                add(f"port:{m.group(1)}")
                break
        for pat in _PATH_ASSERT_PATTERNS:
            for m in pat.finditer(stripped):
                raw = m.group(1).strip("`'\" ").rstrip(".,:;!?")
                if raw:
                    add(f"path:{raw}")
                break
    return found


def _extract_turn_from_transcript(
    transcript_path: object, omi_dir: Path | str | None = None
) -> tuple[str, bool]:
    """Return ``(last_assistant_text, saw_live_env_tool_this_turn)`` from a transcript.

    Supports Claude Code JSONL transcripts (``type`` in ``user``/``assistant``)
    and best-effort generic JSONL records. Fails open to ``("", False)``.
    """
    if not isinstance(transcript_path, str) or not transcript_path.strip():
        return "", False
    try:
        path = Path(transcript_path).expanduser()
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TRANSCRIPT_TAIL_BYTES:
                fh.seek(size - _TRANSCRIPT_TAIL_BYTES)
            tail = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return "", False

    records: list[dict[str, Any]] = []
    for line in tail.splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            records.append(obj)

    last_user_idx = -1
    for idx, rec in enumerate(records):
        rec_type = str(rec.get("type") or "").lower()
        msg = rec.get("message")
        role = str(msg.get("role") or "").lower() if isinstance(msg, dict) else ""
        if rec_type in ("user", "user_input") or (role == "user" and not _is_tool_result_msg(msg)):
            last_user_idx = idx

    turn_records = records[last_user_idx + 1 :] if last_user_idx >= 0 else records
    last_text = ""
    saw_env_tool = False
    for rec in turn_records:
        msg = rec.get("message")
        if isinstance(msg, dict) and str(msg.get("role") or "").lower() == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                last_text = content.strip()
            elif isinstance(content, list):
                text_parts: list[str] = []
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = str(block.get("type") or "")
                    if btype == "text" and isinstance(block.get("text"), str):
                        text_parts.append(block["text"])
                    elif btype == "tool_use":
                        tool_event = {
                            "tool_name": block.get("name") or "",
                            "tool_input": block.get("input") or {},
                        }
                        if is_env_check_tool(tool_event, omi_dir):
                            saw_env_tool = True
                if text_parts:
                    last_text = "\n".join(text_parts).strip()
        elif (
            isinstance(rec.get("content"), str)
            and str(rec.get("role") or "").lower() == "assistant"
        ):
            last_text = rec["content"].strip()
    return last_text, saw_env_tool


def _is_tool_result_msg(msg: object) -> bool:
    if not isinstance(msg, dict):
        return False
    content = msg.get("content")
    if not isinstance(content, list):
        return False
    return any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def check_stop(
    event: dict[str, Any], omi_dir: Path | str | None = None
) -> tuple[bool, str]:
    """Check whether a ``Stop`` hook should block for an unverified environment fact.

    Returns ``(should_block, reason)``. Fails open on missing transcript/session.
    """
    if not enabled():
        return False, ""
    session = str(event.get("session_id") or event.get("session") or "")
    if not session or env_verified_this_turn(session):
        return False, ""

    direct_text = str(
        event.get("last_assistant_message") or event.get("assistant_message") or ""
    ).strip()
    transcript_text, saw_env_tool = _extract_turn_from_transcript(
        event.get("transcript_path"), omi_dir
    )
    if saw_env_tool:
        return False, ""
    assistant_text = direct_text or transcript_text
    claims = claims_environment_fact(assistant_text)
    if not claims:
        return False, ""
    if _block_count(session) >= _max_stop_blocks():
        return False, ""

    _bump_block_count(session)
    with contextlib.suppress(Exception):
        compliance.log_event(
            compliance.KIND_DECISION,
            session=session,
            tool="Stop",
            command="",
            rule_id=RULE_ID,
            severity="soft",
            outcome="deny",
            detail=f"claims={claims[:4]!r}",
        )
    shown = ", ".join(claims[:3])
    reason = (
        f"VERIFY-FIRST ({RULE_ID}): your response asserts environment fact(s) "
        f"({shown}) without a live tool check this turn. Do not rely on OMI "
        "memory for live host, model, port, or path state — run a live tool "
        "check (e.g. Bash: hostname/env/curl/ls or Read outside the vault) "
        "to verify before answering."
    )
    return True, reason

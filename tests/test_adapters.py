# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Tests for the harness-agnostic guard adapter (Phase 4)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from omind import adapters, guard


def test_normalize_claude_shape() -> None:
    action = adapters.normalize_action(
        {"tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "s"}
    )
    assert action == {
        "tool": "Bash",
        "command": "ls",
        "session": "s",
        "is_omi_consult": False,
        "file_path": "",
        "prompt": "",
        "transcript_path": "",
        "consult_target": "",
        "consult_kind": "search",
        "cwd": "",
        "stdin_write": False,
    }


def test_normalize_other_harness_shapes() -> None:
    # Hermes/OpenCode-ish: top-level tool/command/session.
    action = adapters.normalize_action({"tool": "shell", "command": "gh pr create", "session": "h"})
    assert action["command"] == "gh pr create" and action["session"] == "h"
    # An mcp__omi__ tool is recognized as a consult regardless of harness.
    consult = adapters.normalize_action(
        {"name": "mcp__omi__read-note", "tool_input": {"name": "Operational Rules"}, "session": "h"}
    )
    assert consult["is_omi_consult"] is True
    assert consult["consult_target"] == "Operational Rules"
    # `args` is accepted as the command when no command/tool_input is present.
    assert adapters.normalize_action({"args": "rm -rf /"})["command"] == "rm -rf /"


def test_normalize_accepts_array_shaped_args() -> None:
    """A list argv must reach the guard as a command, not be dropped to ''."""
    action = adapters.normalize_action(
        {"tool": "shell", "args": ["gh", "repo", "delete", "a/b"], "session": "z"}
    )
    assert action["command"] == "gh repo delete a/b"
    inner = adapters.normalize_action({"tool": "shell", "input": {"command": "rm -rf /"}})
    assert inner["command"] == "rm -rf /"


def test_run_adapter_hard_block_denies_any_harness() -> None:
    event = io.StringIO(json.dumps({"tool": "shell", "command": "gh pr create", "session": "a1"}))
    assert adapters.run_adapter(event) == 2  # hard rule fires without a consult too


def test_run_adapter_fails_closed_on_unparseable_event() -> None:
    """A mangled event in an enforcement component must block, not wave through."""
    assert adapters.run_adapter(io.StringIO("{not valid json")) == 2
    assert adapters.run_adapter(io.StringIO("[1, 2, 3]")) == 2  # not an object
    # A genuinely empty stream is not an error — nothing to guard.
    assert adapters.run_adapter(io.StringIO("   ")) == 0


def test_run_adapter_consult_clears_then_gate_allows() -> None:
    guard.clear_gate("a2")
    blocked = io.StringIO(json.dumps({"tool": "shell", "command": "ls", "session": "a2"}))
    assert adapters.run_adapter(blocked) == 2  # gate closed
    consult = io.StringIO(json.dumps({"name": "mcp__omi__read-note", "session": "a2"}))
    assert adapters.run_adapter(consult) == 0  # consult clears the gate
    assert guard.consulted_this_turn("a2")
    allowed = io.StringIO(json.dumps({"tool": "shell", "command": "ls", "session": "a2"}))
    assert adapters.run_adapter(allowed) == 0  # now allowed for the turn
    guard.clear_gate("a2")


def test_run_guard_adapter_action_dispatches() -> None:
    guard.clear_gate("a3")
    event = io.StringIO(json.dumps({"tool": "shell", "command": "ls", "session": "a3"}))
    assert guard.run_guard("adapter", event) == 2
    guard.clear_gate("a3")


# -- 2.41.0: per-harness rendering ------------------------------------------


def test_run_adapter_hermes_renders_claude_json(capsys: pytest.CaptureFixture[str]) -> None:
    event = io.StringIO(json.dumps({"tool": "shell", "command": "gh pr create", "session": "h1"}))
    code = adapters.run_adapter(event, harness="hermes")
    out = capsys.readouterr().out
    assert code == 0  # block is in the JSON, not the exit code
    assert json.loads(out)["decision"] == "block"


def test_run_adapter_opencode_renders_json_signal(capsys: pytest.CaptureFixture[str]) -> None:
    payload = {"tool": "bash", "command": "gh repo delete a/b", "session": "o1"}
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="opencode")
    out = capsys.readouterr().out
    assert code == 2
    assert json.loads(out)["allow"] is False


# -- 2.41.3: Codex (snake_case stdin, per-event deny shape) ------------------


def test_normalize_codex_shape() -> None:
    # Codex sends Claude-shaped snake_case fields; normalize handles them as-is.
    action = adapters.normalize_action(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "gh repo delete a/b"},
            "session_id": "cx",
            "tool_use_id": "t1",
        }
    )
    assert action["command"] == "gh repo delete a/b" and action["session"] == "cx"


def test_run_adapter_codex_pretooluse_deny(capsys: pytest.CaptureFixture[str]) -> None:
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "gh repo delete a/b"},
        "session_id": "cx1",
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="codex")
    out = capsys.readouterr().out
    assert code == 0  # the deny rides in the JSON, not the exit code
    hso = json.loads(out)["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse" and hso["permissionDecision"] == "deny"


def test_run_adapter_codex_permissionrequest_deny(capsys: pytest.CaptureFixture[str]) -> None:
    payload = {
        "hook_event_name": "PermissionRequest",
        "tool_name": "Bash",
        "tool_input": {"command": "gh repo delete a/b"},
        "session_id": "cx2",
    }
    adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="codex")
    hso = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert hso["hookEventName"] == "PermissionRequest"
    assert hso["decision"] == {"behavior": "deny", "message": hso["decision"]["message"]}


def test_run_adapter_codex_allow_emits_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    guard.clear_gate("cx3")
    consult = io.StringIO(json.dumps({"tool_name": "mcp__omi__read-note", "session_id": "cx3"}))
    assert adapters.run_adapter(consult, harness="codex") == 0  # consult clears the gate
    capsys.readouterr()
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
               "tool_input": {"command": "ls"}, "session_id": "cx3"}
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="codex")
    assert code == 0 and capsys.readouterr().out == ""  # allow -> empty stdout
    guard.clear_gate("cx3")


# -- 2.44.0: Gemini CLI (BeforeTool, single-underscore MCP names) ------------


def test_normalize_gemini_shape() -> None:
    # Gemini's run_shell_command carries the command in tool_input.
    action = adapters.normalize_action(
        {
            "hook_event_name": "BeforeTool",
            "tool_name": "run_shell_command",
            "tool_input": {"command": "gh pr merge 5"},
            "session_id": "gm",
        }
    )
    assert action["command"] == "gh pr merge 5" and action["session"] == "gm"
    # Gemini namespaces MCP tools with single underscores (mcp_<server>_<tool>);
    # the consult must still be recognized so it can clear the gate.
    consult = adapters.normalize_action(
        {"tool_name": "mcp_omi_search-vault", "session_id": "gm"}
    )
    assert consult["is_omi_consult"] is True


def test_run_adapter_gemini_deny_emits_decision_json(capsys: pytest.CaptureFixture[str]) -> None:
    payload = {
        "hook_event_name": "BeforeTool",
        "tool_name": "run_shell_command",
        "tool_input": {"command": "gh repo delete a/b"},
        "session_id": "gm1",
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="gemini")
    out = capsys.readouterr().out
    assert code == 0  # deny rides in the JSON, not the exit code
    assert json.loads(out)["decision"] == "deny"


def test_run_adapter_gemini_consult_clears_gate(capsys: pytest.CaptureFixture[str]) -> None:
    guard.clear_gate("gm2")
    consult = io.StringIO(json.dumps({"tool_name": "mcp_omi_read-note", "session_id": "gm2"}))
    assert adapters.run_adapter(consult, harness="gemini") == 0  # Gemini consult clears it
    assert guard.consulted_this_turn("gm2")
    guard.clear_gate("gm2")


# -- 2.44.0: OpenClaw gateway (detect-only) ---------------------------------


def test_run_adapter_openclaw_detect_only(capsys: pytest.CaptureFixture[str]) -> None:
    payload = {"tool": "shell", "command": "gh repo delete a/b", "session": "oc1"}
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="openclaw")
    out = capsys.readouterr().out
    assert code == 0  # detect-only: the verdict is advisory, never aborts
    body = json.loads(out)
    assert body["allow"] is False and body["rule_id"]  # the deny is still reported


def test_normalize_preserves_prompt_context() -> None:
    action = adapters.normalize_action(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "echo hi"},
            "session_id": "cxp",
            "prompt": "I give you explicit permission to make the change.",
        }
    )
    assert action["prompt"] == "I give you explicit permission to make the change."


# -- #311: Poolside pool CLI (PreToolUse hook, snake_case decision JSON) ------


def test_run_adapter_poolside_deny_emits_snake_case_decision(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # pool's shell tool carries the command line as `cmd`, not `command`.
    payload = {
        "hook_api_version": "1.0",
        "hook_event_name": "PreToolUse",
        "tool_name": "shell",
        "tool_input": {"cmd": "gh repo delete a/b", "description": "nuke it"},
        "session_id": "ps1",
        "tool_call_id": "chatcmpl-tool-1",
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="poolside")
    out = capsys.readouterr().out
    assert code == 0  # the deny rides in the JSON, not the exit code
    decision = json.loads(out)["hook_specific_output"]
    assert decision["permission_decision"] == "deny"
    assert decision["hook_event_name"] == "PreToolUse"
    assert "BLOCKED by" in decision["permission_decision_reason"]


def test_run_adapter_poolside_consult_clears_gate(capsys: pytest.CaptureFixture[str]) -> None:
    # pool names MCP tools `<server>__<tool>` with no `mcp__` prefix; the consult
    # must still be recognized or the gate could never clear under pool.
    guard.clear_gate("ps2")
    consult = io.StringIO(
        json.dumps(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "omi__search-vault",
                "tool_input": {"query": "poolside hooks", "limit": 1},
                "session_id": "ps2",
            }
        )
    )
    assert adapters.run_adapter(consult, harness="poolside") == 0
    assert capsys.readouterr().out == ""  # allow -> empty stdout
    assert guard.consulted_this_turn("ps2")
    guard.clear_gate("ps2")


def test_normalize_action_reads_poolside_cmd_key() -> None:
    action = adapters.normalize_action(
        {"tool_name": "shell", "tool_input": {"cmd": "gh pr merge 5"}, "session_id": "ps3"}
    )
    assert action["command"] == "gh pr merge 5"


# -- Antigravity (agy) --------------------------------------------------------


def test_normalize_agy_shape() -> None:
    action = adapters.normalize_action(
        {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git push origin main --force"},
            },
            "conversationId": "agy-sess-1",
        }
    )
    assert action["command"] == "git push origin main --force"
    assert action["session"] == "agy-sess-1"

    consult = adapters.normalize_action(
        {
            "toolCall": {
                "name": "omi_read-note",
                "args": {"name": "Instructions"},
            },
            "conversationId": "agy-sess-2",
        }
    )
    assert consult["is_omi_consult"] is True
    assert consult["consult_target"] == "Instructions"


def test_run_adapter_agy_deny_emits_json_decision(
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = {
        "toolCall": {
            "name": "run_command",
            "args": {"CommandLine": "gh repo delete a/b"},
        },
        "conversationId": "agy-deny-1",
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="agy")
    out = capsys.readouterr().out
    assert code == 0  # Antigravity expects exit code 0
    decision = json.loads(out)
    assert decision["decision"] == "deny"
    assert "omi-guard" in decision["reason"]


def test_run_adapter_agy_consult_clears_gate(
    capsys: pytest.CaptureFixture[str],
) -> None:
    guard.clear_gate("agy-gate-1")
    consult = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "name": "omi_search-vault",
                    "args": {"query": "auth"},
                },
                "conversationId": "agy-gate-1",
            }
        )
    )
    assert adapters.run_adapter(consult, harness="agy") == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"decision": "allow"}
    assert guard.consulted_this_turn("agy-gate-1")

    # Following action in same turn is allowed and renders {"decision": "allow"}
    allowed = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "ls -la"},
                },
                "conversationId": "agy-gate-1",
            }
        )
    )
    assert adapters.run_adapter(allowed, harness="agy") == 0
    out2 = capsys.readouterr().out
    assert json.loads(out2) == {"decision": "allow"}
    guard.clear_gate("agy-gate-1")


def test_run_adapter_agy_call_mcp_tool_consult_clears_gate(
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = "agy-call-mcp-1"
    guard.clear_gate(session)
    # Non-OMI MCP calls stay gated before consult
    other_mcp = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "name": "call_mcp_tool",
                    "args": {"ServerName": "github", "ToolName": "list_issues"},
                },
                "conversationId": session,
            }
        )
    )
    assert adapters.run_adapter(other_mcp, harness="agy") == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"

    # Lazy-loaded OMI consult via call_mcp_tool is allowed and clears the gate
    consult = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "name": "call_mcp_tool",
                    "args": {
                        "ServerName": "omi",
                        "ToolName": "search-vault",
                        "Arguments": {"query": "auth"},
                    },
                },
                "conversationId": session,
            }
        )
    )
    assert adapters.run_adapter(consult, harness="agy") == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"}
    assert guard.consulted_this_turn(session)

    # Subsequent non-OMI tool call is now allowed
    followup = io.StringIO(
        json.dumps(
            {
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "ls -la"},
                },
                "conversationId": session,
            }
        )
    )
    assert adapters.run_adapter(followup, harness="agy") == 0
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"}
    guard.clear_gate(session)



def test_normalize_carries_the_transcript_path_for_midturn_authorization() -> None:
    """#290: without it the guard cannot see a message the human sent mid-turn."""
    from omind import adapters

    event = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "transcript_path": "/t.jsonl"}
    assert adapters.normalize_action(event)["transcript_path"] == "/t.jsonl"
    assert adapters.normalize_action({"tool_name": "Bash"})["transcript_path"] == ""


def test_run_adapter_fails_open_when_a_classifier_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#420: every harness reaches the core through check_action, so a crashing
    classifier must render an ALLOW, not escape as a traceback."""

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("classifier exploded")

    monkeypatch.setattr(guard, "_repo_root_for_action", boom)
    guard.clear_gate("a420")
    event = io.StringIO(json.dumps({"tool": "shell", "command": "ls", "session": "a420"}))
    assert adapters.run_adapter(event) == 0


def _adapter_error_events(session: str) -> list[dict[str, object]]:
    from omind import compliance

    return [
        e
        for e in compliance.read_events()
        if e.get("rule_id") == guard.GUARD_ERROR_RULE and e.get("session") == session
    ]


def test_run_adapter_agy_fails_open_when_translation_raises(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#420 review: translate_event runs before check_action. A transcript line
    that is valid JSON but not an object made agy_last_prompt raise
    AttributeError; the agy adapter must render ALLOW in its own format and log."""
    transcript = tmp_path / "agy.jsonl"
    transcript.write_text('["USER_INPUT"]\n', encoding="utf-8")
    payload = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}},
        "conversationId": "agy-420",
        "transcriptPath": str(transcript),
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="agy")
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out) == {"decision": "allow"}
    assert "internal error in guard adapter translate" in captured.err
    events = _adapter_error_events("agy-420")
    assert len(events) == 1
    assert events[0]["outcome"] == "fail-open"
    assert "AttributeError" in str(events[0]["detail"])


def test_run_adapter_agy_fail_open_still_honours_hard_rules(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    transcript = tmp_path / "agy.jsonl"
    transcript.write_text('["USER_INPUT"]\n', encoding="utf-8")
    payload = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "gh repo delete a/b"}},
        "conversationId": "agy-420h",
        "transcriptPath": str(transcript),
    }
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="agy")
    assert code == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "deny"


def _agy_broken_transcript_event(
    tmp_path: Path, args: dict[str, str], session: str, tool: str
) -> dict[str, Any]:
    """An agy event whose transcript makes ``translate_event`` raise (#420)."""
    transcript = tmp_path / "agy.jsonl"
    transcript.write_text('["USER_INPUT"]\n', encoding="utf-8")
    return {
        "toolCall": {"name": tool, "args": args},
        "conversationId": session,
        "transcriptPath": transcript.as_posix(),
    }


@pytest.mark.parametrize(
    ("tool", "args", "decision"),
    [
        ("send_command_input", {"CommandId": "abc", "Input": "gh repo delete a/b\n"}, "deny"),
        ("send_command_input", {"CommandId": "abc", "Input": "gh repo delete a/b\r\n"}, "deny"),
        ("send_command_input", {"CommandId": "abc", "Input": "y\n"}, "allow"),
        ("run_command", {"CommandLine": "gh repo delete a/b"}, "deny"),
    ],
)
def test_run_adapter_agy_fail_open_fallback_reads_stdin_input(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    tool: str,
    args: dict[str, str],
    decision: str,
) -> None:
    """#496: the fail-open fallback derives the command through
    guard.shell_command_text, so a send_command_input ``Input`` that hits the
    translation error path still meets the hard rules, like ``CommandLine``."""
    session = f"agy-496-{tool}-{decision}-{len(args)}"
    payload = _agy_broken_transcript_event(tmp_path, args, session, tool)
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="agy")
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["decision"] == decision
    assert "internal error in guard adapter translate" in captured.err
    events = _adapter_error_events(session)
    assert len(events) == 1
    assert events[0]["outcome"] == ("fail-open" if decision == "allow" else "error")


@pytest.mark.parametrize(
    "event",
    [
        {"command": "gh repo delete a/b", "tool_input": {"Input": "y\n"}},
        {
            "tool_input": {"Input": "y\n"},
            "toolCall": {"args": {"CommandLine": "gh repo delete a/b"}},
        },
        {"tool_input": {"command": "gh repo delete a/b", "Input": "y\n"}},
    ],
)
def test_adapter_fail_open_verdict_command_beats_typed_input(event: dict[str, Any]) -> None:
    """#496 review: a real command key in any source outranks typed ``Input``,
    as in ``_derive_command``, so a harmless keystroke cannot mask a hard rule."""
    verdict = adapters._fail_open_verdict(
        event, None, RuntimeError("boom"), None, stage="adapter translate"
    )
    assert not verdict.allow


def test_adapter_fail_open_verdict_never_raises_on_odd_shapes() -> None:
    """The fallback's best-effort read tolerates any raw event shape (#496)."""
    exc = RuntimeError("boom")
    events: list[Any] = [
        {},
        {"toolCall": "nope"},
        {"toolCall": {"args": ["x"]}},
        {"tool_input": {"command": 7}},
        {"toolCall": {"args": {"Input": 5}}},
        None,
    ]
    for event in events:
        verdict = adapters._fail_open_verdict(event, None, exc, None, stage="adapter translate")
        assert verdict.allow


def test_run_adapter_opencode_fails_open_when_normalize_raises(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A non-exit-code harness (OpenCode's JSON signal) gets an allow signal."""

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("normalize exploded")

    monkeypatch.setattr(adapters, "normalize_action", boom)
    payload = {"tool": "bash", "command": "ls", "session": "oc-420"}
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness="opencode")
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out)["allow"] is True
    events = _adapter_error_events("oc-420")
    assert len(events) == 1
    assert "RuntimeError: normalize exploded" in str(events[0]["detail"])


def test_run_adapter_fails_open_when_render_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from omind import harness as harness_mod

    real = harness_mod.render_decision
    calls: list[bool] = []

    def flaky(*args: Any, **kwargs: Any) -> int:
        if not calls:
            calls.append(True)
            raise RuntimeError("render exploded")
        return real(*args, **kwargs)

    monkeypatch.setattr(harness_mod, "render_decision", flaky)
    monkeypatch.setattr(guard, "check_action", lambda *_a, **_k: guard.Verdict(allow=True))
    payload = {"tool": "shell", "command": "ls", "session": "r420"}
    assert adapters.run_adapter(io.StringIO(json.dumps(payload))) == 0
    assert len(_adapter_error_events("r420")) == 1


# --- #420 round 3: hard rules hold in every adapter format ---


def _harness_payload(harness: str, command: str, session: str) -> dict[str, object]:
    from omind import harness as harness_mod

    if harness_mod.spec_for(harness).block_format == harness_mod.FMT_AGY:
        return {
            "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
            "conversationId": session,
        }
    return {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": session}


def _rendered_deny(harness: str, code: int, out: str) -> bool:
    """Whether the harness reads this adapter output as a hard (non-gate) deny."""
    from omind import harness as harness_mod

    fmt = harness_mod.spec_for(harness).block_format
    if fmt == harness_mod.FMT_EXIT2:
        return code == 2
    if not out.strip():
        return False
    data = json.loads(out)
    if fmt == harness_mod.FMT_CLAUDE_JSON:
        return bool(data.get("decision") == "block")
    if fmt in (harness_mod.FMT_JSON_SIGNAL, harness_mod.FMT_OPENCLAW):
        # The OpenCode plugin enforces only a rule_id outside the consult gate.
        rule_id = str(data.get("rule_id") or "")
        return data.get("allow") is False and bool(rule_id) and not rule_id.startswith("omi-gate")
    if fmt == harness_mod.FMT_CODEX_HOOK:
        hook = data["hookSpecificOutput"]
        decision = hook.get("permissionDecision") or hook.get("decision", {}).get("behavior")
        return bool(decision == "deny")
    if fmt in (harness_mod.FMT_GEMINI, harness_mod.FMT_AGY, harness_mod.FMT_GROK):
        return bool(data.get("decision") == "deny")
    if fmt == harness_mod.FMT_POOLSIDE:
        return bool(data["hook_specific_output"]["permission_decision"] == "deny")
    raise AssertionError(f"unhandled format {fmt}")


def _no_home(*_args: object, **_kwargs: object) -> Path:
    raise RuntimeError("Could not determine home directory.")


_ALL_HARNESSES = sorted(__import__("omind.harness", fromlist=["HARNESSES"]).HARNESSES)


@pytest.mark.parametrize("harness", _ALL_HARNESSES)
@pytest.mark.parametrize("command", ["sudo rm -rf /x", "sudo ls", "gh repo delete foo/bar --yes"])
def test_run_adapter_hard_rules_hold_with_no_state_dir(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    harness: str,
    command: str,
) -> None:
    """#420 round 3: with no resolvable state dir, load_learned() raised out of
    load_policy() and the seed hard rules were lost — every format rendered allow."""
    from omind import paths

    monkeypatch.setattr(paths, "state_dir", _no_home)
    payload = _harness_payload(harness, command, f"nh-{harness}")
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness=harness)
    assert _rendered_deny(harness, code, capsys.readouterr().out)


#: #430: hard rules missed code run inside a local shell wrapper or behind a
#: command-position wrapper the anchor did not know.
WRAPPED_HARD_COMMANDS = (
    "bash -c 'sudo rm -rf /x'",
    'sh -c "sudo rm -rf /x"',
    "eval 'sudo rm -rf /x'",
    "echo 'sudo rm -rf /x' | bash",
    "bash -c 'gh repo delete o/r --yes'",
    "env sudo rm -rf /x",
    "nice sudo rm -rf /x",
    "timeout 5 sudo rm -rf /x",
    "/usr/bin/env sudo rm -rf /x",
    # #430 review: every bypass the roundtable found, in every adapter.
    "echo sudo rm -rf /x | bash",
    "printf '%s %s' sudo id | sh",
    "echo 'sudo rm -rf /x' | bash > log",
    "echo 'sudo rm -rf /x' | bash 2> err",
    "echo 'sudo id' | bash -o pipefail",
    "bash <<< 'sudo id'",
    "bash -c '\"$@\"' _ sudo rm -rf /x",
    'sh -c \'"$0" "$@"\' sudo id',
    "timeout 5 -- sudo id",
    "timeout 5s -k 2s sudo id",
    "nice -n -5 sudo id",
    'env -S "sudo rm -rf /x"',
    "env -S sudo id",
)


@pytest.mark.parametrize("no_state_dir", [False, True])
@pytest.mark.parametrize("harness", _ALL_HARNESSES)
@pytest.mark.parametrize("command", WRAPPED_HARD_COMMANDS)
def test_run_adapter_denies_wrapped_hard_rule_commands(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    harness: str,
    command: str,
    no_state_dir: bool,
) -> None:
    if no_state_dir:  # #421: the seed rules must hold with no state dir too
        from omind import paths

        monkeypatch.setattr(paths, "state_dir", _no_home)
    payload = _harness_payload(harness, command, f"w430-{harness}")
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness=harness)
    assert _rendered_deny(harness, code, capsys.readouterr().out)


def _rule_events(rule_id: str, session: str) -> list[dict[str, object]]:
    from omind import compliance

    return [
        e
        for e in compliance.read_events()
        if e.get("rule_id") == rule_id and e.get("session") == session
    ]


def test_run_adapter_render_failure_does_not_double_log_a_decided_deny(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """check_action already logged the deny; a render failure after it must log
    only the internal error, or one attempt counts twice toward escalation."""
    from omind import harness as harness_mod

    real = harness_mod.render_decision
    calls: list[bool] = []

    def flaky(*args: Any, **kwargs: Any) -> int:
        if not calls:
            calls.append(True)
            raise RuntimeError("render exploded")
        return real(*args, **kwargs)

    monkeypatch.setattr(harness_mod, "render_decision", flaky)
    payload = {"tool": "shell", "command": "sudo rm -rf /x", "session": "dl420"}
    assert adapters.run_adapter(io.StringIO(json.dumps(payload))) == 2
    err = capsys.readouterr().err
    assert "internal error in guard adapter render" in err
    assert len(_rule_events("sudo-use-fleet-sudo", "dl420")) == 1
    errors = _rule_events(guard.GUARD_ERROR_RULE, "dl420")
    assert len(errors) == 1
    assert errors[0]["outcome"] == "error"


def test_run_adapter_names_the_failing_stage(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("normalize exploded")

    monkeypatch.setattr(adapters, "normalize_action", boom)
    payload = {"tool": "bash", "command": "ls", "session": "st420"}
    assert adapters.run_adapter(io.StringIO(json.dumps(payload))) == 0
    assert "internal error in guard adapter normalize" in capsys.readouterr().err


def _render_always_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    from omind import harness as harness_mod

    def boom(*_args: object, **_kwargs: object) -> int:
        raise RuntimeError("render exploded")

    monkeypatch.setattr(harness_mod, "render_decision", boom)


@pytest.mark.parametrize("harness", _ALL_HARNESSES)
def test_run_adapter_last_resort_renders_a_literal_deny(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], harness: str
) -> None:
    """Both renders fail: a standing deny must still read as a deny in the
    harness's own format — empty stdout is ``{}`` (= allow) for OpenCode."""
    _render_always_raises(monkeypatch)
    payload = _harness_payload(harness, "sudo rm -rf /x", f"lr-{harness}")
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness=harness)
    assert _rendered_deny(harness, code, capsys.readouterr().out)


@pytest.mark.parametrize("harness", _ALL_HARNESSES)
def test_run_adapter_last_resort_renders_a_literal_allow(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], harness: str
) -> None:
    _render_always_raises(monkeypatch)
    monkeypatch.setattr(guard, "check_action", lambda *_a, **_k: guard.Verdict(allow=True))
    payload = _harness_payload(harness, "ls", f"la-{harness}")
    code = adapters.run_adapter(io.StringIO(json.dumps(payload)), harness=harness)
    out = capsys.readouterr().out
    assert code == 0
    assert not _rendered_deny(harness, code, out)
    if out.strip():
        data = json.loads(out)
        assert data.get("allow", True) is True
        assert data.get("decision", "allow") == "allow"


# -- fetch-then-commit freshness across harnesses ----------------------------


def _bare_repo(root: Path, name: str) -> Path:
    repo = root / name
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (repo / ".git" / "config").write_text(
        '[remote "origin"]\n\turl = https://example.invalid/r.git\n', encoding="utf-8"
    )
    return repo.resolve()


def _shell_event(harness: str, command: str, session: str, cwd: Path, root: Path) -> dict[str, Any]:
    """One shell call in ``harness``'s native hook shape, run in ``cwd``.
    ``root`` is the session's workspace root, which differs from ``cwd``."""
    if harness == "grok":
        return {
            "hookEventName": "pre_tool_use",
            "toolName": "run_terminal_command",
            "toolInput": {"command": command},
            "sessionId": session,
            "cwd": str(cwd),
        }
    if harness == "agy":
        return {
            "toolCall": {"name": "run_command", "args": {"CommandLine": command, "Cwd": str(cwd)}},
            "conversationId": session,
            "workspacePaths": [str(root)],
        }
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": _SHELL_TOOL.get(harness, "Bash"),
        "tool_input": {"cmd" if harness == "poolside" else "command": command},
        "session_id": session,
        "cwd": str(cwd),
    }


#: The shell tool name each harness sends; the rest send ``Bash``.
_SHELL_TOOL = {
    "gemini": "run_shell_command",
    "hermes": "terminal",
    "opencode": "bash",
    "poolside": "shell",
}


def _denied(code: int, out: str) -> bool:
    """A deny in any harness's block format: exit 2, or a deny/block JSON."""
    if code == 2:
        return True
    try:
        body = json.loads(out) if out.strip() else {}
    except ValueError:
        return False
    text = json.dumps(body)
    return '"deny"' in text or '"block"' in text or body.get("allow") is False


@pytest.mark.parametrize(
    "harness", ["claude", "codex", "grok", "agy", "gemini", "hermes", "opencode", "poolside"]
)
@pytest.mark.parametrize("dash_c", [False, True])
def test_fetch_then_multiline_commit_is_fresh_in_every_harness(
    harness: str, dash_c: bool, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A clean standalone fetch frees the next commit in the same repo, in
    every harness that runs the guard (MiniMax models run inside these). The
    commit message spans lines, the session's workspace root is another repo,
    and the repo comes from `git -C` or from the shell's cwd. Each harness
    sends its own shell tool name, so the commit before the fetch must be
    blocked too: a non-`Bash` name used to skip the freshness gate."""
    root = _bare_repo(tmp_path, "workspace")
    target = _bare_repo(tmp_path, "todo")
    session = f"fresh-{harness}-{int(dash_c)}"
    guard.clear_gate(session)
    guard.record_consult(session, kind="read", target=guard.GIT_RULES_NOTE, relevant=True)
    prefix = f'git -C "{target}"' if dash_c else "git"
    cwd = root if dash_c else target

    last = {"text": ""}

    def run(command: str) -> bool:
        event = _shell_event(harness, command, session, cwd, root)
        code = adapters.run_adapter(io.StringIO(json.dumps(event)), harness=harness)
        captured = capsys.readouterr()
        last["text"] = captured.out + captured.err
        return not _denied(code, captured.out)

    commit = f'{prefix} commit -q -am "Add #15" -m "Co-Authored-By: A <a@example.com>\nSession: x"'
    assert not run(commit), "a commit before any fetch must be blocked"
    assert "freshness" in last["text"], "blocked by the freshness gate, not another rule"
    assert run(f"{prefix} fetch --all --prune")
    assert str(target) in guard._fresh_repos(session)
    assert run(commit), "the commit after a clean fetch must pass"
    guard.clear_gate(session)


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("exec_command", {"cmd": "git commit -am x"}),
        ("local_shell", {"command": ["git", "commit", "-am", "x"]}),
        ("shell_command", {"command": "git commit -am x"}),
    ],
)
def test_codex_shell_tools_reach_the_bash_path(tool: str, tool_input: dict[str, Any]) -> None:
    """#473: Codex's own shell tools, with `cmd` or an argv list, normalize
    to a Bash action carrying the command."""
    action = adapters.normalize_action({"tool_name": tool, "tool_input": tool_input})
    assert action["tool"] == "Bash"
    assert action["command"] == "git commit -am x"


def test_non_shell_tool_with_a_command_key_is_not_bash() -> None:
    action = adapters.normalize_action(
        {"tool_name": "read_file", "tool_input": {"command": "x", "path": "/a"}}
    )
    assert action["tool"] == "read_file"


# --- #475: Antigravity send_command_input types into a running command ---


def _agy_stdin_event(text: str, session: str, root: Path | None = None) -> dict[str, Any]:
    event: dict[str, Any] = {
        "toolCall": {"name": "send_command_input", "args": {"CommandId": "abc", "Input": text}},
        "conversationId": session,
    }
    if root is not None:
        event["workspacePaths"] = [str(root)]
    return event


@pytest.mark.parametrize("text", ["gh repo delete a/b\n", "gh repo delete a/b\r\n"])
def test_agy_send_command_input_hard_rule_is_denied(
    text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """#475: a hard-rule command typed into a running shell is denied, the
    same as when run_command starts it, trailing Enter or not."""
    code = adapters.run_adapter(
        io.StringIO(json.dumps(_agy_stdin_event(text, "agy-475-hard"))), harness="agy"
    )
    out = capsys.readouterr().out
    assert code == 0
    body = json.loads(out)
    assert body["decision"] == "deny"
    assert "delete a repo" in body["reason"]


def test_agy_send_command_input_normalizes_to_bash() -> None:
    from omind import harness as harness_mod

    event = harness_mod.translate_event("agy", _agy_stdin_event("git commit -am x\n", "s"))
    action = adapters.normalize_action(event)
    assert action["tool"] == "Bash"
    assert action["command"] == "git commit -am x"


def test_agy_send_command_input_commit_hits_the_freshness_gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#475: `git commit` typed into a running shell meets the commit
    freshness gate exactly as run_command's commit does."""
    target = _bare_repo(tmp_path, "todo")
    session = "agy-475-fresh"
    guard.clear_gate(session)
    guard.record_consult(session, kind="read", target=guard.GIT_RULES_NOTE, relevant=True)

    def run(event: dict[str, Any]) -> tuple[bool, str]:
        code = adapters.run_adapter(io.StringIO(json.dumps(event)), harness="agy")
        captured = capsys.readouterr()
        return not _denied(code, captured.out), captured.out + captured.err

    allowed, text = run(_agy_stdin_event("git commit -am x\n", session, target))
    assert not allowed, "a typed commit before any fetch must be blocked"
    assert "freshness" in text
    shell_allowed, shell_text = run(
        {
            "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -am x"}},
            "conversationId": session,
            "workspacePaths": [str(target)],
        }
    )
    assert not shell_allowed and "freshness" in shell_text
    guard.clear_gate(session)


def test_agy_typed_fetch_never_grants_commit_freshness(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#475 review: a fetch typed into a running command may never reach a
    shell, and its result carries no exit code to retract a failure with, so
    it is allowed but does not free the next commit. A run_command fetch does."""
    target = _bare_repo(tmp_path, "todo")
    session = "agy-475-typed-fetch"
    guard.clear_gate(session)
    guard.record_consult(session, kind="read", target=guard.GIT_RULES_NOTE, relevant=True)

    def run(event: dict[str, Any]) -> tuple[bool, str]:
        code = adapters.run_adapter(io.StringIO(json.dumps(event)), harness="agy")
        captured = capsys.readouterr()
        return not _denied(code, captured.out), captured.out + captured.err

    fetch = "git fetch --all --prune"
    assert run(_agy_stdin_event(fetch + "\n", session, target))[0]
    assert not guard._fresh_repos(session)
    allowed, text = run(_agy_stdin_event("git commit -am x\n", session, target))
    assert not allowed and "freshness" in text
    shell_fetch = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": fetch}},
        "conversationId": session,
        "workspacePaths": [str(target)],
    }
    assert run(shell_fetch)[0]
    assert run(_agy_stdin_event("git commit -am x\n", session, target))[0]
    guard.clear_gate(session)


@pytest.mark.parametrize("text", ["y\n", "q", "\n", ""])
def test_agy_send_command_input_harmless_text_is_allowed(
    text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """#475: a keystroke answer to a prompt is not a repo action; it is
    allowed once the turn has consulted memory, and never raises."""
    session = f"agy-475-ok-{len(text)}"
    guard.clear_gate(session)
    guard.mark_consulted(session)
    code = adapters.run_adapter(
        io.StringIO(json.dumps(_agy_stdin_event(text, session))), harness="agy"
    )
    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out) == {"decision": "allow"}
    assert "internal error" not in captured.err
    guard.clear_gate(session)

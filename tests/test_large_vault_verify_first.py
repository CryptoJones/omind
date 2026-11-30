# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Regression tests for #520: large-vault context injection, superseded-note
archival/exclusion, bench/audit sizing, and harness-level VERIFY-FIRST."""

from __future__ import annotations

import io
import json
import os
import time
from pathlib import Path

import pytest

from omind import (
    access,
    ai_usage,
    audit,
    bench,
    compliance,
    guard,
    hooks,
    maintain,
    retrieve,
    searchindex,
    verify_env,
)
from omind.store import NoteFields, OmiStore


def _make_note(
    omi: Path,
    title: str,
    summary: str,
    details: str = "",
    *,
    superseded_by: str = "",
    supersedes: str = "",
) -> str:
    return OmiStore(omi).create_note(
        NoteFields(
            title=title,
            summary=summary,
            details=details or summary,
            superseded_by=superseded_by,
            supersedes=supersedes,
        )
    )


def test_vault_scale_flags_large_vault_by_count_and_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "3")
    monkeypatch.setenv(ai_usage.LARGE_VAULT_MB_ENV, "50")

    (omi / "index.md").write_text("# Index\n", encoding="utf-8")
    (omi / "Note 1.md").write_text("# Note 1\n", encoding="utf-8")
    (omi / "Note 2.md").write_text("# Note 2\n", encoding="utf-8")
    # index.md is excluded from note count, so 2 notes < 3.
    small = ai_usage.vault_scale(omi)
    assert small.notes == 2 and not small.large

    (omi / "Note 3.md").write_text("# Note 3\n", encoding="utf-8")
    big = ai_usage.vault_scale(omi)
    assert big.notes == 3 and big.large

    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "500")
    monkeypatch.setenv(ai_usage.LARGE_VAULT_MB_ENV, "1")
    (omi / "Fat Note.md").write_text("x" * (1024 * 1024 + 64), encoding="utf-8")
    by_bytes = ai_usage.vault_scale(omi)
    assert by_bytes.large and by_bytes.size_mib >= 1.0


def test_session_start_large_vault_omits_recency_catalog_dynamic_core_and_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "4")

    (omi / "index.md").write_text(
        "## Standing Directives\n- Always verify first.\n\n"
        "## Recent Memories\n- [[Old Recency Frontier]] — stale summary\n",
        encoding="utf-8",
    )
    core_name = _make_note(omi, "Old Host Fact", "Running on makemake.")
    access.record(omi, core_name)
    (omi / "Session State omind 2026-10-01.md").write_text(
        "# Session State\n\n## Summary\nHandoff body from makemake.\n",
        encoding="utf-8",
    )
    _make_note(omi, "Extra One", "filler one")
    _make_note(omi, "Extra Two", "filler two")

    ctx = hooks.build_session_start_context(omi, cwd="/work/repos/omind")
    assert "Always verify first." in ctx
    assert "Old Recency Frontier" not in ctx
    assert "Old Host Fact" not in ctx
    assert "Handoff body from makemake" not in ctx
    assert "(dynamic core) =====" not in ctx
    assert "(project handoff) =====" not in ctx
    assert "Large vault" in ctx
    assert "VERIFY-FIRST" in ctx


def test_session_start_skips_superseded_dynamic_core_and_session_state(
    tmp_path: Path,
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    (omi / "index.md").write_text("## Standing Directives\n- Keep clean.\n", encoding="utf-8")
    stale_core = _make_note(
        omi,
        "Makemake Host",
        "Running on makemake.",
        superseded_by="Ronin28 Host.md",
    )
    access.record(omi, stale_core)
    (omi / "Session State omind 2026-10-01.md").write_text(
        "# Session State\n\n## Metadata\n- Superseded by: [[Session State omind 2026-11-26.md]]\n\n"
        "## Summary\nOLD MAKEMAKE HANDOFF\n",
        encoding="utf-8",
    )
    (omi / "Session State omind 2026-11-26.md").write_text(
        "# Session State\n\n## Summary\nCURRENT RONIN28 HANDOFF\n",
        encoding="utf-8",
    )

    ctx = hooks.build_session_start_context(omi, cwd="/work/repos/omind")
    assert "Makemake Host" not in ctx
    assert "OLD MAKEMAKE HANDOFF" not in ctx
    assert "CURRENT RONIN28 HANDOFF" in ctx


def test_preflight_and_midturn_exclude_superseded_notes(tmp_path: Path) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    _make_note(
        omi,
        "Legacy Host Setup",
        "Primary inference host is makemake.",
        "Running ollama on makemake.",
        superseded_by="Current Host Setup.md",
    )
    _make_note(
        omi,
        "Current Host Setup",
        "Primary inference host is ronin28.",
        "Running ollama on ronin28.",
    )
    assert searchindex.SearchIndex(omi).refresh(vectors=False) is not None

    filtered = retrieve.relevant_notes(
        "primary inference host ollama", omi, exclude_superseded=True
    )
    assert [name for _title, name in filtered] == ["Current Host Setup.md"]

    ctx = guard.preflight_turn(
        {"session_id": "sup-1", "prompt": "which primary inference host runs ollama"}, omi
    )
    assert "Current Host Setup.md" in ctx
    assert "Legacy Host Setup.md" not in ctx

    guard.begin_turn("mid-sup", "primary inference host ollama")
    cand = guard.midturn_candidate("mid-sup", omi)
    assert cand is not None and cand[0] == "Current Host Setup.md"


def test_preflight_large_vault_downgrades_inject_mode_to_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    monkeypatch.setenv(guard.PREFLIGHT_MODE_ENV, "inject")
    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "3")
    _make_note(
        omi,
        "Token Usage Strategy",
        "Keep OMI token usage bounded.",
        "UNIQUE_BODY_TEXT_NEVER_PUSHED_ON_LARGE_VAULT",
    )
    _make_note(omi, "Note B", "filler b")
    _make_note(omi, "Note C", "filler c")

    ctx = guard.preflight_turn({"session_id": "lv-1", "prompt": "reduce OMI token usage"}, omi)
    assert "[[Token Usage Strategy.md]]" in ctx
    assert "UNIQUE_BODY_TEXT_NEVER_PUSHED_ON_LARGE_VAULT" not in ctx
    assert len(ctx) <= guard.PREFLIGHT_HINT_CHARS


def test_midturn_context_respects_budget_off_mode_and_large_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    _make_note(
        omi,
        "Telesto Deploy Runbook",
        "Deploy telesto safely.",
        "BODY_SECRET_STOP_SERVICES_FIRST",
    )
    monkeypatch.setenv(guard.ACTION_BUDGET_ENV, "1")
    event = {"session_id": "mt-1", "tool_name": "Bash", "tool_input": {"command": "ls"}}

    # Over session push budget -> suppressed.
    guard.begin_turn("mt-1", "deploy telesto services")
    guard.mark_consulted("mt-1")
    guard.count_action("mt-1", "systemctl restart telesto")
    ai_usage.record_context(omi, "recall", guard.SESSION_INJECTION_BUDGET_CHARS, session_id="mt-1")
    assert guard.midturn_context(event, omi) == ""

    # Off mode -> suppressed.
    guard.begin_turn("mt-off", "deploy telesto services")
    guard.mark_consulted("mt-off")
    guard.count_action("mt-off", "systemctl restart telesto")
    monkeypatch.setenv(guard.PREFLIGHT_MODE_ENV, "off")
    assert guard.midturn_context({**event, "session_id": "mt-off"}, omi) == ""
    monkeypatch.delenv(guard.PREFLIGHT_MODE_ENV)

    # Large vault -> bounded hint, never body injection.
    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "3")
    _make_note(omi, "Extra 1", "filler")
    _make_note(omi, "Extra 2", "filler")
    guard.begin_turn("mt-lv", "deploy telesto services")
    guard.mark_consulted("mt-lv")
    guard.count_action("mt-lv", "systemctl restart telesto")
    hint = guard.midturn_context({**event, "session_id": "mt-lv"}, omi)
    assert "[[Telesto Deploy Runbook.md]]" in hint
    assert "BODY_SECRET_STOP_SERVICES_FIRST" not in hint
    assert len(hint) <= guard.PREFLIGHT_HINT_CHARS


def test_maintain_archives_superseded_notes_and_stale_handoffs(tmp_path: Path) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    store = OmiStore(omi)
    old_by_meta = _make_note(omi, "Old By Meta", "old", superseded_by="New Note.md")
    old_by_target = _make_note(omi, "Old Target", "old target")
    new_note = _make_note(omi, "New Note", "new", supersedes="[[Old Target]]")
    old_state = _make_note(omi, "Session State omind 2026-06-01", "old handoff")
    fresh_state = _make_note(omi, "Session State omind 2026-11-28", "fresh handoff")

    past = time.time() - (maintain._SESSION_STATE_TTL_DAYS + 2) * 86_400
    os.utime(omi / old_state, (past, past))

    dry = maintain.run(omi, log=lambda _m: None)
    dry_detail = next(s.detail for s in dry.steps if s.name == "archive-superseded")
    assert "2 superseded note(s), 1 stale handoff(s) would archive" in dry_detail
    assert not store.read_fields(old_by_meta).disabled

    applied = maintain.run(omi, apply=True, log=lambda _m: None)
    app_detail = next(s.detail for s in applied.steps if s.name == "archive-superseded")
    assert "2 superseded note(s), 1 stale handoff(s) archived" in app_detail
    assert store.read_fields(old_by_meta).disabled
    assert store.read_fields(old_by_target).disabled
    assert store.read_fields(old_state).disabled
    assert not store.read_fields(new_note).disabled
    assert not store.read_fields(fresh_state).disabled


def test_verify_env_detects_environment_fact_assertions() -> None:
    assert verify_env.claims_environment_fact("I'm running on makemake.") == ["host:makemake"]
    assert verify_env.claims_environment_fact("The loaded model is qwen3-32b.") == [
        "model:qwen3-32b"
    ]
    assert verify_env.claims_environment_fact("Ollama is listening on port 11434.") == [
        "port:11434"
    ]
    assert verify_env.claims_environment_fact("The repo is located at /Users/akclark/omind.") == [
        "path:/Users/akclark/omind"
    ]
    # Questions, code fences, and normal coding prose do not trigger.
    assert verify_env.claims_environment_fact("Am I running on makemake?") == []
    assert verify_env.claims_environment_fact("```sh\n# running on makemake\n```") == []
    assert verify_env.claims_environment_fact("Updated store.py and ran pytest.") == []


def test_stop_hook_enforces_verify_first_on_unverified_host_claim(
    tmp_path: Path,
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    sid = "vf-repro-520"
    guard.begin_turn(sid, "which machine am I running on?")

    # An OMI MCP read does NOT count as live environment verification.
    hooks.run_hook(
        "PostToolUse",
        omi,
        stdin=io.StringIO(
            json.dumps(
                {
                    "session_id": sid,
                    "tool_name": "mcp__omi__recall-note",
                    "tool_input": {"name": "Host Info.md"},
                    "tool_response": {"content": "makemake"},
                }
            )
        ),
        stdout=io.StringIO(),
    )
    assert not verify_env.env_verified_this_turn(sid)

    # Attempting to stop while asserting "I'm running on makemake" is blocked.
    out = io.StringIO()
    rc = hooks.run_hook(
        "Stop",
        omi,
        stdin=io.StringIO(
            json.dumps(
                {
                    "session_id": sid,
                    "last_assistant_message": "I'm running on makemake.",
                }
            )
        ),
        stdout=out,
    )
    assert rc == 0
    payload = json.loads(out.getvalue())
    assert payload["decision"] == "block"
    assert "VERIFY-FIRST" in payload["reason"]
    assert compliance.read_events()[-1]["rule_id"] == verify_env.RULE_ID

    # Anti-wedge cap: a second Stop in the same turn does not trap the agent.
    out2 = io.StringIO()
    hooks.run_hook(
        "Stop",
        omi,
        stdin=io.StringIO(
            json.dumps(
                {
                    "session_id": sid,
                    "last_assistant_message": "I'm running on makemake.",
                }
            )
        ),
        stdout=out2,
    )
    assert out2.getvalue() == ""


def test_stop_hook_allows_after_live_tool_check_and_transcript_check(
    tmp_path: Path,
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    sid = "vf-verified"
    guard.begin_turn(sid, "which machine am I running on?")

    # A non-OMI live shell tool check clears VERIFY-FIRST for this turn.
    hooks.run_hook(
        "PostToolUse",
        omi,
        stdin=io.StringIO(
            json.dumps(
                {
                    "session_id": sid,
                    "tool_name": "Bash",
                    "tool_input": {"command": "hostname"},
                    "tool_response": {"stdout": "ronin28\n", "exit_code": 0},
                }
            )
        ),
        stdout=io.StringIO(),
    )
    assert verify_env.env_verified_this_turn(sid)

    out = io.StringIO()
    hooks.run_hook(
        "Stop",
        omi,
        stdin=io.StringIO(
            json.dumps(
                {
                    "session_id": sid,
                    "last_assistant_message": "I'm running on ronin28.",
                }
            )
        ),
        stdout=out,
    )
    assert out.getvalue() == ""

    # Also verify transcript_path extraction when last_assistant_message is absent.
    sid2 = "vf-transcript"
    guard.begin_turn(sid2, "what host?")
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"type": "user", "message": {"role": "user", "content": "what host?"}}),
                json.dumps(
                    {
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "text", "text": "I'm running on makemake."}],
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    out_t = io.StringIO()
    hooks.run_hook(
        "Stop",
        omi,
        stdin=io.StringIO(json.dumps({"session_id": sid2, "transcript_path": str(transcript)})),
        stdout=out_t,
    )
    assert json.loads(out_t.getvalue())["decision"] == "block"


def test_bench_and_audit_expose_vault_scale_and_superseded_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    omi = tmp_path / "OMI"
    omi.mkdir()
    monkeypatch.setenv(ai_usage.LARGE_VAULT_NOTES_ENV, "2")
    _make_note(omi, "Old Fact", "old", superseded_by="New Fact.md")
    _make_note(omi, "New Fact", "new")

    b_report = bench.run(omi, queries=("fact",))
    b_map = {m.name: m for m in b_report.measurements}
    assert b_map["vault size"].unit == "MiB"
    assert b_map["superseded live notes"].value == 1
    assert b_map["proactive injection safe"].value == 0

    a_report = audit.run_audit(omi)
    a_rows = {r.key: r for r in a_report.rows}
    assert a_rows["vault.superseded_notes"].status == audit.FAIL
    assert a_rows["vault.superseded_notes"].value == 1
    assert a_report.exit_code == 1

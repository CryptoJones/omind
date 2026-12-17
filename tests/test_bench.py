# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Tests for `omind bench` — the retrieval performance report.

The point of these is that the report *runs and measures the right things* on
any vault; the absolute numbers are hardware-dependent, so nothing here asserts
a latency. The one behavioural claim worth pinning is that the index answers a
query the pre-index substring scan could not.
"""

from __future__ import annotations

from pathlib import Path

from omind import bench
from omind.store import NoteFields, OmiStore


def _vault(tmp_path: Path) -> Path:
    omi = tmp_path / "OMI"
    store = OmiStore(omi)
    store.create_note(
        NoteFields(
            title="Signing Runbook",
            summary="what to do when a release fails to sign",
            details="Re-run the notarization step with a fresh Developer ID cert.",
            tags=["release"],
        )
    )
    store.create_note(NoteFields(title="Nebraska", summary="Go Big Red", tags=["fun"]))
    return omi


def test_report_covers_latency_and_tokens(tmp_path: Path) -> None:
    report = bench.run(_vault(tmp_path), queries=("nebraska",))
    names = [m.name for m in report.measurements]
    assert "notes in vault" in names
    assert "MCP tools exposed" in names
    assert "MCP tool schemas" in names
    assert "index build (from scratch)" in names
    assert "index refresh (no changes)" in names
    assert any(name.startswith("search ") for name in names)
    assert "SessionStart capsule" in names
    assert "list-notes, one page" in names
    units = {m.unit for m in report.measurements}
    assert {"ms", "tokens", "count"} <= units


def test_report_measures_the_reduced_mcp_surface(tmp_path: Path) -> None:
    report = bench.run(_vault(tmp_path), queries=("nebraska",))
    by_name = {m.name: m.value for m in report.measurements}
    assert by_name["MCP tools exposed"] == 13
    assert by_name["MCP tool schemas"] > 0


def test_paging_is_reported_as_a_token_saving(tmp_path: Path) -> None:
    report = bench.run(_vault(tmp_path), queries=("nebraska",))
    by_name = {m.name: m.value for m in report.measurements}
    assert by_name["list-notes, one page"] <= by_name["list-notes, unpaged (was)"]


def test_the_index_answers_what_the_scan_could_not(tmp_path: Path) -> None:
    """A query whose words are spread across a note's sections: the substring
    scan needs the literal phrase and finds nothing; the index ranks it first."""
    omi = _vault(tmp_path)
    store = OmiStore(omi)
    query = "release signing failure"
    assert store._scan_search(query) == []
    assert [s.filename for s in store.search(query)][:1] == ["Signing Runbook.md"]


def test_report_serialises_to_json_and_text(tmp_path: Path) -> None:
    report = bench.run(_vault(tmp_path), queries=("nebraska",))
    assert report.to_dict()["vault"].endswith("OMI")
    assert "omind bench" in report.format()


def test_quality_report_calculates_recall_and_mrr(tmp_path: Path) -> None:
    omi = _vault(tmp_path)
    report = bench.run_quality(
        omi,
        cases=(
            ("release signing failure", "Signing Runbook.md"),
            ("nebraska", "Nebraska.md"),
            ("missing target is skipped", "Absent.md"),
        ),
    )
    by_name = {measurement.name: measurement for measurement in report.measurements}
    assert by_name["quality cases"].value == 2
    assert by_name["quality cases"].detail == "1 skipped"
    assert by_name["recall@1"].value == 100.0
    assert by_name["recall@5"].value == 100.0
    assert by_name["MRR"].value == 1.0


def test_quality_report_handles_no_matching_labelled_notes(tmp_path: Path) -> None:
    report = bench.run_quality(
        _vault(tmp_path),
        cases=(("unknown", "Absent.md"),),
    )
    by_name = {measurement.name: measurement for measurement in report.measurements}
    assert by_name["quality cases"].value == 0
    assert by_name["MRR"].value == 0


def test_precision_report_measures_what_preflight_would_inject(tmp_path: Path) -> None:
    # #321: the cost of an unbidden injection is the number this reports.
    report = bench.run_precision(
        _vault(tmp_path),
        cases=(
            ("what to do when a release fails to sign", "Signing Runbook.md"),
            ("missing target is skipped", "Absent.md"),
        ),
    )
    by_name = {measurement.name: measurement for measurement in report.measurements}
    assert by_name["precision cases"].value == 1
    assert by_name["injection precision"].value == 100.0
    # The hint is the shipped default and must be an order of magnitude cheaper.
    assert by_name["hint payload, median"].value < by_name["inject payload, median"].value
    assert by_name["context saved per 1 turns"].value > 0


def test_precision_report_handles_no_matching_labelled_notes(tmp_path: Path) -> None:
    report = bench.run_precision(_vault(tmp_path), cases=(("unknown", "Absent.md"),))
    by_name = {measurement.name: measurement for measurement in report.measurements}
    assert by_name["precision cases"].value == 0


def test_cli_latency_times_the_hot_paths_in_a_sandbox() -> None:
    # #529: subprocess timings only — no threshold, the numbers are hardware's.
    report = bench.run_cli_latency(runs=1)
    by_name = {m.name: m for m in report.measurements}
    assert set(by_name) == {
        "omind --version",
        "omind guard check",
        "omind guard reset",
        "omind hook PostToolUse",
    }
    assert all(m.unit == "ms" and m.value > 0 for m in by_name.values())
    # --version, reset and the hook never fail; check may allow (0) or gate (2).
    assert by_name["omind --version"].detail == "exit 0"
    assert by_name["omind guard reset"].detail == "exit 0"
    assert by_name["omind hook PostToolUse"].detail == "exit 0"
    assert by_name["omind guard check"].detail in {"exit 0", "exit 2"}

# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Tests for the omind package skeleton."""

import argparse
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import omind
from omind.cli import build_parser, main


def test_version_is_set() -> None:
    # Compare against pyproject's version (the single source of truth) so a
    # release bump can't leave __version__ behind — that happened in 2.0.1.
    # (regex; tomllib would do too now that the floor is 3.11)
    pyproject = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE)
    assert declared is not None
    assert omind.__version__ == declared.group(1)

    # uv.lock is the THIRD file CONTRIBUTING requires in lockstep, and it was
    # the one nothing checked — 8.11.0 shipped with the lock still saying
    # 8.10.1 precisely because this test stopped at __version__.
    lock = (Path(__file__).parent.parent / "uv.lock").read_text(encoding="utf-8")
    locked = re.search(r'^name = "omind"\nversion = "([^"]+)"', lock, re.MULTILINE)
    assert locked is not None, "no omind package entry in uv.lock"
    assert locked.group(1) == declared.group(1), (
        "uv.lock is behind pyproject.toml — run `uv lock` and commit the result"
    )


def test_serve_help_states_the_unauthenticated_risk() -> None:
    """The `serve` risk model must be reachable without running the server (#190).

    It used to exist only in a stderr warning printed for a non-localhost bind
    — which the default, correct, localhost user never sees. The person who
    needs it is the one about to move the port.
    """
    parser = build_parser()
    serve = parser._subparsers._group_actions[0].choices["serve"]  # type: ignore[union-attr]
    rendered = serve.format_help()
    assert "UNAUTHENTICATED" in rendered
    assert "docs/serve.md" in rendered
    # And the short help, which is what `omind help` and `omind --help` list.
    assert "unauthenticated" in parser.format_help().lower()


def test_serve_risk_doc_exists_and_covers_every_write_route() -> None:
    """docs/serve.md must not drift behind a newly added destructive route."""
    doc = (Path(__file__).parent.parent / "docs" / "serve.md").read_text(encoding="utf-8")
    app_source = (
        Path(__file__).parent.parent / "src" / "omind" / "web" / "app.py"
    ).read_text(encoding="utf-8")
    write_routes = set(
        re.findall(r'@app\.(?:post|put|delete|patch)\("(/api/[^"]+)"', app_source)
    )
    assert write_routes  # the regex still matches the app
    missing = {route for route in write_routes if route.split("{")[0] not in doc}
    assert not missing, f"docs/serve.md does not mention write routes: {sorted(missing)}"


def test_help_command_uses_live_nested_parser(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["help", "ai", "usage"]) == 0
    output = capsys.readouterr().out
    assert "usage: omind ai usage" in output
    assert "--since" in output and "--json" in output


def test_help_command_reports_unknown_component(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["help", "ai", "usgae"]) == 2
    error = capsys.readouterr().err
    assert "unknown command component" in error
    assert "usage" in error


def test_doctor_subcommand_parses() -> None:
    args = build_parser().parse_args(["doctor", "--folder", "OMI", "--server-name", "obsidian"])
    assert args.command == "doctor"
    assert args.folder == "OMI"
    assert args.server_name == "obsidian"


def test_hook_subcommand_parses() -> None:
    args = build_parser().parse_args(["hook", "PostToolUse", "--folder", "OMI"])
    assert args.command == "hook"
    assert args.event == "PostToolUse"
    assert args.folder == "OMI"
    assert args.omi_dir is None


def test_hook_subcommand_accepts_omi_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    omi = tmp_path / "CustomVault" / "OMI"
    omi.mkdir(parents=True)
    args = build_parser().parse_args(
        ["hook", "PostToolUse", "--harness", "agy", "--omi-dir", str(omi)]
    )
    assert args.omi_dir == omi

    event = {
        "toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}},
        "conversationId": "conv-cli-omi-dir",
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(event)))
    rc = main(["hook", "PostToolUse", "--harness", "agy", "--omi-dir", str(omi)])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == {}


def test_hook_subcommand_rejects_unknown_event() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["hook", "NotAnEvent"])


def test_reindex_subcommand_parses() -> None:
    args = build_parser().parse_args(["reindex", "--folder", "OMI"])
    assert args.command == "reindex"
    assert args.folder == "OMI"


def test_consolidate_subcommand_parses() -> None:
    args = build_parser().parse_args(["consolidate", "--limit", "2"])
    assert args.command == "consolidate"
    assert args.limit == 2
    assert args.apply is None
    applying = build_parser().parse_args(["consolidate", "--apply", "0123456789abcdef"])
    assert applying.apply == "0123456789abcdef"


def test_reindex_regenerates_index_for_directly_written_note(tmp_path: Path) -> None:
    # Simulate a session that wrote a note file directly (bypassing the store),
    # then ran `omind reindex` to refresh index.md safely.
    omi = tmp_path / "OMI"
    omi.mkdir()
    (omi / "Hand Written.md").write_text("# Hand Written\n\n## Summary\nhi\n", encoding="utf-8")
    rc = main(["reindex", "--vault", str(tmp_path), "--folder", "OMI"])
    assert rc == 0
    index = (omi / "index.md").read_text(encoding="utf-8")
    assert "[[Hand Written]]" in index


def test_reindex_migrates_stray_journals_into_journal_subfolder(tmp_path: Path) -> None:
    from omind import hooks

    omi = tmp_path / "OMI"
    omi.mkdir()
    name = "Session Journal 2026-06-01.md"
    (omi / name).write_text(hooks.journal_header(name), encoding="utf-8")
    rc = main(["reindex", "--vault", str(tmp_path), "--folder", "OMI"])
    assert rc == 0
    assert (omi / "Journal" / name).is_file()
    assert not (omi / name).exists()
    assert "Session Journal" not in (omi / "index.md").read_text(encoding="utf-8")


def test_rollup_subcommand_parses() -> None:
    args = build_parser().parse_args(["rollup", "--week", "2026-W24", "--delete"])
    assert args.command == "rollup"
    assert args.week == "2026-W24"
    assert args.retain_days == 30
    assert args.delete is True


def test_rollup_rejects_bad_week(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["rollup", "--week", "next-week"])
    assert rc == 1
    assert "--week" in capsys.readouterr().err


def test_rollup_compacts_a_week_of_journals(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from omind import hooks

    omi = tmp_path / "OMI"
    jdir = omi / "Journal"
    jdir.mkdir(parents=True)
    name = "Session Journal 2026-06-08.md"
    (jdir / name).write_text(
        hooks.journal_header(name)
        + "- 09:00 [session aaaa1111] PostToolUse Bash -> `make` (ok)\n",
        encoding="utf-8",
    )
    rc = main(["rollup", "--week", "2026-W24", "--vault", str(tmp_path), "--folder", "OMI"])
    assert rc == 0
    assert "Session Journal Rollup 2026-W24.md" in capsys.readouterr().out
    assert (jdir / "Session Journal Rollup 2026-W24.md").is_file()
    assert (jdir / "Archive" / name).is_file()


def test_rollup_nothing_to_do(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["rollup", "--vault", str(tmp_path), "--folder", "OMI"])
    assert rc == 0
    assert "nothing to roll up" in capsys.readouterr().out


def test_note_subcommand_parses() -> None:
    args = build_parser().parse_args(
        ["note", "--title", "An Insight", "--tags", "a,b", "--folder", "OMI"]
    )
    assert args.command == "note"
    assert args.title == "An Insight"
    assert args.tags == "a,b"


def test_note_requires_title() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["note"])


def test_note_creates_then_updates(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    common = ["--vault", str(tmp_path), "--folder", "OMI"]
    rc = main(["note", "--title", "Attention Insight", "--summary", "gist",
               "--tags", "thesis,attention", "--details", "first body", *common])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "created Attention Insight.md"

    note = (tmp_path / "OMI" / "Attention Insight.md").read_text(encoding="utf-8")
    assert note.startswith("---\n") and "\ntype:" in note  # OKF frontmatter w/ required type
    assert "# Attention Insight" in note
    assert "## Summary\ngist" in note
    assert "#thesis" in note and "first body" in note
    assert "[[Attention Insight]]" in (tmp_path / "OMI" / "index.md").read_text(encoding="utf-8")

    # Re-writing the same title updates in place (upsert), not a duplicate/error.
    rc = main(["note", "--title", "Attention Insight", "--summary", "revised",
               "--details", "second body", *common])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "updated Attention Insight.md"
    note = (tmp_path / "OMI" / "Attention Insight.md").read_text(encoding="utf-8")
    assert "revised" in note and "second body" in note


def test_note_reads_details_from_stdin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("piped body text"))
    rc = main(["note", "--title", "Piped", "--vault", str(tmp_path), "--folder", "OMI"])
    assert rc == 0
    assert "piped body text" in (tmp_path / "OMI" / "Piped.md").read_text(encoding="utf-8")


# -- 2.41.0: note --connection (comma-safe) + omind search -------------------


def test_note_connection_flag_preserves_comma_titles(tmp_path: Path) -> None:
    rc = main([
        "note", "--title", "Test Note",
        "--summary", "s", "--details", "body",
        "--connection", "A Note, with a comma",
        "--connection", "Plain Other",
        "--connections", "CsvOne,CsvTwo",
        "--vault", str(tmp_path), "--folder", "OMI",
    ])
    assert rc == 0
    note = (tmp_path / "OMI" / "Test Note.md").read_text(encoding="utf-8")
    assert "[[A Note, with a comma]]" in note  # comma title kept whole
    assert "[[Plain Other]]" in note
    assert "[[CsvOne]]" in note and "[[CsvTwo]]" in note  # CSV still splits on commas


def test_search_finds_notes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from omind.store import NoteFields, OmiStore

    OmiStore(tmp_path / "OMI").create_note(
        NoteFields(title="Codeberg Note", summary="about codeberg releases")
    )
    assert main(["search", "codeberg", "--vault", str(tmp_path), "--folder", "OMI"]) == 0
    assert "Codeberg Note" in capsys.readouterr().out
    # a miss prints "no matches"
    assert main(["search", "zzznotthere", "--vault", str(tmp_path), "--folder", "OMI"]) == 0
    assert "no matches" in capsys.readouterr().out


def test_search_explain_reports_the_recency_rank(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#507: ``--explain`` names every leg that moved a result, recency included.
    ``Hit.recency_rank`` existed but was never filled in, so the line showed only
    keyword and semantic ranks."""
    from omind.store import NoteFields, OmiStore

    OmiStore(tmp_path / "OMI").create_note(
        NoteFields(title="Codeberg Note", summary="about codeberg releases")
    )
    args = ["search", "codeberg", "--explain", "--vault", str(tmp_path), "--folder", "OMI"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "Codeberg Note" in out
    assert "keyword=1" in out
    assert "recency=1" in out


def test_dedup_hint_warns_about_a_similar_existing_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """3.0.0: creating a note close in meaning to an existing one hints (to stderr,
    non-blocking) to update the existing note instead of duplicating."""
    from omind import embed
    from omind.cli import _dedup_hint
    from omind.store import NoteFields, OmiStore

    pytest.importorskip("numpy")

    vocab = ["release", "push", "forge", "smoothie"]

    def _enc(texts: list[str]) -> list[list[float]]:
        rows = []
        for text in texts:
            low = text.lower()
            vec = [float(low.count(w)) for w in vocab]
            norm = sum(x * x for x in vec) ** 0.5 or 1.0
            rows.append([x / norm for x in vec])
        return rows

    monkeypatch.setattr(embed, "available", lambda: True)
    monkeypatch.setattr(embed, "encode", _enc)
    monkeypatch.setenv("OMI_DEDUP_THRESHOLD", "0.3")
    omi = tmp_path / "OMI"
    OmiStore(omi).create_note(
        NoteFields(title="Release Guide", summary="how to release and push to the forge")
    )
    fields = NoteFields(title="Shipping Steps", summary="release and push to the forge")
    _dedup_hint(omi, fields, "Shipping Steps.md")
    err = capsys.readouterr().err
    assert "Release Guide" in err and "similar" in err
    embed.reset()


def test_doctor_warns_when_semantic_search_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A degraded search must not report as a green tick.

    `semantic search: off` was severity "ok". On a real 784-note vault, turning
    the semantic leg on moved recall@1 40% -> 60% and MRR 0.42 -> 0.64, so the
    green tick reported "materially worse recall than you could have" as
    healthy — the same shape as an index that silently stopped updating.
    """
    from omind import cli, embed
    from omind.provision import SetupConfig

    monkeypatch.setattr(
        embed, "status", lambda: {"available": False, "reason": "model2vec not importable"}
    )
    config = SetupConfig(vault=tmp_path, folder="OMI")
    checks = {c.key: c for c in cli._diagnose_search_index(config)}
    assert checks["search_semantic"].level == "warn"
    message = checks["search_semantic"].message
    assert "omind[embed]" in message
    # The reason already carries the install command; saying it twice is what a
    # real Windows install actually printed.
    assert message.count("omind[embed]") == 1


# --- #529: lazy subcommand imports and the guard/hook fast path ------------

_HEAVY = ("omind.agents", "omind.provision")


def _loaded_after(code: str, tmp_path: Path, stdin: str = "") -> list[str]:
    """Run ``code`` in a fresh interpreter (pytest has already imported
    everything) and return which heavy modules it left in sys.modules."""
    probe = f"[m for m in {_HEAVY!r} if m in sys.modules]"
    script = f"{code}\nimport json, sys\nprint(json.dumps({probe}))"
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
    }
    out = subprocess.run(
        [sys.executable, "-c", script],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=True,
    ).stdout
    return list(json.loads(out.strip().splitlines()[-1]))


def test_importing_cli_skips_agents_and_provision(tmp_path: Path) -> None:
    assert _loaded_after("import omind.cli", tmp_path) == []


@pytest.mark.parametrize(
    ("argv", "event"),
    [
        (["guard", "check"], {"tool": "Bash", "command": "ls", "session": "t"}),
        (["guard", "reset"], {"session": "t"}),
        (["hook", "PostToolUse"], {"hook_event_name": "PostToolUse", "tool_name": "Bash"}),
    ],
)
def test_guard_and_hook_dispatch_without_agents(
    tmp_path: Path, argv: list[str], event: dict[str, str]
) -> None:
    omi = (tmp_path / "OMI").as_posix()
    code = f"from omind.cli import main\nmain({[*argv, '--omi-dir', omi]!r})"
    assert _loaded_after(code, tmp_path, stdin=json.dumps(event)) == []


def test_fast_parser_matches_the_full_parser() -> None:
    from omind.cli import _fast_parser

    def subparsers(p: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                return dict(action.choices)
        return {}

    full, fast = subparsers(build_parser()), subparsers(_fast_parser())
    assert set(fast) == {"guard", "hook"}
    for name in fast:
        assert fast[name].format_help() == full[name].format_help()
    for argv in (
        ["guard", "check"],
        ["guard", "pause", "--for", "2h", "--harness", "codex"],
        ["hook", "PostToolUse", "--harness", "agy", "--folder", "X"],
    ):
        assert _fast_parser().parse_args(argv) == build_parser().parse_args(argv)

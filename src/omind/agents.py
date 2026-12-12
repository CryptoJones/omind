# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Aaron K. Clark
"""Provision other AI agents (Hermes Agent, OpenClaw) to use OMI memory.

`omind setup --agent hermes|openclaw` mirrors what the Claude Code path does:
scaffold the OMI folder, initialize the mesh node, then wire the agent to
omind's own node MCP server (`omind node`). The agent-specific part is where the MCP server
gets declared — Hermes Agent reads a ``mcp_servers`` block in
``~/.hermes/config.yaml`` (YAML), OpenClaw a ``mcp.servers`` block in
``~/.openclaw/openclaw.json`` (JSON) — plus an ``omind-omi-memory`` skill
dropped into the agent's skills directory that teaches it to write memory
through the single-writer ``omind note`` path (see docs/mesh.md).

Neither agent ships a scriptable idempotent "mcp add" (Hermes' turns
interactive when the server already exists), so omind merges the config files
directly, the same way it merges Claude Code's settings.json: touch only the
entry it owns, refuse to overwrite a file it cannot parse.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.resources
import json
import os
import shlex
import shutil
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, ClassVar

import tomlkit
import tomlkit.exceptions
import yaml

from omind import filelock, paths, seeds
from omind.hooks import command_is_omind_hook
from omind.provision import (
    LEGACY_SERVER_NAME,
    CheckResult,
    Logger,
    Provisioner,
    ProvisionError,
    SetupConfig,
    _diagnose_omi_folder,
    _diagnose_tools,
    canonical_omind_argv,
    canonical_omind_cmd,
    cmd_needs_quotes,
    diagnose,
    double_quote,
    go_cmd_breaks,
    hook_arg_quote,
    hook_line,
    hook_quote,
)


def _js_string(value: str) -> str:
    """*value* escaped for the inside of a double-quoted JavaScript string literal.

    A raw Windows path is not a valid literal: every uv tool path holds ``\\uv``,
    which JavaScript reads as a malformed ``\\uXXXX`` escape, so the whole
    OpenCode/DSH guard failed to load. JSON string syntax is a subset of
    JavaScript's, so the JSON-encoded body round-trips exactly.
    """
    return json.dumps(value)[1:-1]


def _substitute_omind(
    content: str,
    extra: dict[str, str] | None = None,
    *,
    escape: Callable[[str], str] = str,
) -> str:
    """Fill a guard template's omind placeholders from :func:`canonical_omind_argv`.

    ``__OMIND_BIN__`` is the executable and ``__OMIND_ARGS__`` the space-joined
    tail: empty for a launcher, ``-m omind`` for the Windows module form (#380).
    Templates invoke ``$OMIND $OMIND_ARGS ...`` so both forms run unchanged.
    *extra* maps further placeholders (``__OMI_DIR__`` …) to their values.
    Every value goes through *escape*: :func:`_js_string` for the JavaScript
    templates, while the shell template keeps its own single-quote literals.
    """
    argv = canonical_omind_argv()
    values = {"__OMIND_BIN__": argv[0], "__OMIND_ARGS__": " ".join(argv[1:])}
    values.update(extra or {})
    for placeholder, value in values.items():
        content = content.replace(placeholder, escape(value))
    return content


# -- agent locations ---------------------------------------------------------


def hermes_root() -> Path:
    """Hermes Agent's state directory (honors ``HERMES_HOME`` like Hermes does)."""
    env = os.environ.get("HERMES_HOME")
    return Path(env).expanduser() if env else Path.home() / ".hermes"


def hermes_config_path() -> Path:
    return hermes_root() / "config.yaml"


def hermes_skill_dir() -> Path:
    return hermes_root() / "skills" / "memory" / "omind-omi-memory"


def hermes_guard_script_path() -> Path:
    """Where omind writes Hermes' OMI-guard ``pre_tool_call`` adapter script."""
    return hermes_root() / "hooks" / "omi-guard-hermes.sh"


def hermes_allowlist_path() -> Path:
    """Hermes' shell-hook consent allowlist. omind pre-approves its own priming
    hook here so it loads without an interactive prompt (the user opted in by
    running setup); mirrors ``agent/shell_hooks.py`` in hermes-agent."""
    return hermes_root() / "shell-hooks-allowlist.json"


#: Current and legacy OpenClaw state-directory / config-file names (the
#: project was renamed Clawdbot -> Moltbot -> OpenClaw; old installs keep
#: their old paths).
OPENCLAW_ROOT_DIRNAMES = (".openclaw", ".clawdbot", ".moltbot")
OPENCLAW_CONFIG_FILENAMES = ("openclaw.json", "clawdbot.json", "moltbot.json")


def openclaw_root() -> Path:
    """OpenClaw's state directory: the first existing root, else ``~/.openclaw``."""
    home = Path.home()
    for name in OPENCLAW_ROOT_DIRNAMES:
        candidate = home / name
        if candidate.is_dir():
            return candidate
    return home / OPENCLAW_ROOT_DIRNAMES[0]


def openclaw_config_path() -> Path:
    """OpenClaw's config file: the first existing name, else ``openclaw.json``."""
    root = openclaw_root()
    for name in OPENCLAW_CONFIG_FILENAMES:
        candidate = root / name
        if candidate.is_file():
            return candidate
    return root / OPENCLAW_CONFIG_FILENAMES[0]


def openclaw_skill_dir() -> Path:
    return openclaw_root() / "skills" / "omind-omi-memory"


def openclaw_bootstrap_path() -> Path:
    """The OMI priming bootstrap file omind owns for OpenClaw. Kept in a folder
    omind controls (basename ``MEMORY.md`` so OpenClaw recognizes it) so a
    user-authored ``~/.openclaw/MEMORY.md`` is never touched."""
    return openclaw_root() / "omind" / "MEMORY.md"


def opencode_config_dir() -> Path:
    """OpenCode's config directory: ``$XDG_CONFIG_HOME/opencode`` or
    ``~/.config/opencode``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "opencode"


def opencode_config_path() -> Path:
    return opencode_config_dir() / "opencode.json"


def opencode_guard_plugin_path() -> Path:
    """Where omind writes the OMI-guard plugin.

    V1 auto-loads global plugins from ``~/.config/opencode/plugin/``; V2 also
    discovers that directory (alongside ``plugins/``), so one file serves both.
    """
    return opencode_config_dir() / "plugin" / "omi-guard.js"


def dsh_home() -> Path:
    """DSH's home directory: ``$DSH_HOME`` or ``~/.dsh``."""
    env = os.environ.get("DSH_HOME")
    return Path(env) if env else Path.home() / ".dsh"


def dsh_home_patch_path() -> Path:
    """DSH's home-level user patch layer: ``<dsh_home>/cordis.patch.yml``.

    Applied over every profile's own layer, so an entry here affects ALL
    profiles (headless, web, tui). This is the DSH analogue of
    ``~/.claude.json`` — the right place to install omind hooks machine-wide.
    """
    return dsh_home() / "cordis.patch.yml"


def dsh_guard_plugin_path() -> Path:
    """Where omind writes the OMI-guard DSH Cordis plugin."""
    return dsh_home() / "plugins" / "omi-guard.dsh.js"


def codex_config_dir() -> Path:
    """OpenAI Codex CLI's config directory: ``$CODEX_HOME`` or ``~/.codex``."""
    base = os.environ.get("CODEX_HOME")
    return Path(base) if base else Path.home() / ".codex"


def codex_hooks_path() -> Path:
    """Codex's lifecycle-hooks file (same event schema as Claude Code hooks)."""
    return codex_config_dir() / "hooks.json"


def codex_config_path() -> Path:
    """Codex CLI's own config file (TOML, unlike every other agent's JSON/YAML).
    The ``[mcp_servers.<name>]`` tables that ``codex mcp add`` writes live here."""
    return codex_config_dir() / "config.toml"


def codex_agents_path() -> Path:
    """Codex's global instructions file."""
    return codex_config_dir() / "AGENTS.md"


def codex_skill_dir() -> Path:
    """User-scope Codex skill installed by omind setup."""
    return codex_config_dir() / "skills" / "omind"


#: Substring identifying omind's own Codex guard hook command, so a re-run finds
#: and replaces only our entry (and never duplicates) inside the user's hooks.json.
CODEX_GUARD_MARKER = "guard adapter --harness codex"
CODEX_BOOTSTRAP_START = "<!-- omind:codex-bootstrap:start -->"
CODEX_BOOTSTRAP_END = "<!-- omind:codex-bootstrap:end -->"
CODEX_HOOK_EVENT_STATE_KEYS = {
    "PreToolUse": "pre_tool_use",
    "PermissionRequest": "permission_request",
    "PostToolUse": "post_tool_use",
    "PreCompact": "pre_compact",
    "PostCompact": "post_compact",
    "SessionStart": "session_start",
    "SubagentStart": "subagent_start",
    "SubagentStop": "subagent_stop",
}
CODEX_HOOK_EVENTS = (
    "PreToolUse",
    "PermissionRequest",
    "PostToolUse",
    "PreCompact",
    "PostCompact",
    "SessionStart",
    "SubagentStart",
    "SubagentStop",
)


def grok_config_dir() -> Path:
    """Grok Build's config directory: ``$GROK_HOME`` or ``~/.grok``."""
    base = os.environ.get("GROK_HOME")
    return Path(base) if base else Path.home() / ".grok"


def grok_config_path() -> Path:
    """Grok's user config. MCP servers live in ``[mcp_servers.<name>]``."""
    return grok_config_dir() / "config.toml"


def grok_hooks_path() -> Path:
    """The hook file omind owns. Sibling JSON files in the same directory stay."""
    return grok_config_dir() / "hooks" / "omind.json"


def grok_skill_dir() -> Path:
    """User-scope Grok skill installed by omind setup."""
    return grok_config_dir() / "skills" / "omind"


def grok_rules_path() -> Path:
    """Home rule Grok injects into every session. SessionStart stdout is ignored,
    so this file is the priming channel."""
    return grok_config_dir() / "rules" / "omind.md"


GROK_BOOTSTRAP_START = "<!-- omind:grok-bootstrap:start -->"
GROK_BOOTSTRAP_END = "<!-- omind:grok-bootstrap:end -->"
GROK_HOOK_EVENTS = (
    "PreToolUse",
    "UserPromptSubmit",
    "PostToolUse",
    "Stop",
    "SessionStart",
)


def _codex_omind_hook(event: str, hook: dict[str, Any]) -> bool:
    command = str(hook.get("command", ""))
    if event in {"PreToolUse", "PermissionRequest"}:
        return CODEX_GUARD_MARKER in command
    if event in {"PostToolUse", "SessionStart"}:
        return command_is_omind_hook(command)
    return False


def _group_has_omind_hook(group: object) -> bool:
    """True when a hooks-array matcher group contains an ``omind hook`` command.

    Checks the command strings themselves rather than substring-matching the
    group's JSON dump: Windows resolves the executable to ``omind.EXE``, so the
    dump never contains the literal :data:`HOOK_MARKER` and the old idiom both
    failed verification and made the dedup filter append duplicates (#261).
    """
    if not isinstance(group, dict):
        return False
    hooks = group.get("hooks")
    return any(
        isinstance(h, dict) and command_is_omind_hook(str(h.get("command", "")))
        for h in (hooks if isinstance(hooks, list) else [])
    )


def gemini_config_dir() -> Path:
    """Gemini CLI's config directory: ``$GEMINI_HOME`` or ``~/.gemini``."""
    base = os.environ.get("GEMINI_HOME")
    return Path(base) if base else Path.home() / ".gemini"


def gemini_settings_path() -> Path:
    """Gemini CLI's settings file (``hooks`` + ``mcpServers`` both live here)."""
    return gemini_config_dir() / "settings.json"


#: Substring identifying omind's own Gemini guard hook command inside the user's
#: settings.json, so a re-run replaces only our entry and never duplicates it.
GEMINI_GUARD_MARKER = "guard adapter --harness gemini"

#: Substring identifying the retired OpenClaw guard entry older omind wrote to
#: openclaw.json's ``hooks.agent`` (OpenClaw rejects it; setup removes it, #425).
OPENCLAW_GUARD_MARKER = "guard adapter --harness openclaw"
#: Poolside hook entries omind owns carry this ``name`` prefix and/or run omind
#: with ``--harness poolside``; re-runs replace exactly those and nothing else.
POOLSIDE_HOOK_NAME_PREFIX = "omind-omi-"
POOLSIDE_HARNESS_FLAG = "--harness poolside"


def poolside_config_dir() -> Path:
    """Poolside's config directory: ``$POOLSIDE_HOME`` or ``~/.config/poolside``."""
    base = os.environ.get("POOLSIDE_HOME")
    return Path(base) if base else Path.home() / ".config" / "poolside"


def poolside_settings_path() -> Path:
    """The ``pool`` CLI's settings file — the same one ``pool mcp add`` writes."""
    return poolside_config_dir() / "settings.yaml"


def goose_config_dir() -> Path:
    """Block goose's config directory: ``$XDG_CONFIG_HOME/goose`` or
    ``~/.config/goose``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "goose"


def goose_config_path() -> Path:
    """goose's config file (``config.yaml``) — the ``extensions`` map lives here."""
    return goose_config_dir() / "config.yaml"


def goose_hints_path() -> Path:
    """goose's global hints file, injected into every session's system prompt."""
    return goose_config_dir() / ".goosehints"


#: Fence markers for omind's managed OMI block inside goose's ``.goosehints``, so
#: a re-run replaces only our own text and user-authored hints survive. Kept in
#: sync with :data:`seeds.GOOSE_HINTS_BOOTSTRAP_TEMPLATE`.
GOOSE_HINTS_START = "<!-- omind:goose-bootstrap:start -->"
GOOSE_HINTS_END = "<!-- omind:goose-bootstrap:end -->"


# -- Antigravity CLI (agy) locations -------------------------------------------


def agy_config_dir() -> Path:
    """Antigravity's global customization directory: ``$AGY_CONFIG_DIR``,
    ``$ANTIGRAVITY_CONFIG_DIR``, or ``~/.gemini/config``."""
    for env in ("AGY_CONFIG_DIR", "ANTIGRAVITY_CONFIG_DIR"):
        val = os.environ.get(env)
        if val:
            return Path(val).expanduser()
    return Path.home() / ".gemini" / "config"


def agy_cli_dir() -> Path:
    """Antigravity CLI state directory: ``$AGY_HOME``, ``$ANTIGRAVITY_HOME``,
    or ``~/.gemini/antigravity-cli``."""
    for env in ("AGY_HOME", "ANTIGRAVITY_HOME"):
        val = os.environ.get(env)
        if val:
            return Path(val).expanduser()
    return Path.home() / ".gemini" / "antigravity-cli"


def agy_mcp_config_path() -> Path:
    """Antigravity's MCP configuration file (``mcp_config.json``)."""
    return agy_config_dir() / "mcp_config.json"


def agy_hooks_path() -> Path:
    """Antigravity's lifecycle hooks file (``hooks.json``)."""
    return agy_config_dir() / "hooks.json"


def agy_agents_path() -> Path:
    """Antigravity's global rules / instruction file (``AGENTS.md``)."""
    return agy_config_dir() / "AGENTS.md"


def agy_skill_dir() -> Path:
    """Where omind writes the packaged omind skill for Antigravity."""
    return agy_config_dir() / "skills" / "omind"


AGY_HOOK_NAME = "omind-omi-memory"
AGY_BOOTSTRAP_START = seeds.AGY_BOOTSTRAP_START
AGY_BOOTSTRAP_END = seeds.AGY_BOOTSTRAP_END


# -- MCP-only agent locations (Claude Desktop, Kiro, VS Code, Amazon Q) --------
#
# These four register the omi MCP server into a JSON config file and nothing
# else (no guard, no skill). Claude Desktop and VS Code keep their config under
# the OS application-support dir; Kiro and Amazon Q under a fixed ``~`` subdir.


def _app_support_dir() -> Path:
    """The per-user directory GUI apps store config under: ``~/Library/Application
    Support`` (macOS), ``%APPDATA%`` (Windows), else ``$XDG_CONFIG_HOME`` /
    ``~/.config`` (Linux)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return Path(base) if base else Path.home() / "AppData" / "Roaming"
    base = os.environ.get("XDG_CONFIG_HOME")
    return Path(base) if base else Path.home() / ".config"


def claude_desktop_dir() -> Path:
    """Claude Desktop's config directory (per-OS application-support / Claude)."""
    return _app_support_dir() / "Claude"


def claude_desktop_config_path() -> Path:
    return claude_desktop_dir() / "claude_desktop_config.json"


def kiro_root() -> Path:
    """Kiro IDE's state directory (``~/.kiro``)."""
    return Path.home() / ".kiro"


def kiro_config_path() -> Path:
    """Kiro's user-level MCP config (``~/.kiro/settings/mcp.json``)."""
    return kiro_root() / "settings" / "mcp.json"


def vscode_user_dir() -> Path:
    """VS Code's per-user config directory (application-support / Code / User)."""
    return _app_support_dir() / "Code" / "User"


def vscode_config_path() -> Path:
    """VS Code's user-level MCP config (``<User>/mcp.json``)."""
    return vscode_user_dir() / "mcp.json"


def amazonq_root() -> Path:
    """Amazon Q Developer's config directory (``~/.aws/amazonq``)."""
    return Path.home() / ".aws" / "amazonq"


def amazonq_config_path() -> Path:
    """Amazon Q's global MCP config (``~/.aws/amazonq/mcp.json``)."""
    return amazonq_root() / "mcp.json"


# -- shared agent machinery ---------------------------------------------------


class AgentProvisioner(Provisioner):
    """Common shape for non-Claude agents: config-file merge + memory skill."""

    AGENT_LABEL: ClassVar[str] = ""
    INSTALL_HINT: ClassVar[str] = ""
    #: The shell this harness runs hook command strings in on Windows, as a
    #: :func:`provision.hook_quote` key. Every hook the harness runs is rendered
    #: through :meth:`_omind_cmd`, so one harness uses one quoting convention.
    #: POSIX is unaffected (always ``shlex.quote``).
    WINDOWS_HOOK_SHELL: ClassVar[str] = "bash"

    REQUIRED_TOOLS: ClassVar[dict[str, str]] = {
        "git": "the mesh replicates the memory folder over git",
    }

    def agent_root(self) -> Path:
        raise NotImplementedError

    def skill_dir(self) -> Path:
        raise NotImplementedError

    def check_prereqs(self) -> None:
        super().check_prereqs()
        root = self.agent_root()
        if not root.is_dir():
            message = (
                f"{self.AGENT_LABEL} not found: {root} does not exist. "
                f"{self.INSTALL_HINT}"
            )
            if self.config.dry_run:
                self.log(f"  WARNING: {message}")
            else:
                raise ProvisionError(message)
        else:
            self.log(f"  {self.AGENT_LABEL} found: {root}")

    def install_memory_skill(self) -> None:
        skill = self.skill_dir() / paths.AGENT_SKILL_FILENAME
        content = seeds.AGENT_SKILL_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        )
        self._write_if_absent(skill, content)

    def _drop_legacy_entry(self, servers: dict[str, Any]) -> None:
        """Remove the retired 1.x obsidian-mcp entry from an agent's servers map."""
        legacy = servers.get(LEGACY_SERVER_NAME)
        if (
            self.config.server_name != LEGACY_SERVER_NAME
            and isinstance(legacy, dict)
            and "obsidian-mcp" in json.dumps(legacy)
        ):
            del servers[LEGACY_SERVER_NAME]
            self._record(
                f"remove retired MCP server '{LEGACY_SERVER_NAME}' (obsidian-mcp, "
                "replaced by `omind node`)"
            )

    def _omind_cmd(self) -> str:
        """The pinned omind prefix, quoted for this harness's Windows hook shell."""
        return canonical_omind_cmd(hook_quote(self.WINDOWS_HOOK_SHELL))

    def _arg(self, value: object, posix: Callable[[str], str] = double_quote) -> str:
        """*value* quoted as a hook argument for this harness's Windows hook
        shell; *posix* is the call site's POSIX quoting, kept byte-for-byte."""
        return hook_arg_quote(self.WINDOWS_HOOK_SHELL, str(value), posix)

    def _hook_line(self, command: str) -> str:
        """*command* finished for this harness's Windows hook shell: a
        PowerShell hook hands its exit code back (#425 review); see
        :func:`provision.hook_line`."""
        return hook_line(self.WINDOWS_HOOK_SHELL, command)

    def _omind_hook_command(self, event: str) -> str:
        """The ``omind hook <event>`` invocation an agent runs for OMI priming.

        Absolute ``omind`` path when resolvable (the agent's spawn environment
        may lack ``~/.local/bin`` on PATH); the ``omind hook`` prefix always
        contains :data:`HOOK_MARKER` so re-runs find and replace our own entry.
        Both folder values are quoted so a path like ``My Vault`` cannot
        word-split into a stray positional.
        """
        omind = self._omind_cmd()
        return (
            f"{omind} hook {event} --vault {self._arg(self.config.vault)} "
            f"--folder {self._arg(self.config.folder)}"
        )

    def integrate(self) -> None:
        # No `claude mcp` CLI here; the retired obsidian entry (if any) lives
        # in these agents' own config files and is dropped by register_mcp.
        self.register_mcp()
        self.install_memory_skill()
        self.install_priming()

    def install_priming(self) -> None:
        """Wire the agent's session-start OMI priming. Overridden per agent —
        Hermes installs a ``pre_llm_call`` hook, OpenClaw a bootstrap file."""
        return None

    def verify(self) -> None:
        """Read-back check; these agents have no `mcp get`-style CLI probe."""
        if self.config.dry_run:
            return
        if self.registered_server() == self.desired_server_entry():
            self.log(f"  verified: '{self.config.server_name}' wired into {self.AGENT_LABEL}")
        else:
            self.log(
                f"  NOTE: could not confirm '{self.config.server_name}' in the "
                f"{self.AGENT_LABEL} config; re-run with --force or wire it manually "
                "(`omind quickstart`)."
            )


# -- Hermes Agent --------------------------------------------------------------


class HermesProvisioner(AgentProvisioner):
    """Wire Hermes Agent: ``mcp_servers`` in config.yaml + the memory skill."""

    AGENT_LABEL = "Hermes Agent"
    INSTALL_HINT = "Install Hermes Agent (it creates ~/.hermes on first run), then re-run."
    DONE_MESSAGE = "Done. Restart Hermes Agent to load the OMI memory tools."
    # No shell: agent/shell_hooks.py `_spawn` runs split_command_line(command)
    # with shell=False, which on Windows is shlex.split(posix=False) and strips
    # one layer of matching quotes, so a double-quoted path is one argv token.
    WINDOWS_HOOK_SHELL = "argv"

    def agent_root(self) -> Path:
        return hermes_root()

    def skill_dir(self) -> Path:
        return hermes_skill_dir()

    def _read_config(self) -> dict[str, Any]:
        """Load config.yaml as a dict; raise rather than clobber bad YAML."""
        path = hermes_config_path()
        if not path.is_file():
            return {}
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ProvisionError(
                f"{path} is not valid YAML ({exc}); refusing to overwrite. "
                "Fix or remove it and re-run."
            ) from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ProvisionError(
                f"{path} does not contain a YAML mapping; refusing to overwrite."
            )
        return data

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_config()
        except ProvisionError:
            return None
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return None
        server = servers.get(self.config.server_name)
        return server if isinstance(server, dict) else None

    def register_mcp(self) -> None:
        path = hermes_config_path()
        data = self._read_config()
        desired = self.desired_server_entry()
        existing = self.registered_server()
        if existing == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            servers = {}
        self._drop_legacy_entry(servers)
        servers[self.config.server_name] = desired
        data["mcp_servers"] = servers
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> "
            f"{self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(
                path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
            )

    def install_priming(self) -> None:
        """Install the OMI priming hook into Hermes' ``hooks.pre_llm_call`` and
        pre-approve it in the shell-hook allowlist.

        Hermes fires ``pre_llm_call`` before every LLM turn and injects any
        ``{"context": ...}`` the hook prints; ``omind hook pre_llm_call`` emits
        OMI priming once per session. We touch only our own entry (identified by
        :data:`HOOK_MARKER`), leaving any user-authored hooks in place.
        """
        path = hermes_config_path()
        data = self._read_config()
        command = self._omind_hook_command("pre_llm_call")
        desired = {"command": command, "timeout": 15}

        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        entries = hooks.get("pre_llm_call")
        existing = entries if isinstance(entries, list) else []
        kept = [
            e
            for e in existing
            if not (
                isinstance(e, dict)
                and isinstance(e.get("command"), str)
                and command_is_omind_hook(e["command"])
            )
        ]
        merged = kept + [desired]

        if merged != existing or self.config.force:
            hooks["pre_llm_call"] = merged
            data["hooks"] = hooks
            self._record(f"install OMI priming hook (pre_llm_call) in {path}")
            if not self.config.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_text(
                    path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
                )
        else:
            self.log(f"  OMI priming hook already installed in {path}")

        self._allowlist_hook("pre_llm_call", command, command_is_omind_hook)

    def integrate(self) -> None:
        super().integrate()
        self.install_guard()

    def _write_guard_script(self) -> None:
        """Write Hermes' OMI-guard ``pre_tool_call`` adapter from package data,
        substituting the omind binary + OMI folder. Managed (refreshed on drift)."""
        dest = hermes_guard_script_path()
        try:
            content = (
                importlib.resources.files("omind")
                .joinpath("omi-guard-hermes.sh")
                .read_text(encoding="utf-8")
            )
        except Exception as exc:
            self.log(f"  WARNING: could not read omi-guard-hermes.sh from package data: {exc}")
            return
        content = _substitute_omind(content, {"__OMI_DIR__": str(self.config.omi_dir)})
        self._write_managed(dest, content)
        if not self.config.dry_run:
            with contextlib.suppress(OSError):
                dest.chmod(0o755)

    def install_guard(self) -> None:
        """Install the OMI-compliance guard into Hermes' ``pre_tool_call`` hook.

        Hermes' ``pre_tool_call`` can BLOCK (it accepts Claude-Code-style
        ``{"decision":"block"}``), so this gives Hermes the same hard-blocks +
        per-turn consult gate the Claude adapter enforces; the per-turn RESET
        rides on the existing ``pre_llm_call`` priming hook (Hermes' turn
        boundary). The guard entry is identified by the script filename, so
        re-runs never duplicate and user hooks are preserved."""
        self._write_guard_script()
        path = hermes_config_path()
        data = self._read_config()
        command = str(hermes_guard_script_path())
        marker = hermes_guard_script_path().name
        desired = {"command": command, "timeout": 10}

        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        entries = hooks.get("pre_tool_call")
        existing = entries if isinstance(entries, list) else []
        kept = [
            e
            for e in existing
            if not (
                isinstance(e, dict)
                and isinstance(e.get("command"), str)
                and marker in e["command"]
            )
        ]
        merged = kept + [desired]
        if merged != existing or self.config.force:
            hooks["pre_tool_call"] = merged
            data["hooks"] = hooks
            self._record(f"install OMI guard hook (pre_tool_call) in {path}")
            if not self.config.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_text(
                    path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
                )
        else:
            self.log(f"  OMI guard hook already installed in {path}")
        self._allowlist_hook("pre_tool_call", command, lambda c: marker in c)

    def _allowlist_hook(self, event: str, command: str, owned: Callable[[str], bool]) -> None:
        """Pre-approve a hook command in Hermes' consent allowlist so it loads
        without a TTY prompt. Matching is by (event, command); replaces any prior
        omind-owned approval for that event (``owned(command)`` is true) so a
        drifted command can't leave a stale grant. The priming hook passes
        :func:`command_is_omind_hook`, the matcher doctor and the hook list use:
        a quoted pin (``'/home/jane doe/bin/omind' hook``) does not contain the
        bare ``omind hook`` marker. Never overwrites a file it can't parse."""
        path = hermes_allowlist_path()
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            self.log(
                f"  NOTE: {path} is unreadable/invalid; skipping allowlist "
                "pre-approval (approve the hook at Hermes' TTY prompt, or run "
                "Hermes with --accept-hooks once)."
            )
            return
        data = raw if isinstance(raw, dict) else {}
        approvals = data.get("approvals")
        approvals = approvals if isinstance(approvals, list) else []

        already = any(
            isinstance(e, dict) and e.get("event") == event and e.get("command") == command
            for e in approvals
        )
        if already and not self.config.force:
            return

        kept = [
            e
            for e in approvals
            if not (
                isinstance(e, dict) and e.get("event") == event and owned(str(e.get("command", "")))
            )
        ]
        kept.append({"event": event, "command": command})
        data["approvals"] = kept
        self._record(f"pre-approve OMI {event} hook in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(
                path, json.dumps(data, indent=2, sort_keys=True) + "\n"
            )


# -- OpenClaw -------------------------------------------------------------------


class OpenClawProvisioner(AgentProvisioner):
    """Wire OpenClaw: ``mcp.servers`` in openclaw.json + the memory skill."""

    AGENT_LABEL = "OpenClaw"
    INSTALL_HINT = "Install OpenClaw (it creates ~/.openclaw on first run), then re-run."
    DONE_MESSAGE = "Done. Restart OpenClaw to load the OMI memory tools."
    # No Windows hook shell to render for: OpenClaw has no shell-command hooks
    # (its hooks are in-process JS plugins), so omind installs none (#425).

    def agent_root(self) -> Path:
        return openclaw_root()

    def skill_dir(self) -> Path:
        return openclaw_skill_dir()

    def registered_server(self) -> dict[str, Any] | None:
        path = openclaw_config_path()
        try:
            data = self._read_settings(path)
        except ProvisionError:
            return None
        mcp = data.get("mcp")
        servers = mcp.get("servers") if isinstance(mcp, dict) else None
        if not isinstance(servers, dict):
            return None
        server = servers.get(self.config.server_name)
        return server if isinstance(server, dict) else None

    def register_mcp(self) -> None:
        with self._config_lock():
            self._register_mcp_locked()

    def _register_mcp_locked(self) -> None:
        path = openclaw_config_path()
        data = self._read_settings(path)
        desired = self.desired_server_entry()
        existing = self.registered_server()
        if existing == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        mcp = data.get("mcp")
        if not isinstance(mcp, dict):
            mcp = {}
        servers = mcp.get("servers")
        if not isinstance(servers, dict):
            servers = {}
        self._drop_legacy_entry(servers)
        servers[self.config.server_name] = desired
        mcp["servers"] = servers
        data["mcp"] = mcp
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> "
            f"{self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def install_priming(self) -> None:
        """Wire OpenClaw to read OMI first each session.

        OpenClaw has no stdout-context hook (Claude's SessionStart, Hermes'
        pre_llm_call); it injects recognized "bootstrap" files (``MEMORY.md`` &
        co.) into the system prompt's Project Context on a session's first turn.
        So omind writes a managed ``MEMORY.md`` priming file in a folder it owns
        and registers it under ``hooks.internal.entries.bootstrap-extra-files``,
        touching only that entry's enable flag and our own path.
        """
        bootstrap = openclaw_bootstrap_path()
        content = seeds.AGENT_PRIMING_BOOTSTRAP_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        )
        # Managed (not write-if-absent): this carries omind's own priming text,
        # so existing installs must pick up edits rather than keep a stale copy.
        self._write_managed(bootstrap, content)

        with self._config_lock():
            self._register_bootstrap(bootstrap)

    def _register_bootstrap(self, bootstrap: Path) -> None:
        """The ``bootstrap-extra-files`` read-modify-write, under the config lock."""
        path = openclaw_config_path()
        data = self._read_settings(path)
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        internal = hooks.get("internal")
        if not isinstance(internal, dict):
            internal = {}
        entries = internal.get("entries")
        if not isinstance(entries, dict):
            entries = {}
        extra = entries.get("bootstrap-extra-files")
        if not isinstance(extra, dict):
            extra = {}
        path_list = extra.get("paths")
        path_list = path_list if isinstance(path_list, list) else []

        wanted = str(bootstrap)
        if wanted in path_list and extra.get("enabled") is True and not self.config.force:
            self.log(f"  OMI bootstrap priming already registered in {path}")
            return
        if wanted not in path_list:
            path_list.append(wanted)
        extra["enabled"] = True
        extra["paths"] = path_list
        entries["bootstrap-extra-files"] = extra
        internal["entries"] = entries
        hooks["internal"] = internal
        data["hooks"] = hooks
        self._record(f"register OMI bootstrap priming (bootstrap-extra-files) in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def integrate(self) -> None:
        super().integrate()
        self.remove_retired_guard()

    def remove_retired_guard(self) -> None:
        """Strip the ``hooks.agent`` guard entry older omind wrote (#425).

        omind used to register ``{"event": "pre_tool", "command": "<omind>
        guard adapter --harness openclaw"}`` under ``hooks.agent``. OpenClaw has
        no such key: ``hooks`` is a strict object (enabled, path, token,
        presets, mappings, gmail, internal, ...), its tool gating is the
        in-process plugin hook ``before_tool_call``, and it has no shell-command
        hook at all. OpenClaw 2026.9.7 ``openclaw config validate`` answers
        ``hooks: Unrecognized key: "agent"`` for that entry, and its strict
        validation makes the Gateway REFUSE TO START. So the entry never ran a
        guard anywhere and broke the gateway it was added to; setup now removes
        omind's own entry (by :data:`OPENCLAW_GUARD_MARKER`) and leaves any
        other content alone. OpenClaw gets MCP memory, the skill and bootstrap
        priming; the guard needs an OpenClaw plugin, not a config entry.
        """
        path = openclaw_config_path()
        if not path.exists():
            return
        with self._config_lock():
            data = self._read_settings(path)
            hooks = data.get("hooks")
            agent_hooks = hooks.get("agent") if isinstance(hooks, dict) else None
            if not isinstance(hooks, dict) or not isinstance(agent_hooks, list):
                return
            kept = [e for e in agent_hooks if not self._is_retired_guard(e)]
            if kept == agent_hooks:
                return
            if kept:
                hooks["agent"] = kept
            else:
                del hooks["agent"]
            if hooks:
                data["hooks"] = hooks
            else:
                del data["hooks"]
            self._record(
                f"remove retired OMI guard entry (hooks.agent, rejected by OpenClaw) from {path}"
            )
            if not self.config.dry_run:
                paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    @staticmethod
    def _is_retired_guard(entry: object) -> bool:
        """Whether *entry* is omind's own retired guard: matched on its
        ``command`` only, so a user hook that merely mentions the adapter (in a
        ``description``, say) is left alone."""
        if not isinstance(entry, dict):
            return False
        command = entry.get("command")
        return isinstance(command, str) and OPENCLAW_GUARD_MARKER in command

    @contextlib.contextmanager
    def _config_lock(self) -> Iterator[None]:
        """Hold ``openclaw.json``'s sibling ``.lock`` across a read-modify-write
        (AGENTS.md: harness settings files). A dry run whose directory does not
        exist yet writes nothing, so it runs unlocked rather than create it."""
        path = openclaw_config_path()
        if not path.parent.is_dir():
            if self.config.dry_run:
                yield
                return
            path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            yield

    def _retired_guard_present(self) -> bool:
        try:
            data = self._read_settings(openclaw_config_path())
        except ProvisionError:
            return False
        hooks = data.get("hooks")
        agent_hooks = hooks.get("agent") if isinstance(hooks, dict) else None
        return any(
            self._is_retired_guard(e)
            for e in (agent_hooks if isinstance(agent_hooks, list) else [])
        )


# -- Gemini CLI -----------------------------------------------------------------


class GeminiProvisioner(AgentProvisioner):
    """Wire the OMI guard into the Google Gemini CLI via its ``BeforeTool`` hook.

    Gemini CLI's hooks live under a top-level ``hooks`` key in
    ``~/.gemini/settings.json``. ``BeforeTool`` is the PreToolUse analog and can
    HARD-BLOCK: omind mounts ``omind guard adapter --harness gemini`` matching
    every tool (``matcher: ".*"``). On a deny the adapter prints
    ``{"decision":"deny","reason":...}`` on stdout (exit 0), which Gemini enforces
    as a tool block.

    Guard-only: Gemini MCP-memory registration (``mcpServers`` in the same file)
    is a separate concern and intentionally not bundled here.
    """

    AGENT_LABEL = "Gemini CLI"
    INSTALL_HINT = "Install the Gemini CLI (`npm i -g @google/gemini-cli`), then re-run."
    # gemini-cli 0.46.0 HookRunner.executeCommandHook spawns
    # getShellConfiguration(): on Windows `pwsh -NoProfile -Command <cmd>` (or
    # `powershell.exe -NoProfile -NonInteractive -Command`). PowerShell rejects
    # `"<path>" -m omind ...`; it needs the call operator.
    # Exit code (#425 review): executeCommandHook itself appends
    # `; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }` when the shell is
    # PowerShell, and omind's BeforeTool deny rides in stdout JSON on exit 0
    # (FMT_GEMINI), so blocking never depended on it. The omind suffix is
    # added anyway (one rule for every PowerShell hook); it exits first.
    WINDOWS_HOOK_SHELL = "powershell"
    DONE_MESSAGE = (
        "Done. Restart the Gemini CLI to load the OMI guard "
        "(needs a Gemini CLI with BeforeTool hook support)."
    )

    def agent_root(self) -> Path:
        return gemini_config_dir()

    def integrate(self) -> None:
        # Guard-only wiring (no MCP/skill/priming — see the class docstring).
        self.install_guard()

    def _guard_hook_group(self) -> dict[str, Any]:
        """One ``BeforeTool`` matcher group running the omind gemini adapter on
        every tool. Gemini pipes the event JSON on stdin; the adapter reads it."""
        omind = self._omind_cmd()
        return {
            "matcher": ".*",
            "hooks": [
                {
                    "type": "command",
                    "command": self._hook_line(f"{omind} guard adapter --harness gemini"),
                    "name": "omind-omi-guard",
                    "timeout": 30000,
                }
            ],
        }

    def install_guard(self) -> None:
        """Merge omind's guard hook into ``~/.gemini/settings.json`` under
        ``hooks.BeforeTool``, replacing only our own entry (by
        :data:`GEMINI_GUARD_MARKER`) so user-authored hooks are preserved."""
        path = gemini_settings_path()
        data = self._read_settings(path)
        desired = self._guard_hook_group()
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        groups = hooks.get("BeforeTool")
        existing = groups if isinstance(groups, list) else []
        kept = [
            g
            for g in existing
            if not (isinstance(g, dict) and GEMINI_GUARD_MARKER in json.dumps(g))
        ]
        merged = kept + [desired]
        if merged != existing or self.config.force:
            hooks["BeforeTool"] = merged
            data["hooks"] = hooks
            self._record(f"install OMI guard hook (BeforeTool) in {path}")
            if not self.config.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")
        else:
            self.log(f"  OMI guard hook already installed in {path}")

    def _guard_wired(self) -> bool:
        try:
            data = self._read_settings(gemini_settings_path())
        except ProvisionError:
            return False
        hooks = data.get("hooks")
        groups = hooks.get("BeforeTool") if isinstance(hooks, dict) else None
        return any(
            isinstance(g, dict) and GEMINI_GUARD_MARKER in json.dumps(g)
            for g in (groups or [])
        )

    def verify(self) -> None:
        if self.config.dry_run:
            return
        if self._guard_wired():
            self.log(f"  verified: OMI guard wired into Gemini CLI ({gemini_settings_path()})")
        else:
            self.log(
                "  NOTE: could not confirm the OMI guard in Gemini's settings.json; "
                "re-run with --force."
            )


# -- Poolside (pool CLI) --------------------------------------------------------


class PoolsideProvisioner(AgentProvisioner):
    """Wire Poolside's ``pool`` CLI: the omi MCP server plus the OMI guard and
    memory hooks, both in ``~/.config/poolside/settings.yaml``.

    ``pool`` is an Agent Client Protocol client for Poolside's Laguna agent. It
    reads ``mcp_servers`` out of settings.yaml — the same table its own
    ``pool mcp add`` writes — so omind merges into that file and leaves the
    surrounding ``pool``/``agent_servers`` keys untouched.

    ``pool`` (>= 1.0.16) also runs Claude-shaped lifecycle hooks declared under a
    top-level ``hooks`` key in the same file (#311; #302 shipped MCP-only on the
    belief that no such key existed). omind mounts five of them, each a flat
    ``{name, matcher, command, timeout}`` entry:

    - ``PreToolUse`` -> ``omind guard adapter --harness poolside`` — HARD-BLOCK:
      a snake_case ``hook_specific_output`` deny on stdout drops the tool call
      and the reason is shown to the model (live-verified against pool 1.0.16);
    - ``UserPromptSubmit`` -> ``omind guard preflight --harness poolside`` — the
      per-turn memory preflight + consult gate;
    - ``PostToolUse`` / ``Stop`` / ``SessionStart`` -> ``omind hook <event>
      --harness poolside`` — journal, verifier, accounting, loop guard, priming.

    The ``--harness poolside`` flag makes omind translate Poolside's payload
    (``<server>__<tool>`` MCP names, ``tool_input.cmd``, ``tool_output``) onto
    the Claude shape and answer in Poolside's, so Laguna gets the same OMI
    enforcement Claude Code does, not just OMI memory.
    """

    AGENT_LABEL = "Poolside (pool CLI)"
    INSTALL_HINT = "Install the pool CLI and run `pool login`, then re-run."
    # docs.poolside.ai/hooks: `command` "Runs through /bin/sh -c on Unix or
    # cmd /c on Windows".
    WINDOWS_HOOK_SHELL = "cmd"
    DONE_MESSAGE = (
        "Done. Start a new `pool` session to pick up the omi MCP server and the "
        "OMI guard + memory hooks (`pool mcp list` should show the server)."
    )

    #: The hook events omind mounts in pool's settings.yaml, in file order.
    HOOK_EVENTS: ClassVar[tuple[str, ...]] = (
        "PreToolUse",
        "UserPromptSubmit",
        "PostToolUse",
        "Stop",
        "SessionStart",
    )
    #: Per-event hook timeouts (seconds; pool's default is 60). The guard is on
    #: the synchronous pre-tool path, so it gets the Claude hook-set's budget.
    HOOK_TIMEOUTS: ClassVar[dict[str, int]] = {
        "PreToolUse": 15,
        "UserPromptSubmit": 20,
        "PostToolUse": 20,
        "Stop": 20,
        "SessionStart": 20,
    }

    def agent_root(self) -> Path:
        return poolside_config_dir()

    def integrate(self) -> None:
        # No skill dir: Laguna reads OMI through the MCP tools and is primed by
        # the SessionStart hook, like Claude Code.
        self.register_mcp()
        self.install_hooks()

    def _hook_command(self, event: str) -> str:
        """The shell command pool runs for one hook event; absolute ``omind``
        path, quoted folder values (see :meth:`_omind_hook_command`)."""
        omind = self._omind_cmd()
        if event == "PreToolUse":
            return f"{omind} guard adapter {POOLSIDE_HARNESS_FLAG}"
        if event == "UserPromptSubmit":
            omi_dir = self._arg(self.config.omi_dir)
            return f"{omind} guard preflight {POOLSIDE_HARNESS_FLAG} --omi-dir {omi_dir}"
        return f"{self._omind_hook_command(event)} {POOLSIDE_HARNESS_FLAG}"

    def desired_hook_entries(self) -> dict[str, dict[str, Any]]:
        """The one entry omind owns per event, in pool's flat hook shape."""
        return {
            event: {
                "name": f"{POOLSIDE_HOOK_NAME_PREFIX}{event.lower()}",
                "matcher": "*",
                "command": self._hook_command(event),
                "timeout": self.HOOK_TIMEOUTS[event],
            }
            for event in self.HOOK_EVENTS
        }

    @staticmethod
    def _owned_hook(entry: object) -> bool:
        if not isinstance(entry, dict):
            return False
        name = str(entry.get("name") or "")
        command = str(entry.get("command") or "")
        return name.startswith(POOLSIDE_HOOK_NAME_PREFIX) or (
            POOLSIDE_HARNESS_FLAG in command and "omind" in command
        )

    def install_hooks(self) -> None:
        """Merge omind's five hook entries into settings.yaml under ``hooks``,
        replacing only entries omind owns (by name prefix / ``--harness
        poolside``) so user-authored hooks and pool's own sibling keys (such as
        ``stop_hook_max_continuations``) are preserved."""
        path = poolside_settings_path()
        data = self._read_config()
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        changed = False
        for event, desired in self.desired_hook_entries().items():
            existing = hooks.get(event)
            existing_list = existing if isinstance(existing, list) else []
            kept = [e for e in existing_list if not self._owned_hook(e)]
            merged = kept + [desired]
            if merged != existing_list or self.config.force:
                hooks[event] = merged
                changed = True
        if not changed:
            self.log(f"  OMI guard + memory hooks already installed in {path}")
            return
        data["hooks"] = hooks
        self._record(f"install OMI guard + memory hooks ({', '.join(self.HOOK_EVENTS)}) in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))

    def _hooks_wired(self) -> bool:
        """True when every event carries omind's exact desired entry."""
        try:
            data = self._read_config()
        except ProvisionError:
            return False
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            return False
        for event, desired in self.desired_hook_entries().items():
            entries = hooks.get(event)
            if not isinstance(entries, list) or desired not in entries:
                return False
        return True

    def verify(self) -> None:
        super().verify()
        if self.config.dry_run:
            return
        if self._hooks_wired():
            self.log(f"  verified: OMI guard + memory hooks wired into {poolside_settings_path()}")
        else:
            self.log(
                "  NOTE: could not confirm the OMI hooks in poolside settings.yaml; "
                "re-run with --force."
            )

    def _read_config(self) -> dict[str, Any]:
        """Load settings.yaml as a dict; raise rather than clobber bad YAML."""
        path = poolside_settings_path()
        if not path.is_file():
            return {}
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ProvisionError(
                f"{path} is not valid YAML ({exc}); refusing to overwrite. "
                "Fix or remove it and re-run."
            ) from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ProvisionError(
                f"{path} does not contain a YAML mapping; refusing to overwrite."
            )
        return data

    def desired_server_entry(self) -> dict[str, Any]:
        """The exact shape ``pool mcp add`` writes: flat command + args list."""
        argv = canonical_omind_argv()
        return {
            "command": argv[0],
            "args": [
                *argv[1:],
                "node",
                "--vault",
                str(self.config.vault),
                "--folder",
                self.config.folder,
            ],
        }

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_config()
        except ProvisionError:
            return None
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            return None
        server = servers.get(self.config.server_name)
        return server if isinstance(server, dict) else None

    def register_mcp(self) -> None:
        path = poolside_settings_path()
        data = self._read_config()
        desired = self.desired_server_entry()
        if self.registered_server() == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        servers = data.get("mcp_servers")
        if not isinstance(servers, dict):
            servers = {}
        self._drop_legacy_entry(servers)
        servers[self.config.server_name] = desired
        data["mcp_servers"] = servers
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> "
            f"{self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(
                path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
            )


# -- OpenCode -------------------------------------------------------------------


class OpenCodeProvisioner(AgentProvisioner):
    """Wire OpenCode V1 and V2: the ``omi`` MCP server in ``opencode.json`` plus
    the OMI-guard plugin. One file in ``~/.config/opencode/plugin/`` serves both
    (V2 discovers that directory too); the plugin exports both hook APIs, so it
    blocks hard-rule denies in either client.

    The MCP entry deliberately keeps V1's shape (``mcp.<name>`` + ``enabled``):
    V1 cannot read V2's ``mcp.servers`` form, while V2 normalizes V1 config in
    memory. One shape is the only one both clients understand.
    """

    AGENT_LABEL = "OpenCode"
    INSTALL_HINT = "Install OpenCode (`npm i -g opencode-ai`), then re-run."
    DONE_MESSAGE = (
        "Done. Reload OpenCode (V2 reloads on save; restart V1) to load the "
        "OMI memory + guard plugin."
    )

    def agent_root(self) -> Path:
        return opencode_config_dir()

    def skill_dir(self) -> Path:
        return opencode_config_dir() / "skill" / "omind-omi-memory"

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_settings(opencode_config_path())
        except ProvisionError:
            return None
        mcp = data.get("mcp")
        server = mcp.get(self.config.server_name) if isinstance(mcp, dict) else None
        return server if isinstance(server, dict) else None

    def desired_server_entry(self) -> dict[str, Any]:
        # OpenCode local MCP server: a `type: local` + command array.
        return {
            "type": "local",
            "command": [
                *canonical_omind_argv(),
                "node",
                "--vault",
                str(self.config.vault),
                "--folder",
                self.config.folder,
            ],
            "enabled": True,
        }

    def register_mcp(self) -> None:
        path = opencode_config_path()
        data = self._read_settings(path)
        desired = self.desired_server_entry()
        if self.registered_server() == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        mcp = data.get("mcp")
        if not isinstance(mcp, dict):
            mcp = {}
        mcp[self.config.server_name] = desired
        data["mcp"] = mcp
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> {self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def integrate(self) -> None:
        super().integrate()
        self.install_guard()

    def install_guard(self) -> None:
        """Write the dual V1/V2 OMI-guard plugin to OpenCode's global plugin dir.

        The file lives in ``plugin/`` (singular) because V1 discovers only that
        directory and V2 discovers it as well as ``plugins/``. A single copy
        avoids V2's duplicate-plugin-ID rejection; the plugin itself exports
        both V1 and V2 entrypoints. Managed (refreshed on drift).
        """
        dest = opencode_guard_plugin_path()
        try:
            content = (
                importlib.resources.files("omind")
                .joinpath("omi-guard.opencode.js")
                .read_text(encoding="utf-8")
            )
        except Exception as exc:
            self.log(f"  WARNING: could not read omi-guard.opencode.js from package data: {exc}")
            return
        content = _substitute_omind(
            content, {"__OMI_DIR__": str(self.config.omi_dir)}, escape=_js_string
        )
        self._write_managed(dest, content)


# -- DeepSeek Harness -----------------------------------------------------------


class DeepseekProvisioner(AgentProvisioner):
    """Wire the DeepSeek Harness (dsh) into OMI memory + guard.

    DSH is a Cordis-plugin agent runtime. It loads its plugin tree from a
    profile (``~/.dsh/profiles/<profile>/cordis.yml``) overlaid by patch layers:
    the profile's own ``cordis.patch.yml``, then the HOME-level
    ``~/.dsh/cordis.patch.yml`` (applies to all profiles), then ``--patch``
    overlays. omind writes the OMI MCP server entry + the guard plugin entry
    into the HOME-level patch so they survive profile switches and re-runs.

    The guard is a JS Cordis plugin (``omi-guard.dsh.js``) that hooks
    ``tools/pre-execute`` to deny blocked tool calls and ``agent/pre-step`` to
    reset the per-turn consult gate + inject proactive memory. Priming and
    journaling are handled inside the plugin itself (via ``omind hook``), so
    there is no separate shell-hook installation — the plugin is the hook.

    MCP servers in DSH are registered via the ``@deepseek-ai/dsh-mcp-client``
    plugin entry, whose config carries ``serverName``, ``transport``,
    ``command``, ``args``, and ``failOnStartupError``.
    """

    AGENT_LABEL = "DeepSeek Harness"
    INSTALL_HINT = "Install DSH (`npm i -g @deepseek-ai/dsh`), then re-run."
    DONE_MESSAGE = (
        "Done. Restart DSH (or start a new session with `dsh --profile headless`) "
        "to load the OMI memory + guard plugin."
    )

    def agent_root(self) -> Path:
        return dsh_home()

    def skill_dir(self) -> Path:
        return dsh_home() / "skill" / "omind-omi-memory"

    def desired_mcp_entry(self) -> dict[str, Any]:
        """The ``@deepseek-ai/dsh-mcp-client`` entry for the OMI server."""
        argv = canonical_omind_argv()
        return {
            "id": "mcp-omi",
            "name": "@deepseek-ai/dsh-mcp-client",
            "config": {
                "serverName": self.config.server_name,
                "transport": "stdio",
                "command": argv[0],
                "args": [
                    *argv[1:],
                    "node",
                    "--vault", str(self.config.vault),
                    "--folder", self.config.folder,
                ],
                "failOnStartupError": False,
            },
        }

    def desired_guard_entry(self) -> dict[str, Any]:
        """The Cordis plugin entry that loads the DSH guard plugin.

        The ``name`` is a ``file://`` URL so the Cordis loader resolves it as an
        absolute path regardless of the active profile's ``baseUrl``.
        """
        plugin_url = Path(dsh_guard_plugin_path()).resolve().as_uri()
        return {
            "id": "omind-guard",
            "name": plugin_url,
        }

    def registered_server(self) -> dict[str, Any] | None:
        """Return the current MCP entry from the patch, or None if absent/divergent."""
        entries = self._patch_entries(dsh_home_patch_path())
        for e in entries:
            if isinstance(e, dict) and e.get("id") == "mcp-omi":
                return e
        return None

    def _patch_entries(self, path: Path) -> list[dict[str, Any]]:
        """Return the flat list of entries inside this patch file's ``insert``
        blocks (plus top-level id-targeted entries), so re-runs can merge
        idempotently."""
        if not path.is_file():
            return []
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ProvisionError(
                f"{path} is not valid YAML ({exc}); refusing to overwrite."
            ) from exc
        if not isinstance(data, list):
            return []
        entries: list[dict[str, Any]] = []
        for row in data:
            if not isinstance(row, dict):
                continue
            if "insert" in row and isinstance(row["insert"], list):
                entries.extend(e for e in row["insert"] if isinstance(e, dict))
            elif "id" in row:
                entries.append(row)
        return entries

    def _sync_patch(self, path: Path) -> None:
        """Rewrite the DSH home-level patch file, syncing omind-owned entries.

        Reads the existing YAML list, removes any prior ``mcp-omi`` /
        ``omind-guard`` entries (from any ``insert`` block or top-level), and
        appends a fresh ``insert`` block with the current desired set. All
        user-authored entries are preserved verbatim.
        """
        self._record(f"sync DSH patch entries in {path}")
        if self.config.dry_run:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # Load existing doc (list of rows)
        doc: list[Any] = []
        if path.is_file():
            try:
                doc = yaml.safe_load(path.read_text(encoding="utf-8")) or []
            except (OSError, UnicodeDecodeError, yaml.YAMLError):
                doc = []
        if not isinstance(doc, list):
            doc = []
        # Walk rows, stripping omind-owned entries from insert blocks + top-level.
        pruned: list[Any] = []
        for row in doc:
            if not isinstance(row, dict):
                pruned.append(row)
                continue
            if "insert" in row and isinstance(row["insert"], list):
                kept = [
                    e for e in row["insert"]
                    if not (isinstance(e, dict)
                            and str(e.get("id") or "") in ("mcp-omi", "omind-guard"))
                ]
                if kept:
                    pruned.append({"insert": kept})
                # If nothing remains, drop the now-empty insert block.
            elif row.get("id") in ("mcp-omi", "omind-guard"):
                continue  # skip omind-owned top-level patches
            else:
                pruned.append(row)
        # Append a fresh insert block with omind's current desired entries.
        pruned.append({"insert": [self.desired_mcp_entry(), self.desired_guard_entry()]})
        paths.atomic_write_text(
            path,
            yaml.safe_dump(pruned, sort_keys=False, allow_unicode=True),
        )

    def register_mcp(self) -> None:
        """Register the ``omi`` MCP server in the DSH home-level patch.

        Delegates to :meth:`_sync_patch`, which writes BOTH the MCP entry and the
        guard-plugin entry (the guard entry is harmless if the plugin file hasn't
        been written yet).
        """
        path = dsh_home_patch_path()
        entries = self._patch_entries(path)
        if self.desired_mcp_entry() in entries and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already registered "
                f"in {path}"
            )
        else:
            self._sync_patch(path)

    def install_priming(self) -> None:
        """DSH priming is handled entirely by the guard plugin (it hooks
        ``agent/session-start`` and ``agent/pre-step`` internally), so there is
        nothing to install here beyond writing the plugin file."""
        return None

    def integrate(self) -> None:
        self.register_mcp()
        self.install_memory_skill()
        self.install_guard()

    def install_guard(self) -> None:
        """Write the OMI-guard DSH plugin from package data, substituting the
        omind binary + OMI folder, and register it in the DSH home-level patch.
        Managed (refreshed on drift).."""
        dest = dsh_guard_plugin_path()
        try:
            content = (
                importlib.resources.files("omind")
                .joinpath("omi-guard.dsh.js")
                .read_text(encoding="utf-8")
            )
        except Exception as exc:
            self.log(
                f"  WARNING: could not read omi-guard.dsh.js from package data: {exc}"
            )
            return
        content = _substitute_omind(
            content,
            {
                "__OMI_DIR__": str(self.config.omi_dir),
                "__OMI_VAULT__": str(self.config.vault),
                "__OMI_FOLDER__": self.config.folder,
            },
            escape=_js_string,
        )
        self._write_managed(dest, content)
        # Register both the MCP server and guard entry in the patch file.
        path = dsh_home_patch_path()
        entries = self._patch_entries(path)
        if (
            any(isinstance(e, dict) and e.get("id") == "omind-guard" for e in entries)
            and any(isinstance(e, dict) and e.get("id") == "mcp-omi" for e in entries)
            and not self.config.force
        ):
            self.log(f"  OMI guard plugin already registered in {path}")
        else:
            self._sync_patch(path)

    def verify(self) -> None:
        """Read-back check: confirm the MCP server + guard plugin are in the patch."""
        if self.config.dry_run:
            return
        path = dsh_home_patch_path()
        entries = self._patch_entries(path)
        mcp_ok = any(
            isinstance(e, dict) and e.get("id") == "mcp-omi" for e in entries
        )
        guard_ok = any(
            isinstance(e, dict) and e.get("id") == "omind-guard" for e in entries
        )
        plugin_path = dsh_guard_plugin_path()
        if mcp_ok and guard_ok:
            self.log(
                f"  verified: OMI MCP server + guard plugin wired into DSH ({path})"
            )
        else:
            missing = []
            if not mcp_ok:
                missing.append("MCP server")
            if not guard_ok:
                missing.append("guard plugin")
            self.log(
                f"  NOTE: could not confirm {' + '.join(missing)} in DSH patch "
                f"({path}); re-run with --force or wire manually (`omind quickstart`)."
            )
        if not plugin_path.is_file():
            self.log(
                f"  NOTE: guard plugin file missing at {plugin_path}; "
                "re-run with --force."
            )


# -- Codex CLI ------------------------------------------------------------------


class CodexProvisioner(AgentProvisioner):
    """Wire OpenAI Codex CLI into OMI memory, guard hooks, and the ``omi`` MCP server.

    Codex (>= 0.117) adopted Claude-style ``PreToolUse`` / ``PermissionRequest``
    command hooks under the top-level ``hooks`` key in ``~/.codex/hooks.json``
    (the ``hooks`` feature is stable and on by default — no ``config.toml``
    change needed). omind mounts ``omind guard adapter --harness codex`` on BOTH events
    (PreToolUse blocks at the tool call; PermissionRequest is the approval-path
    backstop); on a hard-rule deny the adapter emits Codex's
    ``permissionDecision: deny`` / ``decision.behavior: deny`` shape. Codex's
    trust model records hooks by hash and SKIPS untrusted ones, so the user must
    review + trust the hook once via ``/hooks`` — that step can't be scripted.

    omind also mounts ``omind hook SessionStart`` so Codex gets the same OMI
    priming content as Claude Code. A managed global ``AGENTS.md`` block points
    fresh Codex sessions at OMI even before the hook is trusted.

    Separately, the ``omi`` MCP server (the actual note tools — search-vault,
    create-note, etc.) is registered into ``~/.codex/config.toml`` under
    ``[mcp_servers.omi]`` — the same table ``codex mcp add`` writes. Unlike
    every other agent config omind touches, ``config.toml`` is TOML, so this
    uses :mod:`tomlkit` (round-trip parsing) instead of the JSON
    ``_read_settings``/``write_text(json.dumps(...))`` idiom, to avoid
    clobbering the user's other TOML tables, comments, and formatting.
    """

    AGENT_LABEL = "Codex CLI"
    INSTALL_HINT = "Install Codex CLI (`npm i -g @openai/codex`, or the snap), then re-run."
    # Codex (0.154.0) runs hooks in the session shell: build_hooks_config
    # (codex-rs/core/src/session/mod.rs) uses shell.derive_exec_args, and
    # shell_detect.rs makes PowerShell (pwsh, else powershell.exe) the Windows
    # default -> `<pwsh> -NoProfile -Command <cmd>`. One convention for the
    # guard, SessionStart and PostToolUse hooks alike.
    # Exit code (#425 review): Codex does NOT propagate it itself;
    # hooks/src/engine/command_runner.rs build_command passes the command as
    # the one -Command argument, unwrapped. PreToolUse blocks on exit 0 plus
    # hookSpecificOutput JSON (what FMT_CODEX_HOOK emits) or on exit 2 plus
    # stderr (hooks/src/events/pre_tool_use.rs); any other code is a
    # non-blocking failure. So every Codex hook gets POWERSHELL_EXIT_SUFFIX.
    WINDOWS_HOOK_SHELL = "powershell"
    DONE_MESSAGE = (
        "Done. Restart Codex to load the OMI memory tools, /omind skill, trusted "
        "omind hooks, and the global AGENTS.md bootstrap."
    )

    def agent_root(self) -> Path:
        return codex_config_dir()

    def integrate(self) -> None:
        self.install_guard()
        self.install_priming()
        self.install_accounting()
        self.register_mcp()
        self.install_hook_trust()
        self.install_bootstrap()
        self.install_packaged_skill(codex_skill_dir())

    def _guard_hook_group(self) -> dict[str, Any]:
        """One Claude-schema matcher group running the omind codex adapter on all
        tools. Codex pipes the event JSON on stdin; the adapter reads it directly."""
        omind = self._omind_cmd()
        return {
            "hooks": [
                {
                    "type": "command",
                    "command": self._hook_line(
                        f"{omind} guard adapter --harness codex "
                        f"--omi-dir {self._arg(self.config.omi_dir, shlex.quote)}"
                    ),
                    "timeout": 30,
                }
            ]
        }

    def _read_hooks_file(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Return ``(root, hooks)`` for Codex's current hooks file.

        omind 3.7.0 briefly wrote Claude's event map at the file root. Codex
        rejects that shape with "unknown field `PreToolUse`, expected `hooks`".
        Read both forms so setup can migrate affected installs without losing
        user-authored hook groups.
        """
        root = self._read_settings(codex_hooks_path())
        raw_hooks = root.get("hooks")
        hooks = raw_hooks if isinstance(raw_hooks, dict) else {}
        for event in CODEX_HOOK_EVENTS:
            if event not in root:
                continue
            legacy = root[event]
            current = hooks.get(event)
            if current is None:
                hooks[event] = legacy
            elif isinstance(current, list) and isinstance(legacy, list):
                hooks[event] = current + [g for g in legacy if g not in current]
        return root, hooks

    def install_guard(self) -> None:
        """Merge omind's guard hook into ``~/.codex/hooks.json`` for ``PreToolUse``
        and ``PermissionRequest``, replacing only our own entry (by
        :data:`CODEX_GUARD_MARKER`) so user-authored hooks are preserved."""
        path = codex_hooks_path()
        data, hooks_cfg = self._read_hooks_file()
        desired = self._guard_hook_group()
        changed = False
        for event in ("PreToolUse", "PermissionRequest"):
            groups = hooks_cfg.get(event)
            existing = groups if isinstance(groups, list) else []
            kept = [
                g
                for g in existing
                if not (isinstance(g, dict) and CODEX_GUARD_MARKER in json.dumps(g))
            ]
            merged = kept + [desired]
            if merged != existing:
                hooks_cfg[event] = merged
                changed = True
        for event in CODEX_HOOK_EVENTS:
            if event in data:
                del data[event]
                changed = True
        if data.get("hooks") != hooks_cfg:
            data["hooks"] = hooks_cfg
            changed = True
        if changed or self.config.force:
            self._record(
                f"install OMI guard hooks (PreToolUse + PermissionRequest) in {path}"
            )
            if not self.config.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")
        else:
            self.log(f"  OMI guard hooks already installed in {path}")

    def install_priming(self) -> None:
        """Merge omind's ``SessionStart`` priming hook into Codex's hooks file,
        replacing only omind's own prior entry and preserving user hooks."""
        path = codex_hooks_path()
        data, hooks_cfg = self._read_hooks_file()
        command = self._hook_line(self._omind_hook_command("SessionStart"))
        desired = {"hooks": [{"type": "command", "command": command, "timeout": 15}]}

        groups = hooks_cfg.get("SessionStart")
        existing = groups if isinstance(groups, list) else []
        kept = [
            g
            for g in existing
            if not _group_has_omind_hook(g)
        ]
        merged = kept + [desired]
        if merged == existing and not self.config.force:
            self.log(f"  OMI priming hook already installed in {path}")
            return

        hooks_cfg["SessionStart"] = merged
        data["hooks"] = hooks_cfg
        self._record(f"install OMI priming hook (SessionStart) in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def install_accounting(self) -> None:
        """Record OMI MCP response sizes after Codex tool calls.

        The same hook also feeds the existing privacy-safe journal and
        deterministic relevance verifier. Economy/balanced profiles never start
        a verifier model subprocess.
        """
        path = codex_hooks_path()
        data, hooks_cfg = self._read_hooks_file()
        command = self._hook_line(self._omind_hook_command("PostToolUse"))
        desired = {"hooks": [{"type": "command", "command": command, "timeout": 15}]}

        groups = hooks_cfg.get("PostToolUse")
        existing = groups if isinstance(groups, list) else []
        kept = [
            group
            for group in existing
            if not _group_has_omind_hook(group)
        ]
        merged = kept + [desired]
        if merged == existing and not self.config.force:
            self.log(f"  OMI accounting hook already installed in {path}")
            return

        hooks_cfg["PostToolUse"] = merged
        data["hooks"] = hooks_cfg
        self._record(f"install OMI MCP accounting hook (PostToolUse) in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def _guard_wired(self) -> bool:
        try:
            _root, hooks_cfg = self._read_hooks_file()
        except ProvisionError:
            return False
        return all(
            any(
                isinstance(g, dict) and CODEX_GUARD_MARKER in json.dumps(g)
                for g in (hooks_cfg.get(event) or [])
            )
            for event in ("PreToolUse", "PermissionRequest")
        )

    def verify(self) -> None:
        if self.config.dry_run:
            return
        if self._guard_wired():
            self.log(f"  verified: OMI guard wired into Codex ({codex_hooks_path()})")
        else:
            self.log(
                "  NOTE: could not confirm the OMI guard in Codex's hooks.json; "
                "re-run with --force."
            )
        if self._priming_wired():
            self.log(f"  verified: OMI priming wired into Codex ({codex_hooks_path()})")
        else:
            self.log(
                "  NOTE: could not confirm OMI SessionStart priming in Codex's "
                "hooks.json; re-run with --force."
            )
        if self._accounting_wired():
            self.log(f"  verified: OMI MCP accounting wired into Codex ({codex_hooks_path()})")
        else:
            self.log(
                "  NOTE: could not confirm OMI PostToolUse accounting in Codex's "
                "hooks.json; re-run with --force."
            )
        if self._hook_trust_installed():
            self.log(f"  verified: omind Codex hooks trusted in {codex_config_path()}")
        else:
            self.log(
                "  NOTE: could not confirm persisted trust for omind Codex hooks; "
                "re-run with --force or use `/hooks`."
            )
        if self.registered_mcp_entry() == self.desired_mcp_entry():
            self.log(f"  verified: MCP server '{self.config.server_name}' wired into Codex "
                      f"({codex_config_path()})")
        else:
            self.log(
                "  NOTE: could not confirm the MCP server in Codex's config.toml; "
                "re-run with --force."
            )
        if self.bootstrap_installed():
            self.log(f"  verified: OMI bootstrap pointer installed in {codex_agents_path()}")
        else:
            self.log(
                "  NOTE: could not confirm the OMI bootstrap pointer in Codex's "
                "AGENTS.md; re-run with --force."
            )

    # -- global AGENTS.md bootstrap ----------------------------------------

    def _priming_wired(self) -> bool:
        try:
            _root, hooks_cfg = self._read_hooks_file()
        except ProvisionError:
            return False
        return any(_group_has_omind_hook(g) for g in (hooks_cfg.get("SessionStart") or []))

    def _accounting_wired(self) -> bool:
        try:
            _root, hooks_cfg = self._read_hooks_file()
        except ProvisionError:
            return False
        return any(
            _group_has_omind_hook(group) for group in (hooks_cfg.get("PostToolUse") or [])
        )

    # -- persisted hook trust ----------------------------------------------

    @staticmethod
    def hook_trust_hash(event: str, group: dict[str, Any]) -> str:
        """Return Codex's current trusted_hash for one matcher group.

        This mirrors Codex's `version_for_toml` canonical JSON hash over the
        event name plus matcher group. It intentionally normalizes command hook
        defaults that Codex's serde layer contributes (`async = false`) so the
        hash matches what Codex records through `/hooks`.
        """
        event_name = CODEX_HOOK_EVENT_STATE_KEYS[event]
        identity: dict[str, Any] = {"event_name": event_name}
        matcher = group.get("matcher")
        if matcher is not None:
            identity["matcher"] = matcher

        hooks: list[dict[str, Any]] = []
        for raw in group.get("hooks") or []:
            if not isinstance(raw, dict):
                continue
            hook_type = raw.get("type")
            if hook_type == "command":
                item: dict[str, Any] = {
                    "async": bool(raw.get("async", False)),
                    "command": raw.get("command", ""),
                    "type": "command",
                }
                if raw.get("timeout") is not None:
                    item["timeout"] = raw["timeout"]
                if raw.get("commandWindows") is not None:
                    item["commandWindows"] = raw["commandWindows"]
                if raw.get("command_windows") is not None:
                    item["commandWindows"] = raw["command_windows"]
                if raw.get("statusMessage") is not None:
                    item["statusMessage"] = raw["statusMessage"]
                hooks.append(item)
            elif hook_type in {"prompt", "agent"}:
                hooks.append({"type": hook_type})
        identity["hooks"] = hooks

        encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        return "sha256:" + hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def hook_state_key(event: str, group_index: int, hook_index: int) -> str:
        event_name = CODEX_HOOK_EVENT_STATE_KEYS[event]
        return f"{codex_hooks_path()}:{event_name}:{group_index}:{hook_index}"

    def omind_hook_trust_entries(self) -> dict[str, str]:
        try:
            _root, hooks_cfg = self._read_hooks_file()
        except ProvisionError:
            return {}
        entries: dict[str, str] = {}
        for event in ("PreToolUse", "PermissionRequest", "PostToolUse", "SessionStart"):
            groups = hooks_cfg.get(event)
            if not isinstance(groups, list):
                continue
            for group_index, group in enumerate(groups):
                if not isinstance(group, dict):
                    continue
                hooks = group.get("hooks")
                if not isinstance(hooks, list):
                    continue
                if not any(isinstance(h, dict) and _codex_omind_hook(event, h) for h in hooks):
                    continue
                trusted_hash = self.hook_trust_hash(event, group)
                for hook_index, hook in enumerate(hooks):
                    if isinstance(hook, dict) and _codex_omind_hook(event, hook):
                        entries[self.hook_state_key(event, group_index, hook_index)] = trusted_hash
        return entries

    def _hook_trust_installed(self) -> bool:
        try:
            doc = self._read_toml_config()
        except ProvisionError:
            return False
        hooks = doc.get("hooks")
        state = hooks.get("state") if isinstance(hooks, dict) else None
        if not isinstance(state, dict):
            return False
        for key, trusted_hash in self.omind_hook_trust_entries().items():
            entry = state.get(key)
            if not isinstance(entry, dict) or entry.get("trusted_hash") != trusted_hash:
                return False
        return True

    def install_hook_trust(self) -> None:
        """Persist trust for omind-owned Codex hooks in ``config.toml``.

        This writes only the entries whose hook command is owned by omind. The
        hash is computed from the exact hook definition on this machine, so path
        differences across hosts are handled at install time.
        """
        desired = self.omind_hook_trust_entries()
        if not desired:
            return

        path = codex_config_path()
        doc = self._read_toml_config()
        hooks = doc.get("hooks")
        if not isinstance(hooks, dict):
            hooks = tomlkit.table()
            doc["hooks"] = hooks
        state = hooks.get("state")
        if not isinstance(state, dict):
            state = tomlkit.table()
            hooks["state"] = state

        changed = False
        for key, trusted_hash in desired.items():
            entry = state.get(key)
            if isinstance(entry, dict) and entry.get("trusted_hash") == trusted_hash:
                continue
            new_entry = tomlkit.table()
            new_entry["trusted_hash"] = trusted_hash
            state[key] = new_entry
            changed = True

        if not changed and not self.config.force:
            self.log(f"  omind Codex hooks already trusted in {path}")
            return

        self._record(f"persist trust for omind Codex hooks in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, tomlkit.dumps(doc))

    def bootstrap_content(self) -> str:
        return seeds.CODEX_AGENTS_BOOTSTRAP_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        )

    def bootstrap_installed(self) -> bool:
        path = codex_agents_path()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return CODEX_BOOTSTRAP_START in text and CODEX_BOOTSTRAP_END in text

    def install_bootstrap(self) -> None:
        """Install/update the managed OMI bootstrap block in Codex's global
        ``AGENTS.md`` while preserving user-authored text before and after it."""
        path = codex_agents_path()
        desired = self.bootstrap_content().rstrip() + "\n"
        try:
            current = path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError) as exc:
            raise ProvisionError(f"could not read {path}: {exc}") from exc

        start = current.find(CODEX_BOOTSTRAP_START)
        end = current.find(CODEX_BOOTSTRAP_END)
        if start >= 0 and end >= start:
            end += len(CODEX_BOOTSTRAP_END)
            updated = current[:start].rstrip() + "\n\n" + desired + current[end:].lstrip()
        elif current.strip():
            updated = current.rstrip() + "\n\n" + desired
        else:
            updated = "# Global Codex Instructions\n\n" + desired

        if updated == current and not self.config.force:
            self.log(f"  OMI bootstrap pointer already installed in {path}")
            return

        self._record(f"install OMI bootstrap pointer in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, updated)

    # -- MCP registration (config.toml, TOML — see class docstring) ---------

    def _read_toml_config(self) -> tomlkit.TOMLDocument:
        """Load config.toml via tomlkit; raise rather than clobber bad/foreign TOML."""
        path = codex_config_path()
        if not path.is_file():
            return tomlkit.document()
        try:
            return tomlkit.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomlkit.exceptions.ParseError) as exc:
            raise ProvisionError(
                f"{path} is not valid TOML ({exc}); refusing to overwrite. "
                "Fix or remove it and re-run."
            ) from exc

    def desired_mcp_entry(self) -> dict[str, Any]:
        argv = canonical_omind_argv()
        return {
            "command": argv[0],
            "args": [
                *argv[1:],
                "node",
                "--vault",
                str(self.config.vault),
                "--folder",
                self.config.folder,
            ],
        }

    def registered_mcp_entry(self) -> dict[str, Any] | None:
        try:
            doc = self._read_toml_config()
        except ProvisionError:
            return None
        servers = doc.get("mcp_servers")
        entry = servers.get(self.config.server_name) if isinstance(servers, dict) else None
        if not isinstance(entry, dict):
            return None
        return {"command": entry.get("command"), "args": list(entry.get("args") or [])}

    def register_mcp(self) -> None:
        """Idempotently merge ``[mcp_servers.omi]`` into ``~/.codex/config.toml``,
        replacing only that table so the rest of the user's config.toml (other
        tables, comments, formatting) survives untouched."""
        path = codex_config_path()
        doc = self._read_toml_config()
        desired = self.desired_mcp_entry()
        if self.registered_mcp_entry() == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        servers = doc.get("mcp_servers")
        if not isinstance(servers, dict):
            servers = tomlkit.table()
            doc["mcp_servers"] = servers
        elif self.config.server_name != LEGACY_SERVER_NAME and LEGACY_SERVER_NAME in servers:
            del servers[LEGACY_SERVER_NAME]
        entry = tomlkit.table()
        entry["command"] = desired["command"]
        entry["args"] = desired["args"]
        servers[self.config.server_name] = entry
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> {self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, tomlkit.dumps(doc))


# -- goose (Block) --------------------------------------------------------------


class GooseProvisioner(AgentProvisioner):
    """Wire Block's goose agent: the ``omi`` MCP server as a stdio *extension* in
    ``~/.config/goose/config.yaml`` plus an OMI priming block in the global
    ``~/.config/goose/.goosehints`` file.

    goose reads MCP servers from a top-level ``extensions`` map (its own term for
    MCP servers), each a ``{type: stdio, cmd, args, enabled, timeout, ...}`` entry
    — the same shape ``goose configure`` writes. It has no blocking pre-tool or
    session-start shell hooks, so (unlike Claude/Codex/Poolside) omind cannot
    install the OMI *guard* here: goose gets OMI **memory + priming** only. Priming
    rides ``.goosehints``, the hints file goose injects into the system prompt on
    every session, via a managed block that is idempotent and preserves any
    user-authored hints.
    """

    AGENT_LABEL = "goose"
    INSTALL_HINT = (
        "Install goose (https://block.github.io/goose/) and launch it once "
        "(creates ~/.config/goose), then re-run."
    )
    DONE_MESSAGE = (
        "Done. Start a new goose session to load the OMI memory tools (the `omi` "
        "extension) and the .goosehints priming."
    )

    def agent_root(self) -> Path:
        return goose_config_dir()

    def _read_config(self) -> dict[str, Any]:
        """Load config.yaml as a dict; raise rather than clobber bad YAML."""
        path = goose_config_path()
        if not path.is_file():
            return {}
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ProvisionError(
                f"{path} is not valid YAML ({exc}); refusing to overwrite. "
                "Fix or remove it and re-run."
            ) from exc
        if data is None:
            return {}
        if not isinstance(data, dict):
            raise ProvisionError(
                f"{path} does not contain a YAML mapping; refusing to overwrite."
            )
        return data

    def desired_server_entry(self) -> dict[str, Any]:
        """The stdio *extension* entry goose writes for an MCP server (``cmd`` +
        ``args``, not the ``command`` shape every other agent uses)."""
        command = self._server_command()
        return {
            "type": "stdio",
            "name": self.config.server_name,
            "cmd": command[0],
            "args": command[1:],
            "enabled": True,
            "env_keys": [],
            "envs": {},
            "timeout": 300,
        }

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_config()
        except ProvisionError:
            return None
        extensions = data.get("extensions")
        if not isinstance(extensions, dict):
            return None
        server = extensions.get(self.config.server_name)
        return server if isinstance(server, dict) else None

    def register_mcp(self) -> None:
        path = goose_config_path()
        data = self._read_config()
        desired = self.desired_server_entry()
        if self.registered_server() == desired and not self.config.force:
            self.log(
                f"  extension '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        extensions = data.get("extensions")
        if not isinstance(extensions, dict):
            extensions = {}
        self._drop_legacy_entry(extensions)
        extensions[self.config.server_name] = desired
        data["extensions"] = extensions
        self._record(
            f"register MCP extension '{self.config.server_name}' in {path} -> "
            f"{self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(
                path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
            )

    def integrate(self) -> None:
        # goose has no skills dir and no blocking hooks: MCP + .goosehints priming
        # only (see the class docstring).
        self.register_mcp()
        self.install_priming()

    def bootstrap_content(self) -> str:
        return seeds.GOOSE_HINTS_BOOTSTRAP_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        )

    def bootstrap_installed(self) -> bool:
        try:
            text = goose_hints_path().read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return GOOSE_HINTS_START in text and GOOSE_HINTS_END in text

    def install_priming(self) -> None:
        """Install/update the managed OMI block in goose's global ``.goosehints``
        while preserving user-authored hints before and after it."""
        path = goose_hints_path()
        block = self.bootstrap_content().rstrip()
        try:
            current = path.read_text(encoding="utf-8") if path.is_file() else ""
        except (OSError, UnicodeDecodeError) as exc:
            raise ProvisionError(f"could not read {path}: {exc}") from exc

        start = current.find(GOOSE_HINTS_START)
        end = current.find(GOOSE_HINTS_END)
        if start >= 0 and end >= start:
            before, after = current[:start], current[end + len(GOOSE_HINTS_END) :]
        else:
            before, after = current, ""
        parts = [p for p in (before.rstrip(), block, after.lstrip()) if p]
        updated = "\n\n".join(parts) + "\n"

        if updated == current and not self.config.force:
            self.log(f"  OMI priming already installed in {path}")
            return
        self._record(f"install OMI priming block in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, updated)

    def verify(self) -> None:
        if self.config.dry_run:
            return
        if self.registered_server() == self.desired_server_entry():
            self.log(
                f"  verified: '{self.config.server_name}' extension wired into "
                f"{self.AGENT_LABEL} ({goose_config_path()})"
            )
        else:
            self.log(
                f"  NOTE: could not confirm '{self.config.server_name}' in goose's "
                "config.yaml; re-run with --force or wire it manually "
                "(`omind quickstart`)."
            )
        if self.bootstrap_installed():
            self.log(f"  verified: OMI priming installed in {goose_hints_path()}")
        else:
            self.log(
                "  NOTE: could not confirm the OMI priming block in goose's "
                ".goosehints; re-run with --force."
            )


# -- Antigravity CLI (agy) -----------------------------------------------------


class AgyProvisioner(AgentProvisioner):
    """Wire Google Antigravity CLI (agy) into OMI memory, hooks, skill, and bootstrap.

    Antigravity CLI reads:
    - MCP servers from ``~/.gemini/config/mcp_config.json`` under ``mcpServers``;
    - Lifecycle hooks from ``~/.gemini/config/hooks.json``;
    - Custom skills from ``~/.gemini/config/skills/<name>/SKILL.md``;
    - Global instructions from ``~/.gemini/config/AGENTS.md``.

    omind configures:
    1. The ``omi`` MCP server in ``mcp_config.json``;
    2. Lifecycle hooks in ``hooks.json``:
       - ``PreToolUse`` -> ``omind guard adapter --harness agy`` (hard-block guard);
       - ``PostToolUse`` -> ``omind hook PostToolUse --harness agy`` (action accounting);
       - ``PreInvocation`` -> ``omind hook PreInvocation --harness agy`` (OMI priming);
       - ``Stop`` -> ``omind hook Stop --harness agy`` (loop guard);
    3. The packaged ``omind`` skill in ``~/.gemini/config/skills/omind/``;
    4. The global bootstrap instructions in ``~/.gemini/config/AGENTS.md``.
    """

    AGENT_LABEL = "Antigravity CLI (agy)"
    INSTALL_HINT = "Install the Antigravity CLI (`agy`), then re-run."
    # agy 1.2.14 (Go) jsonhook.executeCommandModeHook runs
    # exec.CommandContext(ctx, "cmd", "/c", command) on Windows (`sh -c` on
    # POSIX), per the disassembled official windows-x64 build.
    WINDOWS_HOOK_SHELL = "cmd"
    DONE_MESSAGE = (
        "Done. Restart the Antigravity CLI to load the OMI memory tools, hooks, and skill."
    )

    def agent_root(self) -> Path:
        root = agy_config_dir()
        if not root.is_dir() and agy_cli_dir().is_dir():
            return agy_cli_dir()
        return root

    def skill_dir(self) -> Path:
        return agy_skill_dir()

    def config_path(self) -> Path:
        return agy_mcp_config_path()

    def hooks_path(self) -> Path:
        return agy_hooks_path()

    def agents_path(self) -> Path:
        return agy_agents_path()

    def check_prereqs(self) -> None:
        super().check_prereqs()
        root = self.agent_root()
        if not root.is_dir() and not agy_cli_dir().is_dir() and shutil.which("agy") is None:
            message = (
                f"{self.AGENT_LABEL} not found: {root} does not exist. "
                f"{self.INSTALL_HINT}"
            )
            if self.config.dry_run:
                self.log(f"  WARNING: {message}")
            else:
                raise ProvisionError(message)
        else:
            self.log(f"  {self.AGENT_LABEL} found: {root if root.is_dir() else agy_cli_dir()}")

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_settings(self.config_path())
        except ProvisionError:
            return None
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            return None
        entry = servers.get(self.config.server_name)
        return entry if isinstance(entry, dict) else None

    def desired_server_entry(self) -> dict[str, Any]:
        argv = canonical_omind_argv()
        return {
            "command": argv[0],
            "args": [
                *argv[1:],
                "node",
                "--vault",
                str(self.config.vault),
                "--folder",
                self.config.folder,
            ],
        }

    def register_mcp(self) -> None:
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            data = self._read_settings(path)
            desired = self.desired_server_entry()
            if self.registered_server() == desired and not self.config.force:
                self.log(
                    f"  MCP server '{self.config.server_name}' already points at "
                    f"{self.config.omi_dir}"
                )
                return
            servers = data.get("mcpServers")
            if not isinstance(servers, dict):
                servers = {}
            self._drop_legacy_entry(servers)
            servers[self.config.server_name] = desired
            data["mcpServers"] = servers
            self._record(
                f"register MCP server '{self.config.server_name}' in {path} -> "
                f"{self.config.omi_dir}"
            )
            if not self.config.dry_run:
                paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def desired_hook_block(self) -> dict[str, Any]:
        omind = self._omind_cmd()
        omi_dir = self._arg(self.config.omi_dir, shlex.quote)
        return {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{omind} guard adapter --harness agy --omi-dir {omi_dir}",
                            "timeout": 30,
                        }
                    ],
                }
            ],
            "PostToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {
                            "type": "command",
                            "command": (
                                f"{omind} hook PostToolUse --harness agy --omi-dir {omi_dir}"
                            ),
                            "timeout": 30,
                        }
                    ],
                }
            ],
            "PreInvocation": [
                {
                    "type": "command",
                    "command": f"{omind} hook PreInvocation --harness agy --omi-dir {omi_dir}",
                    "timeout": 30,
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": f"{omind} hook Stop --harness agy --omi-dir {omi_dir}",
                    "timeout": 30,
                }
            ],
        }

    def _read_hooks(self) -> dict[str, Any]:
        return self._read_settings(self.hooks_path())

    def _hooks_wired(self) -> bool:
        try:
            data = self._read_hooks()
        except ProvisionError:
            return False
        entry = data.get(AGY_HOOK_NAME)
        return isinstance(entry, dict) and entry == self.desired_hook_block()

    def install_hooks(self) -> None:
        path = self.hooks_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            data = self._read_hooks()
            desired = self.desired_hook_block()
            if data.get(AGY_HOOK_NAME) == desired and not self.config.force:
                self.log(f"  OMI hooks already installed in {path}")
                return
            data[AGY_HOOK_NAME] = desired
            self._record(f"install OMI hooks in {path}")
            if not self.config.dry_run:
                paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def bootstrap_content(self) -> str:
        return seeds.AGY_AGENTS_BOOTSTRAP_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        )

    def bootstrap_installed(self) -> bool:
        path = self.agents_path()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return AGY_BOOTSTRAP_START in text and AGY_BOOTSTRAP_END in text

    def install_bootstrap(self) -> None:
        path = self.agents_path()
        desired = self.bootstrap_content().rstrip() + "\n"
        path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            try:
                current = path.read_text(encoding="utf-8") if path.is_file() else ""
            except (OSError, UnicodeDecodeError) as exc:
                raise ProvisionError(f"could not read {path}: {exc}") from exc

            start = current.find(AGY_BOOTSTRAP_START)
            end = current.find(AGY_BOOTSTRAP_END)
            if start >= 0 and end >= start:
                end += len(AGY_BOOTSTRAP_END)
                updated = current[:start].rstrip() + "\n\n" + desired + current[end:].lstrip()
            elif current.strip():
                updated = current.rstrip() + "\n\n" + desired
            else:
                updated = "# Global Antigravity Instructions\n\n" + desired

            if updated == current and not self.config.force:
                self.log(f"  OMI bootstrap pointer already installed in {path}")
                return

            self._record(f"install OMI bootstrap pointer in {path}")
            if not self.config.dry_run:
                paths.atomic_write_text(path, updated)

    def integrate(self) -> None:
        self.register_mcp()
        self.install_hooks()
        self.install_packaged_skill(self.skill_dir())
        self.install_bootstrap()

    def verify(self) -> None:
        if self.config.dry_run:
            return
        mcp_ok = self.registered_server() == self.desired_server_entry()
        hooks_ok = self._hooks_wired()
        if mcp_ok:
            self.log(
                f"  verified: MCP server '{self.config.server_name}' wired into Antigravity "
                f"({self.config_path()})"
            )
        else:
            self.log(
                f"  NOTE: could not confirm '{self.config.server_name}' in Antigravity config; "
                "re-run with --force."
            )
        if hooks_ok:
            self.log(f"  verified: OMI hooks wired into Antigravity ({self.hooks_path()})")
        else:
            self.log(
                "  NOTE: could not confirm OMI hooks in Antigravity hooks.json; "
                "re-run with --force."
            )
        if self.bootstrap_installed():
            self.log(f"  verified: OMI bootstrap installed in {self.agents_path()}")
        else:
            self.log(
                f"  NOTE: could not confirm OMI bootstrap in {self.agents_path()}; "
                "re-run with --force."
            )


# -- MCP-only targets (register the omi server, no guard / skill / priming) -----


class McpOnlyProvisioner(AgentProvisioner):
    """An agent wired purely by writing the ``omi`` MCP server into a JSON config
    block — no guard hook, no memory skill, no priming.

    Subclasses set :attr:`AGENT_LABEL`, :attr:`INSTALL_HINT`, :attr:`DONE_MESSAGE`,
    :meth:`agent_root` and :meth:`config_path`. Most use the standard
    ``{"command", "args"}`` stdio entry under an ``mcpServers`` block; VS Code
    overrides :attr:`BLOCK_KEY` to ``"servers"`` and :attr:`STDIO_TYPE` to emit an
    explicit ``"type": "stdio"`` field.
    """

    #: Top-level JSON key the agent reads its MCP servers from.
    BLOCK_KEY: ClassVar[str] = "mcpServers"
    #: Whether each server entry carries an explicit ``"type": "stdio"`` (VS Code).
    STDIO_TYPE: ClassVar[bool] = False

    def config_path(self) -> Path:
        raise NotImplementedError

    def registered_server(self) -> dict[str, Any] | None:
        try:
            data = self._read_settings(self.config_path())
        except ProvisionError:
            return None
        block = data.get(self.BLOCK_KEY)
        server = block.get(self.config.server_name) if isinstance(block, dict) else None
        return server if isinstance(server, dict) else None

    def desired_server_entry(self) -> dict[str, Any]:
        argv = canonical_omind_argv()
        entry: dict[str, Any] = {}
        if self.STDIO_TYPE:
            entry["type"] = "stdio"
        entry["command"] = argv[0]
        entry["args"] = [
            *argv[1:],
            "node",
            "--vault",
            str(self.config.vault),
            "--folder",
            self.config.folder,
        ]
        return entry

    def register_mcp(self) -> None:
        path = self.config_path()
        data = self._read_settings(path)
        desired = self.desired_server_entry()
        if self.registered_server() == desired and not self.config.force:
            self.log(
                f"  MCP server '{self.config.server_name}' already points at "
                f"{self.config.omi_dir}"
            )
            return
        block = data.get(self.BLOCK_KEY)
        if not isinstance(block, dict):
            block = {}
        self._drop_legacy_entry(block)
        block[self.config.server_name] = desired
        data[self.BLOCK_KEY] = block
        self._record(
            f"register MCP server '{self.config.server_name}' in {path} -> {self.config.omi_dir}"
        )
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, json.dumps(data, indent=2) + "\n")

    def integrate(self) -> None:
        # MCP registration only — no skill / priming / guard for these targets.
        self.register_mcp()


class ClaudeDesktopProvisioner(McpOnlyProvisioner):
    """Wire the Claude Desktop app: the ``omi`` server in its
    ``claude_desktop_config.json`` (``mcpServers`` block, stdio)."""

    AGENT_LABEL = "Claude Desktop"
    INSTALL_HINT = "Install the Claude Desktop app and launch it once, then re-run."
    DONE_MESSAGE = "Done. Restart Claude Desktop to load the OMI memory tools."

    def agent_root(self) -> Path:
        return claude_desktop_dir()

    def config_path(self) -> Path:
        return claude_desktop_config_path()


class KiroProvisioner(McpOnlyProvisioner):
    """Wire Kiro IDE: the ``omi`` server in ``~/.kiro/settings/mcp.json``
    (``mcpServers`` block, stdio)."""

    AGENT_LABEL = "Kiro"
    INSTALL_HINT = "Install Kiro (it creates ~/.kiro on first run), then re-run."
    DONE_MESSAGE = "Done. Restart Kiro (or reconnect MCP) to load the OMI memory tools."

    def agent_root(self) -> Path:
        return kiro_root()

    def config_path(self) -> Path:
        return kiro_config_path()


class VsCodeProvisioner(McpOnlyProvisioner):
    """Wire VS Code's native MCP: the ``omi`` server in the user-level
    ``mcp.json`` (a ``servers`` block with an explicit ``type: stdio``)."""

    AGENT_LABEL = "VS Code"
    INSTALL_HINT = "Install VS Code and launch it once (creates its User dir), then re-run."
    DONE_MESSAGE = "Done. Reload VS Code to load the OMI memory tools (needs MCP/agent mode)."
    BLOCK_KEY = "servers"
    STDIO_TYPE = True

    def agent_root(self) -> Path:
        return vscode_user_dir()

    def config_path(self) -> Path:
        return vscode_config_path()


class AmazonQProvisioner(McpOnlyProvisioner):
    """Wire the Amazon Q Developer CLI/IDE: the ``omi`` server in
    ``~/.aws/amazonq/mcp.json`` (``mcpServers`` block, stdio)."""

    AGENT_LABEL = "Amazon Q"
    INSTALL_HINT = "Install Amazon Q (it creates ~/.aws/amazonq), then re-run."
    DONE_MESSAGE = "Done. Restart Amazon Q to load the OMI memory tools."

    def agent_root(self) -> Path:
        return amazonq_root()

    def config_path(self) -> Path:
        return amazonq_config_path()


# -- diagnose -------------------------------------------------------------------


def _unreadable_config(read: Callable[[], object]) -> str | None:
    """Why *read* cannot read its config (the ``ProvisionError`` text, which names
    the file), or None when it reads fine.

    The ``*_wired`` / ``registered_server`` probes swallow that error and answer
    "not installed", so doctor said "run `omind setup`" for a file setup then
    refuses (#435). Doctor checks this first and reports the file instead.
    """
    try:
        read()
    except ProvisionError as exc:
        return str(exc)
    return None


def _diagnose_agent(
    provisioner: AgentProvisioner, read_config: Callable[[], object] | None = None
) -> list[CheckResult]:
    """The agent-specific doctor checks shared by Hermes and OpenClaw.

    *read_config* reads the config holding the MCP entry; when given, an
    unreadable file is a ``fail`` that names it rather than "not registered"
    (#435).
    """
    config = provisioner.config
    label = provisioner.AGENT_LABEL
    key = label.split()[0].lower()
    results = _diagnose_tools(provisioner.REQUIRED_TOOLS)

    root = provisioner.agent_root()
    if root.is_dir():
        results.append(CheckResult(f"{key}_root", "ok", f"{label} found: {root}"))
    else:
        results.append(
            CheckResult(f"{key}_root", "fail", f"{label} not found: {root} does not exist")
        )

    results.extend(_diagnose_omi_folder(config))

    name = config.server_name
    server = provisioner.registered_server()
    bad = _unreadable_config(read_config) if read_config is not None else None
    if bad is not None:
        results.append(CheckResult(f"{key}_mcp_registration", "fail", bad))
    elif server is None:
        results.append(
            CheckResult(
                f"{key}_mcp_registration",
                "fail",
                f"MCP server '{name}' not in the {label} config "
                f"(run `omind setup --agent {key}`)",
            )
        )
    elif server != provisioner.desired_server_entry():
        results.append(
            CheckResult(
                f"{key}_mcp_registration",
                "warn",
                f"MCP server '{name}' in the {label} config differs from the "
                f"expected wiring (run `omind setup --agent {key}`)",
            )
        )
    else:
        results.append(
            CheckResult(f"{key}_mcp_registration", "ok", f"MCP server '{name}' -> {config.omi_dir}")
        )

    skill = provisioner.skill_dir() / paths.AGENT_SKILL_FILENAME
    if skill.is_file():
        results.append(CheckResult(f"{key}_skill", "ok", f"memory skill installed: {skill}"))
    else:
        results.append(
            CheckResult(
                f"{key}_skill",
                "warn",
                f"memory skill missing: {skill} (run `omind setup --agent {key}`)",
            )
        )
    return results


def diagnose_hermes(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_agent(HermesProvisioner(config=config, log=lambda _msg: None))


def diagnose_openclaw(config: SetupConfig) -> list[CheckResult]:
    prov = OpenClawProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_agent(prov, lambda: prov._read_settings(openclaw_config_path()))
    if prov._retired_guard_present():
        results.append(
            CheckResult(
                "openclaw_guard",
                "fail",
                f"{openclaw_config_path()} still carries omind's retired hooks.agent "
                "guard entry, which OpenClaw rejects (the gateway refuses to start); "
                "run `omind setup --agent openclaw` to remove it",
            )
        )
    else:
        results.append(
            CheckResult(
                "openclaw_guard",
                "ok",
                "no OMI guard for OpenClaw: it has no shell-command hooks "
                "(tool gating is an in-process plugin hook)",
            )
        )
    return results


def diagnose_opencode(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_agent(OpenCodeProvisioner(config=config, log=lambda _msg: None))


def diagnose_codex(config: SetupConfig) -> list[CheckResult]:
    """Codex reads the omi MCP tools directly, with OMI priming from hooks.json
    and the global AGENTS.md bootstrap."""
    prov = CodexProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = codex_config_dir()
    if root.is_dir():
        results.append(CheckResult("codex_root", "ok", f"Codex CLI found: {root}"))
    else:
        results.append(
            CheckResult("codex_root", "fail", f"Codex CLI not found: {root} does not exist")
        )
    results.extend(_diagnose_omi_folder(prov.config))
    if prov._guard_wired():
        results.append(
            CheckResult(
                "codex_guard",
                "ok",
                f"OMI guard wired into {codex_hooks_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "codex_guard",
                "fail",
                "OMI guard not in Codex hooks.json (run `omind setup --agent codex`)",
            )
        )
    if prov._priming_wired():
        results.append(
            CheckResult(
                "codex_priming",
                "ok",
                f"OMI SessionStart priming wired into {codex_hooks_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "codex_priming",
                "fail",
                "OMI SessionStart priming not in Codex hooks.json "
                "(run `omind setup --agent codex`)",
            )
        )
    if prov._accounting_wired():
        results.append(
            CheckResult(
                "codex_accounting",
                "ok",
                f"OMI PostToolUse accounting wired into {codex_hooks_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "codex_accounting",
                "fail",
                "OMI PostToolUse accounting not in Codex hooks.json "
                "(run `omind setup --agent codex`)",
            )
        )
    if prov.bootstrap_installed():
        results.append(
            CheckResult(
                "codex_bootstrap",
                "ok",
                f"OMI bootstrap pointer installed in {codex_agents_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "codex_bootstrap",
                "fail",
                f"OMI bootstrap pointer missing from {codex_agents_path()} "
                "(run `omind setup --agent codex`)",
            )
        )
    skill = codex_skill_dir() / paths.AGENT_SKILL_FILENAME
    if skill.is_file():
        results.append(CheckResult("codex_skill", "ok", f"omind skill installed: {skill}"))
    else:
        results.append(
            CheckResult(
                "codex_skill",
                "warn",
                f"omind skill missing: {skill} (run `omind setup --agent codex`)",
            )
        )
    if prov._hook_trust_installed():
        results.append(
            CheckResult(
                "codex_hook_trust",
                "ok",
                f"persisted trust for omind Codex hooks in {codex_config_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "codex_hook_trust",
                "fail",
                "persisted trust for omind Codex hooks missing "
                "(run `omind setup --agent codex`)",
            )
        )
    name = config.server_name
    entry = prov.registered_mcp_entry()
    if entry is None:
        results.append(
            CheckResult(
                "codex_mcp_registration",
                "fail",
                f"MCP server '{name}' not in Codex's config.toml "
                f"(run `omind setup --agent codex`)",
            )
        )
    elif entry != prov.desired_mcp_entry():
        results.append(
            CheckResult(
                "codex_mcp_registration",
                "warn",
                f"MCP server '{name}' in Codex's config.toml differs from the "
                f"expected wiring (run `omind setup --agent codex`)",
            )
        )
    else:
        results.append(
            CheckResult("codex_mcp_registration", "ok", f"MCP server '{name}' -> {config.omi_dir}")
        )
    return results


def diagnose_gemini(config: SetupConfig) -> list[CheckResult]:
    """Gemini is guard-only here (no MCP/skill), so its doctor checks the
    settings.json ``BeforeTool`` guard wiring rather than MCP registration."""
    prov = GeminiProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = gemini_config_dir()
    if root.is_dir():
        results.append(CheckResult("gemini_root", "ok", f"Gemini CLI found: {root}"))
    else:
        results.append(
            CheckResult("gemini_root", "fail", f"Gemini CLI not found: {root} does not exist")
        )
    results.extend(_diagnose_omi_folder(prov.config))
    bad = _unreadable_config(lambda: prov._read_settings(gemini_settings_path()))
    if bad is not None:
        results.append(CheckResult("gemini_guard", "fail", bad))
    elif prov._guard_wired():
        results.append(
            CheckResult("gemini_guard", "ok", f"OMI guard wired into {gemini_settings_path()}")
        )
    else:
        results.append(
            CheckResult(
                "gemini_guard",
                "fail",
                "OMI guard not in Gemini settings.json (run `omind setup --agent gemini`)",
            )
        )
    return results


def _diagnose_mcp_only(provisioner: McpOnlyProvisioner) -> list[CheckResult]:
    """Doctor checks for an MCP-registration-only target: tools + agent root +
    OMI folder + MCP registration. No skill check (these install none)."""
    config = provisioner.config
    label = provisioner.AGENT_LABEL
    key = config.agent
    results = _diagnose_tools(provisioner.REQUIRED_TOOLS)

    root = provisioner.agent_root()
    if root.is_dir():
        results.append(CheckResult(f"{key}_root", "ok", f"{label} found: {root}"))
    else:
        results.append(
            CheckResult(f"{key}_root", "fail", f"{label} not found: {root} does not exist")
        )

    results.extend(_diagnose_omi_folder(config))

    name = config.server_name
    server = provisioner.registered_server()
    if server is None:
        results.append(
            CheckResult(
                f"{key}_mcp_registration",
                "fail",
                f"MCP server '{name}' not in the {label} config "
                f"(run `omind setup --agent {key}`)",
            )
        )
    elif server != provisioner.desired_server_entry():
        results.append(
            CheckResult(
                f"{key}_mcp_registration",
                "warn",
                f"MCP server '{name}' in the {label} config differs from the "
                f"expected wiring (run `omind setup --agent {key}`)",
            )
        )
    else:
        results.append(
            CheckResult(f"{key}_mcp_registration", "ok", f"MCP server '{name}' -> {config.omi_dir}")
        )
    return results


def diagnose_claude_desktop(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_mcp_only(ClaudeDesktopProvisioner(config=config, log=lambda _msg: None))


def diagnose_kiro(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_mcp_only(KiroProvisioner(config=config, log=lambda _msg: None))


def diagnose_vscode(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_mcp_only(VsCodeProvisioner(config=config, log=lambda _msg: None))


def diagnose_q(config: SetupConfig) -> list[CheckResult]:
    return _diagnose_mcp_only(AmazonQProvisioner(config=config, log=lambda _msg: None))


def diagnose_deepseek(config: SetupConfig) -> list[CheckResult]:
    """Doctor checks for DSH: tools + DSH home + OMI folder + MCP + guard plugin."""
    prov = DeepseekProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)

    root = dsh_home()
    if root.is_dir():
        results.append(CheckResult("deepseek_root", "ok", f"DSH found: {root}"))
    else:
        results.append(
            CheckResult(
                "deepseek_root", "fail",
                f"DSH not found: {root} does not exist (install `npm i -g @deepseek-ai/dsh`)",
            )
        )

    results.extend(_diagnose_omi_folder(config))

    # MCP server + guard plugin in the home-level patch.
    path = dsh_home_patch_path()
    try:
        entries = prov._patch_entries(path)
    except ProvisionError as exc:
        # Doctor never raises on a garbage config (#435): report it instead.
        results.append(CheckResult("deepseek_patch", "fail", str(exc)))
        return results
    mcp_ok = any(isinstance(e, dict) and e.get("id") == "mcp-omi" for e in entries)
    guard_ok = any(isinstance(e, dict) and e.get("id") == "omind-guard" for e in entries)
    plugin_path = dsh_guard_plugin_path()

    if mcp_ok:
        results.append(
            CheckResult("deepseek_mcp_registration", "ok", f"OMI MCP server registered in {path}")
        )
    else:
        results.append(
            CheckResult(
                "deepseek_mcp_registration", "fail",
                f"OMI MCP server not in DSH patch ({path}) (run `omind setup --agent deepseek`)",
            )
        )

    if guard_ok and plugin_path.is_file():
        results.append(
            CheckResult("deepseek_guard", "ok", f"OMI guard plugin wired in {path} ({plugin_path})")
        )
    elif not guard_ok:
        results.append(
            CheckResult(
                "deepseek_guard", "fail",
                f"OMI guard plugin not in DSH patch ({path}) (run `omind setup --agent deepseek`)",
            )
        )
    elif not plugin_path.is_file():
        results.append(
            CheckResult(
                "deepseek_guard", "warn",
                "OMI guard plugin entry present but file missing: "
                f"{plugin_path} (run `omind setup --agent deepseek --force`)",
            )
        )

    skill = prov.skill_dir() / paths.AGENT_SKILL_FILENAME
    if skill.is_file():
        results.append(CheckResult("deepseek_skill", "ok", f"memory skill installed: {skill}"))
    else:
        results.append(
            CheckResult(
                "deepseek_skill", "warn",
                f"memory skill missing: {skill} (run `omind setup --agent deepseek`)",
            )
        )
    return results


def diagnose_goose(config: SetupConfig) -> list[CheckResult]:
    """Doctor for goose: tools + goose config dir + OMI folder + the ``omi``
    extension in config.yaml + the .goosehints priming block. No guard check —
    goose has no blocking hooks (see :class:`GooseProvisioner`)."""
    prov = GooseProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = goose_config_dir()
    if root.is_dir():
        results.append(CheckResult("goose_root", "ok", f"goose found: {root}"))
    else:
        results.append(
            CheckResult("goose_root", "fail", f"goose not found: {root} does not exist")
        )
    results.extend(_diagnose_omi_folder(config))
    name = config.server_name
    server = prov.registered_server()
    if server is None:
        results.append(
            CheckResult(
                "goose_mcp_registration",
                "fail",
                f"extension '{name}' not in goose's config.yaml "
                "(run `omind setup --agent goose`)",
            )
        )
    elif server != prov.desired_server_entry():
        results.append(
            CheckResult(
                "goose_mcp_registration",
                "warn",
                f"extension '{name}' in goose's config.yaml differs from the "
                "expected wiring (run `omind setup --agent goose`)",
            )
        )
    else:
        results.append(
            CheckResult("goose_mcp_registration", "ok", f"extension '{name}' -> {config.omi_dir}")
        )
    if prov.bootstrap_installed():
        results.append(
            CheckResult("goose_priming", "ok", f"OMI priming installed in {goose_hints_path()}")
        )
    else:
        results.append(
            CheckResult(
                "goose_priming",
                "fail",
                f"OMI priming missing from {goose_hints_path()} "
                "(run `omind setup --agent goose`)",
            )
        )
    return results


# -- dispatch -------------------------------------------------------------------

def _hook_commands_in(node: object) -> list[str]:
    """Every ``command`` string in a hook config subtree."""
    if isinstance(node, dict):
        found = [node["command"]] if isinstance(node.get("command"), str) else []
        return found + [c for v in node.values() for c in _hook_commands_in(v)]
    if isinstance(node, list):
        return [c for v in node for c in _hook_commands_in(v)]
    return []


def _only_folder_quoted(commands: list[str], folder: str) -> bool:
    """Whether every ``"…"`` in *commands* is there only for the OMI *folder*.

    A quoted run is the folder's when it is the folder name itself (Poolside's
    ``--folder "My Memory"``) or a path that ends in it under a parent needing
    no quotes (agy's ``--omi-dir "C:\\vault\\My Memory"``).
    """
    for command in commands:
        for run in command.split('"')[1::2]:
            if run == folder:
                continue
            parent = run[: -len(folder)] if run.endswith(folder) else None
            if parent and parent[-1] in "/\\" and not cmd_needs_quotes(parent):
                continue
            return False
    return True


def _go_cmd_quote_check(
    key: str, agent: str, commands: list[str], folder: str
) -> CheckResult | None:
    """A warning when an installed agy/pool hook carries a double quote (#425).

    Both run hooks through Go's ``exec.Command("cmd", "/c", command)``, which
    escapes every inner ``"`` as ``\\"``; cmd.exe cannot read that, so the hook
    fails on every call. Setup only writes one when a path needing quotes has
    no 8.3 short name, so the fix is on the filesystem, not in omind. The OMI
    folder is the exception (#435): Poolside passes it as a bare name, which
    ``GetShortPathNameW`` resolves against the process's working directory, not
    the vault, so setup cannot count on a short name for it. A folder that
    needs quotes is named outright, and leads the message when it is the only
    quoted part: the fix is a plainer folder name.
    """
    broken = [c for c in commands if go_cmd_breaks(c)]
    if not broken:
        return None
    rerun = f"re-run `omind setup --agent {agent}`"
    folder_note = ""
    if cmd_needs_quotes(folder):
        folder_fix = "pick an OMI folder name without spaces or special characters (`--folder`)"
        if _only_folder_quoted(broken, folder):
            return CheckResult(
                key,
                "warn",
                f"{len(broken)} {agent} hook command(s) carry the OMI folder name "
                f"{folder!r} in double quotes, which Go's `cmd /c` escaping breaks, "
                "so those hooks fail, and no 8.3 short name stands in for it: "
                f"{folder_fix}, and {rerun}.",
            )
        folder_note = f" The OMI folder name {folder!r} needs quotes too: {folder_fix}."
    return CheckResult(
        key,
        "warn",
        f"{len(broken)} {agent} hook command(s) contain a double quote, which Go's "
        "`cmd /c` escaping breaks, so those hooks fail: a path with a space or "
        "other special character has no 8.3 short name. Install omind (and the "
        "vault) under a path without spaces, or enable 8.3 names on that volume "
        "(`fsutil 8dot3name set <drive>: 0`, then recreate the directory), and "
        f"{rerun}.{folder_note}",
    )


def diagnose_poolside(config: SetupConfig) -> list[CheckResult]:
    """Doctor for Poolside: the ``mcp_servers`` entry for this vault AND the five
    OMI hook entries under ``hooks`` in the same settings.yaml (#311)."""
    prov = PoolsideProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = poolside_config_dir()
    if root.is_dir():
        results.append(CheckResult("poolside_root", "ok", f"pool CLI found: {root}"))
    else:
        results.append(
            CheckResult("poolside_root", "fail", f"pool CLI not found: {root} does not exist")
        )
    results.extend(_diagnose_omi_folder(prov.config))
    bad = _unreadable_config(prov._read_config)
    if bad is not None:
        results.append(CheckResult("poolside_mcp", "fail", bad))
    elif prov.registered_server() == prov.desired_server_entry():
        results.append(
            CheckResult(
                "poolside_mcp",
                "ok",
                f"omi MCP server wired into {poolside_settings_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "poolside_mcp",
                "fail",
                "omi MCP server not in poolside settings.yaml "
                "(run `omind setup --agent poolside`)",
            )
        )
    if bad is not None:
        # The same unreadable settings.yaml holds the hooks too (#435).
        results.append(CheckResult("poolside_guard", "fail", bad))
    elif prov._hooks_wired():
        results.append(
            CheckResult(
                "poolside_guard",
                "ok",
                f"OMI guard + memory hooks wired into {poolside_settings_path()}",
            )
        )
    else:
        results.append(
            CheckResult(
                "poolside_guard",
                "fail",
                "OMI guard/memory hooks not in poolside settings.yaml "
                "(run `omind setup --agent poolside`)",
            )
        )
    try:
        hooks = prov._read_config().get("hooks")
    except ProvisionError:
        hooks = None
    groups = hooks.values() if isinstance(hooks, dict) else []
    owned = [e for g in groups if isinstance(g, list) for e in g if prov._owned_hook(e)]
    quoted = _go_cmd_quote_check(
        "poolside_cmd_quotes", "poolside", _hook_commands_in(owned), config.folder
    )
    if quoted is not None:
        results.append(quoted)
    return results


def diagnose_agy(config: SetupConfig) -> list[CheckResult]:
    """Doctor checks for Antigravity (agy): tools + root + OMI folder + MCP + hooks +
    skill + bootstrap."""
    prov = AgyProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = prov.agent_root()
    if root.is_dir() or agy_cli_dir().is_dir() or shutil.which("agy") is not None:
        results.append(CheckResult("agy_root", "ok", f"Antigravity found: {root}"))
    else:
        results.append(
            CheckResult(
                "agy_root",
                "fail",
                f"Antigravity config directory not found: {root} does not exist",
            )
        )
    results.extend(_diagnose_omi_folder(config))
    name = config.server_name
    server = prov.registered_server()
    if server is None:
        results.append(
            CheckResult(
                "agy_mcp_registration",
                "fail",
                f"MCP server '{name}' not in {prov.config_path()} (run `omind setup --agent agy`)",
            )
        )
    elif server != prov.desired_server_entry():
        results.append(
            CheckResult(
                "agy_mcp_registration",
                "warn",
                f"MCP server '{name}' in {prov.config_path()} differs from expected wiring "
                f"(run `omind setup --agent agy`)",
            )
        )
    else:
        results.append(
            CheckResult("agy_mcp_registration", "ok", f"MCP server '{name}' -> {config.omi_dir}")
        )
    bad = _unreadable_config(prov._read_hooks)
    if bad is not None:
        results.append(CheckResult("agy_hooks", "fail", bad))
    elif prov._hooks_wired():
        results.append(CheckResult("agy_hooks", "ok", f"OMI hooks wired into {prov.hooks_path()}"))
    else:
        results.append(
            CheckResult(
                "agy_hooks",
                "fail",
                f"OMI hooks missing from {prov.hooks_path()} (run `omind setup --agent agy`)",
            )
        )
    try:
        agy_block = prov._read_hooks().get(AGY_HOOK_NAME)
    except ProvisionError:
        agy_block = None
    quoted = _go_cmd_quote_check(
        "agy_cmd_quotes", "agy", _hook_commands_in(agy_block), config.folder
    )
    if quoted is not None:
        results.append(quoted)
    skill_file = prov.skill_dir() / paths.AGENT_SKILL_FILENAME
    if skill_file.is_file():
        results.append(CheckResult("agy_skill", "ok", f"omind skill found: {skill_file}"))
    else:
        results.append(
            CheckResult(
                "agy_skill",
                "fail",
                f"omind skill missing from {skill_file} (run `omind setup --agent agy`)",
            )
        )
    if prov.bootstrap_installed():
        results.append(
            CheckResult("agy_bootstrap", "ok", f"OMI bootstrap pointer in {prov.agents_path()}")
        )
    else:
        results.append(
            CheckResult(
                "agy_bootstrap",
                "fail",
                f"OMI bootstrap pointer missing from {prov.agents_path()} "
                "(run `omind setup --agent agy`)",
            )
        )
    return results


# -- Grok Build -----------------------------------------------------------------


class GrokProvisioner(AgentProvisioner):
    """Wire Grok Build: the ``omi`` MCP server, guard hooks, skill, and a home rule.

    Grok reads MCP servers from ``[mcp_servers.<name>]`` in ``~/.grok/config.toml``
    and hooks from every JSON file under ``~/.grok/hooks/``. omind owns
    ``hooks/omind.json`` and leaves every other file alone. Grok does not inject
    ``SessionStart`` stdout, and it discards stdout from an allowing
    ``UserPromptSubmit`` hook, so priming is a managed ``~/.grok/rules/omind.md``
    (loaded into the system prompt) plus the packaged skill. That rules file
    names the Dix persona notes. The hooks still run: PreToolUse hard-blocks,
    UserPromptSubmit resets the per-turn gate, and PostToolUse can inject
    ``additionalContext``.
    """

    AGENT_LABEL = "Grok Build"
    INSTALL_HINT = "Install the Grok CLI (`grok`) and launch it once, then re-run."
    DONE_MESSAGE = (
        "Done. Start a new Grok session to load the OMI memory tools, hooks, skill, "
        "and rules."
    )

    def agent_root(self) -> Path:
        return grok_config_dir()

    def skill_dir(self) -> Path:
        return grok_skill_dir()

    def integrate(self) -> None:
        self.register_mcp()
        self.install_hooks()
        self.install_packaged_skill(self.skill_dir())
        self.install_bootstrap()

    def _read_toml_config(self) -> tomlkit.TOMLDocument:
        path = grok_config_path()
        if not path.is_file():
            return tomlkit.document()
        try:
            return tomlkit.parse(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomlkit.exceptions.ParseError) as exc:
            raise ProvisionError(
                f"{path} is not valid TOML ({exc}). Refusing to overwrite it."
            ) from exc

    def desired_mcp_entry(self) -> dict[str, Any]:
        argv = canonical_omind_argv()
        return {
            "command": argv[0],
            "args": [
                *argv[1:],
                "node",
                "--vault",
                str(self.config.vault),
                "--folder",
                self.config.folder,
            ],
        }

    def registered_mcp_entry(self) -> dict[str, Any] | None:
        try:
            doc = self._read_toml_config()
        except ProvisionError:
            return None
        servers = doc.get("mcp_servers")
        entry = servers.get(self.config.server_name) if isinstance(servers, dict) else None
        if not isinstance(entry, dict):
            return None
        return {"command": entry.get("command"), "args": list(entry.get("args") or [])}

    def register_mcp(self) -> None:
        path = grok_config_path()
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            doc = self._read_toml_config()
            desired = self.desired_mcp_entry()
            if self.registered_mcp_entry() == desired and not self.config.force:
                self.log(
                    f"  MCP server '{self.config.server_name}' already points at "
                    f"{self.config.omi_dir}"
                )
                return
            servers = doc.get("mcp_servers")
            if not isinstance(servers, dict):
                servers = tomlkit.table()
                doc["mcp_servers"] = servers
            elif self.config.server_name != LEGACY_SERVER_NAME and LEGACY_SERVER_NAME in servers:
                del servers[LEGACY_SERVER_NAME]
            entry = tomlkit.table()
            entry["command"] = desired["command"]
            entry["args"] = desired["args"]
            servers[self.config.server_name] = entry
            self._record(
                f"register MCP server '{self.config.server_name}' in {path} -> "
                f"{self.config.omi_dir}"
            )
            if not self.config.dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                paths.atomic_write_text(path, tomlkit.dumps(doc))

    def _hook_command(self, event: str) -> str:
        omind = self._omind_cmd()
        omi = self._arg(self.config.omi_dir)
        if event == "PreToolUse":
            body = f"{omind} guard adapter --harness grok --omi-dir {omi}"
        elif event == "UserPromptSubmit":
            body = f"{omind} guard preflight --harness grok --omi-dir {omi}"
        else:
            body = f"{self._omind_hook_command(event)} --harness grok"
        return self._hook_line(body)

    def desired_hooks_document(self) -> dict[str, Any]:
        timeouts = {
            "PreToolUse": 30,
            "UserPromptSubmit": 30,
            "PostToolUse": 30,
            "Stop": 20,
            "SessionStart": 20,
        }
        return {
            "hooks": {
                event: [
                    {
                        "hooks": [
                            {
                                "type": "command",
                                "command": self._hook_command(event),
                                "timeout": timeouts[event],
                            }
                        ]
                    }
                ]
                for event in GROK_HOOK_EVENTS
            }
        }

    def _read_hooks(self) -> dict[str, Any]:
        return self._read_settings(grok_hooks_path())

    def _hooks_wired(self) -> bool:
        try:
            data = self._read_hooks()
        except ProvisionError:
            return False
        return data == self.desired_hooks_document()

    def install_hooks(self) -> None:
        path = grok_hooks_path()
        desired = self.desired_hooks_document()
        # A missing file is {}. Bad JSON or an unreadable file raises, and
        # that error must propagate: treating it as absent would overwrite it.
        current = self._read_hooks()
        if current == desired and not self.config.force:
            self.log(f"  OMI hooks already installed in {path}")
            return
        self._record(f"install OMI hooks in {path}")
        if self.config.dry_run:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with filelock.exclusive(path.with_suffix(path.suffix + ".lock")):
            paths.atomic_write_text(path, json.dumps(desired, indent=2) + "\n")

    def bootstrap_content(self) -> str:
        return seeds.GROK_RULES_TEMPLATE.format(
            vault=self.config.vault,
            folder=self.config.folder,
            omi_dir=self.config.omi_dir,
        ).rstrip() + "\n"

    def bootstrap_installed(self) -> bool:
        path = grok_rules_path()
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return False
        return GROK_BOOTSTRAP_START in text and GROK_BOOTSTRAP_END in text

    def install_bootstrap(self) -> None:
        path = grok_rules_path()
        desired = self.bootstrap_content()
        try:
            current = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            current = ""
        except (OSError, UnicodeDecodeError) as exc:
            raise ProvisionError(
                f"Could not read {path}; refusing to overwrite it."
            ) from exc
        start = current.find(GROK_BOOTSTRAP_START)
        end = current.find(GROK_BOOTSTRAP_END)
        if start >= 0 and end >= start:
            prefix = current[:start].rstrip()
            suffix = current[end + len(GROK_BOOTSTRAP_END) :].lstrip()
            if prefix and suffix:
                updated = f"{prefix}\n\n{desired}\n{suffix}"
            elif prefix:
                updated = f"{prefix}\n\n{desired}"
            elif suffix:
                updated = f"{desired}\n{suffix}"
            else:
                updated = desired
        elif current.strip():
            updated = current.rstrip() + "\n\n" + desired
        else:
            updated = desired
        if updated == current and not self.config.force:
            self.log(f"  OMI bootstrap pointer already in {path}")
            return
        self._record(f"install OMI bootstrap pointer in {path}")
        if not self.config.dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(path, updated)

    def verify(self) -> None:
        if self.config.dry_run:
            return
        if self.registered_mcp_entry() == self.desired_mcp_entry():
            self.log(
                f"  verified: MCP server '{self.config.server_name}' wired into "
                f"{grok_config_path()}"
            )
        else:
            self.log(
                "  NOTE: could not confirm the MCP server in Grok's config.toml; "
                "re-run with --force."
            )
        if self._hooks_wired():
            self.log(f"  verified: OMI hooks installed in {grok_hooks_path()}")
        else:
            self.log("  NOTE: could not confirm the OMI hooks; re-run with --force.")
        skill = self.skill_dir() / paths.AGENT_SKILL_FILENAME
        if skill.is_file():
            self.log(f"  verified: omind skill installed in {skill}")
        else:
            self.log("  NOTE: could not confirm the omind skill; re-run with --force.")
        if self.bootstrap_installed():
            self.log(f"  verified: OMI bootstrap pointer installed in {grok_rules_path()}")
        else:
            self.log("  NOTE: could not confirm the OMI rules pointer; re-run with --force.")


def diagnose_grok(config: SetupConfig) -> list[CheckResult]:
    """Doctor checks for Grok Build: root, OMI folder, MCP, hooks, skill, rules."""
    prov = GrokProvisioner(config=config, log=lambda _msg: None)
    results = _diagnose_tools(prov.REQUIRED_TOOLS)
    root = prov.agent_root()
    if root.is_dir():
        results.append(CheckResult("grok_root", "ok", f"Grok Build found: {root}"))
    else:
        results.append(
            CheckResult(
                "grok_root",
                "fail",
                f"Grok config directory not found: {root} does not exist",
            )
        )
    results.extend(_diagnose_omi_folder(config))
    name = config.server_name
    try:
        entry = prov.registered_mcp_entry()
    except ProvisionError as exc:
        results.append(CheckResult("grok_mcp_registration", "fail", str(exc)))
        entry = None
    if entry is None:
        results.append(
            CheckResult(
                "grok_mcp_registration",
                "fail",
                f"MCP server '{name}' not in {grok_config_path()} "
                "(run `omind setup --agent grok`)",
            )
        )
    elif entry != prov.desired_mcp_entry():
        results.append(
            CheckResult(
                "grok_mcp_registration",
                "warn",
                f"MCP server '{name}' in {grok_config_path()} differs from expected wiring "
                "(run `omind setup --agent grok`)",
            )
        )
    else:
        results.append(
            CheckResult("grok_mcp_registration", "ok", f"MCP server '{name}' -> {config.omi_dir}")
        )
    bad = _unreadable_config(prov._read_hooks)
    if bad is not None:
        results.append(CheckResult("grok_hooks", "fail", bad))
    elif prov._hooks_wired():
        results.append(CheckResult("grok_hooks", "ok", f"OMI hooks wired into {grok_hooks_path()}"))
    else:
        results.append(
            CheckResult(
                "grok_hooks",
                "fail",
                f"OMI hooks missing from {grok_hooks_path()} (run `omind setup --agent grok`)",
            )
        )
    try:
        hook_doc = prov._read_hooks()
    except ProvisionError:
        hook_doc = None
    quoted = _go_cmd_quote_check(
        "grok_cmd_quotes", "grok", _hook_commands_in(hook_doc), config.folder
    )
    if quoted is not None:
        results.append(quoted)
    skill_file = prov.skill_dir() / paths.AGENT_SKILL_FILENAME
    if skill_file.is_file():
        results.append(CheckResult("grok_skill", "ok", f"omind skill found: {skill_file}"))
    else:
        results.append(
            CheckResult(
                "grok_skill",
                "fail",
                f"omind skill missing from {skill_file} (run `omind setup --agent grok`)",
            )
        )
    if prov.bootstrap_installed():
        results.append(
            CheckResult("grok_bootstrap", "ok", f"OMI bootstrap pointer in {grok_rules_path()}")
        )
    else:
        results.append(
            CheckResult(
                "grok_bootstrap",
                "fail",
                f"OMI bootstrap pointer missing from {grok_rules_path()} "
                "(run `omind setup --agent grok`)",
            )
        )
    return results


PROVISIONERS: dict[str, type[Provisioner]] = {
    "claude": Provisioner,
    "hermes": HermesProvisioner,
    "openclaw": OpenClawProvisioner,
    "opencode": OpenCodeProvisioner,
    "codex": CodexProvisioner,
    "gemini": GeminiProvisioner,
    "claude-desktop": ClaudeDesktopProvisioner,
    "kiro": KiroProvisioner,
    "vscode": VsCodeProvisioner,
    "q": AmazonQProvisioner,
    "deepseek": DeepseekProvisioner,
    "poolside": PoolsideProvisioner,
    "goose": GooseProvisioner,
    "agy": AgyProvisioner,
    "antigravity": AgyProvisioner,
    "grok": GrokProvisioner,
}

DIAGNOSERS = {
    "claude": diagnose,
    "hermes": diagnose_hermes,
    "openclaw": diagnose_openclaw,
    "opencode": diagnose_opencode,
    "codex": diagnose_codex,
    "gemini": diagnose_gemini,
    "claude-desktop": diagnose_claude_desktop,
    "kiro": diagnose_kiro,
    "vscode": diagnose_vscode,
    "q": diagnose_q,
    "deepseek": diagnose_deepseek,
    "poolside": diagnose_poolside,
    "goose": diagnose_goose,
    "agy": diagnose_agy,
    "antigravity": diagnose_agy,
    "grok": diagnose_grok,
}

AGENT_CHOICES = tuple(PROVISIONERS)


def run_setup_for(config: SetupConfig, log: Logger = print) -> list[str]:
    """Run the provisioner for ``config.agent`` (claude, hermes, openclaw, opencode,
    codex, gemini, deepseek, poolside, goose, agy, grok, claude-desktop, kiro, vscode, q)."""
    return PROVISIONERS[config.agent](config=config, log=log).run()


def diagnose_for(config: SetupConfig) -> list[CheckResult]:
    """The doctor checks for ``config.agent``."""
    return DIAGNOSERS[config.agent](config)

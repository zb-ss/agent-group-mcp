"""Codex CLI.

MCP servers are TOML tables in the repo's `.codex/config.toml`; hooks live
in `.codex/hooks.json`. Hooks follow the standard contract and fire on
`UserPromptSubmit` and `Stop`.

Three things shape this adapter:

  * Python can read TOML but not write it, so our server table sits between
    two marker comments and only that span is ever rewritten. A table named
    `agent-bus` outside the markers is somebody else's and stays untouched.
  * Codex starts MCP servers with a minimal environment, so the variables a
    second session needs are listed in `env_vars` to be passed through.
    AGENT_BUS_SPAWN_TOKEN is what links a spawned session to its spawn record.
  * Codex asks the user to approve each hook and ties the approval to the
    hook's definition. The hook commands therefore carry no agent name —
    the hook finds its agent from the payload's `cwd` — and come out
    identical in every repo.

Its hooks follow the standard contract with one trap: stdout that starts
with `[` or `{` is parsed as JSON, and a hook whose output fails to parse
is discarded. Context for the prompt therefore goes out as JSON, never as
the plain text other clients take.

An idle Codex session is woken from the sender's side: `codex queue`
adds a message to a thread, and a running Codex starts a turn with it
within seconds. The thread id is the hook payload's `session_id`; the
hooks record it with the executable that runs the session (`routes`).
The queued text only starts the turn — the prompt hook then adds the
mail, as on any other turn. MCP servers do not receive that thread id at
startup: Codex supplies `_meta.threadId` on tool calls. Each server gets
a separate address, bound to its thread on the first call. Hooks use the
payload's session_id (or CODEX_THREAD_ID) to find that address.
"""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

from .. import settings
from . import base
from .base import UnreadableConfigError, WiringState, WiringStatus

CLIENT_ID = "codex"
# Shells/hooks receive the environment variable; MCP tool calls carry
# threadId in _meta (sessionId changes when a conversation is resumed).
SESSION_KEY_ENV = "CODEX_THREAD_ID"
SESSION_KEY_META = "threadId"
# The prompt a woken Codex session starts its turn with; the mail itself
# follows from the prompt hook.
QUEUE_NOTICE = "[agent-bus] New mail from peers has arrived; it is shown below."

HOOK_EVENTS = (
    ("UserPromptSubmit", "hook-user-prompt"),
    ("Stop", "hook-stop"),
)
PASSED_THROUGH_ENV = (
    "AGENT_BUS_SESSION", "AGENT_BUS_SPAWN_TOKEN", "AGENT_BUS_AUTHORITY_TOKEN", "AGENT_BUS_INSTANCE",
    "AGENT_BUS_DB", "AGENT_BUS_AUDIT_LOG",
)

# Where Codex keeps its per-user config; it honours this variable itself.
CODEX_HOME_ENV = "CODEX_HOME"

BLOCK_START = "# >>> agent-bus: managed by `agent-bus init`, regenerated on every run >>>"
BLOCK_END = "# <<< agent-bus <<<"


class CodexHookDialect(base.StandardHookDialect):
    def prompt_output(self, context: str | None) -> str:
        if not context:
            return ""
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": context,
            }
        }) + "\n"


def queue_command(*, thread: str, executable: str | None) -> list[str]:
    """The command that starts a turn in Codex thread `thread`: with the
    executable the session runs, while it is still there."""
    recorded = executable if executable and os.path.isfile(executable) else None
    program = settings.codex_bin() or recorded or "codex"
    return [program, "queue", "--thread", thread, "--message", QUEUE_NOTICE]


def _toml_string(value: str) -> str:
    # a JSON string literal is a valid TOML basic string
    return json.dumps(value, ensure_ascii=False)


def _server_block(*, name: str, repo: Path, bin_path: str) -> str:
    env_vars = ", ".join(_toml_string(v) for v in PASSED_THROUGH_ENV)
    return "\n".join([
        BLOCK_START,
        f"[mcp_servers.{base.SERVER_KEY}]",
        f"command = {_toml_string(bin_path)}",
        'args = ["serve"]',
        f"env_vars = [{env_vars}]",
        "",
        f"[mcp_servers.{base.SERVER_KEY}.env]",
        f"AGENT_BUS_NAME = {_toml_string(name)}",
        f"AGENT_BUS_REPO = {_toml_string(str(repo))}",
        BLOCK_END,
    ]) + "\n"


def _read_text(path: Path) -> str:
    return base.read_config_text(path) if path.exists() else ""


def _parse(path: Path, text: str) -> dict:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise UnreadableConfigError(path, f"not valid TOML ({e})") from None


def _server_table(config: dict) -> dict | None:
    servers = config.get("mcp_servers")
    table = servers.get(base.SERVER_KEY) if isinstance(servers, dict) else None
    return table if isinstance(table, dict) else None


def _has_block(text: str) -> bool:
    return BLOCK_START in text and BLOCK_END in text


def _check_markers(path: Path, text: str) -> None:
    """Our block must appear exactly once, opened before it is closed.

    Anything else — a stray marker from a hand edit, a merge, a copy-paste
    or an interrupted write — makes "the span between the markers" mean
    something we cannot guess, and replacing it would delete whatever the
    user put in between.
    """
    starts, ends = text.count(BLOCK_START), text.count(BLOCK_END)
    if (starts, ends) == (0, 0):
        return
    if starts != 1 or ends != 1 or text.index(BLOCK_START) > text.index(BLOCK_END):
        raise UnreadableConfigError(
            path,
            f"its agent-bus markers are not a single well-formed block "
            f"({starts} start, {ends} end). Tidy them up by hand, or delete "
            f"both marker lines and the table between them, then re-run init",
        )


def _without_block(text: str) -> str:
    """`text` with our managed span removed. Assumes `_check_markers` passed."""
    if not _has_block(text):
        return text
    before, _, rest = text.partition(BLOCK_START)
    _, _, after = rest.partition(BLOCK_END)
    return before + after.removeprefix("\n")


def _splice(text: str, block: str) -> str:
    """`text` with our block replaced in place, or appended."""
    if _has_block(text):
        before, _, rest = text.partition(BLOCK_START)
        _, _, after = rest.partition(BLOCK_END)
        return before + block + after.removeprefix("\n")
    if text and not text.endswith("\n"):
        text += "\n"
    return text + ("\n" if text else "") + block


def user_config_path() -> Path:
    home = os.environ.get(CODEX_HOME_ENV, "").strip()
    return (Path(home).expanduser() if home else Path.home() / ".codex") / "config.toml"


def user_level_server() -> bool:
    """Whether the user's own Codex config declares an agent-bus MCP server.
    Read-only and forgiving: a missing, unreadable or malformed file is "no"."""
    try:
        config = tomllib.loads(user_config_path().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return _server_table(config) is not None


class CodexWiring:
    client_id = CLIENT_ID
    limitations = (
        "Codex reads a repo's .codex/ files only once the project is trusted, "
        "and runs each hook only after you approve it under /hooks.",
    )

    @staticmethod
    def wired_for_user() -> bool:
        """Codex is usually wired once per user, not per repo."""
        return user_level_server()

    def files(self, repo: Path) -> list[Path]:
        return [repo / ".codex" / "config.toml", repo / ".codex" / "hooks.json"]

    def inspect(self, repo: Path) -> WiringState:
        config_path, hooks_path = self.files(repo)
        try:
            text = _read_text(config_path)
            _check_markers(config_path, text)
            table = _server_table(_parse(config_path, text))
            # a table of ours lives inside our markers; one that survives
            # their removal is the user's, even if our block is there too
            theirs = _server_table(_parse(config_path, _without_block(text)))
            base.load_json_object(hooks_path)
        except UnreadableConfigError:
            return WiringState(WiringStatus.UNREADABLE)
        if table is None:
            return WiringState(WiringStatus.ABSENT)
        env = table.get("env")
        name = env.get("AGENT_BUS_NAME") if isinstance(env, dict) else None
        if _has_block(text) and theirs is None:
            return WiringState(WiringStatus.MANAGED, name)
        return WiringState(WiringStatus.HANDWRITTEN, name, can_force=False)

    def apply(self, repo: Path, *, name: str, bin_path: str) -> None:
        config_path, hooks_path = self.files(repo)
        # work everything out before writing anything: never half-wire a repo
        new_config = self._new_config(config_path, name=name, repo=repo, bin_path=bin_path)
        hooks = base.load_json_object(hooks_path)
        self._merge_hooks(hooks, bin_path=bin_path)

        base.write_config_text(config_path, new_config)
        base.write_json_object(hooks_path, hooks)

    @staticmethod
    def _new_config(path: Path, *, name: str, repo: Path, bin_path: str) -> str:
        text = _read_text(path)
        _check_markers(path, text)
        if _server_table(_parse(path, _without_block(text))) is not None:
            raise UnreadableConfigError(
                path, f"has its own [mcp_servers.{base.SERVER_KEY}] table; remove it "
                "or set AGENT_BUS_NAME there yourself"
            )
        new_text = _splice(text, _server_block(name=name, repo=repo, bin_path=bin_path))
        # the block is text, the file is the user's: prove the result still
        # parses and says what we meant before it replaces anything
        table = _server_table(_parse(path, new_text))
        if not table or table.get("env", {}).get("AGENT_BUS_NAME") != name:
            raise UnreadableConfigError(path, "could not add the agent-bus server table")
        return new_text

    @staticmethod
    def _merge_hooks(data: dict, *, bin_path: str) -> None:
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = {}
        for event, subcommand in HOOK_EVENTS:
            groups = hooks.get(event)
            if not isinstance(groups, list):
                groups = []
            kept = [g for g in groups if CLIENT_ID not in base.group_owners(g)]
            kept.append({"hooks": [{
                "type": "command",
                "command": base.hook_command(
                    name=None, bin_path=bin_path, subcommand=subcommand, client=CLIENT_ID,
                ),
            }]})
            hooks[event] = kept
        data["hooks"] = hooks

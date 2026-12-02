"""Prod an idle dispatcher whose dispatch mail stays unread.

The rule: fail closed. The only text ever typed is the constant below, never
task text, config text or message text. It is typed only when the dispatcher's
window is the only one of its name with a single pane, the client's own
process runs in it and the pane's last lines show the client's idle, empty
prompt. Pane text is never returned, logged or stored: it only meets the
pattern. A window somebody is looking at is fine: the line is typed at an
empty prompt.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import tmux
from ..commands import Runner
from . import windows

NUDGE_LINE = "agent-bus: unread dispatch mail; read your inbox."


def _result(row: Any, result: str, reason: str | None = None) -> dict:
    out = {"session": row.name, "window": row.tmux_window, "result": result}
    if reason:
        out["reason"] = reason
    return out


def nudge(row: Any, *, cfg: Mapping, run: Runner) -> dict:
    """`nudged`, or `kept` with the reason nothing was typed."""
    template = cfg["spawn"]["clients"].get(row.client) or {}
    idle = template.get("idle_prompt")
    if not idle:
        return _result(row, "kept", f"no idle prompt pattern for {row.client}")
    if not (row.tmux_session and row.tmux_window):
        return _result(row, "kept", "no tmux window recorded")
    common = {"tmux_bin": cfg["spawn"]["tmux_bin"], "timeout": cfg["spawn"]["tmux_timeout_seconds"],
              "run": run}
    try:
        found = tmux.windows(row.tmux_session, row.tmux_window, **common)
        reason = windows.window_reason(found, allow_attached=True)
        if reason:
            return _result(row, "kept", reason)
        if not windows.prompt_is_idle(found[0].id, idle, **common):
            return _result(row, "kept", "the prompt is not idle or holds input")
        command = template.get("command")
        tmux.send_line(
            found[0].id, NUDGE_LINE,
            client=command[0] if isinstance(command, list) and command else "",
            process_name=template.get("process_name") or None, **common,
        )
    except tmux.TmuxError as exc:
        return _result(row, "kept", type(exc).__name__)
    return _result(row, "nudged")

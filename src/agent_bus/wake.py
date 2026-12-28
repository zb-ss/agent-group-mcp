"""Push-style wake-on-send.

When a peer sends a message, the bus looks up the recipient's wake
command (if any) and fires it as a detached fire-and-forget subprocess.
The wake command is whatever the user's setup makes feasible:

  - emacs/vterm:    emacsclient -e "(with-current-buffer ...)"
  - desktop:        notify-send agent-bus "$AGENT_BUS_BODY_PREVIEW"
  - tmux:           tmux send-keys -t main:agents.0 "check inbox" Enter
  - screen:         screen -S agent -X stuff "check inbox\\n"
  - anything else:  webhook curl, custom script, ntfy push…

Design constraints:
  - Generic MCP, no Claude-Code-only features. The wake fires from the
    sender's MCP server process (or from `agent-bus send` in a shell)
    regardless of which client the *recipient* uses.
  - Opt-in per agent. No wake.json entry → no command runs, and the
    client's native wake (`watch.py`, `push.py`) is used where it has
    one. An entry — a command, or `false` — overrides native wake for
    that agent. An entry keyed by a bare repo name covers every agent in
    that repo that has no entry of its own.
  - Latency-sensitive: subprocess.Popen returns immediately, so the
    sender never blocks on the recipient's wake. The command's exit status
    is collected in the background (`reap`), so it does not stay defunct.

The wake command is invoked through `/bin/sh -c`, so any shell features
work. The full message body goes on stdin as JSON; a 200-char preview
plus the routing metadata go on environment variables for ergonomic
templates. Wake commands run as the local user — treat wake.json as
sensitive in the same way you'd treat ~/.bashrc.

If a wake fires (or fails to fire), the audit log records an `op="wake"`
row alongside the `send` rows, so every push attempt is traceable.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

from . import identity
from .paths import db_path, ensure_parents

WAKE_CONFIG_FILENAME = "wake.json"
BODY_PREVIEW_LIMIT = 200


def wake_config_path() -> Path:
    """Lives alongside the bus.db so test fixtures pick up the override
    via AGENT_BUS_DB automatically."""
    return db_path().parent / WAKE_CONFIG_FILENAME


def load_wake_config(*, path: Path | None = None) -> dict[str, Any]:
    """Parse wake.json. Returns {} on any failure (missing, malformed,
    permission denied) — wake is opt-in and a broken config should not
    break the bus."""
    p = path or wake_config_path()
    if not p.exists():
        return {}
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def save_wake_config(cfg: dict[str, Any], *, path: Path | None = None) -> None:
    p = path or wake_config_path()
    ensure_parents(p)
    p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _resolve_command(entry: Any) -> str | None:
    """A wake.json value may be a plain command string, a dict with a
    `command` field (and optional metadata for future use), or null/false
    to explicitly disable. Anything else is ignored."""
    if entry is None or entry is False:
        return None
    if isinstance(entry, str):
        return entry.strip() or None
    if isinstance(entry, dict):
        cmd = entry.get("command")
        if isinstance(cmd, str) and cmd.strip():
            return cmd.strip()
    return None


def wake_command(
    config: dict[str, Any], agent: str, group: str | None = None
) -> tuple[str | None, str]:
    """Find the command that wakes `agent`: its own entry, else — for a
    session — its client's, else its repo's.

    Returns ``(command, status)``; the command is None when the status is
    ``"no-config"`` or ``"disabled"``. The most specific entry always wins,
    so disabling one client does not fall back to the repo-wide command.
    """
    parsed = identity.parse_or_none(agent)
    client_address = parsed.client_address if parsed and parsed.is_session else None
    for key in (agent, client_address, group):
        if key is None or key not in config:
            continue
        cmd = _resolve_command(config[key])
        return (cmd, "configured") if cmd else (None, "disabled")
    return None, "no-config"


def fire_wake(
    agent: str,
    *,
    from_agent: str,
    to_agent: str,
    body: str,
    thread_id: str,
    message_id: str,
    config: dict[str, Any] | None = None,
    group: str | None = None,
) -> tuple[bool, str]:
    """Look up `agent` (then its `group`) in wake.json and run the command.

    Returns ``(fired, status)``:
      - ``(False, "no-config")``  : neither the agent nor its repo has an entry
      - ``(False, "disabled")``   : entry is explicitly null/false/empty
      - ``(True,  "fired:OK")``   : subprocess launched
      - ``(False, "fired:ERR…")`` : Popen raised before launch

    Note: ``"fired:OK"`` only means the process was launched, not that
    the wake command succeeded. The send does not wait for the exit
    code — that would defeat the fire-and-forget contract — and nothing
    looks at it (`reap` only collects it). Callers can inspect the audit
    log to confirm wakes were attempted; debugging a wake command's
    output is the user's job (we redirect stdout/stderr to /dev/null
    on purpose so a slow or noisy wake never floods the MCP transport).
    """
    cfg = config if config is not None else load_wake_config()
    cmd, status = wake_command(cfg, agent, group)
    if cmd is None:
        return False, status

    env = os.environ.copy()
    env.update(
        {
            "AGENT_BUS_FROM": from_agent,
            "AGENT_BUS_TO": to_agent,
            "AGENT_BUS_THREAD_ID": thread_id,
            "AGENT_BUS_MESSAGE_ID": message_id,
            "AGENT_BUS_BODY_PREVIEW": body[:BODY_PREVIEW_LIMIT],
        }
    )
    payload = json.dumps(
        {
            "from": from_agent,
            "to": to_agent,
            "thread_id": thread_id,
            "message_id": message_id,
            "body": body,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    try:
        proc = subprocess.Popen(
            cmd,
            shell=True,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,  # detach from agent-bus's process group
        )
    except (OSError, ValueError) as e:
        return False, f"fired:ERR:{type(e).__name__}"

    # Hand the payload over without ever waiting on the child. A wake
    # command that does not read stdin — `notify-send`, `tmux send-keys` —
    # fills the pipe buffer, and a plain blocking write would then stall the
    # sender for as long as that process lives. A non-blocking write puts in
    # what fits and drops the rest; the routing metadata is on the
    # environment anyway, so a truncated body only costs a command that
    # bothers to read it a longer preview.
    _hand_over_payload(proc, payload)
    reap(proc)  # only now: until here proc.stdin is this thread's
    return True, "fired:OK"


def reap(proc: subprocess.Popen) -> None:
    """Collect the command's exit status when it ends, so a long-lived
    sender (the MCP server) is not left with a defunct child. On a thread of
    its own, and a daemon one: a send never waits for the command, and
    neither does a sender that is exiting."""
    try:
        threading.Thread(target=proc.wait, name="agent-bus-reap", daemon=True).start()
    except RuntimeError:
        pass  # no thread to spare: the child is left as before, the command did start


def _hand_over_payload(proc: subprocess.Popen, payload: bytes) -> None:
    if proc.stdin is None:
        return
    try:
        os.set_blocking(proc.stdin.fileno(), False)
    except (OSError, ValueError):
        pass
    try:
        proc.stdin.write(payload)
    except (BlockingIOError, BrokenPipeError, OSError, ValueError):
        pass  # the child is slow, gone, or not listening — not our problem
    finally:
        try:
            proc.stdin.close()
        except (BlockingIOError, BrokenPipeError, OSError, ValueError):
            pass

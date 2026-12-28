"""Hook handlers: surface pending mail at the two turn boundaries.

Exposed as `agent-bus hook-user-prompt` (before the model sees a prompt)
and `agent-bus hook-stop` (when the agent is about to stop). Whose inbox to
drain comes from `resolution.resolve` — $AGENT_BUS_NAME, or `--client` plus
the repo the hook payload reports — narrowed to the session this hook runs
for (`sessions.SessionRegistry.for_hook`). A hook that cannot tell which
session it belongs to drains only the address the client's sessions share,
never another session's own mail. What to print is the client's business
(`clients.hook_dialect`); draining and formatting are shared. Each delivered
message gets a sibling `deliver` audit row so the log shows the hook path.

For a client whose idle sessions are woken by their sender (Codex, agy),
the hooks also keep that session's wake route current: busy from the start
of a turn, idle once it ends with nothing to act on (`routes.py`). agy's
sender also needs credentials that agy gives only to its agent: the
prompt hook asks the agent once to run `agent-bus wake-register`
(`run_wake_register`), which keeps them for senders.
"""

from __future__ import annotations

import os
import re
import select
import shlex
import sqlite3
import sys
import time
from dataclasses import dataclass
from typing import Iterable, Mapping, TextIO

from . import authority, clients, identity, procs, push, push_credentials, resolution, settings
from .clients.base import HookDialect
from .identity import KIND_BROADCAST, KIND_GROUP
from .init_cmd import detect_agent_bus_bin
from .procs import Proc
from .routes import WakeRoutes
from .sessions import SessionRegistry
from . import storage as storage_mod
from .storage import Message, Storage


def read_payload(stdin: TextIO) -> dict:
    """Consume the hook payload. Always read it, even when the name comes
    from the environment, so the client's pipe never blocks."""
    try:
        return resolution.parse_hook_payload(_read_available(stdin))
    except Exception:
        # Hook input is best-effort; never block on a bad pipe.
        return {}


def _read_available(stdin: TextIO) -> str:
    """Whatever payload is actually coming, and never more than a moment's wait.

    A hook runs inside the agent's turn: a client waits for it before making
    its next model request. Reading to end-of-input is therefore only safe
    when end-of-input is certain to arrive. It is not when the hook inherited
    a terminal, which never sends one, and not when it inherited a pipe the
    client keeps open — either way `read()` would hold the turn open forever.

    So: nothing at all from a terminal, and otherwise only what arrives
    within `settings.hook_payload_timeout_seconds()`. Losing a slow payload
    costs at worst the repo hint, which resolution recovers from the working
    directory; hanging the agent costs the whole session.
    """
    try:
        if stdin.isatty():
            return ""
    except (AttributeError, ValueError, OSError):
        pass

    fd = None
    if os.name == "posix":  # select() on a pipe is POSIX-only
        try:
            fd = stdin.fileno()
        except (AttributeError, ValueError, OSError):
            fd = None
    if fd is None:
        return stdin.read()  # an in-memory stream, as the tests use

    deadline = time.monotonic() + settings.hook_payload_timeout_seconds()
    chunks: list[bytes] = []
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            ready, _, _ = select.select([fd], [], [], remaining)
        except (OSError, ValueError):
            break
        if not ready:
            break  # nobody is writing; take what we have
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break  # end of input, the normal case
        chunks.append(chunk)
    return b"".join(chunks).decode("utf-8", "replace")


def _client_of(name: str | None) -> str | None:
    parsed = identity.parse_or_none(name) if name else None
    return parsed.client if parsed else None


def _identify(
    store: Storage, payload: dict, client: str | None, actor: str | None = None,
    *, ancestry: list[Proc] | None = None,
) -> tuple[str | None, HookDialect]:
    """(agent name, dialect). The name is None when this client has no
    agent in the payload's repo — a user-wide hook firing in a repo that is
    not on the bus, which is not an error. `actor` names the agent outright
    and skips resolution."""
    if actor:
        return actor, clients.hook_dialect(client or _client_of(actor))
    name, dialect = resolve_agent(store, payload, client)
    if name is None:
        return None, dialect
    return session_of(
        store, name, payload, dialect, ancestry=ancestry, follow_switch=True
    ), dialect


@dataclass(frozen=True)
class _Turn:
    """One hook run: who it is for, and what the client said about it."""

    name: str | None
    dialect: HookDialect
    payload: dict
    client: str | None
    # this process's ancestry, looked up only for a client whose sessions
    # are woken by their sender (see `_note_route`)
    ancestry: list[Proc] | None


def _wake_for_late_mail(store: Storage, turn: _Turn) -> None:
    """Mail sent between this hook's drain and its marking the session
    idle found the session busy, so nobody queued a turn for it. Queue
    one now; a sender that saw the session idle already has, and then
    this finds the route taken."""
    if turn.ancestry is None or turn.name is None:
        return
    thread = turn.dialect.session_from_payload(turn.payload)
    try:
        if not thread or not store.pending_count(agent=turn.name, actionable_only=True):
            return
        routes = WakeRoutes(store)
        mine = tuple(
            r for r in routes.covering([turn.name])[turn.name] if r.route_key == thread
        )
        if mine:
            fired, status = push.push_wake(routes, turn.name, mine)
            if fired or status.startswith("fired:"):
                push.audit_push(turn.name, status, note="mail arrived as the turn ended")
    except sqlite3.Error as e:
        sys.stderr.write(f"agent-bus hook: could not wake this session for late mail: {e}\n")


def _begin(
    store: Storage, stdin: TextIO | None, client: str | None, actor: str | None
) -> _Turn:
    payload = read_payload(stdin or sys.stdin)
    client_id = (
        client or os.environ.get(resolution.CLIENT_ENV)
        or _client_of(actor or os.environ.get(resolution.NAME_ENV))
    )
    pushed_to = clients.can_push(client_id) and settings.native_wake_enabled()
    ancestry = procs.ancestry() if pushed_to else None
    name, dialect = _identify(store, payload, client, actor, ancestry=ancestry)
    return _Turn(name, dialect, payload, client_id, ancestry)


def _note_route(store: Storage, turn: _Turn, *, busy: bool) -> None:
    """For a client whose idle sessions the sender wakes: how to reach
    this session, and whether it is busy now. Best-effort — a hook that
    has delivered its mail must not fail over bookkeeping."""
    if turn.ancestry is None or turn.name is None or turn.client is None:
        return
    thread = turn.dialect.session_from_payload(turn.payload)
    if not thread:
        return
    owner = procs.client_of(turn.ancestry)
    try:
        WakeRoutes(store).note_push(
            route_key=thread, client=turn.client, address=turn.name, owner=owner,
            command=procs.executable(owner.pid) if owner else None, busy=busy,
        )
    except sqlite3.Error as e:
        sys.stderr.write(f"agent-bus hook: could not record how to wake this session: {e}\n")


def _note_state(
    store: Storage, turn: _Turn, state: str, *, keep_done: bool = False
) -> None:
    """Report what this session is doing. Only a session address is
    written: a state on the shared client address would be wrong.
    Best-effort, like `_note_route`."""
    if turn.name is None:
        return
    parsed = identity.parse_or_none(turn.name)
    if parsed is None or not parsed.is_session:
        return
    try:
        store.set_state(turn.name, state, keep_done=keep_done)
    except sqlite3.Error as e:
        sys.stderr.write(f"agent-bus hook: could not record this session's state: {e}\n")


def _registration_request(turn: _Turn) -> str | None:
    """For a client that gives the credentials to wake a session only to
    its agent's commands (agy): what to ask the agent so that it registers
    them — once per conversation and client process, with a different text
    after a restart. Best-effort, like `_note_route`."""
    registration = clients.push_registration(turn.client)
    if registration is None or turn.ancestry is None or turn.name is None:
        return None
    thread = turn.dialect.session_from_payload(turn.payload)
    if not thread:
        return None
    try:
        asked = push_credentials.request_once(thread, procs.client_of(turn.ancestry))
        if asked is None:
            return None
    except OSError as e:
        sys.stderr.write(f"agent-bus hook: could not ask for the wake registration: {e}\n")
        return None
    command = f"{shlex.quote(_own_command())} wake-register --client {turn.client}"
    again = asked == push_credentials.ASK_AGAIN
    request = registration.request_again if again else registration.request
    return request.format(command=command)


def _own_command() -> str:
    """This agent-bus, by the path the client runs its hooks with: the
    same command in every repo, so that allowing it once allows it
    everywhere."""
    argv0 = sys.argv[0] if sys.argv else ""
    if os.path.isabs(argv0) and os.path.basename(argv0) == "agent-bus":
        return argv0
    return detect_agent_bus_bin()


def resolve_agent(
    store: Storage, payload: dict, client: str | None
) -> tuple[str | None, HookDialect]:
    """(agent name, dialect) for the payload's repo, before narrowing it
    to the session the hook runs for (`session_of`)."""
    client = client or os.environ.get(resolution.CLIENT_ENV)
    explicit = os.environ.get(resolution.NAME_ENV)
    dialect = clients.hook_dialect(client or _client_of(explicit))
    try:
        who = resolution.resolve(
            storage=store,
            client=client,
            repo_hint=dialect.repo_from_payload(payload),
            registered_only=True,
        )
    except resolution.IdentityError as e:
        sys.stderr.write(f"agent-bus hook: {e}\n")
        raise SystemExit(2) from None
    return (who.name if who else None), dialect


def session_of(
    store: Storage, name: str, payload: dict, dialect: HookDialect,
    *, ancestry: list[Proc] | None = None, follow_switch: bool = False,
) -> str:
    """The session address this hook runs for, when this one can be told;
    otherwise the client address all its sessions share. Never a session
    address merely asked for (`AGENT_BUS_SESSION`): another session may
    hold it. `ancestry` saves looking this process's up again.

    `follow_switch` is for a fresh hook run, whose payload names the
    conversation the client is in now; a caller that holds an older
    payload must leave it off."""
    parsed = identity.parse_or_none(name)
    if not settings.sessions_enabled() or parsed is None or parsed.client_address is None:
        return name
    reported = dialect.session_from_payload(payload)
    key = reported or clients.session_key(parsed.client, os.environ)
    registry = SessionRegistry(store)
    if follow_switch and reported and clients.switches_in_process(parsed.client):
        ancestry = procs.ancestry() if ancestry is None else ancestry
        _follow_switch(registry, parsed.client_address, reported, ancestry)
    found = registry.for_hook(
        parsed.client_address, session_key=key, ancestry=ancestry
    )
    return found or parsed.client_address


def _follow_switch(
    registry: SessionRegistry, client_address: str, reported: str, ancestry: list[Proc]
) -> None:
    """The client moved to another conversation without restarting
    (/resume, /clear): its session row follows. Best-effort, like
    `_note_route`; never raises."""
    try:
        registry.rekey(client_address, reported, ancestry=ancestry)
    except (sqlite3.Error, OSError) as e:
        sys.stderr.write(
            f"agent-bus hook: could not record this session's new conversation id: {e}\n"
        )


GROUP_LEGEND = (
    "(A message to everyone in a repo is handled by the first agent there "
    "to see it. You saw these first, so they are yours.)"
)
FYI_HEADER = (
    "For your information only — a repo-mate already has these; act only "
    "if one concerns your own work:"
)


def _audience(m: Message, reader: str) -> str:
    if m.kind == KIND_GROUP:
        return f" to everyone in {authority.header_field(m.addressed_to)}"
    if m.kind == KIND_BROADCAST:
        return " to everyone on the bus"
    parsed = identity.parse_or_none(reader)
    if parsed is not None and parsed.is_session and m.to_agent == parsed.client_address:
        return f" to any {authority.header_field(m.to_agent)} session"
    return ""


UNVERIFIED_MARK = "[unverified: not the dispatcher]"


# Every break str.splitlines recognises (plus \r\n as one).
_LINE_BREAK = re.compile("\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029]")


def _format_message(m: Message, reader: str, reserved: frozenset[str] = frozenset()) -> str:
    # Only the stored column earns the mark; every typed part is scrubbed.
    mark = f" {authority.VERIFIED_MARK}" if m.authority == authority.ROLE_DISPATCHER else ""
    if m.authority is None and m.from_agent in reserved:
        mark = f" {UNVERIFIED_MARK}"
    # Continuation lines are indented so no body line can look like a header.
    body = _LINE_BREAK.sub("\n  | ", authority.scrub(m.body))
    return (
        f"- from {authority.header_field(m.from_agent)}{mark}{_audience(m, reader)} "
        f"at {m.sent_at} (thread {authority.header_field(m.thread_id)}): {body}"
    )


def format_messages(
    msgs: Iterable[Message], reader: str, reserved: frozenset[str] = frozenset()
) -> str:
    """Messages the reader must handle first, then the ones a repo-mate
    already claimed."""
    mine: list[Message] = []
    taken: list[Message] = []
    for m in msgs:
        (taken if m.is_claimed_by_other(reader) else mine).append(m)

    lines = [_format_message(m, reader, reserved) for m in mine]
    if any(m.kind == KIND_GROUP for m in mine):
        lines.append(GROUP_LEGEND)
    if any(m.authority == authority.ROLE_DISPATCHER for m in mine):
        lines.append(authority.LEGEND)
    if taken:
        lines.append(FYI_HEADER)
        lines.extend(
            f"{_format_message(m, reader, reserved)} [already picked up by {m.claimed_by}]"
            for m in taken
        )
    return "\n".join(lines)


def drain(store: Storage, name: str, *, actionable_only: bool = False) -> list[Message]:
    # a hook firing is a sign of life: some clients never call an MCP tool
    # between turns, and fan-out skips agents that look long gone
    store.touch_agent(name)
    return store.read_inbox(
        agent=name, mark_read=True, actor=name, also_deliver=True,
        actionable_only=actionable_only,
    )


def run_hook_user_prompt(
    *,
    storage: Storage | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    actor: str | None = None,
    client: str | None = None,
) -> int:
    """Surface pending peer messages as extra context for the next turn.

    Exit code is always 0 — this hook must never block a user submission.
    """
    store = storage or Storage()
    out = stdout or sys.stdout
    turn = _begin(store, stdin, client, actor)
    name = turn.name
    # busy before the drain: mail sent after it reaches this turn's end,
    # rather than queueing another turn
    _note_route(store, turn, busy=True)
    _note_state(store, turn, storage_mod.STATE_WORKING)

    msgs = drain(store, name) if name else []
    context = None
    if msgs:
        header = f"[agent-bus] {len(msgs)} new message(s) since last turn:"
        context = header + "\n" + format_messages(msgs, name, store.authority_addresses())
    request = _registration_request(turn)
    if request:
        context = f"{context}\n\n{request}" if context else request
    out.write(turn.dialect.prompt_output(context))
    out.flush()
    return 0


def run_hook_stop(
    *,
    storage: Storage | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    actor: str | None = None,
    client: str | None = None,
) -> int:
    """Keep the agent going if it has mail it must act on.

    Nothing to act on → the client is told to stop normally (for most
    clients: no output at all). Otherwise the messages become the reason
    the turn stays open.
    """
    store = storage or Storage()
    out = stdout or sys.stdout
    turn = _begin(store, stdin, client, actor)
    name = turn.name

    # only what this agent must act on: a copy a repo-mate already claimed
    # must not keep a second agent's turn open
    msgs = drain(store, name, actionable_only=True) if name else []
    reason = None
    if msgs:
        reason = (
            "Pending messages from peers — handle them before stopping:\n"
            + format_messages(msgs, name, store.authority_addresses())
        )
    out.write(turn.dialect.stop_output(reason))
    out.flush()
    # the turn goes on when there was mail; otherwise the session is idle
    _note_route(store, turn, busy=reason is not None)
    if reason is None:
        _note_state(store, turn, storage_mod.STATE_WAITING, keep_done=True)
        _wake_for_late_mail(store, turn)
    return 0


def run_wake_register(
    *,
    storage: Storage | None = None,
    env: Mapping[str, str] | None = None,
    stdout: TextIO | None = None,
    client: str | None = None,
) -> int:
    """`agent-bus wake-register`, run by the agent itself when the prompt
    hook asks it to: keep the credentials its client gives only to the
    agent's commands, so that senders can wake the session
    (`push_credentials.py`). Prints nothing secret.

    Exit code 0 also when there is nothing to keep (the session is not on
    the bus, native wake is off); 1 when the credentials are missing from
    the environment; 2 for a client that needs no registration.
    """
    out = stdout or sys.stdout
    env = os.environ if env is None else env
    client = client or env.get(resolution.CLIENT_ENV)
    registration = clients.push_registration(client)
    if registration is None:
        out.write(f"agent-bus: {client or 'this client'} needs no wake registration.\n")
        return 2
    credentials = registration.from_env(env)
    if credentials is None:
        out.write(
            "agent-bus: nothing to register here: run this as a shell command "
            "of the agent itself.\n"
        )
        return 1
    if not settings.native_wake_enabled():
        out.write(f"agent-bus: native wake is off ({settings.NATIVE_WAKE_ENV}); nothing kept.\n")
        return 0
    try:
        route = WakeRoutes(storage or Storage()).get(credentials.thread)
        if route is None or route.client != client:
            out.write("agent-bus: this session is not on the bus; nothing kept.\n")
            return 0
        push_credentials.register(
            credentials.thread, route.process, credentials.endpoint, credentials.secret
        )
    except (OSError, sqlite3.Error) as e:
        out.write(f"agent-bus: could not keep the wake registration: {e}\n")
        return 1
    out.write(
        f"agent-bus: registered for as long as this {client} process runs. "
        "Nothing else to do; carry on. Run this again only when a new agent-bus "
        "request asks for it.\n"
    )
    return 0

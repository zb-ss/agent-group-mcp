"""`agent-bus` command-line entrypoint.

Every subcommand talks directly to the SQLite store and the audit log —
no MCP round trip. That keeps the human first-class even when no Claude
session is running, and means humans can use the bus from any shell.

Identity for `send`/`chat` defaults to $AGENT_BUS_NAME, then "human".
The same identity is upserted into the agents table so peers can target
the human directly.

All "human-readable" subcommands (`inbox`, `agents`, `tail`, `status`) use the
shared formatting helpers in `formatting.py` so colors and column widths
stay consistent between the CLI and the chat TUI. Add `--json` to any
of them to get the raw machine-readable shape (stable across releases).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import __version__, audit
from . import clients
from . import config
from . import formatting as fmt
from . import identity
from . import init_cmd
from . import repo_identity
from . import resolution
from . import settings
from . import spawn
from . import status
from . import wake
from .migrations import SchemaTooNewError
from .paths import audit_path
from .clients.base import UnreadableConfigError
from .sessions import SessionRegistry
from .storage import BROADCAST, KIND_SESSION, Storage, UnknownRecipientError
from .watch import WAKE_EXIT_CODE

NAME_COL = 18
TARGET_COL = 18
EXIT_SCHEMA_TOO_NEW = 3


def _human_identity(explicit: str | None) -> str:
    return explicit or os.environ.get("AGENT_BUS_NAME") or "human"


def _register_speaker(store: Storage, name: str) -> None:
    """Put whoever is speaking on the roster without moving anyone.

    $AGENT_BUS_REPO describes $AGENT_BUS_NAME and nobody else, so it is only
    authoritative when we speak as that name. Speaking as any other name
    (`--name`) registers it if it is new and otherwise leaves its repo alone.
    """
    env_repo = os.environ.get("AGENT_BUS_REPO")
    if env_repo and name == os.environ.get("AGENT_BUS_NAME"):
        store.upsert_agent(name, env_repo)
        return
    store.ensure_agent(name, str(Path.cwd()))


def _emit(fragments: list[fmt.Fragment]) -> None:
    sys.stdout.write(fmt.render_plain(fragments) + "\n")


# --------------------------- subcommand handlers ---------------------------


def cmd_send(args: argparse.Namespace) -> int:
    store = Storage()
    speaker = _human_identity(args.name)
    _register_speaker(store, speaker)

    target = args.to or BROADCAST
    body = args.body
    try:
        result = store.send_message(
            from_agent=speaker,
            to=target,
            body=body,
            thread_id=args.thread,
            actor=speaker,
            authority_token=os.environ.get(resolution.AUTHORITY_TOKEN_ENV) or None,
        )
    except UnknownRecipientError as e:
        sys.stderr.write(f"agent-bus: {e}\n")
        return 1
    if args.json:
        sys.stdout.write(json.dumps(result) + "\n")
        return 0

    sent_at = result.get("sent_at", "")
    thread = result.get("thread_id")
    recipients = result.get("recipients", [])
    if not recipients:
        sys.stdout.write("(nobody to deliver to — message dropped)\n")
        return 0
    target_label = fmt.fan_out_label(target, result["kind"], len(recipients))

    _emit(
        fmt.fragments_for_message(
            sent_at=sent_at,
            from_agent=speaker,
            to_agent=target_label,
            body=body,
            thread_id=thread,
            name_col=NAME_COL,
            target_col=TARGET_COL,
            show_thread=True,
        )
    )
    return 0


def cmd_inbox(args: argparse.Namespace) -> int:
    store = Storage()
    name = args.name or os.environ.get("AGENT_BUS_NAME") or "human"
    msgs = store.read_inbox(
        agent=name,
        mark_read=not args.peek,
        limit=args.limit,
        actor=name,
    )
    if args.json:
        sys.stdout.write(json.dumps([m.to_dict() for m in msgs]) + "\n")
        return 0
    if not msgs:
        sys.stdout.write(f"(no messages for {name})\n")
        return 0
    width = fmt.terminal_width()
    if args.short:
        for m in msgs:
            _emit(
                fmt.fragments_for_message(
                    sent_at=m.sent_at,
                    from_agent=m.from_agent,
                    to_agent=m.to_agent,
                    body=m.body,
                    thread_id=m.thread_id,
                    name_col=NAME_COL,
                    target_col=TARGET_COL,
                    show_thread=True,
                )
            )
        return 0
    for m in msgs:
        for line in fmt.fragments_for_message_block(
            sent_at=m.sent_at,
            from_agent=m.from_agent,
            to_agent=m.to_agent,
            body=m.body,
            thread_id=m.thread_id,
            width=width,
        ):
            _emit(line)
    return 0


def cmd_agents(args: argparse.Namespace) -> int:
    store = Storage()
    rows = store.list_agents_with_counts()
    live = SessionRegistry(store).live_names()
    if args.json:
        out = []
        for a, c in rows:
            row = a.to_dict(pending_count=c)
            row["live"] = (a.name in live) if a.kind == KIND_SESSION else None
            out.append(row)
        sys.stdout.write(json.dumps(out) + "\n")
        return 0
    if not rows:
        sys.stdout.write("(no agents registered yet)\n")
        return 0
    # sessions sit four columns in, so leave room for them
    name_col = max(NAME_COL, max(len(a.name) for a, _ in rows) + 4)
    by_group: dict[str, list] = {}
    for agent, count in rows:
        by_group.setdefault(agent.group, []).append((agent, count))
    for group, members in by_group.items():
        (first, _count), *rest = members
        if not rest and first.name == group:
            _emit(_agent_line(first, _count, name_col=name_col, show_repo=True))
            continue
        agents = sum(1 for a, _ in members if a.kind != KIND_SESSION)
        _emit([
            (f"class:agent-{fmt.safe_class(group)}", group.ljust(name_col)),
            ("", "  "),
            ("class:system", f"repo={first.repo_path}"),
            ("", "  "),
            ("class:ts", f"{agents} agents" if agents != 1 else "1 agent"),
        ])
        for agent, count in members:
            if agent.kind == KIND_SESSION:
                state = "running" if agent.name in live else "ended"
                _emit(_agent_line(
                    agent, count, name_col=name_col, show_repo=False, indent=4,
                    state=state,
                ))
            else:
                _emit(_agent_line(agent, count, name_col=name_col, show_repo=False, indent=2))
    return 0


def _agent_line(
    agent, count: int, *, name_col: int, show_repo: bool, indent: int = 0,
    state: str | None = None,
) -> list[fmt.Fragment]:
    line: list[fmt.Fragment] = [
        ("", " " * indent),
        (f"class:agent-{fmt.safe_class(agent.name)}", agent.name.ljust(name_col - indent)),
    ]
    if show_repo:
        line += [("", "  "), ("class:system", f"repo={agent.repo_path}")]
    if state is not None:
        line += [("", "  "), ("class:system" if state == "running" else "class:ts", state)]
    line += [
        ("", "  "),
        ("class:ts", f"seen {fmt.humanize_relative(agent.last_seen)}"),
        ("", "  "),
        ("class:thread" if count == 0 else "class:op-send", f"pending={count}"),
    ]
    if agent.topic:
        line += [("", "  "), ("class:system", agent.topic)]
    return line


def _audit_render_line(row: dict) -> str:
    return fmt.render_plain(fmt.fragments_for_audit_row(row, name_col=NAME_COL))


def _audit_render_block(row: dict) -> str:
    """Multi-line render of an audit row including the full body preview."""
    body = row.get("body_preview") or ""
    thread_id = row.get("thread_id")
    from_agent = row.get("from") or row.get("actor") or "?"
    to_agent = row.get("to") or "*"
    sent_at = row.get("ts") or ""
    op = row.get("op", "?")
    width = fmt.terminal_width()
    out: list[str] = []
    # header is the same one-liner, minus the body
    header_frags = fmt.fragments_for_audit_row({**row, "body_preview": ""}, name_col=NAME_COL)
    out.append(fmt.render_plain(header_frags).rstrip())
    for body_line in fmt.wrap_body(body, width=width):
        out.append(body_line)
    return "\n".join(out)


def cmd_tail(args: argparse.Namespace) -> int:
    log = audit_path()
    if not args.follow:
        rows = audit.tail(limit=args.limit)
        if args.json:
            for r in rows:
                sys.stdout.write(json.dumps(r) + "\n")
        elif args.full:
            for r in rows:
                sys.stdout.write(_audit_render_block(r) + "\n")
        else:
            for r in rows:
                sys.stdout.write(_audit_render_line(r) + "\n")
        return 0

    # follow mode: print last N, then stream new lines as they arrive.
    def _emit_line(raw: str) -> None:
        raw = raw.rstrip("\n")
        if not raw:
            return
        if args.json:
            sys.stdout.write(raw + "\n")
            return
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            sys.stdout.write(raw + "\n")
            return
        if args.full:
            sys.stdout.write(_audit_render_block(row) + "\n")
        else:
            sys.stdout.write(_audit_render_line(row) + "\n")

    if log.exists():
        with log.open("r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        for line in lines[-args.limit :]:
            _emit_line(line)
        sys.stdout.flush()

    last_size = log.stat().st_size if log.exists() else 0
    last_inode = log.stat().st_ino if log.exists() else None
    try:
        while True:
            time.sleep(0.2)
            if not log.exists():
                last_size = 0
                last_inode = None
                continue
            st = log.stat()
            if last_inode is not None and st.st_ino != last_inode:
                last_size = 0
            last_inode = st.st_ino
            if st.st_size < last_size:
                last_size = 0
            if st.st_size > last_size:
                with log.open("r", encoding="utf-8", errors="replace") as f:
                    f.seek(last_size)
                    chunk = f.read()
                    last_size = st.st_size
                for line in chunk.splitlines():
                    _emit_line(line)
                sys.stdout.flush()
    except KeyboardInterrupt:
        return 0


def cmd_forget(args: argparse.Namespace) -> int:
    store = Storage()
    name = args.name
    if args.group:
        removed = store.forget_group(name)
        if not removed:
            sys.stdout.write(f"(no agents in a repo named {name!r} on the roster)\n")
            return 0
        sys.stdout.write(f"forgot {len(removed)} agent(s): {', '.join(removed)}\n")
        return 0

    pending = store.pending_count(agent=name)
    ok = store.forget_agent(name)
    if not ok:
        members = [a.name for a in store.list_agents() if a.group == name]
        if members:
            sys.stdout.write(
                f"{name!r} is a repo with {len(members)} agent(s): "
                f"{', '.join(members)}. Forget one by its full name, or all "
                f"of them with `agent-bus forget --group {name}`.\n"
            )
            return 1
        sys.stdout.write(f"(no agent named {name!r} on the roster)\n")
        return 0
    sys.stdout.write(f"forgot agent {name!r}. ")
    if pending > 0:
        sys.stdout.write(
            f"{pending} undelivered message(s) remain in the DB; "
            f"they will be delivered if {name!r} reconnects.\n"
        )
    else:
        sys.stdout.write("no undelivered messages.\n")
    return 0


def _parse_clients(raw: str | None) -> list[str]:
    """`--clients a,b` as a list, checked against what init can wire."""
    if not raw:
        return list(init_cmd.DEFAULT_CLIENTS)
    wanted = [c.strip() for c in raw.split(",") if c.strip()]
    known = clients.wirable_clients()
    unknown = [c for c in wanted if c not in known]
    if unknown or not wanted:
        raise ValueError(
            f"unknown client(s): {', '.join(unknown) or '(none given)'}. "
            f"init can wire: {', '.join(known)}"
        )
    return list(dict.fromkeys(wanted))


def _plan_as_json(plan: init_cmd.InitPlan) -> dict:
    return {
        "repo": str(plan.repo),
        "name": plan.name,
        "action": plan.action.value,
        "previous_name": plan.previous_name,
        "notes": plan.notes,
        "clients": [
            {
                "client": c.client,
                "name": plan.agent_name(c.client) if plan.name else None,
                "action": c.action.value,
                "previous_name": c.previous_name,
            }
            for c in plan.clients
        ],
    }


def _print_plan_table(plans: list[init_cmd.InitPlan]) -> None:
    width_name = max((len(p.name) for p in plans if p.name), default=8)
    width_name = max(width_name, 8)
    width_action = max(len(a.value) for a in init_cmd.Action)
    for p in plans:
        repo_short = str(p.repo)
        try:
            repo_short = "~/" + str(p.repo.relative_to(Path.home()))
        except ValueError:
            pass
        wired = ",".join(c.client for c in p.clients if c.is_change)
        line = (
            f"  {p.action.value:<{width_action}}  "
            f"{p.name:<{width_name}}  {repo_short}"
        )
        if wired:
            line += f"   [{wired}]"
        if p.notes:
            line += f"   ({'; '.join(p.notes)})"
        sys.stdout.write(line + "\n")


def cmd_init(args: argparse.Namespace) -> int:
    """Wire each requested MCP client into one or many repos."""
    paths = [Path(p) for p in (args.paths or [Path.cwd()])]
    bin_path = init_cmd.detect_agent_bus_bin(args.bin_path)

    if args.name and (args.scan or len(paths) != 1):
        sys.stderr.write(
            "--name only applies to single-repo init "
            "(omit --scan and pass exactly one path)\n"
        )
        return 2
    try:
        client_ids = _parse_clients(args.clients)
    except ValueError as e:
        sys.stderr.write(f"agent-bus: {e}\n")
        return 2

    store = Storage()
    plans = init_cmd.plan_for_paths(
        paths,
        scan=args.scan,
        prefix=args.prefix,
        override=args.name,
        force=args.force,
        bin_path=bin_path,
        client_ids=client_ids,
        storage=store,
    )

    if args.json:
        sys.stdout.write(json.dumps([_plan_as_json(p) for p in plans], indent=2) + "\n")
        return 0

    if not plans:
        sys.stdout.write("(no repos found)\n")
        return 0

    _print_plan_table(plans)
    counts = init_cmd.summarise(plans)
    changes = [p for p in plans if p.is_change]
    sys.stdout.write(
        f"\n{len(plans)} repo(s) scanned · clients={','.join(client_ids)} · "
        f"write={counts['write']} refresh={counts['refresh']} "
        f"renamed={counts['rename']} "
        f"handwritten-skip={counts['skip-handwritten']} "
        f"unreadable-skip={counts['skip-unreadable']} "
        f"ignored={counts['skip-ignored']} "
        f"not-repo={counts['skip-not-repo']}\n"
    )

    # Single-repo init writes immediately; --scan needs --apply.
    is_bulk = args.scan or len(paths) != 1
    will_apply = args.apply or not is_bulk

    if not changes:
        sys.stdout.write("nothing to do.\n")
        return 0

    if not will_apply:
        sys.stdout.write(
            f"\nDRY RUN. Re-run with --apply to write changes "
            f"({len(changes)} repo(s) will be modified).\n"
        )
        return 0

    written, failed = [], []
    for p in changes:
        try:
            init_cmd.apply_plan(p, bin_path=bin_path, storage=store)
        except UnreadableConfigError as e:
            # one repo's surprising config must not abandon the rest half-done
            failed.append((p, e))
        else:
            written.append(p)
    sys.stdout.write(f"\nApplied to {len(written)} repo(s).\n")
    for plan, error in failed:
        sys.stderr.write(f"agent-bus: skipped {plan.repo} — {error}\n")
    for client_id in client_ids:
        for limitation in clients.wiring(client_id).limitations:
            sys.stdout.write(f"note ({client_id}): {limitation}\n")
    return 1 if failed else 0


def cmd_config(args: argparse.Namespace) -> int:
    cfg_path = config.config_path()
    try:
        effective = config.load()
    except config.ConfigError as exc:
        sys.stdout.write(f"{exc}\n")
        return 1
    exists = cfg_path.exists()
    if args.json:
        payload = {"path": str(cfg_path), "exists": exists, "config": effective}
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        return 0
    sys.stdout.write(f"# {cfg_path} ({'present' if exists else 'not present, defaults in effect'})\n")
    sys.stdout.write(json.dumps(effective, indent=2) + "\n")
    return 0


def cmd_wake_config(args: argparse.Namespace) -> int:
    action = args.action
    cfg_path = wake.wake_config_path()

    if action == "show":
        cfg = wake.load_wake_config()
        if args.json:
            sys.stdout.write(json.dumps(cfg, indent=2) + "\n")
            return 0
        if not cfg:
            sys.stdout.write(f"(no wake commands configured — {cfg_path} does not exist)\n")
            return 0
        sys.stdout.write(f"# {cfg_path}\n")
        repos = {a.group for a in Storage().list_agents() if a.client}
        for name, entry in cfg.items():
            cmd = entry if isinstance(entry, str) else (entry.get("command") if isinstance(entry, dict) else None)
            cmd_repr = cmd if cmd else "(disabled)"
            scope = "  # every agent in the repo without its own entry" if name in repos else ""
            sys.stdout.write(f"{name:<24} {cmd_repr}{scope}\n")
        return 0

    if action == "set":
        if not args.name or not args.command:
            sys.stdout.write("usage: agent-bus wake-config set NAME COMMAND\n")
            return 2
        cfg = wake.load_wake_config()
        cfg[args.name] = args.command
        wake.save_wake_config(cfg)
        sys.stdout.write(f"wake command set for {args.name!r} → {args.command}\n")
        return 0

    if action == "clear":
        if not args.name:
            sys.stdout.write("usage: agent-bus wake-config clear NAME\n")
            return 2
        cfg = wake.load_wake_config()
        if args.name not in cfg:
            sys.stdout.write(f"(no wake command for {args.name!r})\n")
            return 0
        del cfg[args.name]
        wake.save_wake_config(cfg)
        sys.stdout.write(f"cleared wake command for {args.name!r}\n")
        return 0

    if action == "test":
        if not args.name:
            sys.stdout.write("usage: agent-bus wake-config test NAME\n")
            return 2
        parsed = identity.parse_or_none(args.name)
        fired, status = wake.fire_wake(
            args.name,
            from_agent="wake-config-test",
            to_agent=args.name,
            body="agent-bus wake test — if you see something happen, the wake command worked.",
            thread_id="test-thread",
            message_id="test-message",
            # an agent without an entry of its own falls back to its repo's
            group=parsed.group if parsed and parsed.client else None,
        )
        sys.stdout.write(f"{args.name}: fired={fired}, status={status}\n")
        return 0 if fired else 1

    sys.stdout.write(f"unknown wake-config action: {action!r}\n")
    return 2


def _spawn_failure(
    message: str, hint: str | None, code: int, notes: list[str] | None = None
) -> int:
    for note in notes or []:
        sys.stderr.write(f"agent-bus: note: {note}\n")
    sys.stderr.write(f"agent-bus: {message}\n")
    if hint:
        sys.stdout.write(hint + "\n")
    return code


def cmd_spawn(args: argparse.Namespace) -> int:
    try:
        cfg = config.load()
        request = spawn.SpawnRequest(
            repo=args.repo,
            client=args.client,
            name=args.name,
            prompt_file=Path(args.prompt_file),
            model=args.model,
            worktree=args.worktree,
            clone=args.clone,
            remote=not args.no_remote,
            dry_run=args.dry_run,
        )
        result = spawn.spawn(request, storage=Storage(), cfg=cfg)
    except config.ConfigError as e:
        return _spawn_failure(str(e), None, 1, getattr(e, "notes", None))
    except spawn.SpawnError as e:
        return _spawn_failure(str(e), e.hint, e.exit_code, e.notes)
    for note in result.notes:
        sys.stderr.write(f"agent-bus: note: {note}\n")
    if args.json:
        sys.stdout.write(json.dumps(result.to_dict(), indent=2) + "\n")
        return 0
    where = f"tmux {result.tmux_session}:{result.tmux_window} ({result.work_dir})"
    if result.launched:
        sys.stdout.write(f"launched {result.name} in {where}\n")
        sys.stdout.write(f"attach: tmux attach -t {result.tmux_session}\n")
    else:
        sys.stdout.write(f"would launch {result.name} in {where}\n{result.command}\n")
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    try:
        cfg = config.load()
        store = Storage()
        record = store.get_spawn(args.address)
        if record is None:
            sys.stderr.write(f"agent-bus: {args.address} is not a spawned session\n")
            return 1
        found = spawn.find_resumable(
            record.client,
            cfg=cfg,
            clone=Path(record.repo_path),
            work_dir=Path(record.work_dir),
            label=record.tmux_window,
            title=record.session_title,
        )
        if found is None:
            sys.stderr.write(
                f"agent-bus: no resumable {record.client} session found for {args.address}\n"
            )
            return 1
        request = spawn.ResumeRequest(
            address=args.address,
            client=record.client,
            label=record.tmux_window,
            title=record.session_title,
            work_dir=Path(record.work_dir),
            repo_path=Path(record.repo_path),
            prompt_file=Path(args.prompt_file),
            session_id=found.session_id,
            model=args.model or record.model,
            remote=not args.no_remote,
            dry_run=args.dry_run,
        )
        result = spawn.resume(request, storage=store, cfg=cfg)
    except config.ConfigError as e:
        return _spawn_failure(str(e), None, 1, getattr(e, "notes", None))
    except spawn.SpawnError as e:
        return _spawn_failure(str(e), e.hint, e.exit_code, e.notes)
    for note in result.notes:
        sys.stderr.write(f"agent-bus: note: {note}\n")
    if args.json:
        sys.stdout.write(json.dumps(result.to_dict(), indent=2) + "\n")
        return 0
    where = f"tmux {result.tmux_session}:{result.tmux_window} ({result.work_dir})"
    if result.launched:
        sys.stdout.write(f"launched {result.name} in {where}\n")
        sys.stdout.write(f"attach: tmux attach -t {result.tmux_session}\n")
    else:
        sys.stdout.write(f"would launch {result.name} in {where}\n{result.command}\n")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    try:
        cfg = config.load()
    except config.ConfigError as e:
        # a broken optional file must not hide the roster
        sys.stderr.write(f"agent-bus: warning: {e}; using default settings\n")
        cfg = config.defaults()
    store = Storage()
    try:
        repo_identity.refresh_missing(
            store, cfg["repos"], budget_seconds=cfg["repos"]["status_budget_seconds"]
        )
    except (OSError, subprocess.SubprocessError):
        pass
    rows = status.collect(
        store,
        grace_seconds=cfg["spawn"]["startup_grace_seconds"],
        include_ended=args.all,
        hide_done_after_seconds=cfg["status"]["hide_done_after_seconds"],
    )
    if args.json:
        clients = cfg["spawn"]["clients"]
        out = [
            {**r.to_dict(), "resume": None if r.live else status.resume_line(r, clients)}
            for r in rows
        ]
        sys.stdout.write(json.dumps(out, indent=2) + "\n")
        return 0
    if not rows:
        sys.stdout.write("(no sessions running)\n")
        return 0
    for line in status.fragments(rows, cfg["spawn"]["clients"]):
        _emit(line)
    return 0


def cmd_chat(args: argparse.Namespace) -> int:
    from .chat_tui import main as chat_main

    return chat_main(name=args.name, repo_path=args.repo)


def cmd_hook_stop(args: argparse.Namespace) -> int:
    from .hooks import run_hook_stop

    return run_hook_stop(client=args.client)


def cmd_hook_user_prompt(args: argparse.Namespace) -> int:
    from .hooks import run_hook_user_prompt

    return run_hook_user_prompt(client=args.client)


def cmd_wake_register(args: argparse.Namespace) -> int:
    from .hooks import run_wake_register

    return run_wake_register(client=args.client)


def cmd_hook_watch(args: argparse.Namespace) -> int:
    from .watch import run_hook_watch

    return run_hook_watch(
        client=args.client, max_seconds=args.max_seconds, handle_signals=True
    )


def cmd_serve(args: argparse.Namespace) -> int:  # pragma: no cover
    from .server import main as server_main

    server_main(client=args.client)
    return 0


# --------------------------- argparse wiring -------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agent-bus",
        description=(
            "Local multi-agent message bus. Tools talk over MCP; the CLI "
            "talks directly to the SQLite store + audit log."
        ),
        epilog=(
            "This list shows top-level commands only. Run `agent-bus COMMAND --help` "
            "for a command's options and subcommands: `agent-bus dispatch --help` "
            "lists reply drafts, messages, incidents and the decision log."
        ),
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"agent-bus {__version__}",
        help="Print the installed version and exit.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    # send
    s = sub.add_parser("send", help="Send a message (default: broadcast)")
    s.add_argument("body", help="Message text.")
    s.add_argument("--to", help="Recipient name. Default '*' (broadcast).")
    s.add_argument("--thread", help="Continue an existing thread by ID.")
    s.add_argument("--name", help="Identity to send as. Default env or 'human'.")
    s.add_argument("--json", action="store_true", help="Emit JSON result.")
    s.set_defaults(func=cmd_send)

    # inbox
    s = sub.add_parser("inbox", help="Read this agent's unread messages.")
    s.add_argument("--name", help="Whose inbox to read. Default env or 'human'.")
    s.add_argument(
        "--limit", type=int, default=50, metavar="N", help="Read at most N messages (default 50)."
    )
    s.add_argument("--peek", action="store_true", help="Don't mark messages read.")
    s.add_argument(
        "--short",
        action="store_true",
        help="One-line summaries (truncates long bodies) instead of full text.",
    )
    s.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    s.set_defaults(func=cmd_inbox)

    # agents
    s = sub.add_parser("agents", help="List registered agents.")
    s.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    s.set_defaults(func=cmd_agents)

    # forget
    s = sub.add_parser(
        "forget",
        help="Remove an agent from the roster. Message history is preserved.",
    )
    s.add_argument("name", help="Agent name to remove from the roster.")
    s.add_argument(
        "--group",
        action="store_true",
        help="Treat NAME as a repo and forget every agent in it.",
    )
    s.set_defaults(func=cmd_forget)

    # tail
    s = sub.add_parser("tail", help="Tail the audit log (one-line summaries).")
    s.add_argument("-f", "--follow", action="store_true", help="Stream new rows live.")
    s.add_argument(
        "--limit", type=int, default=50, metavar="N", help="Show the newest N rows (default 50)."
    )
    s.add_argument(
        "--full",
        action="store_true",
        help="Wrap full body preview on multiple lines under each header.",
    )
    s.add_argument("--json", action="store_true", help="Emit raw JSON rows.")
    s.set_defaults(func=cmd_tail)

    # init
    s = sub.add_parser(
        "init",
        help="Wire agent-bus into one or many repos, once per MCP client.",
        description=(
            "Single-repo (no --scan): writes immediately. "
            "Bulk (--scan): dry-run by default; pass --apply to commit. "
            "Per-repo overrides: drop a `.agent-bus-name` file with the "
            "desired name, or `.agent-bus-ignore` to opt the repo out."
        ),
    )
    s.add_argument(
        "paths",
        nargs="*",
        help="Repo paths (or roots to scan with --scan). Default: current directory.",
    )
    s.add_argument(
        "--scan",
        action="store_true",
        help="Treat paths as parents; walk them for git repos and init each.",
    )
    s.add_argument(
        "--apply",
        action="store_true",
        help="Required to actually write when scanning. Single-repo writes immediately.",
    )
    s.add_argument(
        "--force",
        action="store_true",
        help="Overwrite hand-written `mcpServers.agent-bus` entries (default: skip).",
    )
    s.add_argument(
        "--prefix",
        help="Slug prefix prepended to every derived name.",
    )
    s.add_argument(
        "--name",
        help="Explicit group name for the repo (single-repo init only). "
             "Each client is wired as <name>/<client>.",
    )
    s.add_argument(
        "--clients",
        help="Comma-separated MCP clients to wire "
             f"({', '.join(clients.wirable_clients())}). Default: "
             f"{','.join(init_cmd.DEFAULT_CLIENTS)}.",
    )
    s.add_argument(
        "--bin-path",
        help="Absolute path to the `agent-bus` binary written into the configs. "
             "Default: $AGENT_BUS_BIN, or `which agent-bus`, or 'agent-bus'.",
    )
    s.add_argument(
        "--json",
        action="store_true",
        help="Emit the plan as JSON (no apply).",
    )
    s.set_defaults(func=cmd_init)

    # config
    s = sub.add_parser(
        "config",
        help="Show the effective config.json (shipped defaults merged with your file).",
    )
    s.add_argument("action", choices=("show",), help="show: print the effective config.")
    s.add_argument("--json", action="store_true", help="Emit JSON.")
    s.set_defaults(func=cmd_config)

    # wake-config
    s = sub.add_parser(
        "wake-config",
        help="View or edit per-agent wake commands fired on new mail.",
    )
    s.add_argument(
        "action",
        choices=("show", "set", "clear", "test"),
        help="show: list; set: assign a command; clear: remove; test: fire it now.",
    )
    s.add_argument("name", nargs="?", help="Agent name (required for set/clear/test).")
    s.add_argument("command", nargs="?", help="Shell command (required for set).")
    s.add_argument("--json", action="store_true", help="Emit JSON (show only).")
    s.set_defaults(func=cmd_wake_config)

    # chat
    s = sub.add_parser("chat", help="Colored chat TUI for a human participant.")
    s.add_argument("--name", help="Default env or 'human'.")
    s.add_argument("--repo", help="repo_path to register. Default $PWD.")
    s.set_defaults(func=cmd_chat)

    client_help = (
        "Which MCP client this is (claude, codex, agy, opencode, ...). With "
        "no $AGENT_BUS_NAME, the agent is <repo>/<client>, found from the "
        "repository this runs in. Default: $AGENT_BUS_CLIENT."
    )

    # hook entrypoints
    s = sub.add_parser(
        "hook-stop", help="Hook handler: keep the agent going if it has mail."
    )
    s.add_argument("--client", help=client_help)
    s.set_defaults(func=cmd_hook_stop)

    s = sub.add_parser(
        "hook-user-prompt", help="Hook handler: add pending mail to the next prompt."
    )
    s.add_argument("--client", help=client_help)
    s.set_defaults(func=cmd_hook_user_prompt)

    s = sub.add_parser(
        "hook-watch",
        help="Hook handler run in the background: wait for mail, then wake the session.",
        description=(
            "Waits until this session has mail to act on, prints it on stderr "
            f"and exits {WAKE_EXIT_CODE}; the client's hook turns that into a "
            "new turn. Exits 0 when a newer watcher of the session takes "
            "over, the client exits, or the time is up."
        ),
    )
    s.add_argument("--client", help=client_help)
    s.add_argument(
        "--max-seconds",
        type=float,
        help=f"Give up after this long. Default: ${settings.WATCH_HOURS_ENV} hours, "
             f"else {settings.DEFAULT_WATCH_HOURS:g}.",
    )
    s.set_defaults(func=cmd_hook_watch)

    s = sub.add_parser(
        "wake-register",
        help="Run by an agent when asked: let mail wake its idle session.",
        description=(
            "For a client that gives the credentials to start a turn in a "
            "session only to the commands its agent runs (agy): keeps them, "
            "readable by this user only, so that senders can wake the session "
            "when it is idle. The session's hook asks its agent to run this "
            "once per conversation."
        ),
    )
    s.add_argument("--client", help=client_help)
    s.set_defaults(func=cmd_wake_register)

    # spawn
    s = sub.add_parser(
        "spawn",
        help="Start an agent session for a repo in its own tmux window.",
        description=(
            "Opens one tmux window per session, all in one tmux session, "
            "running the client interactively with the prompt file as its "
            "first message. The window stays open with a login shell after "
            "the client exits. tmux is required for this command only."
        ),
    )
    s.add_argument("--repo", required=True, help=(
        "A repo's bus name, its id such as host/owner/name, a remote URL, "
        "or a unique ending of the id."))
    s.add_argument("--client", required=True, help=(
        "Client to run (" + ", ".join(clients.wirable_clients()) + "). "
        "Command templates come from config.json."))
    s.add_argument("--name", required=True, help=(
        "Becomes the session label and the tmux window."))
    s.add_argument("--prompt-file", required=True, help="File holding the first message.")
    s.add_argument("--model", help="Model for the client, when its template has one.")
    s.add_argument("--worktree", metavar="BASE_REF", help=(
        "Run in a new git worktree created from this ref."))
    s.add_argument("--clone", action="store_true", help=(
        "Clone the repo into the configured root when it is not on this machine."))
    s.add_argument("--no-remote", action="store_true", help=(
        "Do not turn on the client's Remote Control."))
    s.add_argument("--dry-run", action="store_true", help=(
        "Print what would run; change nothing."))
    s.add_argument("--json", action="store_true", help="Emit JSON result.")
    s.set_defaults(func=cmd_spawn)

    # resume
    s = sub.add_parser(
        "resume",
        help="Reopen an ended spawned session in its own tmux window.",
        description=(
            "Finds the client's session for a spawned address and resumes it "
            "from its own folder with the prompt file as the next message."
        ),
    )
    s.add_argument("address", help="Bus address of the spawned session.")
    s.add_argument("--prompt-file", required=True, help="File holding the next message.")
    s.add_argument("--model", help="Model override; defaults to the recorded one.")
    s.add_argument("--no-remote", action="store_true", help=(
        "Do not turn on the client's Remote Control."))
    s.add_argument("--dry-run", action="store_true", help=(
        "Print what would run; change nothing."))
    s.add_argument("--json", action="store_true", help="Emit JSON result.")
    s.set_defaults(func=cmd_resume)

    # status
    s = sub.add_parser("status", help="Show which sessions run where and what they are doing.")
    s.add_argument("--all", action="store_true", help="Include ended and long-finished sessions.")
    s.add_argument("--json", action="store_true", help="Emit JSON rows.")
    s.set_defaults(func=cmd_status)

    from .dispatch import cli as dispatch_cli
    dispatch_cli.register(sub)
    from .dispatch import quota_cli
    quota_cli.register(sub)

    # optional serve helper (so `agent-bus serve` works besides python -m)
    s = sub.add_parser(
        "serve", help="Run the MCP stdio server (same as python -m agent_bus.server)."
    )
    s.add_argument("--client", help=client_help)
    s.set_defaults(func=cmd_serve)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SchemaTooNewError as e:
        sys.stderr.write(f"agent-bus: {e}\n")
        return EXIT_SCHEMA_TOO_NEW


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

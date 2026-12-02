"""Existing work on a task: find it, and say which of it dispatch can continue.

The rule: this module looks for work on a task that dispatch did not start,
and says which of it is a session dispatch can continue. It reads names only
(bus session names, topics and links; handoff channel directory names;
Claude Code `custom-title` records) plus, for a matched session, the `cwd`
strings of its transcript; never conversation content. It never raises into
the run: errors come back as strings that carry an exception class name and
a count, never a path, a title or an id.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

from .. import identity
from ..clients import claude
from ..session_ids import is_session_id  # noqa: F401  (re-exported)
from ..storage import TIMESTAMP_FORMAT
from . import model, settings

KIND_BUS = "bus_session"
KIND_HANDOFF = "handoff_channel"
KIND_TITLE = "claude_title"
MODE_MESSAGE = "message"
MODE_RESUME = "resume"
STATE_LIVE = "live"
STATE_ENDED = "ended"
STATE_POSSIBLY_RUNNING = "possibly running"

_CWD_MARKER = b'"cwd"'
_TITLE_MARKER = b'"custom-title"'
_NON_ALNUM = re.compile(r"[^A-Za-z0-9]")


@dataclass(frozen=True)
class Match:
    kind: str
    name: str
    where: str
    last_activity: str | None
    client: str | None = None
    live: bool = False
    session_id: str | None = None
    path: str | None = None

    @property
    def key(self) -> str:
        text = "\n".join((self.kind, self.where, self.name, self.session_id or ""))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Index:
    matches: tuple[Match, ...] = ()
    errors: tuple[str, ...] = ()


def search_key(task, dispatch_cfg: Mapping) -> str | None:
    """The text to look for, or None when the search is off for this task.

    GitHub is not in the default source list: its task id is the API's
    internal numeric id, which nobody writes into a title or channel name,
    and an issue number is too short for a safe substring search."""
    cfg = dispatch_cfg["duplicates"]
    if not cfg.get("enabled"):
        return None
    entry = dispatch_cfg["sources"].get(task.source, {})
    if settings.source_type(task.source, entry) not in cfg.get("sources", []):
        return None
    return task.task_id or None


def _parse_stamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _stamp(mtime: float) -> str:
    return model.format_now(datetime.fromtimestamp(mtime, timezone.utc))


def _links_mention(links, key: str) -> bool:
    for entry in links or ():
        if not isinstance(entry, Mapping):
            continue
        for field in ("label", "url"):
            value = entry.get(field)
            if isinstance(value, str) and key in value:
                return True
    return False


def bus_matches(rows, key: str, *, exclude, now: datetime, max_age_days) -> list[Match]:
    found: list[Match] = []
    cutoff = now.timestamp() - float(max_age_days) * 86400
    for row in rows:
        if row.name in exclude or getattr(row, "role", None):
            continue
        if not (
            key in row.name or key in (row.topic or "") or _links_mention(row.links, key)
        ):
            continue
        activity = max(row.state_at or "", row.last_seen or "") or None
        if not row.live:
            when = _parse_stamp(activity)
            if when is not None and when.timestamp() < cutoff:
                continue
        found.append(
            Match(KIND_BUS, row.name, row.group, activity, client=row.client, live=bool(row.live))
        )
    return found


def _read_window(path: Path, window_bytes: int, *, tail: bool) -> tuple[bytes, bool]:
    """One read of the last or first `window_bytes`; the flag says the window
    does not start at byte 0 of the file (so its first line may be cut)."""
    with open(path, "rb") as handle:
        if not tail:
            return handle.read(window_bytes), False
        size = os.fstat(handle.fileno()).st_size
        start = max(0, size - window_bytes)
        handle.seek(start)
        return handle.read(window_bytes), start > 0


def _last_title(path: Path, tail_bytes: int) -> str | None:
    """The newest `custom-title` record in the last `tail_bytes` of a session
    file. Claude Code re-appends the record every few lines, so the current
    title is near the end. Only a line that parses as that record counts."""
    data, cut = _read_window(path, tail_bytes, tail=True)
    pos = data.rfind(_TITLE_MARKER)
    while pos != -1:
        start = data.rfind(b"\n", 0, pos) + 1
        end = data.find(b"\n", pos)
        line = data[start:] if end == -1 else data[start:end]
        if not (start == 0 and cut):
            try:
                obj = json.loads(line)
            except (ValueError, UnicodeDecodeError, RecursionError):
                obj = None
            if (
                isinstance(obj, dict)
                and obj.get("type") == "custom-title"
                and isinstance(obj.get("customTitle"), str)
            ):
                return obj["customTitle"]
        pos = data.rfind(_TITLE_MARKER, 0, start)
    return None


def _handoff_error(exc: OSError) -> str:
    return f"existing-work search: handoff store unreadable ({type(exc).__name__})"


def _scan_handoffs(
    dispatch_cfg: Mapping, *, now: datetime, env: Mapping
) -> tuple[list[Match], list[str]]:
    root = settings.handoff_store_dir(dispatch_cfg, env)
    cutoff = now.timestamp() - float(dispatch_cfg["duplicates"]["max_age_days"]) * 86400
    found: list[Match] = []
    failures: list[OSError] = []
    try:
        projects = [e for e in os.scandir(root) if e.is_dir()]
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [_handoff_error(exc)]
    for project in projects:
        try:
            channels = [e for e in os.scandir(os.path.join(project.path, "channels")) if e.is_dir()]
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append(exc)
            continue
        for channel in channels:
            try:
                mtime = _newest_mtime(channel)
            except FileNotFoundError:
                continue
            except OSError as exc:
                failures.append(exc)
                continue
            if mtime < cutoff:
                continue
            found.append(Match(KIND_HANDOFF, channel.name, project.name, _stamp(mtime)))
    errors = []
    if failures:
        errors.append(
            f"existing-work search: {len(failures)} handoff project(s) unreadable "
            f"({type(failures[0]).__name__})"
        )
    return found, errors


def _newest_mtime(channel: os.DirEntry) -> float:
    """Metadata only: no file in the channel is opened."""
    newest = channel.stat().st_mtime
    for entry in os.scandir(channel.path):
        try:
            newest = max(newest, entry.stat().st_mtime)
        except FileNotFoundError:
            continue
    return newest


def _scan_claude_titles(
    dispatch_cfg: Mapping, *, now: datetime, env: Mapping
) -> tuple[list[Match], list[str]]:
    cfg = dispatch_cfg["duplicates"]
    root = settings.claude_projects_dir(dispatch_cfg, env)
    cutoff = now.timestamp() - float(cfg["max_age_days"]) * 86400
    tail_bytes = int(cfg["claude_tail_kb"]) * 1024
    found: list[Match] = []
    failures: list[OSError] = []
    try:
        folders = [e for e in os.scandir(root) if e.is_dir()]
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"existing-work search: Claude session store unreadable ({type(exc).__name__})"]
    for folder in folders:
        try:
            files = [e for e in os.scandir(folder.path) if e.name.endswith(".jsonl")]
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append(exc)
            continue
        for entry in files:
            path = Path(entry.path)
            try:
                mtime = entry.stat().st_mtime
                if mtime < cutoff:
                    continue
                title = _last_title(path, tail_bytes)
            except FileNotFoundError:
                continue
            except OSError as exc:
                failures.append(exc)
                continue
            if title is None:
                continue
            found.append(
                Match(
                    KIND_TITLE,
                    title,
                    folder.name,
                    _stamp(mtime),
                    client=claude.CLIENT_ID,
                    session_id=path.stem if is_session_id(path.stem) else None,
                    path=str(path),
                )
            )
    errors = []
    if failures:
        errors.append(
            f"existing-work search: {len(failures)} Claude session file(s) unreadable "
            f"({type(failures[0]).__name__})"
        )
    return found, errors


# Another client's title reader is one more entry. The key is the boolean
# toggle in `dispatch.duplicates`.
FINDERS: dict[str, Callable] = {
    "handoffs": _scan_handoffs,
    "claude_titles": _scan_claude_titles,
}


def scan(dispatch_cfg: Mapping, *, now: datetime, env: Mapping) -> Index:
    matches: list[Match] = []
    errors: list[str] = []
    for toggle, finder in FINDERS.items():
        if not dispatch_cfg["duplicates"].get(toggle):
            continue
        found, failed = finder(dispatch_cfg, now=now, env=env)
        matches.extend(found)
        errors.extend(failed)
    return Index(tuple(matches), tuple(errors))


def find(
    key: str,
    *,
    rows,
    index: Index,
    exclude_sessions,
    exclude_names,
    now: datetime,
    max_age_days,
    own_titles: frozenset[str] = frozenset(),
    own_folders: frozenset[str] = frozenset(),
) -> list[Match]:
    """Matches for `key`. `exclude_names` leaves out handoff channels dispatch
    made; `own_titles` leaves out Claude Code sessions dispatch started, but
    only inside `own_folders` (the project folders of its own work folder), so
    a session the owner started under the same name elsewhere still counts."""
    found = bus_matches(rows, key, exclude=exclude_sessions, now=now, max_age_days=max_age_days)
    found.extend(
        m for m in index.matches
        if key in m.name and not _is_own(m, exclude_names, own_titles, own_folders)
    )
    found.sort(key=lambda m: (m.kind, m.name))
    found.sort(key=lambda m: m.last_activity or "", reverse=True)
    # Sort is stable, so a second pass keeps kind/name order inside a stamp;
    # matches without activity go last.
    found.sort(key=lambda m: m.last_activity is None)
    return found


def _is_own(
    match: Match, names: frozenset[str] | set[str], titles: frozenset[str],
    folders: frozenset[str],
) -> bool:
    if match.kind == KIND_TITLE:
        return match.where in folders and match.name in titles
    return match.name in names


def folder_keys(work_dir: str | None) -> frozenset[str]:
    """The Claude Code project folder names `work_dir` can appear under (the
    path as given and with symlinks resolved); empty when there is none."""
    if not work_dir:
        return frozenset()
    keys = {_folder_key(work_dir)}
    try:
        keys.add(_folder_key(os.path.realpath(work_dir)))
    except (OSError, ValueError):
        pass
    return frozenset(keys)


def fingerprint(matches: Sequence[Match]) -> str:
    return json.dumps(sorted({m.key for m in matches}))


def shown(
    matches: Sequence[Match], found_targets: Sequence["Target"],
    listed: Collection[str] | None = None,
) -> str:
    """Every match the candidate reported. `listed` holds the keys the message
    named; the rest were only counted (`existing_work_more`), so they count as
    seen but cannot be chosen as a `--session` reference."""
    session_keys = {k for t in found_targets for k in t.keys}
    entries = {
        m.key: {
            "key": m.key, "kind": m.kind, "session": m.key in session_keys,
            "listed": listed is None or m.key in listed,
        }
        for m in matches
    }
    return json.dumps([entries[k] for k in sorted(entries)])


def _stored_list(stored: str | None) -> list:
    if not stored:
        return []
    try:
        value = json.loads(stored)
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def shown_keys(stored: str | None) -> frozenset[str]:
    keys = set()
    for entry in _stored_list(stored):
        if isinstance(entry, str):
            keys.add(entry)
        elif isinstance(entry, dict) and isinstance(entry.get("key"), str):
            keys.add(entry["key"])
    return frozenset(keys)


def session_refs(stored: str | None) -> frozenset[str]:
    return frozenset(
        entry["key"]
        for entry in _stored_list(stored)
        if isinstance(entry, dict)
        and isinstance(entry.get("key"), str)
        and entry.get("session") is True
        and entry.get("listed", True) is True
    )


def all_shown(matches: Sequence[Match], stored: str | None) -> bool:
    known = shown_keys(stored)
    return all(m.key in known for m in matches)


def kinds(matches: Sequence[Match]) -> str:
    return ", ".join(sorted({m.kind for m in matches}))


def session_identity(row) -> str | None:
    """What identifies a live bus session across a rename: the server process
    (pid and start time) plus the client address, the same triple the session
    registry keys on. None for a row that does not carry them."""
    server = getattr(row, "server", None)
    pid, started = getattr(server, "pid", None), getattr(server, "started", None)
    address = getattr(row, "client_address", None)
    if not isinstance(pid, int) or not started or not address:
        return None
    return f"{pid}|{started}|{address}"


def _real_folder(path) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return None


@dataclass(frozen=True)
class Liveness:
    keys: Mapping[str, str]
    keyless: frozenset[str]
    identities: Mapping[str, str] = field(default_factory=dict)  # identity -> name
    # client -> repo roots of its live sessions
    folders: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def runs_in(self, client: str | None, folder: str | None) -> bool:
        """Whether a live session of `client` is registered for `folder`."""
        real = _real_folder(folder)
        return real is not None and real in self.folders.get(client or "", frozenset())

    def identity_of(self, name: str) -> str | None:
        return next((i for i, n in self.identities.items() if n == name), None)

    def name_of(self, *, identity: str | None, session_id: str | None) -> str | None:
        """The current name of a live session: its identity first, then its
        session key. None when neither is live."""
        if identity and identity in self.identities:
            return self.identities[identity]
        if session_id and session_id in self.keys:
            return self.keys[session_id]
        return None


def liveness(live_rows) -> Liveness:
    keys: dict[str, str] = {}
    keyless: set[str] = set()
    identities: dict[str, str] = {}
    folders: dict[str, set[str]] = {}
    for row in live_rows:
        who = session_identity(row)
        if who is not None:
            identities[who] = row.name
        parsed = identity.parse_or_none(row.client_address)
        client = parsed.client if parsed is not None else None
        folder = _real_folder(getattr(row, "repo_path", None))
        if client and folder:
            folders.setdefault(client, set()).add(folder)
        if row.session_key:
            keys[row.session_key] = row.name
            continue
        if client:
            keyless.add(client)
    return Liveness(
        keys, frozenset(keyless), identities,
        {c: frozenset(f) for c, f in folders.items()},
    )


@dataclass(frozen=True)
class Target:
    mode: str
    name: str | None
    client: str | None
    session_id: str | None
    path: str | None
    where: str | None
    last_activity: str | None
    keys: tuple[str, ...]


def _newer(a: str | None, b: str | None) -> str | None:
    return max(a or "", b or "") or None


def _merge(into: Target, match: Match, session_id: str | None) -> Target:
    keys = tuple(sorted({*into.keys, match.key}))
    newest = _newer(into.last_activity, match.last_activity)
    return Target(
        into.mode,
        into.name,
        into.client or match.client,
        into.session_id or session_id,
        into.path,
        into.where,
        newest,
        keys,
    )


def targets(matches: Sequence[Match], *, liveness: Liveness | None, exclude) -> list[Target]:
    live_keys: Mapping[str, str] = liveness.keys if liveness else {}
    messages: dict[str, Target] = {}
    resumes: dict[tuple[str, str], tuple[Target, str]] = {}
    live_groups: dict[tuple[str, str], tuple[str, str]] = {}  # group -> (name, activity)

    def add_message(name: str, match: Match, session_id: str | None) -> None:
        if name in messages:
            messages[name] = _merge(messages[name], match, session_id)
            return
        messages[name] = Target(
            MODE_MESSAGE, name, match.client, session_id, None,
            match.where, match.last_activity, (match.key,),
        )

    for match in matches:
        if match.kind == KIND_BUS and match.live and match.name not in exclude:
            add_message(match.name, match, None)
        elif match.kind == KIND_TITLE and match.session_id:
            if match.session_id in live_keys:
                name = live_keys[match.session_id]
                if name not in exclude:
                    add_message(name, match, match.session_id)
                    live_groups[(match.where, match.name)] = (name, match.last_activity or "")
                continue
            group = (match.where, match.name)
            current = resumes.get(group)
            fresh = Target(
                MODE_RESUME, None, match.client, match.session_id, match.path,
                match.where, match.last_activity, (match.key,),
            )
            if current is None:
                resumes[group] = (fresh, match.name)
                continue
            old = current[0]
            fresher = (match.last_activity or "") > (old.last_activity or "")
            newest, other = (fresh, old) if fresher else (old, fresh)
            resumes[group] = (
                Target(
                    MODE_RESUME, None, newest.client, newest.session_id, newest.path,
                    newest.where, newest.last_activity,
                    tuple(sorted({*newest.keys, *other.keys})),
                ),
                match.name,
            )
    for group, (name, activity) in live_groups.items():
        # An older ended transcript with the same title in the same folder is
        # the live session's own past: one session, not two.
        older = resumes.get(group)
        if older is not None and (older[0].last_activity or "") <= activity:
            del resumes[group]
            messages[name] = replace(
                messages[name], keys=tuple(sorted({*messages[name].keys, *older[0].keys}))
            )
    found = [*messages.values(), *(t for t, _ in resumes.values())]
    found.sort(key=lambda t: t.last_activity or "", reverse=True)
    return found


def session_states(
    found_targets: Sequence[Target], possibly_running: Collection[str] = (),
) -> dict[str, str]:
    states: dict[str, str] = {}
    for target in found_targets:
        if target.mode == MODE_MESSAGE:
            state = STATE_LIVE
        elif any(key in possibly_running for key in target.keys):
            state = STATE_POSSIBLY_RUNNING
        else:
            state = STATE_ENDED
        for key in target.keys:
            states[key] = state
    return states


def _folder_key(value: str) -> str:
    # The same rule as `spawn.path_key`: Claude Code's per-folder key.
    return _NON_ALNUM.sub("-", value)


def _record_cwd(line: bytes) -> str | None:
    """The top-level `cwd` of one transcript record; a line that does not
    parse (a cut first line, a stray byte) or holds the key only inside nested
    content gives nothing."""
    try:
        record = json.loads(line)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    value = record.get("cwd") if isinstance(record, dict) else None
    if not isinstance(value, str) or "\x00" in value:
        return None
    try:
        value.encode("utf-8")  # a lone surrogate cannot become a path
    except UnicodeEncodeError:
        return None
    return value


def _cwd_values(data: bytes, *, newest_first: bool) -> list[str]:
    values = [
        value
        for line in data.split(b"\n")
        if _CWD_MARKER in line
        for value in (_record_cwd(line),)
        if value is not None
    ]
    if newest_first:
        values.reverse()
    return values


def _acceptable(value: str, where: str) -> bool:
    if not os.path.isabs(value):
        return False
    try:
        return where in {_folder_key(value), _folder_key(os.path.realpath(value))}
    except (OSError, ValueError):
        return False


def session_dir(path, where: str, window_bytes: int) -> str | None:
    """The folder the session at `path` was started in, from the top-level
    `cwd` of its transcript records only. A value counts only when its folder
    key equals the project directory the transcript lies in; the lossy
    directory name itself is never turned into a path. Anything unreadable is
    skipped without a word about its content."""
    try:
        for tail in (True, False):
            data, _ = _read_window(Path(path), window_bytes, tail=tail)
            for value in _cwd_values(data, newest_first=tail):
                if _acceptable(value, where):
                    return value
    except (OSError, ValueError):
        return None
    return None


def continued_value(target: Target, *, name, work_dir, at, identity=None) -> str:
    return json.dumps(
        {
            "identity": identity,
            "mode": target.mode,
            "name": name,
            "client": target.client,
            "session_id": target.session_id,
            "work_dir": work_dir,
            "at": at,
        },
        sort_keys=True,
    )


def continued(stored: str | None) -> dict | None:
    if not stored:
        return None
    try:
        value = json.loads(stored)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def is_continued(target: Target, info: dict | None, current_name: str | None = None) -> bool:
    """True when `target` is the session continued before. `current_name` is
    the name that session holds now (it may have renamed itself)."""
    if not info:
        return False
    if current_name and target.mode == MODE_MESSAGE and target.name == current_name:
        return True
    if target.session_id and info.get("session_id") and target.session_id == info["session_id"]:
        return True
    return bool(target.name) and target.name == info.get("name")

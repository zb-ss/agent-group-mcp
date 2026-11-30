"""Message model, source protocol and the per-pass context.

Message text is untrusted: it reaches a prompt file only inside an
untrusted-data block and never an argv or an alert. An alert carries ids, rule
names, links and, for email, the subject, cleaned and capped like a task title.
Decisions carry ids, rule names and links only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from . import notify
from .model import format_now
from .notify import Notification


@dataclass(frozen=True)
class Message:
    source: str  # source instance name
    item_id: str
    container: str  # Slack channel id, mail folder, later a repository
    author: str
    author_kind: str  # "user" or "bot"
    text: str
    at: str  # UTC, TIMESTAMP_FORMAT
    url: str = ""
    title: str = ""
    thread: str | None = None  # parent id when the item is a reply
    mentions: tuple[str, ...] = ()  # from: owner, channel, here
    # What a reply needs: Slack channel/thread_ts; email to/subject/in_reply_to/references.
    reply: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Batch:
    items: tuple[Message, ...]
    cursor: str | None
    errors: tuple[str, ...] = ()  # non-fatal, id-only lines for the run report


class MessageSource(Protocol):
    name: str
    kind: str
    schedule: Mapping | None

    def fetch(self, cursor: str | None, *, now: datetime) -> Batch:
        """Read-only on the remote side and on local mail."""
        ...

    def rules_for(self, message: Message) -> tuple[Sequence[Mapping], str]:
        """The rule list and the default action for that message."""
        ...


@dataclass
class PassCtx:
    cfg: Any
    dispatch: Any
    storage: Any
    store: Any
    notifiers: Any
    now: datetime
    dry_run: bool
    env: Any
    run: Any
    spawn_fn: Any
    send: Any
    rows: Any
    dispatcher: Any
    available: Any
    quota: Any
    http_send: Any | None = None
    scanner_fn: Any | None = None
    decisions: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    spawns: int = 0

    @property
    def stamp(self) -> str:
        return format_now(self.now)


def decision(
    ctx: PassCtx, message: Message, *, rule: str | None, action: str,
    result: str, reason: str | None = None,
) -> dict:
    """Record what happened to a message. No text, title or author."""
    entry = {
        "source": message.source,
        "item_id": message.item_id,
        "container": message.container,
        "rule": rule,
        "action": action,
        "result": result,
        "reason": reason,
        "url": message.url,
    }
    ctx.decisions.append(entry)
    return entry


STATES = {
    "message": "message",
    "draft_ready": "draft ready",
    "needs_owner": "needs you",
    "incident_opened": "incident",
    "incident_closed": "incident closed",
    "incident_report": "incident report",
}


def alert(
    ctx: PassCtx, event: str, *, source: str, title: str, url: str,
    session: str | None = None,
) -> bool:
    """Thin alert: source, state, a title and a link. The title is a rule name,
    an id or an email subject; never a body, a comment, a sender or Slack text."""
    if event not in ctx.dispatch["notify_on"]:
        return True
    delivered, errors = notify.deliver(
        ctx.notifiers,
        Notification(session or source, STATES[event], title, url),
        max_chars=ctx.dispatch["title_max_chars"],
    )
    ctx.errors.extend(errors)
    return delivered


def alert_items(
    ctx: PassCtx, event: str, *, source: str, entries: Sequence[tuple[str, str]],
) -> bool:
    """One alert for a source's pending items of one event. A single item goes
    out as itself; several become one summary listing up to
    `alert_digest_max_items` titles and counting the rest."""
    if event not in ctx.dispatch["notify_on"]:
        return True
    if len(entries) == 1:
        return alert(ctx, event, source=source, title=entries[0][0], url=entries[0][1])
    shown = tuple(entries[: ctx.dispatch["alert_digest_max_items"]])
    delivered, errors = notify.deliver(
        ctx.notifiers,
        Notification(
            source, STATES[event], f"{len(entries)} messages", "",
            items=shown, more=len(entries) - len(shown),
        ),
        max_chars=ctx.dispatch["title_max_chars"],
    )
    ctx.errors.extend(errors)
    return delivered


# The results that sent the owner a message alert, i.e. what `dispatch messages`
# lists by default.
ALERTED_RESULTS = ("needs_owner", "scan_failed", "notified", "drafted")


def listing(
    store, *, include_all: bool = False, source: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Recorded message items, newest first; by default only those that alerted
    the owner. Sender-written values are nested under `untrusted`."""
    records = store.list_items(
        results=None if include_all else ALERTED_RESULTS, source=source, limit=limit,
    )
    return [
        {
            "seen_at": r.seen_at, "source": r.source, "item_id": r.item_id,
            "result": r.result, "rule": r.rule, "url": r.url,
            "untrusted": {"author": r.author, "title": r.title},
        }
        for r in records
    ]

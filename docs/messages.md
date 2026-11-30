# Message sources

_Part of the [agent-bus documentation](../README.md#documentation)._

Beside the task source, `dispatch.sources` can hold message sources: streams
of chat messages or mail rather than tasks. Two types ship, `slack` and
`maildir`. Every source is an instance with a `type`; the type defaults to
the key, so `sources.slack` is a Slack source. A second instance names its
type:

```json
{"dispatch": {"sources": {"slack-alerts": {"type": "slack", "enabled": true, "token_env": "AGENT_BUS_SLACK_ALERTS_TOKEN"}}}}
```

An instance whose name differs from its type starts from the packaged
defaults of that type, not from your edits to the first instance. Each
instance has its own cursor, schedule, rules and dedupe. Everything is off
by default: with only Asana enabled a run behaves as before.

A run fetches each due message source read-only, remembers its position (a
cursor in `dispatch.db`), skips any message it has already seen, and applies
the rules of the source to each new one. A rule's action is one of:

- `ignore`: nothing happens.
- `notify`: a thin alert (see *Alerts*).
- `draft`: the scanner reads the message and may prepare a reply draft for your review (see *Scanner* and *Drafts*). Without an enabled scanner nothing is drafted: each such message gives you a thin `needs_owner` alert instead.
- `respond` (Slack only): start an incident session with a named playbook (see *Incidents*).

`run --dry-run` fetches, matches and reports with `would_*` results but
advances no cursor and writes no item, draft or incident; it sends no alert,
starts no session or scanner process and posts and writes nothing.

`dispatch.message_retention_days` (default `30`) bounds how long the record
of seen messages is kept: at the end of a real run (never a dry run), items
older than that are pruned, except those a pending or sending draft or an
open incident still refers to.

## Schedules

Each source has `schedule`: `{"interval_minutes": 15, "hours": "working"}`.
`hours` is `working` (the days and times of `dispatch.working_hours`),
`always`, or a window object of the same shape as `working_hours`
(`{"days": [...], "start": "08:00", "end": "20:00"}`). A source is fetched
only when its last run is at least `interval_minutes` ago (less
`dispatch.schedule_tolerance_seconds`) and the hours allow it.
`sources.asana.schedule` is `null` by default, meaning every run inside
`working_hours`; set it to give tasks their own cadence.

The task pipeline (spawns, notifications, cleanup, candidates) always stays
inside `dispatch.working_hours`. A run outside those hours still fetches the
message sources whose schedule says `always` or a window containing now.

To poll alert channels around the clock, set `dispatch.timer.always` to
`true` and `timer.interval_minutes` to a short value (for example `5`); the
timer then fires every interval all week and each source's own schedule
decides what is fetched. Run `agent-bus dispatch install-timer` again after
changing `timer.always` or `timer.interval_minutes`; the units on disk are
not rewritten otherwise. With `always` false the units are the
working-hours units as before.

Rules, incidents and tasks run under the run lock. Scanner batches run
afterwards under a separate lock, so a slow model never delays alert polling.

## Slack

A Slack source reads with a user token (`xoxp-...`) through the Web API,
using only the standard library. Put the token in the environment variable
named by `token_env` (default `AGENT_BUS_SLACK_TOKEN`), for timer runs in
the file named by `dispatch.env_file`. The value is never written to the
config, store, log, prompts or the scanner's environment, and errors name
the variable only.

```json
{
  "dispatch": {
    "env_file": "~/.claude-agent-bus/dispatch.env",
    "sources": {
      "slack": {
        "enabled": true,
        "owner_id": "U0000000001",
        "schedule": {"interval_minutes": 15, "hours": "working"},
        "mentions": {"action": "draft", "include_direct_messages": false},
        "channels": {
          "C0000000001": {
            "rules": [
              {
                "name": "infra-critical",
                "bot_ids": ["B0000000001"],
                "mention": ["channel"],
                "lifecycle": {"repeat": ["STILL OPEN"], "close": ["RESOLVED"], "key": "alert (\\w+)"},
                "action": "respond",
                "playbook": "incident"
              }
            ]
          }
        }
      }
    }
  }
}
```

Scopes the token needs: the history scopes of the conversations you read
(`channels:history`, `groups:history`, `im:history`, `mpim:history`), the
matching read scopes for `users.conversations` (`channels:read`,
`groups:read`, `im:read`, `mpim:read`), `chat:write` to post a reply on
approval, and `search:read` for the search path below.

**Mentions of you, anywhere.** `mentions.enabled` (default on) keeps
messages that mention `owner_id`:

- When `mentions.use_search` is true and the `x-oauth-scopes` header of `auth.test` lists `search:read`, one `search.messages` query (`mentions.search_query`, default `<@{owner_id}>`) finds them in every conversation.
- Otherwise the source scans the conversations you are a member of (`users.conversations`, filtered by `mentions.conversation_types` and `mentions.exclude_channels`, refreshed every `mentions.conversations_refresh_minutes`) with `conversations.history` since the cursor, and looks at thread replies of messages up to `thread_lookback_hours` old. Threads older than that are not scanned.
- `mentions.include_direct_messages` (default `false`): when true, a message from someone else in a direct-message conversation with you counts as a mention even without `<@id>`.
- `mentions.action` is `ignore`, `notify` or `draft` (default `draft`).
- Scope awareness: when the token's scopes are known (the `x-oauth-scopes` header of `auth.test`) and lack `im:read`, the source drops `im` from `mentions.conversation_types` and ignores `include_direct_messages`, instead of letting `users.conversations` fail with `missing_scope` and stop the mentions source. It reports one warning per source (remembered in the cursor, so not on every run), and only when direct messages would have been read: `include_direct_messages` is true, or the member scan runs (no `search:read`, or `use_search` false) with `im` in `conversation_types`. Without the header nothing changes.

When one member conversation fails during the scan for a reason other than
membership (a missing scope, `access_denied`, a rate limit after the retry, a
network error), the scan stops there but keeps everything read so far and
advances those cursors. The failing conversation is checked last on the next
run, and the run reports `<source>: conversations.history failed for <id>:
<code>` with no message text. A conversation you left, lost or that was
archived is dropped until the next conversations refresh and reported once
per refresh. The same holds for a ruled channel (one with
`channels.<id>.rules`): when it answers `channel_not_found`,
`not_in_channel` or `is_archived`, even the first one read, the run reports
it by channel id and code and still reads the other ruled channels. A failure before any conversation is read (`auth.test`,
`users.conversations`) fails the source for that run.

**Rate limits.** Calls are paced by `min_interval_seconds` and capped per run
by `max_calls_per_run`. A `429` or `ratelimited` answer waits `Retry-After`
(at most `max_retry_wait_seconds`) and retries once. Redirects are never
followed.

**Channel rules.** `channels.<channel id>.rules` is an ordered list; the first
rule that matches a message wins. Channels with rules are read in addition
to your mentions. In a ruled channel, a message that no rule matches is
ignored unless it mentions you.

| Rule key | Meaning |
| --- | --- |
| `name` | Required, unique in the list; lowercase letters, digits, dashes |
| `action` | `ignore`, `notify`, `draft` or `respond` (required) |
| `bot_ids` / `user_ids` | Match the author: a bot message with one of these bot ids, or a user message with one of these user ids |
| `text` | Regular expressions; the message text must match one |
| `mention` | Any of `owner`, `channel`, `here`: the message must contain that mention (`<!channel>`, `<!here>`) |
| `thread` | `any` (default), `top` (top-level messages only) or `reply` |
| `playbook` | Playbook name; required for `respond`, not allowed otherwise |
| `lifecycle` | `open`, `repeat`, `close` (lists of regular expressions) and `key` (a regular expression; its first group, or the whole match, names the incident). Only with `notify` or `respond` |
| `auto_post_report` | `respond` only: post the incident report as a thread reply without review (default `false`) |

**Lifecycle.** With a `lifecycle` the rule follows one problem through
open, repeat and close. A message matching `close` closes it, one matching
`repeat` changes nothing, and one that meets the rule's other conditions
(and `open`, when set) opens it. One incident exists per key
(`<source>:<channel>:<rule>:<key text>`): a repeat, or a second open for a
key that is open, starts nothing. A close message counts only when the
rule's own author conditions (`bot_ids` or `user_ids`) match it, so a person
quoting the word in the channel cannot close an incident. The example above
starts one incident for a critical alert of the bot that mentions
`<!channel>`, ignores its `STILL OPEN` reminders and closes on `RESOLVED`.
Put real channel, bot and user ids only in your private config.

A `respond` rule, and any rule whose `lifecycle` has a `close` pattern, must
set `bot_ids` or `user_ids`; the config is refused otherwise. Without an
author condition any member of the channel could start or close an incident
session by posting the pattern. Open and close go through the same rule, so
the close message must come from the same author as the alert, and a close
or repeat message must yield the same `key` as the alert.

A `respond` rule without `lifecycle` keeps one incident per rule and
channel until it is closed or expires.

## Seeing which messages an alert meant

```
agent-bus dispatch messages [--all] [--source NAME] [--limit N] [--json]
```

This lists the recorded message items, newest first, with the columns local
time, source, result, rule, from, subject and link. By default it lists the
items that alerted you (results `needs_owner`, `scan_failed`, `notified` and
`drafted`); `--all` lists every result. `--source` keeps one source and
`--limit` the newest N. Items recorded before the upgrade show `-` for sender
and subject. The list is bounded by `dispatch.message_retention_days`.
Subjects and senders are untrusted text: the output is for the terminal, so
do not paste it into a prompt. The command is refused inside any agent
session except the verified dispatcher; it is allowed from your own shell.

## Email (Maildir)

The `maildir` source reads mail that a sync tool such as `mbsync` already
placed in a local Maildir. Reading never changes the mailbox: nothing is
moved, flagged or deleted. agent-bus does not fetch mail itself; run the
sync tool on its own schedule, at least as often as the source's schedule.

```json
{
  "dispatch": {
    "sources": {
      "maildir": {
        "enabled": true,
        "root": "~/Maildir/work",
        "folders": ["INBOX"],
        "drafts_folder": "Drafts",
        "address": "me@example.com",
        "rules": [
          {"name": "important-sender", "from": ["^alice@example\\.com$"], "action": "draft"},
          {"name": "newsletters", "subject": ["(?i)newsletter"], "action": "ignore"}
        ]
      }
    }
  }
}
```

| Key | Meaning (default) |
| --- | --- |
| `root` | The Maildir root, required when enabled (`null`) |
| `folders` | Folders under `root` to read (`["INBOX"]`) |
| `drafts_folder` | Folder under `root` that receives approved drafts (`Drafts`; `null` turns delivery off) |
| `address` | Your address: mail from it is skipped, and it is the `From` of a draft; required to place drafts (`null`) |
| `skip_bulk` | Skip mail with bulk or list headers (`true`) |
| `initial_lookback_minutes` | On the first run, how far back to read; `0` starts from now (`0`) |
| `max_items_per_run` / `max_body_chars` | Bounds per run and per message body (`50`, `4000`) |
| `link_template` | `https://` link with `{message_id}`, used in alerts; without it an alert has no link (`null`), and the alert and `dispatch messages` identify the email by its subject and sender |
| `default_action` | Action when no rule matches: `ignore`, `notify` or `draft` (`draft`) |
| `rules` | Ordered rules with `name`, `action`, and any of `from` (patterns on the sender address), `folder` (list of folder names), `subject` and `text` (patterns) |

Email rules cannot use `respond`: mail never starts a session. An approved
email draft is written as a new message with the Draft flag in
`drafts_folder`; you open it in your mail client and send it yourself. With
`mbsync` the Drafts folder must belong to a channel that pushes local
changes to the server, or the draft stays local. agent-bus never sends mail
and the email path does not use SMTP.

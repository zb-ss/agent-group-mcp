# Storage, migrations and the audit log

_Part of the [agent-bus documentation](../README.md#documentation)._

## SQLite schema

```sql
agents(name PK, repo_path, registered_at, last_seen,
       group_name NULL, client NULL, topic NULL,
       state NULL, state_at NULL, links NULL)       -- links: JSON list
messages(message_id PK, from_agent, to_agent, body, thread_id,
         sent_at, read_at NULL, delivered_at NULL,
         addressed_to NULL, fanout_id NULL, to_group NULL, claimed_by NULL,
         authority NULL)
sessions(server_pid, server_started, client_address,   -- PK
         name, repo_path, lineage, session_key NULL,
         boot_id NULL, pid_ns NULL, started_at, last_seen, ended_at NULL)
wake_routes(route_key PK, client, address, driver, pid NULL, started NULL,
            watcher_pid NULL, watcher_started NULL, token NULL,
            command NULL, state NULL, boot_id NULL, pid_ns NULL,
            updated_at)                             -- how a session can be woken
wakes(address, woken_at, driver)                    -- for the wake rate limit
repos(repo_path PK, repo_id NULL, checked_at)       -- cached remote ids
spawns(name PK, client, repo_id NULL, repo_path, work_dir, model NULL,
       prompt_file, tmux_session, tmux_window, remote, spawned_at,
       role NULL)
authorities(token_sha256 PK, role, created_at, revoked_at NULL,
            name NULL)                              -- hashes only, never tokens
-- Indices:
--   idx_messages_inbox     messages(to_agent, read_at)
--   idx_messages_thread    messages(thread_id, sent_at)
--   idx_messages_fanout    messages(fanout_id)
--   idx_agents_group       agents(group_name)
--   idx_sessions_address   sessions(client_address)
--   idx_wake_routes_address wake_routes(address)
--   idx_wakes_address      wakes(address, woken_at)
-- Startup: PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
```

`messages` is the durable history. **Rows are never deleted** — `read_at`
just flips when a peer pulls a message. The audit log is the recovery
source of truth.

### Migrations

The schema is versioned with `PRAGMA user_version`, which holds
`epoch × 1000 + step`. The epoch is 1, and the current version writes 1009. The database
is migrated forward automatically the first time any `agent-bus` process
opens it; processes starting at the same moment serialize on the write lock
and the steps run once. The first migration of an existing database saves a
copy next to it as `bus.db.pre-migrate-<version>`. There is no downgrade.

The steps:

1. base tables (0.4.x schema)
2. group addressing columns
3. sessions table and agent topics
4. wake routes and wake history
5. session state, repo ids and spawn records
6. session links
7. message authority, spawn roles and authority tokens
8. authority session address
9. spawn session title (the title a spawned session was given, so it can be
   found again when it is resumed)

Migrations only ever **add** nullable columns, tables and indexes, so an
older `agent-bus` still works against a newer database — which matters
because MCP servers started before an upgrade keep running. What an older
version cannot do is expand a repo name into its agents; it writes one row
to the bare name, and the first agent of that repo to read picks it up.
A database of an earlier step upgrades with all rows intact.

The dispatch database (`dispatch.db`) has its own steps, numbered 1 to 8
with no epoch, and it is not copied before a migration:

1. tasks table
2. worktree, hold and approval columns
3. start commit column
4. triage, routing and decision log (the task columns for the client of a
   session, the triage hand-off and the decision, and the `decision_log`
   table)
5. message sources, drafts and incidents (the `source_state`,
   `message_items`, `drafts` and `incidents` tables and the
   `tasks.decision_clone` column)
6. incident spawn attempt time (`incidents.spawn_attempted_at` and the
   `incident_spawn_attempts` table)
7. message item subject and sender (nullable `title` and `author` columns on
   `message_items`)
8. existing work and session titles (nullable task columns for the existing
   work shown to the dispatcher or alerted, the session a decision named, the
   owner's session dispatch continued, and the latest title and the list of every
   title dispatch gave its own sessions for the task)

Reads of a dispatch database at an older step return nothing and never
migrate it.

A change older versions could not survive would bump the schema *epoch*,
which they refuse with a message to upgrade.

---

## Audit logging

Every `send_message`, `read_inbox`, hook delivery, and CLI `send` writes
one JSON-lines record to `audit.log` **before returning**. Row shape:

```json
{
  "ts": "<ISO8601 UTC>",
  "op": "send" | "read" | "deliver" | "claim" | "wake" | "retire" | "session",
  "actor": "<agent or 'human'>",
  "message_id": "...",
  "from": "...",
  "to": "<the agent this row is about>",
  "addressed_to": "<what the sender typed: a name, a repo, or *>",
  "thread_id": "...",
  "body_preview": "<first 200 chars>",
  "body_sha256": "<sha256 of full body>",
  "authority": "<role of a verified sender; send rows only>",
  "wake_status": "<outcome; wake rows only>",
  "wake_driver": "<how the wake was done; wake rows only>"
}
```

`authority`, `wake_status` and `wake_driver` are optional. `session` rows
and rate-limited `wake` rows have a null `message_id` and `body_sha256`,
with a note in `body_preview`.

The full body lives only in SQLite — the log keeps a preview + hash so
it stays grep-friendly while remaining tamper-evident. Hook deliveries
write a paired `read` + `deliver` row so the log shows the hook path.
`claim` marks the agent that took a repo-wide message on, `wake` a wake
command that was launched, `retire` a name that `agent-bus init`
replaced, and `session` a session address being claimed, renamed or given
up (with how much unread mail moved).

## Recovery: reconstructing a thread from the audit log

`messages.body` is the only place full bodies live, but every send is
hashed and previewed in `audit.log`. To grep a thread:

```bash
# every event in thread <id>, in order
grep '"thread_id": "<id>"' ~/.claude-agent-bus/audit.log

# every send by alpha
grep '"op": "send".*"actor": "alpha"' ~/.claude-agent-bus/audit.log

# verify a message body's integrity (preview + hash)
# (-newline '' stops sqlite3 adding a newline to the body)
sqlite3 -newline '' ~/.claude-agent-bus/bus.db \
  "SELECT body FROM messages WHERE message_id='<id>'" \
  | shasum -a 256
# compare against body_sha256 in the matching audit row
```

If the SQLite file is lost, the audit log gives you sender, recipient,
timing, thread, body preview (first 200 chars), and a hash. Full body
recovery requires SQLite + audit cross-reference.

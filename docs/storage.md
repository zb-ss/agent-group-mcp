# Storage, migrations and the audit log

_Part of the [agent-bus documentation](../README.md#documentation)._

## SQLite schema

```sql
agents(name PK, repo_path, registered_at, last_seen,
       group_name NULL, client NULL, topic NULL,
       state NULL, state_at NULL)
messages(message_id PK, from_agent, to_agent, body, thread_id,
         sent_at, read_at NULL, delivered_at NULL,
         addressed_to NULL, fanout_id NULL, to_group NULL, claimed_by NULL,
         authority NULL)
sessions(server_pid, server_started, client_address,   -- PK
         name, repo_path, lineage, session_key NULL, started_at, last_seen)
repos(repo_path PK, repo_id NULL, checked_at)       -- cached remote ids
spawns(name PK, client, repo_id NULL, repo_path, work_dir, model NULL,
       prompt_file, tmux_session, tmux_window, remote, spawned_at,
       role NULL)
authorities(token_sha256 PK, role, created_at, revoked_at NULL,
            name NULL)                              -- hashes only, never tokens
-- Indices on (to_agent, read_at), (thread_id, sent_at),
-- agents(group_name), messages(fanout_id) and sessions(client_address).
-- Startup: PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
```

`messages` is the durable history. **Rows are never deleted** — `read_at`
just flips when a peer pulls a message. The audit log is the recovery
source of truth.

### Migrations

The schema is versioned with `PRAGMA user_version` and migrated forward
automatically the first time any `agent-bus` process opens the database;
processes starting at the same moment serialize on the write lock and the
steps run once. The first migration of an existing database saves a copy
next to it as `bus.db.pre-migrate-<version>`. There is no downgrade.

Migrations only ever **add** nullable columns, tables and indexes, so an
older `agent-bus` still works against a newer database — which matters
because MCP servers started before an upgrade keep running. What an older
version cannot do is expand a repo name into its agents; it writes one row
to the bare name, and the first agent of that repo to read picks it up.
Bus schema step 7 adds `messages.authority`, `spawns.role` and the
`authorities` table, and step 8 adds `authorities.name`; a database of an
earlier step upgrades with all rows intact. The dispatch database
(`dispatch.db`) has its own steps; step 4 adds the task columns for the
client of a session, the triage hand-off and the decision, and the
`decision_log` table. Step 5 adds the `source_state`, `message_items`,
`drafts` and `incidents` tables and the `tasks.decision_clone` column; reads
of a database at an older step return nothing and never migrate it.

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
  "body_sha256": "<sha256 of full body>"
}
```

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
grep '"thread_id":"<id>"' ~/.claude-agent-bus/audit.log

# every send by alpha
grep '"op":"send".*"actor":"alpha"' ~/.claude-agent-bus/audit.log

# verify a message body's integrity (preview + hash)
sqlite3 ~/.claude-agent-bus/bus.db \
  "SELECT body FROM messages WHERE message_id='<id>'" \
  | sha256sum
# compare against body_sha256 in the matching audit row
```

If the SQLite file is lost, the audit log gives you sender, recipient,
timing, thread, body preview (first 200 chars), and a hash. Full body
recovery requires SQLite + audit cross-reference.

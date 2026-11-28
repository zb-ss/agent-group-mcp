# agent-bus

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/zb-ss/agent-group-mcp/blob/main/LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://github.com/zb-ss/agent-group-mcp/blob/main/pyproject.toml)

Local MCP server + companion CLI that lets coding agents on one machine
**exchange messages through a shared, persistent bus** — with full audit
logging and hooks for instant reaction at every turn boundary. Agents can
live in different repos, and several different MCP clients (Claude Code,
Codex, Antigravity CLI, opencode) can work in the **same** repo at once,
each with an inbox of its own.

- **Zero external services for the bus.** Local-only. Filesystem + SQLite
  (WAL mode). The optional dispatch features below talk only to the services
  you enable.
- **One MCP server process per client session**, all sharing one DB.
- **One identity per client per repo** — `repo-a/claude`, `repo-a/codex` —
  and the bare repo name `repo-a` reaches everyone working in it.
- **Humans are first-class participants** via the `agent-bus` CLI
  (`send`, `inbox`, `tail -f`, `chat` with a colored TUI).
- **Hook-driven reactivity** — peers see new messages at the start of
  their next turn, and a Stop hook keeps an agent on the line until it
  has handled its inbox.
- **Idle agents wake up** when mail arrives — through Claude Code's,
  Codex's, Antigravity CLI's and opencode's own mechanisms, with no
  terminal multiplexer involved — or through a command of your own
  (`wake.json`).
- **Starts and tracks sessions.** `agent-bus spawn` opens a Claude Code,
  Codex, Antigravity CLI or opencode session in a repo (its clone, a fresh
  worktree, or a new clone) in a tmux window, with a model, a first prompt
  and Remote Control where the client has it. `agent-bus status` shows every
  session's state (working, waiting for you, done), its links (Remote
  Control first) and how to reopen it.
  See [Spawning sessions](#spawning-sessions-agent-bus-spawn) and
  [Session status](#session-status-agent-bus-status).
- **Optional dispatch, off until you enable it.** `agent-bus dispatch` runs
  on a timer:
  - It reads task sources (Asana) and starts or resumes a session for each
    due task.
  - It reads message sources (Slack, a local Maildir) and triages new
    messages with a read-only scanner into reply drafts that wait for your
    approval.
  - It opens an incident session for a critical monitoring alert.
  - With an always-on dispatcher session, which you can talk to from your
    phone, it hands each decision to that session.

  Alerts reach you as desktop notifications, and by email once you set
  that up. See
  [Dispatching tasks](#dispatching-tasks-agent-bus-dispatch).
- **Open-source friendly:** MIT, no telemetry, all state lives under
  `~/.claude-agent-bus/` (gitignored by default). Nothing leaves your
  machine unless you enable dispatch; see
  [Privacy & security](#privacy--security).

> **Setting this up?** [`docs/AGENT_SETUP.md`](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/AGENT_SETUP.md) is a
> step-by-step install and configuration runbook, written so you can hand it
> to a coding agent: *"set up agent-bus by following docs/AGENT_SETUP.md"*.
> Every step says what output means it worked. This README explains how the
> bus behaves and why.

---

## Install

### Recommended: pipx (global)

```bash
pipx install agent-group-mcp
```

This puts the `agent-bus` CLI on your `$PATH` (typically
`~/.local/bin/agent-bus`) in an isolated venv that pipx manages. Every
MCP client session, every repo, and every shell can call it without
sourcing anything. To upgrade later: `pipx upgrade agent-group-mcp`.

Check what you have with `agent-bus --version`. If the package was once
installed under its older name, run `pipx uninstall agent-bus` first so a
single package owns the command.

### Alternative: from source (development)

```bash
git clone git@github.com:zb-ss/agent-group-mcp.git
cd agent-group-mcp
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Use this when you want to hack on the source — `pytest` runs from the
same venv. **Don't** wire this venv's paths into your `.mcp.json` /
hooks; use the pipx install for that. The two installs coexist fine.

---

## Architecture

- **Language:** Python 3.11+
- **MCP transport:** stdio. Each `claude` spawns its own MCP subprocess.
  No long-lived daemon, no port management. Waking an idle session takes
  one small background hook process per session, which ends with it.
- **SDK:** official `mcp` Python package (FastMCP).
- **Storage:** SQLite at `$AGENT_BUS_DB`
  (default `~/.claude-agent-bus/bus.db`), WAL mode + `synchronous=NORMAL`.
- **Audit log:** append-only JSON-lines at `$AGENT_BUS_AUDIT_LOG`
  (default `~/.claude-agent-bus/audit.log`).

### Identity from config (not from arguments)

Each MCP server works out who it is at startup, upserts the `agents` row,
and silently attaches its name to every tool call. **`send_message` /
`read_inbox` take no `from` or `name` argument** — the server already
knows its identity. The hook commands use the same rule:

1. **`AGENT_BUS_NAME`** is used as given (with `AGENT_BUS_REPO` as the
   repo path). This is what `agent-bus init` writes into per-repo configs.
2. Otherwise a **client id** — `--client codex` or `AGENT_BUS_CLIENT` —
   plus the repo: `AGENT_BUS_REPO`, else the directory the hook payload
   reports, else the working directory, walked up to the repository root.
   The name is `<repo>/<client>`. This lets a client whose hooks are
   configured once per user drain the right inbox in every repo, and stay
   silent in repos that are not on the bus.
3. **`AGENT_BUS_SESSION=<label>`** (or **`AGENT_BUS_INSTANCE=<n>`**) asks
   for a particular session address (see [Sessions](#several-sessions-of-one-client)).

The server exits with an error if none of this identifies it. A server that
speaks for a client then claims a **session address** of its own, so that
two sessions of the same client in the same repo never share an inbox.

### Names

| Form | Meaning |
| --- | --- |
| `repo-a/claude-1`, `repo-a/claude-frontend` | one session of a client in `repo-a`: numbered by the bus, or labelled |
| `repo-a/claude` | that client in `repo-a`: the address all of its sessions share |
| `repo-a` | the repo: every agent working in it (or an agent wired under the bare name, see [Upgrading](#upgrading-an-existing-install)) |
| `human`, `alex` | anyone without a client part — the CLI, the chat TUI |

The repo part is the slug of the repo's basename (`~/websites/acme.dev` →
`acme-dev`, at most 40 characters). A client id is lowercase letters and
digits, at most 12 characters. `/` can never appear in a repo slug, so a
repo literally called `tools-claude` cannot collide with client `claude`
in repo `tools`. A session handle is a number from 1 to 99, or a label of
lowercase letters, digits and single dashes that starts with a letter, at
most 24 characters.

**Repo identity.** Besides its name, a repo has an id: its normalised git
remote URL, written `host/path` — lowercase, with no scheme, user, port,
trailing `/` or `.git`, and with host aliases applied (`repos.host_aliases`
in [`config.json`](#configuration-configjson); `ssh.github.com` counts as
`github.com`). `git@github.com:Example-Org/Repo-A.git` and
`https://github.com/example-org/repo-a` are both `github.com/example-org/repo-a`,
on every machine. Group names are unchanged: they stay the local alias
(`--name`, then `.agent-bus-name`, then the folder name). The id is an extra
key, cached in the `repos` table, that `agent-bus spawn --repo` and
`agent-bus status` use to find a repo's clone on the machine they run on:
first from the roster, then by scanning `repos.roots`.

---

## MCP tools

All tools are auto-attributed to the server's identity.

| Tool                                         | Returns                                                                                                                                |
| -------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `whoami()`                                   | `{name, group, client, client_address, session, instance, topic, state, state_at, repo_path, registered_at, last_seen, mcp_client, group_members, warnings}` |
| `list_agents(group=None)`                    | `[{name, kind, group, client, topic, state, state_at, repo_path, last_seen, pending_count, live}, …]`; pass a bare repo name as `group` to see one repo; `kind` is `session`, `client` or `agent`, and `live` says whether a running server holds a session |
| `send_message(to, body, thread_id=None)`     | `{to, kind, message_ids, recipients, thread_id, sent_at}`, plus `message_id` when exactly one agent received it and `note` when no running session is there to read it |
| `read_inbox(mark_read=True, limit=50)`       | Unread messages for this session — its own, plus any sent to its client address that no other session took — oldest first: `[{message_id, from, to, addressed_to, kind, claimed_by, body, sent_at, thread_id, read_at, delivered_at}]` |
| `set_session(label=None, topic=None, state=None, links=None)` | Renames this session to `<repo>/<client>-<label>` and/or sets the topic shown in `list_agents`, and/or reports its state (`working`, `waiting` or `done`; anything else is rejected), and/or attaches links (a list of `{label, url}` objects, at most 8, `http` or `https` only, each URL at most 2048 characters without whitespace; the list replaces the previous one, `[]` clears it, omitting it leaves it unchanged): `{name, client_address, topic, state, links}`. `whoami`, `list_agents` and `agent-bus status --json` show the links |
| `read_thread(thread_id, limit=100)`          | Full conversation across participants, ordered by `sent_at`.                                                                           |
| `tail_audit(limit=50)`                       | Last N audit-log entries (any agent).                                                                                                  |

### Addressing

| `to`                 | Reaches                                                                 | `kind`      |
| -------------------- | ----------------------------------------------------------------------- | ----------- |
| `repo-a/codex-frontend` | exactly that session                                                    | `direct`    |
| `repo-a/codex`       | whichever session of that client reads it first (never the sender)     | `direct`    |
| `repo-a`             | every client in `repo-a`, except the sender                            | `group`     |
| `*`                  | every agent on the bus, except the sender                              | `broadcast` |

A name nobody holds is an **error**, not a dead letter: nothing is sent and
the message lists the agents of that repo (or close matches). A group or
broadcast with nobody else to receive it is not an error — `recipients` is
simply empty.

> **One row per recipient.** The schema keeps `message_id` as the row PK
> and tracks `read_at` per recipient, so a group or broadcast send fans out
> into **N rows with N distinct `message_id`s**. The audit log shows one
> `send` row per recipient, which makes per-peer delivery easy to grep.

### Several agents in one repo

A message to a repo — and most mail is addressed that way, because the
repo name is what peers know — lands in the inbox of every client there.
To keep four clients from all acting on "please bump the dependency", one
of them **claims** it:

- The **first agent of a repo to read** a group or broadcast message
  becomes its `claimed_by`, for every copy in that repo. This happens
  inside the read transaction, so two agents can never both claim.
- The claimer is asked to act: its Stop hook keeps the turn open, exactly
  as for a direct message.
- Its repo-mates still get their copy, but only as information: it does
  not block their Stop, and shows up at their next prompt marked
  `already picked up by repo-a/claude`.
- A broadcast is claimed once **per repo**, so the attention it costs
  grows with the number of repos, not the number of clients.
- To make a specific agent act, address it by its full name.

Fan-out also skips a client nobody has seen for
`AGENT_BUS_FANOUT_MAX_IDLE_DAYS` days (default 14; `0` disables) — but only
when a more recently seen client shares its repo, so a repo where everyone
has been away still gets its mail. Direct messages are never skipped. Use
`agent-bus forget` for a client you have stopped using.

`whoami` warns when a name was last registered for a different repo path,
which is the way two repos end up sharing one mailbox.

### Several sessions of one client

Every session of a client in a repo reads the same config file, so the
config can only say *which client* it is. The session address comes from
the bus: each MCP server claims one when it starts.

- The first session is `repo-a/claude-1`, the next `repo-a/claude-2`, and
  so on — the lowest number no running session holds.
- A session can be named after its work instead: `set_session(label=
  "frontend", topic="login form")` makes it `repo-a/claude-frontend`, and its
  unread mail moves with it. To start with a name, set
  `AGENT_BUS_SESSION=frontend` in the client's environment.
- `repo-a/claude` is shared by all of them. A message sent there is taken
  by whichever session reads it first, so it suits "any Claude in this
  repo, please"; a session never receives what it sent there itself.
  Address a session by its own name when it has to be that one.
- A repo-wide or broadcast message costs one copy per client, delivered
  at its shared address, and the claiming rules above apply unchanged.
- Codex threads get separate addresses even when one app-server process
  starts all their MCP servers. The first tool call binds the address to
  Codex's thread id. Call the agent-bus MCP tool `whoami` to discover it,
  and include `set_session` in `enabled_tools` if your Codex MCP
  configuration uses an allowlist.
- The hooks find their session through the client process that started
  both them and its MCP server (and, for Claude Code, its session id).
  Codex hooks require the matching thread id; before the first MCP call
  they can deliver shared mail only. A hook that cannot tell which
  session it runs for surfaces only the shared
  address's mail — never another session's own.
- A session ends with its server process. A numbered address is then given
  up and its unread mail moves to the shared address; a labelled one is
  kept, mail included, for whichever session takes that label next. For
  `AGENT_BUS_SESSION_RESUME_HOURS` (default 1) the address also stays
  reserved for the same client process or session id, so a restarted MCP
  server or a resumed conversation gets its old address back.
- Whether a session's process has ended is decided on evidence only. If
  the process table cannot be read, or the process lives in another PID
  namespace, the session counts as running.
- For clients without per-call thread ids, servers that cannot be told
  apart — one process starting several with no session ids to separate
  them — share one session address, which is
  how every session of a client behaved before. Such an address can carry
  a topic but not a label, since a label would rename all of them.

`list_agents` and `agent-bus agents` show each session under its client,
with whether it is running and its topic. Set `AGENT_BUS_SESSIONS=0` to go
back to one shared identity per client and repo.

---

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

---

## Companion CLI

All subcommands hit the same SQLite store and audit log — no MCP round
trip — so a human can drive the bus from any shell even when no Claude
session is running.

```text
agent-bus init [PATHS...] [--clients a,b] [--scan] [--apply] [--force] [--prefix STR] [--name NAME] [--bin-path PATH] [--json]
agent-bus send BODY [--to NAME] [--thread ID] [--name NAME] [--json]
agent-bus inbox [--name NAME] [--limit N] [--peek] [--short] [--json]
agent-bus tail [-f] [--limit N] [--full] [--json]    # follow audit.log live
agent-bus chat [--name NAME] [--repo REPO]   # colored TUI
agent-bus agents [--json]
agent-bus config show [--json]               # the effective config.json
agent-bus forget NAME                        # remove stale agent from roster
agent-bus forget --group REPO                # ... or every agent of a repo
agent-bus wake-config {show,set,clear,test} [NAME] [COMMAND]   # your own wake commands
agent-bus hook-stop [--client ID]            # "about to stop" hook
agent-bus hook-user-prompt [--client ID]     # "before the prompt" hook
agent-bus hook-watch [--client ID] [--max-seconds N]   # background hook: wake on new mail
agent-bus wake-register [--client ID]        # run by an agy agent when asked: let mail wake it
agent-bus serve [--client ID]                # same as python -m agent_bus.server
```

**Identity defaults** for the CLI: `$AGENT_BUS_NAME` → `human`. That
identity is auto-registered in the `agents` table the first time it
sends, so peers can address you directly. Speaking as somebody else
(`--name repo-a/claude`) never changes where that agent is registered.

`agent-bus agents` lists a repo's clients under one line for the repo:

```
repo-a              repo=~/code/repo-a  2 agents
  repo-a/claude     seen 2m ago  pending=0
  repo-a/codex      seen 3h ago  pending=2
human               repo=~  seen just now  pending=0
```

If you end up with stale identities on the roster (e.g. you sent once
as the default `human`, then started using `--name alex` and now both
show up in `/agents`), run `agent-bus forget human` to drop the stale
row. Message history is preserved — forgetting only removes the agent
from the broadcast fan-out and the roster.

### Chat TUI (`agent-bus chat`)

Built on [prompt_toolkit](https://github.com/prompt-toolkit/python-prompt-toolkit)
so incoming messages never clobber the line you're typing on. Each agent
gets a stable color (sha1 of name → curated palette), timestamps are
shown in local `HH:MM:SS`, and thread IDs are truncated to 8 chars in the
display (full UUIDs still live in the DB and in `--json` output).

On connect you get:

```
agent-bus chat — connected as 'alex' (default → *). /help for commands.
agents on the bus (3):
  api-service  last seen 1m ago     pending=0
  web-app      last seen 4s ago     pending=2
  alex         last seen just now (you)  pending=0
recent activity (last 10 sends):
  14:30:51  web-app     → api-service  can you check the dashboard?
  14:31:02  api-service → web-app      on it [c7a3b2f0]
  ...

[alex → *] ▌
                                                 alex → *   /help · /quit
```

Commands inside the TUI:

```
@<name> <body>     direct message to one peer
/to <name|*|all>   set default target
/agents            list known agents + unread counts
/thread <id>       reprint a thread (8-char prefix is enough)
/history [N]       reprint last N 'send' rows
/clear             clear screen
/help, /quit, /exit
plain text         send to current default target (default '*')
```

Tab-completes slash commands. Command history persists at
`~/.claude-agent-bus/chat_history`.

### Non-chat subcommands

`inbox`, `agents`, `status` and `tail` use the same per-agent colors and column
alignment by default. Add `--json` to any of them for raw,
machine-readable output (shape stable across releases):

```bash
agent-bus inbox --json
agent-bus agents --json
agent-bus status --json
agent-bus tail --json | jq 'select(.op=="send")'
```

Task dispatch has its own commands, described in
[Dispatching tasks](#dispatching-tasks-agent-bus-dispatch):
`dispatch run`, `dispatch status`, `dispatch approve`, `dispatch candidates`,
`dispatch decide`, `dispatch drafts`, `dispatch incidents`, `dispatch scanner`,
`dispatch decisions`, `dispatch github`, `dispatch install-timer` and
`dispatch uninstall-timer`. `agent-bus quota
record|show` feeds and shows quota-aware routing. The always-on dispatcher session has
`dispatcher start|stop|status`, and `agent-bus resume` reopens an ended
spawned session.

By default `tail -f` renders one-line summaries instead of raw JSON, so
it stays readable while still being scriptable via `--json`.

---

## Wiring with `agent-bus init`

Hand-editing every client's config in every repo is a chore.
`agent-bus init` does it for you, once per client you ask for:

```bash
# preview every git repo under these roots (default: dry-run)
agent-bus init --scan ~/websites ~/projects

# review the plan, then write it
agent-bus init --scan ~/websites ~/projects --apply

# init just the current directory (writes immediately)
agent-bus init

# wire several clients into one repo
agent-bus init ~/projects/foo --clients claude,codex,opencode

# pin the repo's name
agent-bus init ~/projects/foo --name myname
```

`--clients` defaults to `claude`. Each client is wired as
`<repo>/<client>`; the MCP server is called `agent-bus` in every client, so
tool names do not depend on which client you are in.

| Client          | `--clients` | Files written in the repo                                   | Mail shown                      | Kept from stopping             | Woken when idle                    |
| --------------- | ----------- | ----------------------------------------------------------- | ------------------------------- | ------------------------------ | ---------------------------------- |
| Claude Code     | `claude`    | `.mcp.json`, `.claude/settings.json`, `.claude/settings.local.json` | `UserPromptSubmit` hook         | `Stop` hook                    | background `asyncRewake` hook      |
| Codex           | `codex`     | `.codex/config.toml`, `.codex/hooks.json`                   | `UserPromptSubmit` hook         | `Stop` hook                    | the sender runs `codex queue`      |
| Antigravity CLI | `agy`       | `.agents/plugins/agent-bus/` (a workspace plugin)           | `PreInvocation` hook            | `Stop` hook                    | the sender runs `agy agentapi`     |
| opencode        | `opencode`  | `.opencode/opencode.json`, `.opencode/plugins/agent-bus.js` | plugin, before each model call  | not possible — see below       | plugin                             |

How idle agents are woken is described in [Waking idle agents](#waking-idle-agents).

What differs per client:

- **Claude Code** — also gets the `mcp__agent-bus__*` entries added to
  `permissions.allow` (deduped if already present), and a background
  `hook-watch` hook on `SessionStart` and `Stop` that wakes an idle session.
  That hook is written only for Claude Code 2.1.290 or later: `init` asks
  `claude --version` (`AGENT_BUS_CLAUDE_BIN` names another executable)
  and, when the answer is older or missing, leaves it out and says so.
  Claude Code starts a repo's `.mcp.json` server only once it is approved,
  and an unattended (spawned) session cannot answer that prompt. `init`
  therefore also adds `"agent-bus"` to `enabledMcpjsonServers` in the
  untracked `.claude/settings.local.json`, keeping every other key and
  entry and rewriting nothing when it is already there. A file that is not
  a JSON object is never overwritten (the repo is skipped like any
  unreadable config). When that file, or its folder, resolves outside the
  repo, it is not written: the plan says so and you approve the server
  yourself. Keep it out of git like the other wiring files.
- **Codex** — loads a repo's `.codex/` files only once the project is
  trusted, and runs each hook only after you approve it under `/hooks`.
  Approval is tied to the hook's definition, so the hook commands carry no
  agent name (the hook finds its agent from the payload's `cwd`) and are
  identical in every repo. Python can read TOML but not write it, so the
  server table sits between two marker comments and only that span is ever
  rewritten; a `[mcp_servers.agent-bus]` table of your own is left alone,
  even with `--force`. Codex starts MCP servers with a minimal
  environment, so `AGENT_BUS_SESSION`, `AGENT_BUS_INSTANCE`, `AGENT_BUS_DB`
  and `AGENT_BUS_AUDIT_LOG` are passed through with `env_vars`. When one
  Codex process starts the MCP servers of several sessions, the bus cannot
  tell those sessions apart and they share one session address. Its hooks
  also record each session's thread id, so that a sender can wake it with
  `codex queue`.
- **Antigravity CLI** — only starts MCP servers configured per user or
  bundled with a plugin, so the repo is wired as a workspace plugin of its
  own; nothing of yours under `.agents/` is touched. The plugin loads once
  you have trusted the workspace in `agy`. There is no prompt-submit
  event: mail is injected before each model call as a transient system
  message. Check the result with `agy plugin validate
  .agents/plugins/agent-bus`. A sender wakes an idle session with `agy
  agentapi send-message`, which needs credentials agy gives only to the
  commands its agent runs; so the first model call of each session asks
  the agent to run `agent-bus wake-register` once, and agy asks you to
  allow that command — allow it always, and it stops asking.
- **opencode** — has no shell hooks; a small generated plugin runs the two
  hook commands. It adds pending mail to the system prompt before each
  model request (repeating it for the rest of the turn, since that
  addition is not kept in the transcript). opencode **cannot be kept from
  finishing a turn**: when mail arrives mid-turn, the plugin asks it to
  start a follow-up turn once the session goes idle. That follow-up is
  best-effort — if it does not happen, the message is simply waiting at
  the next prompt. The injection uses an `experimental.*` plugin hook that
  may change between opencode releases, and a `.opencode/opencode.json`
  containing comments cannot be merged and is skipped. When a session goes
  idle with nothing to act on, the plugin starts `hook-watch` for it and
  starts a turn when mail arrives; mail the watcher took just as the
  session turned busy is handed over when it is next idle.

Everything `init` writes contains absolute paths for this machine — add the
files above to your `.gitignore` rather than committing them.

**A client that is not in the list** works too, as long as it can start a
stdio MCP server: give the server `AGENT_BUS_NAME=<repo>/<client>` and
`AGENT_BUS_REPO`, or start it as `agent-bus serve --client <id>` from
inside the repo. If its hooks follow the common contract (plain stdout
becomes context; `{"decision": "block", "reason": …}` keeps the turn
open), point them at `agent-bus hook-user-prompt --client <id>` and
`agent-bus hook-stop --client <id>`.

**Name derivation.** The repo's name is the slug of its basename:
`~/websites/acme.dev` → `acme-dev`, `~/projects/my_thing` → `my-thing`.
Collisions **within one scan** are resolved by prefixing the parent dir
(`projects-foo` vs `websites-foo`), and the plan warns when a name is
already registered for a different repo path.

Two repos with the same basename wired in **separate** `init` runs are the
gap: neither run can see the other, and the warning only appears once one
of them has actually connected. They would then share a name, and so an
inbox. `whoami` reports it, and `agent-bus agents` shows one name against
the wrong path. Wire such repos in a single `--scan`, or pin one with a
`.agent-bus-name` file.

**Per-repo overrides.**

- Drop a `.agent-bus-name` file in any repo containing a single line
  with the desired repo name. `agent-bus init` will use that instead of
  the slug. Useful for keeping a name other agents already know.
- Drop a `.agent-bus-ignore` file (empty) in any repo to opt it out
  entirely. `init` skips the repo, and a client whose MCP server or hooks
  are configured once per user — so they follow you into every repo —
  refuses to join the bus there: the server exits with a message, and the
  hooks stay silent.

**Idempotency.** Re-running `init` is safe: it detects its own previous
output and refreshes it without duplicating hooks or allow-list
entries. Hand-written `agent-bus` entries are left alone unless you
pass `--force`, and a config file that cannot be parsed is reported and
never overwritten.

**Useful flags.**

```
--clients a,b   which clients to wire: claude, codex, agy, opencode (default: claude)
--scan          treat paths as roots; walk for git repos
--apply         actually write (required for --scan; single-repo is implicit)
--force         overwrite hand-written agent-bus entries
--prefix STR    prepend a slug to every derived name (e.g. `--prefix work-`)
--name NAME     explicit repo name (single-repo init only)
--bin-path PATH override the agent-bus binary path written into the configs
--json          emit the plan as JSON without applying (includes each client's name)
```

### Upgrading an existing install

Before per-client identities, each repo had one agent named after the
repo (`acme-dev`). Those names keep working: an agent without a client
part is simply a repo with one agent in it, and mail to `acme-dev`
reaches it as before. Upgrading the package alone changes nothing.

1. Upgrade (`pipx upgrade agent-group-mcp`). The database is migrated
   the first time any command runs, after a copy is saved next to it.
   Sessions that are still running the old version keep working.
2. Preview the new wiring: `agent-bus init --scan <roots>`. A repo wired
   the old way shows as `refresh` with
   `renaming from 'acme-dev' to 'acme-dev/claude'`.
3. Apply it (`--apply`), adding `--clients …` for the other clients you
   use. The old name is retired from the roster. Unread mail addressed to
   it is not lost: `acme-dev` is now the repo's address, and the first
   agent there to read picks it up. A `.agent-bus-name` file keeps naming
   the repo, and `wake.json` entries keyed by the old name now apply to
   the whole repo — neither needs editing.
4. Restart the clients so they start the server under the new name.

If you wired a client yourself — a hand-written config, or one produced
by your own tooling — it keeps its old name until you change it: set
`AGENT_BUS_NAME` to `<repo>/<client>` there (`agent-bus init --json
--clients <client>` prints the exact name), and add `--client <id>` to its
hook commands. For Codex the second part is not optional: Codex parses
hook output that starts with `[` as JSON and discards the hook when that
fails, which is what the plain-text `[agent-bus] …` header looks like.
`--client codex` switches the prompt hook to the JSON form Codex expects.

---

## Wiring it up manually (single repo, no `init`)

Shown for Claude Code; for the other clients the quickest reference is to
run `agent-bus init --clients <client>` in a scratch repo and read what it
wrote.

### 1. `.mcp.json` (one per repo)

Each repo gets its own MCP server with its own identity. Assuming the
pipx install above, `agent-bus serve` is on `$PATH`:

```jsonc
{
  "mcpServers": {
    "agent-bus": {
      "command": "agent-bus",
      "args": ["serve"],
      "env": {
        "AGENT_BUS_NAME": "repo-a/claude",
        "AGENT_BUS_REPO": "/path/to/repo-a"
      }
    }
  }
}
```

If Claude Code's subprocess environment doesn't inherit `~/.local/bin`,
use the absolute pipx path instead, e.g.
`"command": "/home/<you>/.local/bin/agent-bus"`.

In repo B, the same file uses `"AGENT_BUS_NAME": "repo-b/claude"` and the
repo B path. Same `~/.claude-agent-bus/bus.db` is shared automatically.

### 2. `.claude/settings.json` (one per repo)

```jsonc
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "AGENT_BUS_NAME=repo-a/claude agent-bus hook-user-prompt --client claude"
          }
        ]
      }
    ],
    "Stop": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "AGENT_BUS_NAME=repo-a/claude agent-bus hook-stop --client claude"
          }
        ]
      }
    ]
  }
}
```

- `hook-user-prompt` reads the inbox, prints any pending messages, and
  exits 0 — so they show up as extra context for the next response.
- `hook-stop` reads the inbox; if there is nothing this agent must act on
  it exits 0 (allow stop). Otherwise it emits
  `{"decision":"block","reason":"…"}` so the agent keeps the turn open and
  replies via `send_message`.
- `--client` selects the output format the client expects and marks the
  hook as belonging to that client, so `init` can refresh it later without
  touching another client's hooks in the same file.

If you run the CLI from a different `$PATH`, replace `agent-bus` with the
absolute path to the script.

**Waking an idle session** (Claude Code 2.1.290 or later) takes one more
hook, on both `SessionStart` and `Stop`:

```jsonc
{
  "matcher": "",
  "hooks": [
    {
      "type": "command",
      "command": "AGENT_BUS_NAME=repo-a/claude agent-bus hook-watch --client claude --max-seconds 86400 ; [ $? -ne 10 ] || exit 2",
      "asyncRewake": true,
      "timeout": 86430,
      "rewakeSummary": "agent-bus: new mail"
    }
  ]
}
```

Claude Code runs it in the background and starts a turn when it exits 2.
`hook-watch` exits 10 when it has mail and the command turns that, and only
that, into 2: an `agent-bus` too old to know `hook-watch` exits 2 from its
argument parser, which must not wake the model. Do not end this command in
`|| true` — that would swallow the wake too. Keep `timeout` above
`--max-seconds`, so the watcher ends on its own before Claude Code kills it.

**Hooks configured once per user.** A client whose hooks live in a
user-level file cannot carry a per-repo name. Leave the name out —
`agent-bus hook-stop --client codex` — and the hook reads the repo from its
payload, looks up the agent that client registered there, and stays silent
in repos that are not on the bus.

### 3. Pre-approve the MCP tools (optional but recommended)

By default Claude Code will prompt you the first time it calls each
`mcp__agent-bus__*` tool. To skip those prompts, drop this allowlist
into the same `.claude/settings.json`:

```jsonc
{
  "permissions": {
    "allow": [
      "mcp__agent-bus__whoami",
      "mcp__agent-bus__list_agents",
      "mcp__agent-bus__send_message",
      "mcp__agent-bus__read_inbox",
      "mcp__agent-bus__read_thread",
      "mcp__agent-bus__tail_audit",
      "mcp__agent-bus__set_session"
    ]
  }
}
```

---

## Worked example: three-way exchange

Open three terminals.

**Terminal A — Claude session in repo A** (`AGENT_BUS_NAME=alpha`):

```text
> Use the agent-bus MCP to greet beta and the human.
[claude calls send_message(to="*", body="hi everyone, alpha here")]
```

Audit log gains:

```json
{"op":"send","actor":"alpha","from":"alpha","to":"beta","body_preview":"hi everyone, alpha here", ...}
{"op":"send","actor":"alpha","from":"alpha","to":"human","body_preview":"hi everyone, alpha here", ...}
```

**Terminal B — Claude session in repo B** (`AGENT_BUS_NAME=beta`):

The next user prompt fires `hook-user-prompt`, which prints:

```
[agent-bus] 1 new message(s) since last turn:
- from alpha to everyone on the bus at 2026-05-13T... (thread <id>): hi everyone, alpha here
```

Claude replies with `send_message(to="alpha", body="hey alpha, beta here", thread_id="<same>")`. If Claude tries to stop without responding, the Stop hook blocks the turn with that exact reason payload, forcing it to handle the message first.

**Terminal C — human** running `agent-bus chat`:

```text
$ agent-bus chat
agent-bus chat: connected as 'human' (default target *).
[human → *] hello both
[chat] broadcast → alpha, beta (2 msg)

<alpha → human> [thread …] hi everyone, alpha here
[human → *] @alpha thanks for the ping!
[chat] sent → alpha (id 7c2a…)
```

All three participants see each other's messages and can chain replies
on the same `thread_id`.

---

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

---

## Environment variables

| Variable                          | Used by            | Meaning                                                                                  |
| --------------------------------- | ------------------ | ---------------------------------------------------------------------------------------- |
| `AGENT_BUS_NAME`                  | server, hooks, CLI | The agent's full name. Wins over everything else.                                        |
| `AGENT_BUS_REPO`                  | server, hooks      | The repo this agent works in.                                                            |
| `AGENT_BUS_CLIENT`                | server, hooks      | Client id, same as `--client`; used to derive the name when `AGENT_BUS_NAME` is unset.   |
| `AGENT_BUS_SESSION`               | server, hooks      | A label this session asks for: it becomes `<repo>/<client>-<label>`.                    |
| `AGENT_BUS_INSTANCE`              | server, hooks      | `1`..`99`: the session number this session asks for.                                     |
| `AGENT_BUS_SPAWN_TOKEN`           | server             | Set by `agent-bus spawn` in the command it launches; proves the session is the one that spawn started, however late it joins. Not for hand use. |
| `AGENT_BUS_SESSIONS`              | server, hooks      | `0` turns session addresses off: every session of a client shares `<repo>/<client>`.     |
| `AGENT_BUS_SESSION_RESUME_HOURS`  | server             | How long an ended session's address stays reserved for its own comeback. Default `1`, `0` disables. |
| `AGENT_BUS_PROCESS_LOOKUP_TIMEOUT`| server, hooks      | Seconds to wait for `ps` where there is no `/proc` (macOS). Default `2`.                 |
| `AGENT_BUS_FANOUT_MAX_IDLE_DAYS`  | senders            | Skip long-idle clients in repo-wide and broadcast sends. Default `14`, `0` disables.     |
| `AGENT_BUS_HOOK_PAYLOAD_TIMEOUT`  | hooks              | Seconds a hook waits for its input payload before going on without it. Default `5`.     |
| `AGENT_BUS_HOOK_TIMEOUT_MS`       | opencode plugin    | Milliseconds the plugin waits for a hook before sending the model request anyway. Default `10000`. |
| `AGENT_BUS_DB`                    | everything         | Database path. Default `~/.claude-agent-bus/bus.db`.                                     |
| `AGENT_BUS_AUDIT_LOG`             | everything         | Audit log path. Default `~/.claude-agent-bus/audit.log`.                                 |
| `AGENT_BUS_BIN`                   | `init`             | The `agent-bus` path to write into configs (same as `--bin-path`).                       |
| `AGENT_BUS_NATIVE_WAKE`           | `init`, wake paths | `0` turns native wake off: no wake hooks from `init`, and existing ones stand down. Default on. |
| `AGENT_BUS_WATCH_POLL_SECONDS`    | `hook-watch`       | How often a watcher looks for mail. Default `2`.                                         |
| `AGENT_BUS_WATCH_HOURS`           | `init`             | How long each watcher waits before giving up. Default `24`.                              |
| `AGENT_BUS_WAKES_PER_HOUR`        | wake paths         | Native wakes allowed per agent per hour. Default `20`, `0` removes the limit.            |
| `AGENT_BUS_CLAUDE_BIN`            | `init`             | The Claude Code executable asked for its version. Default `claude`.                      |
| `AGENT_BUS_CLIENT_VERSION_TIMEOUT`| `init`             | Seconds to wait for that answer. Default `10`.                                           |
| `AGENT_BUS_CODEX_BIN`             | senders            | The Codex executable that queues a turn. Default: the one the session runs.              |
| `AGENT_BUS_AGY_BIN`               | senders            | The agy executable that starts a turn. Default: the one the session runs.                |

---

## Running the tests

```bash
pip install -e ".[dev]"
pytest
```

The suite covers:

- whoami / env-derived identity, and identity derived from `--client` + repo
- send → read round trip
- broadcast hits all peers, not the sender
- repo-wide addressing, unknown recipients, claiming (incl. two processes racing to claim)
- schema migrations: fresh and 0.4.x databases, concurrent starters, backup, newer-epoch refusal
- `init` per client: written files, idempotency, upgrade of old wiring, unparseable configs left alone
- the generated opencode plugin, driven with fakes under Node (skipped without `node`)
- audit log: one line per op, valid JSON, sha256 matches body, preview ≤ 200 chars
- thread retrieval ordering
- concurrent writers (2 subprocesses × 50 messages each, no loss, no dup `message_id`)
- `hook-stop` empty → exit 0, no stdout
- `hook-stop` with pending → exit 0, valid JSON with `decision: "block"` and bodies in `reason`
- `hook-user-prompt` with pending → bodies in stdout, inbox empty after
- `agent-bus tail -f` integration: send a message in a subprocess, assert it appears within 1s
- config: shipped defaults, deep merge of a user file, unreadable or malformed files
- repo identity: URL normalisation (ssh, https, ports, host aliases), resolving a repo from the roster and from scanned roots
- spawn: command rendering per client, the tmux calls (with a stand-in `tmux`), the cap, cloning, worktrees and their carried-over files, dry runs, registration on the bus
- dispatch: the Asana source, rules, playbooks, state file, notifiers and timer files, driven with fake HTTP, SMTP, tmux and timers (no network)
- authority: token hashing and revocation, verified and forged marks in hook output and `read_inbox`, the audit role, token secrecy in spawn commands and the database, and the dispatcher's start, stop and status
- dispatch triage: candidates, decisions, fallbacks and dry runs, approvals through the dispatcher, unmapped repos, implementation repo patterns, routing policy and the decision model in shadow and active mode (fake HTTP, no Ollama), and `agent-bus resume`
- state reporting: `set_session(state=...)`, the hooks' `working` / `waiting`, and renames carrying the state
- status: states, liveness, `--all`, the `--json` keys
- native wake: `hook-watch` waking, giving up, handing over to a newer watcher, following a session's address, standing down for `wake.json`, the rate limit, a stop signal; the Claude Code hook command's exit codes run for real; Codex routes kept by the hooks and `codex queue` run by senders (with a stand-in `codex`); agy's registration request, private credential store and `agy agentapi send-message` run by senders (with a stand-in `agy`); the opencode plugin's watcher under Node

---

## Contributing

PRs welcome. The codebase is small and intentionally stays that way.

- Install for development: `pip install -e ".[dev]"` (use a venv).
- Run the test suite: `pytest`.
- Style: no formatter pinned, but match what's already there. Type hints
  are encouraged but not enforced.
- All `messages` data and the audit log live under `~/.claude-agent-bus/`
  by default. Pytest fixtures redirect to a per-test `tmp_path` via the
  `AGENT_BUS_DB` / `AGENT_BUS_AUDIT_LOG` env vars — please use them in
  new tests so they never touch a developer's real bus.
- Never commit personal data, real agent names tied to private projects,
  or absolute filesystem paths. The `.gitignore` already excludes
  `*.db`, `audit.log`, `chat_history`, and `.claude-agent-bus/`.

## Spawning sessions (`agent-bus spawn`)

```bash
agent-bus spawn --repo <name> --client <claude|codex|agy|opencode> [--model M] \
    --name <session> --prompt-file F [--worktree <base-ref>] [--clone] \
    [--no-remote] [--dry-run] [--json]
```

`spawn` opens one tmux window per session, all in one tmux session
(`agents` by default), named after the session. The client starts
interactively in the repo's folder with the contents of the prompt file as
its first message, and the window stays open with a login shell after the
client exits, so you can read what happened. Attach with
`tmux attach -t agents`.

```bash
echo "Fix the login redirect loop and open a pull request." > /tmp/prompt.txt
agent-bus spawn --repo repo-a --client claude --name fix-login --prompt-file /tmp/prompt.txt --dry-run
agent-bus spawn --repo repo-a --client claude --name fix-login --prompt-file /tmp/prompt.txt
agent-bus status
```

- **`--repo`** takes a repo's bus name, its id (`github.com/example-org/repo-a`),
  a remote URL, or a unique ending of the id (`example-org/repo-a`,
  `repo-a`). It is resolved to a clone on this machine from the roster,
  then by scanning `repos.roots`. A git worktree is never chosen over its
  main clone, and two different clones that match give exit 2 with both
  paths listed. A repo that is not on this machine exits 1 (see Missing
  clone).
- **Address.** The session becomes `<repo>/<client>-<label>`, for example
  `repo-a/claude-fix-login`; the label is `--name`, at most 24 characters
  (lowercase letters, digits and single dashes, starting with a letter; a
  `--name` that starts with `-` is refused with exit 2).
  Spawn registers it on the roster in state `starting` and starts the
  client with `AGENT_BUS_SESSION=<label>`, so the client's MCP server
  claims exactly that address. The repo must be wired for that client
  (`agent-bus init`). The prompt file is passed to the client as one
  argument, so a file whose first character is `-` (a list item, `---` front
  matter) is refused with exit 2: start it with text, a space or a blank
  line.
- **tmux** is needed for this command only; it is not a dependency of the
  package, and `status` never uses it. Without tmux, spawn exits 1, writes
  nothing to the bus and prints the `cd <dir> && <command>` line to run by
  hand.
- **Remote Control** is on by default for the clients that have it
  (`claude`, `agy`). `--no-remote` turns it off.
- **Cap.** At most `spawn.max_sessions` (default 10) spawned sessions can
  be active (`starting`, `running`, `working` or `waiting`). Another spawn
  exits 4 and names the running ones. A session that reported `done`, or
  has ended, does not count. Spawning a name whose address is still active
  exits 1.
- **Missing clone.** A repo that is not on this machine is cloned only
  with `--clone`, into `repos.clone_root`. Without it, spawn exits 1 and
  prints the `git clone -- <url> <dir>` command. When a clone exists but is
  in a folder spawn does not scan, the message also suggests adding that
  folder to `repos.roots`. The clone runs as
  `git clone -- <url> <temporary sibling>` and the folder is renamed into
  place only when git succeeds, so a failed or timed-out clone leaves
  nothing behind. A folder that already exists at the destination is reused
  only when it is a complete clone of that repo (`git rev-parse --verify
  HEAD` succeeds); a partial one is refused, naming the directory. The
  folder name is the last part of the repo id and must start with a letter,
  digit or underscore (`.git.git` or `.cargo` are refused; repeated `.git`
  suffixes are dropped). When that folder already holds a different repo,
  the clone goes to `<owner>-<name>` beside it (spawn says so); if that is
  taken too, spawn refuses and names both paths. A repo cloned this way is
  wired for the spawned client, so the new session can join the bus, except
  when a wiring file's folder is a symlink leading outside the clone: spawn
  then writes nothing and says how to wire it by hand. With neither
  `repos.clone_root` nor `repos.roots` set, `--clone` exits 2 naming the
  key.
- **Opted-out repos.** A repo with a `.agent-bus-ignore` file is refused
  (exit 1): a session there can never join the bus.
- **Early checks.** The command template and the `worktree_links` entries
  are rendered with sample values first, so a typo in `config.json` fails
  before anything is cloned, created or linked. A client key that is not a
  valid client id exits 2. Expected failures print `agent-bus: <message>`
  and the notes gathered so far, never a traceback.
- **Registration.** The roster rows, the `starting` state and the spawn
  record are written just before the tmux window opens. If tmux refuses,
  exactly what the spawn wrote is removed and any earlier record or state
  is restored.
- **`--worktree <base-ref>`** runs the session in a new detached git
  worktree (`git worktree add --detach -- <dir> <base-ref>`). By default
  (`spawn.worktree_root` is `null`) it is `<clone>/.worktrees/<label>`, and
  `/.worktrees/` is added to the repository's shared `info/exclude` (never
  to a tracked file), once, so git does not list it. With
  `spawn.worktree_root` set, it is `<root>/<group>/<label>` as before and
  nothing is excluded. No fetch is done, so the ref is used as it is
  locally. An existing worktree directory is reused only when it is
  a git worktree of that clone; anything else at that path is refused.
  Why inside the clone: Claude Code, Codex and Antigravity CLI ask whether
  to trust any new folder, which an unattended session cannot answer.
  Claude Code and Codex treat a folder inside a trusted clone as trusted,
  so the worktree starts without a prompt; Antigravity CLI asks again
  unless you opt in to `spawn.clients.agy.worktree_trust` (below), in which
  case answer it in the tmux window; opencode never asks. The trade-off: tools
  that scan or mount the main folder (IDEs, containers, file watchers) also
  see `.worktrees/`. Repo discovery (`init --scan`, `repos.roots`) skips
  `.worktrees` folders, so they are never taken for repos.
  Worktrees lose untracked files, so the client's wiring files and every
  existing entry of `spawn.carry_over` are symlinked in from the clone
  (an entry must be a relative path without `..`; the entry itself may be a
  symlink). A path that already exists in the worktree is left alone and
  nothing is deleted. For Claude Code, spawn also writes a worktree-local
  `.claude/settings.local.json` (a regular file, never a link into the
  clone). It starts from the clone's own file when that is a JSON object,
  lists `agent-bus` in `enabledMcpjsonServers` so the server starts without
  an approval prompt, and, when the worktree's `.claude/settings.json` (for
  example a committed copy) lacks the agent-bus hooks, adds those hooks and
  the agent-bus tool permissions, with the clone's wiring name and binary.
  Spawn says "hooks added through .claude/settings.local.json" when it did
  that, and adds the file to the shared `info/exclude` only if
  `git check-ignore` says git would list it. A wiring file the repo tracks
  that this does not make up for (for example `.mcp.json`) keeps its
  committed copy; spawn prints a note naming it.
  Client state kept outside the repo is linked by the client's
  `worktree_links` list (`source` and `target` templates with
  `{clone_key}`, `{work_dir_key}`, `{clone}`, `{work_dir}`). The Claude
  default links `~/.claude/projects/<clone key>/memory` to the worktree's
  key, so project memory carries over; a key is the absolute path with every
  non-alphanumeric character replaced by `-`. Links are relative (for
  memory, `../<clone key>/memory`), so they still resolve when the client's
  state folder is synced to a machine with another home path. Nothing is
  linked if the source is missing or the target exists. Set
  `spawn.clients.claude.worktree_links` to `[]` to switch it off.
- **`--dry-run`** prints the address, folder and command, and changes
  nothing (no tmux, no clone, no worktree, no link, no database write,
  not even the repo id cache). `--json`
  prints the same as an object.

Exit codes: `0` started (or dry run), `1` could not start (no tmux, no
local clone of the repo, name already active, a malformed `config.json` or
a template typo), `2` bad usage (ambiguous repo, unknown client, a model
for a client that has no model option, a `--name` or prompt file that
starts with `-`, `--clone` with no clone folder configured), `4` the cap is
reached.

### Configuration (`config.json`)

Settings live in `config.json` beside the database
(`~/.claude-agent-bus/config.json`). It is optional: the shipped defaults
below apply, and your file is merged over them key by key. Objects merge,
lists and scalars replace, and `null` removes a fragment. A malformed file
stops `spawn` with an error naming it; `status` warns and carries on.
`agent-bus config show [--json]` prints the file path and the effective merged config.

```json
{
  "repos": {
    "remote": "origin",
    "host_aliases": {"ssh.github.com": "github.com", "altssh.gitlab.com": "gitlab.com"},
    "roots": [],
    "scan_depth": 6,
    "clone_root": null,
    "clone_url": "git@{host}:{path}.git",
    "git_timeout_seconds": 30,
    "id_recheck_seconds": 3600,
    "status_budget_seconds": 5,
    "clone_timeout_seconds": 600
  },
  "status": {
    "hide_done_after_seconds": 86400
  },
  "spawn": {
    "max_sessions": 10,
    "startup_grace_seconds": 120,
    "tmux_bin": "tmux",
    "tmux_session": "agents",
    "tmux_timeout_seconds": 10,
    "after_exit": "exec $SHELL -l",
    "strip_env": ["CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_EFFORT", "CLAUDE_PLUGIN_DATA", "CLAUDE_CODE_BRIDGE_SESSION_ID"],
    "worktree_root": null,
    "carry_over": [],
    "clients": {
      "claude": {"command": ["claude", "-n", "{name}", "--permission-mode", "auto"], "model": ["--model", "{model}"], "remote": ["--remote-control", "{name}"], "prompt": ["{prompt}"],
        "resume": ["claude", "--resume", "{label}"],
        "resume_prompt": ["claude", "--resume", "{session_id}", "--permission-mode", "auto"],
        "session_link": {"env": "CLAUDE_CODE_BRIDGE_SESSION_ID", "url": "https://claude.ai/code/{id}", "label": "Remote Control"},
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u276f\\s*(\\x1b\\[2m[^\\n]*)?$", "tail_lines": 8, "escapes": true},
        "transcripts": "~/.claude/projects/{work_dir_key}/*.jsonl",
        "worktree_links": [{"source": "~/.claude/projects/{clone_key}/memory", "target": "~/.claude/projects/{work_dir_key}/memory"}]},
      "codex": {"command": ["codex"], "model": ["-m", "{model}"], "remote": null, "prompt": ["{prompt}"], "resume": ["codex", "resume"], "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u203a(\\x1b\\[[0-9;]*m)*[ \\t]*(\\x1b\\[2m[^\\n]*)?$", "tail_lines": 8, "escapes": true},
        "user_wired": ["-c", "mcp_servers.agent-bus.env_vars=[\"AGENT_BUS_SESSION\", \"AGENT_BUS_SPAWN_TOKEN\", \"AGENT_BUS_AUTHORITY_TOKEN\", \"AGENT_BUS_REPO\", \"AGENT_BUS_DB\", \"AGENT_BUS_AUDIT_LOG\"]"]},
      "agy": {"command": ["agy", "--mode", "auto", "--add-dir", "{dir}"], "model": ["--model", "{model}"], "remote": ["--remote-control"], "prompt": ["-i", "{prompt}"], "resume": null, "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u2500{10,}[^\\n]*\\n(\\x1b\\[[0-9;]*m)*>(\\x1b\\[[0-9;]*m)*[ \\t]*(\\x1b\\[38;5;246m[^\\n]*)?\\n(\\x1b\\[[0-9;]*m)*\u2500{10,}", "tail_lines": 8, "escapes": true},
        "worktree_trust": {"enabled": false, "file": "~/.gemini/antigravity-cli/settings.json", "key": "trustedWorkspaces"}},
      "opencode": {"command": ["opencode", "--standalone", "--auto"], "model": null, "remote": null, "prompt": ["--prompt", "{prompt}"], "prompt_delivery": "paste", "prompt_ready_seconds": 6, "process_name": null, "resume": null, "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^[^\u2503\\n]*\\n([ \\t]*\u2503[ \\t]*\\n)+[ \\t]*\u2503[^\\n]*\\n[ \\t]*\u2579", "tail_lines": 12, "escapes": false},
        "model_env": {"OPENCODE_CONFIG_CONTENT": {"model": "{model}"}}}
    }
  },
  "dispatch": {
    "env_file": null,
    "max_spawns_per_run": 4,
    "soft_limit": 6,
    "resume_max_transcript_mb": 20,
    "bus_sender": "dispatch",
    "worktree_cleanup": {"enabled": true},
    "window_cleanup": {"enabled": false, "idle_minutes": 240, "max_per_run": 5},
    "working_hours": {"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:00", "end": "19:00"},
    "label": {"template": "t{gid_suffix}-{slug}", "gid_suffix_length": 8},
    "handoff_channel": "{label}",
    "templates_dir": null,
    "prompts_dir": null,
    "title_max_chars": 120,
    "overlap_max_items": 10,
    "fetch_timeout_seconds": 120,
    "schedule_tolerance_seconds": 30,
    "message_retention_days": 30,
    "drafts": {"sending_stale_minutes": 30},
    "notify_on": ["waiting", "done", "ended", "spawn_failed", "notify", "needs_approval", "worktree_removed", "message", "draft_ready", "needs_owner", "incident_opened", "incident_closed", "incident_report"],
    "dispatcher": {"client": "claude", "model": null, "label": "dispatcher", "group": "dispatcher", "dir": null, "playbook": "dispatcher", "remote": true, "keep_alive": false},
    "triage": {"enabled": true, "fallback_after_minutes": 60},
    "routing": {"enabled": false, "clients": {"claude": {"weight": 3, "types": {}, "per_complexity": 1, "models": []}, "codex": {"weight": 2, "types": {}, "per_complexity": 0, "models": []}, "agy": {"weight": 2, "types": {}, "per_complexity": 0, "models": []}}, "complexity": {"max": 5, "signals": []}, "overrides": [],
      "quota": {"enabled": false, "max_age_minutes": 30, "snapshot_dir": null, "record_min_interval_seconds": 20, "weight": 0.5, "min_remaining_percent": 5, "exhausted_factor": 0.0, "reset_soon_minutes": 30, "reset_soon_factor": 0.5,
        "clients": {"claude": {"reader": "snapshot"}, "codex": {"reader": "codex_sessions", "sessions_dir": "~/.codex/sessions", "max_days": 2, "max_files": 5, "max_tail_bytes": 262144}}}},
    "decision_model": {"enabled": false, "mode": "shadow", "endpoint": "http://localhost:11434/v1/systemone", "allow_remote": false, "model": null, "timeout_seconds": 20, "max_state_chars": 2000},
    "defaults": {"client": "claude", "model": null, "worktree": null, "fetch": false, "clone": false, "remote": true},
    "types": {
      "notice": {"action": "notify"},
      "refinement": {"action": "spawn", "playbook": "refinement"},
      "follow-up": {"action": "spawn", "playbook": "follow-up", "resume_playbook": "follow-up-resume"},
      "implementation": {"action": "spawn", "playbook": "implementation", "repos": []}
    },
    "rules": [
      {"type": "refinement", "section": ["(?i)refine"]},
      {"type": "follow-up", "handled_as": ["refinement", "follow-up"], "new_comment": true},
      {"type": "implementation", "section": ["(?i)^(to ?do|ready|in progress)"]}
    ],
    "sources": {
      "asana": {"enabled": false, "base_url": "https://app.asana.com/api/1.0", "token_env": "ASANA_TOKEN", "workspace": null, "lookahead_days": 0, "page_size": 100, "max_pages": 10, "timeout_seconds": 30, "max_retry_wait_seconds": 30, "ignore_own_comments": true, "comment_authors": [], "unmapped_repos": [], "projects": {}, "schedule": null},
      "slack": {"type": "slack", "enabled": false, "base_url": "https://slack.com/api", "token_env": "AGENT_BUS_SLACK_TOKEN", "owner_id": null, "timeout_seconds": 30, "max_retry_wait_seconds": 30, "min_interval_seconds": 1.2, "max_calls_per_run": 40, "page_size": 200, "max_pages": 3, "initial_lookback_minutes": 0, "thread_lookback_hours": 24, "max_text_chars": 4000,
        "schedule": {"interval_minutes": 15, "hours": "working"},
        "mentions": {"enabled": true, "action": "draft", "use_search": true, "search_query": "<@{owner_id}>", "include_direct_messages": false, "conversation_types": ["public_channel", "private_channel", "mpim", "im"], "exclude_channels": [], "conversations_refresh_minutes": 720},
        "channels": {}},
      "github": {"type": "github", "enabled": false, "base_url": "https://api.github.com", "web_base_url": "https://github.com", "api_version": "2022-11-28", "accept": "application/vnd.github+json", "user_agent": "agent-bus-dispatch", "token_env": "AGENT_BUS_GITHUB_TOKEN", "timeout_seconds": 30, "max_retry_wait_seconds": 30, "page_size": 100, "max_pages": 3, "max_calls_per_run": 60, "max_untrusted_alerts_per_run": 3, "state": "open", "updated_within_days": 30, "comment_lookback_days": 14, "owner_login": null, "ignore_own_comments": true, "trusted_authors": [], "failing_conclusions": ["failure", "timed_out"],
        "schedule": {"interval_minutes": 15, "hours": "working"}, "projects": {}, "rules": []},
      "maildir": {"type": "maildir", "enabled": false, "root": null, "folders": ["INBOX"], "drafts_folder": "Drafts", "address": null, "skip_bulk": true, "initial_lookback_minutes": 0, "max_items_per_run": 50, "max_body_chars": 4000, "link_template": null,
        "schedule": {"interval_minutes": 15, "hours": "working"}, "default_action": "draft", "rules": []}
    },
    "notifiers": {
      "log": {"file": null},
      "macos": {"enabled": true, "osascript_bin": "osascript", "title": "agent-bus", "timeout_seconds": 10},
      "linux": {"enabled": true, "notify_send_bin": "notify-send", "title": "agent-bus", "timeout_seconds": 10},
      "email": {"enabled": false, "host": null, "port": 465, "security": "tls", "username": null, "password_env": null, "from": null, "to": [], "subject_prefix": "[agent-bus]", "timeout_seconds": 30}
    },
    "timer": {"name": "agent-bus-dispatch", "interval_minutes": 15, "command": ["{agent_bus_bin}", "dispatch", "run"], "environment": {}, "output_file": null, "launchctl_bin": "launchctl", "systemctl_bin": "systemctl", "timeout_seconds": 30, "always": false},
    "scanner": {"enabled": false, "client": "opencode", "model": null, "playbook": "scanner", "batch_size": 10, "max_batches_per_run": 3, "max_item_chars": 4000, "max_draft_chars": 2000, "max_question_chars": 500, "timeout_seconds": 300, "dir": null,
      "clients": {
        "opencode": {"command": ["opencode", "run", "--file", "{prompt_file}", "{instruction}", "--standalone", "--agent", "scanner"],
          "instruction": "Follow the instructions in the attached file exactly. Answer with one JSON object and nothing else.",
          "pass_env": ["PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"],
          "env": {"OPENCODE_CONFIG_CONTENT": {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
            "agents": {"scanner": {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]}}}},
          "model_env": {"OPENCODE_CONFIG_CONTENT": {"model": "{model}"}}}}},
    "incident": {"client": "claude", "model": null, "group": "ops", "dir": null, "label_prefix": "incident", "remote": true, "max_spawns_per_hour": 2, "max_running": 2, "max_open_hours": 24, "max_alert_chars": 1000, "max_report_chars": 3000, "max_key_chars": 200, "max_name_chars": 120, "max_time_chars": 60, "max_url_chars": 500, "tools_hint": "the server-management tools available in this session"}
  }
}
```

- `repos.roots`: folders scanned (to `scan_depth`) for clones the roster
  does not know, for example `["~/code"]`. `repos.clone_root` is where
  `--clone` clones to; `clone_url` builds the URL from `{host}` and
  `{path}` of the repo id, and any other placeholder or stray brace is
  rejected when the config is loaded. `id_recheck_seconds` is how long a
  cached repo id is trusted before `status` asks git again; an id is never
  cached from a failed or timed-out lookup, and a repo whose remote was
  added or changed later is found again. A repo with no `origin` is
  remembered as such for `repos.id_recheck_seconds`, so `status` and `spawn`
  do not ask git about it each time; `status` spends at most
  `repos.status_budget_seconds` (default 5) on git lookups per call.
- `--repo` matches any group name the roster holds for a clone. Repo URLs
  with a query, a fragment, or an ambiguous authority (`#`, `?`, `\`,
  whitespace, a userinfo or host starting with `-`) are not accepted as
  remotes; the clone URL passed to git is rebuilt from the parsed parts.
- Spawn puts a per-spawn token, `AGENT_BUS_SPAWN_TOKEN`, in the launched
  client's environment; the session's MCP server presents it when it joins.
  The session that carries the token keeps its `starting` state and spawn
  record however long it takes to join (a client may wait on a folder-trust
  or MCP-approval prompt). A session that claims a spawned address without
  the matching token is not the session spawn started: it never inherits the
  state, and the spawn record is removed, so it shows as a normal session.
  Until it joins, a spawned session shows `starting`, then `ended` once
  `spawn.startup_grace_seconds` has passed; it is live again, with its tmux
  location and counted against `spawn.max_sessions`, as soon as it joins. A
  dead spawned session that already reported `working` or `waiting` shows as
  `ended` even inside the startup
  grace (only a session that never reported shows `starting`).
- `spawn.strip_env` lists variables removed from the launched client and
  from the tmux session, so a spawned client does not think it is a child
  of the session that started it (the tmux server keeps the environment of
  whoever started it). The list includes `CLAUDE_CODE_BRIDGE_SESSION_ID`, so
  a spawned session never inherits its parent's Remote Control id.
- `spawn.clients.<client>.session_link` (`{env, url, label}`) gives a session
  its own Remote Control URL as a link. Claude Code sets the variable named
  by `env` (`CLAUDE_CODE_BRIDGE_SESSION_ID`) in the environment of a session
  with Remote Control; the session's agent-bus server builds the link from
  `url` (`https://claude.ai/code/{id}`: `https` only, a literal host, and
  exactly one bare `{id}` placeholder in the path or query) and `label` (`Remote Control`) and keeps it first among the
  session's links, so `agent-bus status` (a `label: url` line under the
  session, and the `links` key of `--json`), `dispatch status` and the alerts link straight to it from a phone. It survives a later
  `set_session(links=[...])`. Nothing is added when the variable is unset or
  empty, when `session_link` is `null` (the default of every other client;
  set one for a client that exposes a similar id), or when the value holds
  anything but letters, digits, dashes and underscores.
- `spawn.worktree_root` is `null` by default: worktrees go to
  `<clone>/.worktrees/<label>` (see `--worktree`). A path puts them under
  `<root>/<group>/<label>` instead.
- The opencode template starts `opencode --standalone --auto`. By default
  opencode runs its sessions through a shared background service, whose MCP
  servers keep the environment of the launch that started the service: a
  later spawn would join the bus with an earlier spawn's token and be taken
  for a stranger. `--standalone` runs a private server with the environment
  of the launching process.
- Codex is usually wired once per user (`[mcp_servers.agent-bus]` in
  `~/.codex/config.toml`, or under `$CODEX_HOME`). When spawn finds that, it
  does not claim the repo is unwired; it adds the `user_wired` fragment
  (below), because Codex does not pass `AGENT_BUS_SESSION` to MCP servers
  that a user-level wiring does not name. If the session is still named
  after the folder rather than the label and `agent-bus status` does not
  link it to the spawn, wire the repo (`agent-bus init --clients codex`),
  which passes the variables through.
- Codex: the managed per-repo block passes `AGENT_BUS_SPAWN_TOKEN` to the
  MCP server along with `AGENT_BUS_SESSION`, so a spawned Codex session is
  linked to its spawn. A repo wired for Codex by an earlier version needs
  `agent-bus init --clients codex` again to get the token. When Codex is
  wired for the user only, the client's `user_wired` fragment (a list of
  arguments, `-c mcp_servers.agent-bus.env_vars=[...]` by default) is added
  right after `command`, so the spawned session passes the variables through
  for that launch; a repo-wired or unwired clone does not get it. Set
  `user_wired` to `null` to switch it off.
- opencode has no model flag, so its template sets `model_env` instead:
  `agent-bus spawn --client opencode --model <model>` puts
  `OPENCODE_CONFIG_CONTENT='{"model":"<model>"}'` in the launched command.
  A client with neither `model` nor `model_env` still refuses `--model`.
  Known limit: opencode 2.4.1 ignores the models of some providers (a local
  Ollama provider was seen; a Google model was honoured) when it starts
  with `--prompt`. The template therefore sets `"prompt_delivery": "paste"`:
  opencode starts without a prompt, spawn waits `prompt_ready_seconds`
  (6 by default) and pastes the prompt file into the window (`tmux
  load-buffer`, `paste-buffer`, Enter), so the prompt still never travels in
  an argument and the model applies. A client that runs under another
  process name than its command's basename (a launcher script) sets
  `process_name` (at most 15 characters, no slash) for the check that the
  paste reaches the client and not a shell; the check cannot be skipped. If the paste fails the session stays
  open and the result carries a note. `"prompt_delivery": "argv"` (the
  default for every other client) passes the `prompt` fragment on the
  command line.
- agy sessions are started with `--add-dir {dir}`, which opens the working
  folder as a workspace; without it agy loaded no workspace plugin, so the
  agent-bus tools were missing and the session stayed `starting`
  (agy 1.5.17).
  Checked with agy 1.5.17 and 1.5.18: a session started in the clone itself
  joins the bus; agy asks once per conversation before it calls an agent-bus
  tool unless you allow those tools in its settings. A worktree session used
  to stay `starting`. The cause: agy does not load a workspace plugin whose
  files are symlinks (`agy plugin validate` accepts both forms, and the same
  files as real files load; tried and ruled out as the cause: folder trust,
  `--add-dir`, the repo path in `mcp_config.json`). Spawn links the plugin
  files into a worktree like every other wiring file, so for agy it then
  replaces those links with real copies of the clone's files (byte for byte,
  still naming the clone, kept out of `git status` through
  `.git/info/exclude`); the worktree session now joins the bus. A plugin file
  the repo itself tracks is left as it is. Dry runs copy nothing.
- `spawn.clients.agy.worktree_trust` (`enabled` false by default, `file`,
  `key`) carries folder trust over to worktrees for Antigravity CLI. It acts
  only when the clone is already listed under `key` in that JSON file; the
  worktree path is then appended to the list and every other key is kept. It
  writes the client's own settings file, and a running agy may rewrite that
  file. Dry runs never write it.
- `spawn.carry_over` lists untracked files or folders of the repo to
  symlink into a worktree, for example `[".tool-config", "local-notes"]`.
- Each client has four fragments, lists of arguments, plus `worktree_links`:
  `command` always
  runs, `model` is added with `--model`, `remote` unless `--no-remote`, and
  `prompt` last. A fragment set to `null` is not available: `--model` for a
  client with `"model": null` exits 2. Placeholders: `{name}` (the
  `--name`), `{label}`, `{address}`, `{model}`, `{repo}`, `{dir}` (the work
  folder), `{prompt_file}`, and `{prompt}`. Every argument is shell-quoted
  except `{prompt}`, which becomes `"$(cat <prompt file>)"`, so the prompt
  never appears in the tmux command line. `worktree_links` is described
  under `--worktree` above (`[]` turns it off).
- `resume_prompt` and `transcripts` make a client resumable by dispatch
  follow-ups. `resume_prompt` is the command that reopens a session by its
  id (`{session_id}`, plus `{label}`, `{address}`, `{dir}`); the prompt and
  the optional `model` and `remote` fragments follow as for `command`.
  `transcripts` is a glob (`{work_dir_key}`, `{work_dir}`) for the client's
  transcript files; the session is found there by its name, and the file's
  size is checked. Only Claude Code has both by default; the others are
  `null`, so their follow-ups start a new session.
- `model_env` (opencode by default) maps environment variables to a JSON
  value with a `{model}` placeholder; it is used for `--model` when the
  client has no `model` fragment.
- A client's `resume` list is how `dispatch status` tells you to reopen a
  spawned session; it is printed after `cd` into the session's folder,
  because clients list and look up sessions by working directory.
  Placeholders: `{label}` (the spawn label) and `{dir}`. The defaults are
  `claude --resume {label}` (spawn names a Claude session after its label)
  and `codex resume` (the picker, filtered to that folder). agy and
  opencode have `null`, so no command is shown for them.

For example, to lower the cap and give Codex its working folder:

```json
{
  "spawn": {
    "max_sessions": 3,
    "clients": {"codex": {"command": ["codex", "-C", "{dir}"]}}
  }
}
```

These commands run as your user, so the file is as sensitive as a shell rc
file. The default templates start clients in their auto permission mode.

## Session status (`agent-bus status`)

`agent-bus status` shows, per repo, every live session and every spawned
session: its client, state, when it was last seen, the tmux
`session:window` it runs in, its folder when that differs from the repo's,
and its topic. Ended sessions are hidden, and so are finished ones (no
running server, state `done`) once their last report is older than
`status.hide_done_after_seconds` (default one day; see *Configuration*).
`--all` shows both; nothing is deleted from the database. With nothing to
show it prints `(no sessions running)`.

Under each session, one indented `label: url` line per link the session
attached (the Remote Control link first). Labels are flattened to one line
and only `http` and `https` links are shown.

Sessions report their state over the bus; nothing is read from terminal
panes.

| State | Where it comes from |
| --- | --- |
| `starting` | `spawn` registered the session; the client has not connected yet |
| `running` | the session is live but has not reported a state |
| `working` | the prompt hook, at the start of a turn, `set_session(state="working")`, or a wake: when the background watcher or a push hands mail over and wakes a session it is `working` (also when it was `done`; a follow-up is new work) |
| `waiting` | the stop hook when a turn really ends (the session waits for you), or `set_session(state="waiting")` |
| `done` | the agent called `set_session(state="done")`; it stays `done` until the next prompt |
| `ended` | the session registry: no running server holds the session, whatever state it last reported |

A stop hook that holds the turn open to deliver mail changes nothing, and a
hook that cannot tell which session it serves writes no state. Renaming a
session with `set_session(label=...)` carries its state and spawn record to
the new name, replacing whatever a previous holder of that label left
behind. A session that takes over a kept label starts without a state, and
a reconnect or restart of the same session's MCP server (same client
process or session id) keeps the state it reported, `done` included; the
`starting` state `spawn` wrote lasts until the session's first report. Tell spawned agents in the prompt to call
`set_session(state="done")` when their task is finished.

`agent-bus status --json` emits one object per session with the keys
`name`, `group`, `client`, `label`, `state`, `reported_state`, `state_at`,
`live`, `spawned`, `last_seen`, `topic`, `pending_count`, `repo_path`,
`repo_id`, `work_dir`, `tmux_session`, `tmux_window`, `model`, `remote`,
`links`, `role` and `resume`.

Under a spawned session that is no longer live, `agent-bus status` prints
the line that reopens it (`resume: cd <folder> && claude --resume <label>`,
from the client's `spawn.clients.<client>.resume`), the same one `dispatch
status` prints; `--json` carries it as `resume` (`null` for a live session or
a client without a `resume` template). It stays there after a window was
closed by the cleanup below.

---

## Dispatching tasks (`agent-bus dispatch`)

`agent-bus dispatch run` reads your tasks from a task source (Asana, or the
issues and pull requests of GitHub repositories, see
[GitHub issues and pull requests](#github-issues-and-pull-requests)),
classifies each task with fixed rules from `config.json`, and
either starts a session for it with `agent-bus spawn` or only notifies you.
It is meant to run from a timer, and it is off until you enable a source.
Beside task sources it can read message sources (Slack, a local Maildir),
triage new messages with a read-only scanner, keep reply drafts for your
review and start an incident session for a monitoring alert; see
[Message sources](#message-sources) and the sections after it. All of that
is off by default.

It works in one of two modes:

- **With a running dispatcher** (see [The dispatcher](#the-dispatcher)) and
  `dispatch.triage.enabled`, the timer only collects candidates: every task
  whose type has the action `spawn` is handed to the dispatcher as one
  structured bus message. The dispatcher decides per candidate: start a new
  session, resume or message an existing one, skip, or ask you. The next
  run carries the decision out.
- **Without a dispatcher**, with triage off, when the dispatcher cannot be
  messaged, or when a candidate has waited longer than
  `dispatch.triage.fallback_after_minutes`, the timer decides by the fixed
  rules alone, as it always did.

A dry run changes nothing in either mode: no bus message, no state written,
no session started.

One run does, in order:

1. Takes a run lock. When another run holds it, the run exits 0 and does nothing.
2. Checks `dispatch.working_hours`. Outside them it stops (`--ignore-hours` skips the check).
3. Sends notifications for sessions it spawned earlier whose state changed (needs review, done, ended without done), and removes worktrees whose branch has been merged (see *Worktree cleanup*).
4. Fetches the incomplete tasks assigned to the token's user that are due on or before today plus `lookahead_days`.
5. Maps each task to a repo through `projects`: the repo comes from the first of the task's memberships whose project id is a key of `projects`. A task can sit in several projects at once, so map only the projects that belong to one repo and leave shared process projects (a board every repo uses, for example) unmapped; a rule's `project` scope is separate from this mapping and can name such a shared project. A task in no configured project is ignored and not stored.
6. Classifies the task: rules are tried in order and the first match wins.
7. Spawns a session with a prompt rendered from a playbook, or notifies only, according to the action of the task's type. With a running dispatcher a spawn-action task is handed to the dispatcher instead (result `delegated`; `would_delegate` in a dry run) and starts once the dispatcher has decided.

```bash
agent-bus dispatch run [--dry-run] [--json] [--ignore-hours]
agent-bus dispatch status [--json]
agent-bus dispatch approve <task-id>
agent-bus dispatch candidates [--json]
agent-bus dispatch decide <task-id> --action start|resume|skip|ask [--source S] [--reason TEXT] [--repo REPO] [--client C] [--model M] [--clone]
agent-bus dispatch drafts list [--all] [--json]
agent-bus dispatch drafts show <id> [--json]
agent-bus dispatch drafts edit <id> --file FILE
agent-bus dispatch drafts approve <id> [--yes]
agent-bus dispatch drafts discard <id>
agent-bus dispatch decisions [--json] [--event EVENT] [--limit N]
agent-bus dispatch github add OWNER/REPO [--source NAME] [--repo REPO]
agent-bus dispatch github remove OWNER/REPO [--source NAME]
agent-bus dispatch github list [--source NAME] [--json]
agent-bus dispatch install-timer [--load] [--bin-path PATH]
agent-bus dispatch uninstall-timer [--unload] [--bin-path PATH]
agent-bus quota show [--json]
agent-bus quota record [--client C]
```

`run --dry-run` prints one decision per mapped task (type, action, result,
reason, label) and changes nothing. It applies `max_spawns_per_run`, the
soft limit and the session cap as a real run would, counting each would-be spawn, so the
report matches what a run does: it makes read-only HTTP requests, but
spawns nothing, sends no notification and creates no state file, prompt file
or lock. Start there. `--json` prints the decisions as JSON.

### Setup

Export the token under the variable name you configure, or put it in an
env file (see below), then add a `dispatch` block to
`~/.claude-agent-bus/config.json`:

```json
{
  "dispatch": {
    "env_file": "~/.claude-agent-bus/dispatch.env",
    "templates_dir": "~/.claude-agent-bus/playbooks",
    "sources": {
      "asana": {
        "enabled": true,
        "token_env": "ASANA_TOKEN",
        "projects": {
          "1000000000000001": {"repo": "example-org/repo-a", "worktree": "origin/main", "fetch": true}
        }
      }
    }
  }
}
```

The token is read from the environment variable named by `token_env`. Only
the name lives in the config; the value is never stored in the config, the
log or `dispatch.db`, and error messages name the variable only.

Launchd and systemd do not inherit your shell environment, so for timer runs
put the token (and the mail password) in `dispatch.env`, as `KEY=VALUE`
lines. The file must be owner-only (`chmod 600`); agent-bus refuses a file
that others can read. A variable already set in the process environment wins
over the file.

### Configuration reference

All keys sit under `dispatch` (unless written with another prefix, such as `spawn.`) and deep-merge over the shipped defaults.
Lists replace on merge, so a custom `rules` replaces the shipped list.
An invalid value makes the config fail to load, naming the dotted key.

| Key | Meaning (default) |
| --- | --- |
| `env_file` | Optional `KEY=VALUE` file read before each run, mode 600 (`null`) |
| `max_spawns_per_run` | New sessions (spawns and resumes) per run (`4`). The bus-wide `spawn.max_sessions` (`10`, the hard limit) applies too |
| `soft_limit` | At or above this many running sessions (counting those started this run) a new one is held for approval (`6`); `null` turns the hold off |
| `resume_max_transcript_mb` | A follow-up resumes an ended session only when its transcript is at most this many MB (`20`) |
| `bus_sender` | Sender name of the bus messages dispatch sends to live sessions (`dispatch`) |
| `worktree_cleanup.enabled` | Remove merged dispatched worktrees (`true`) |
| `window_cleanup.enabled` | Close the tmux window of a long-finished dispatched session (`false`); see *Closing finished windows* |
| `window_cleanup.idle_minutes` / `max_per_run` | Minutes a session must have been `done` before its window may close, and windows closed per run (`240`, `5`) |
| `working_hours.days` / `start` / `end` | Days and local time window in which runs act (`mon`-`fri`, `09:00`-`19:00`) |
| `label.template` | Session label template (`t{gid_suffix}-{slug}`) |
| `label.gid_suffix_length` | Characters of the task id used for `{gid_suffix}` (`8`) |
| `handoff_channel` | Handoff channel name given to the session (`{label}`) |
| `templates_dir` | Directory of playbook files that override the built-ins (`null`) |
| `prompts_dir` | Where rendered prompt files are written (`dispatch-prompts` beside the database) |
| `title_max_chars` | Cap on task text copied into a prompt (`120`) |
| `overlap_max_items` | Cap on the list of other in-flight or handled tasks of the same project (`10`) |
| `fetch_timeout_seconds` | Timeout for `git fetch` before a spawn (`120`) |
| `notify_on` | Which events notify: `waiting`, `done`, `ended`, `spawn_failed`, `notify`, `needs_approval`, `worktree_removed`, and the message events `message`, `draft_ready`, `needs_owner`, `incident_opened`, `incident_closed`, `incident_report` (all thirteen). A config that sets `notify_on` itself must list every event it wants, see *Alerts* |
| `schedule_tolerance_seconds` | Slack allowed before a source counts as due, so a timer that fires a little early still runs it (`30`) |
| `message_retention_days` | Days a seen message item is kept before a real run prunes it; items a pending or sending draft or an open incident refers to are kept (`30`) |
| `drafts.sending_stale_minutes` | Minutes after which a draft still `sending` counts as stale, and `drafts reset` may move it back to `pending` (`30`) |
| `dispatcher.client` | Client the dispatcher runs on, any configured `spawn.clients` entry (`claude`) |
| `dispatcher.model` | Model for the dispatcher (`null`: the client's default) |
| `dispatcher.label` / `group` | Label and group of its bus address `<group>/<client>-<label>` (`dispatcher`, `dispatcher`) |
| `dispatcher.dir` | Its working folder (`null`: `dispatcher` beside the database) |
| `dispatcher.playbook` | Playbook name for its prompt (`dispatcher`) |
| `dispatcher.remote` | Turn the client's Remote Control on (`true`) |
| `dispatcher.keep_alive` | A real `dispatch run` starts the dispatcher when none runs; a start failure is a warning and the run continues with the fixed rules (`false`) |
| `triage.enabled` | Hand spawn-action tasks to a running dispatcher (`true`; inert while none runs) |
| `triage.fallback_after_minutes` | A candidate the dispatcher has not decided after this many minutes is handled by the fixed rules (`60`) |
| `routing.enabled` | Choose client and model by the scoring policy (`false`) |
| `routing.clients.<client>.weight` / `types` / `per_complexity` / `models` | Score parts of a client (`claude` 3/`{}`/1/`[]`, `codex` 2/`{}`/0/`[]`, `agy` 2/`{}`/0/`[]`); see *Routing* |
| `routing.complexity.max` / `signals` | Highest complexity level and the signals that add to it (`5`, `[]`) |
| `routing.overrides` | Ordered owner overrides by repo and type (`[]`) |
| `routing.quota.enabled` | Weigh each client's score by its remaining subscription quota (`false`); see *Quota* |
| `routing.quota.max_age_minutes` | A reading older than this counts as no data, except an exhausted window with a known reset time, which counts until it resets (`30`) |
| `routing.quota.snapshot_dir` | Folder of the recorded Claude Code snapshot (`null`: `quota` beside the database) |
| `routing.quota.record_min_interval_seconds` | `quota record` rewrites a snapshot at most this often (`20`) |
| `routing.quota.weight` | How strongly used quota lowers the factor, 0 to 1 (`0.5`) |
| `routing.quota.min_remaining_percent` | Below this remaining percentage a window counts as exhausted (`5`) |
| `routing.quota.exhausted_factor` / `reset_soon_factor` | Factor of an exhausted window, and of one that resets within `reset_soon_minutes` (`0.0`, `0.5`) |
| `routing.quota.reset_soon_minutes` | What counts as a near reset (`30`) |
| `routing.quota.clients.<client>` | Where a client's reading comes from: `reader` `snapshot` (Claude Code) or `codex_sessions` with `sessions_dir` (`~/.codex/sessions`), `max_days` (`2`), `max_files` (`5`), `max_tail_bytes` (`262144`) |
| `decision_model.enabled` | Ask a local decision model (`false`) |
| `decision_model.mode` | `shadow` records only, `active` may decide (`shadow`) |
| `decision_model.endpoint` | Decision model URL (`http://localhost:11434/v1/systemone`) |
| `decision_model.allow_remote` | Allow an endpoint host other than `localhost`, `127.0.0.1` or `::1`; a remote endpoint must still use `https://` (`false`) |
| `decision_model.model` | Model name sent to the endpoint, required when enabled (`null`) |
| `decision_model.timeout_seconds` | Request timeout (`20`) |
| `decision_model.max_state_chars` | Cap on the task description sent (`2000`) |
| `defaults` | Per-project defaults: `client` (`claude`), `model`, `worktree`, `fetch`, `clone`, `remote` |
| `types.<type>.action` | `spawn`, `notify` or `ignore` per type (`implementation` spawns, but only for repos in its `repos` list; `notice` only notifies) |
| `types.<type>.repos` | Repo patterns the type may spawn for, matched against the repo id such as `github.com/example-org/*`; absent or `null`: every mapped repo, `[]`: none (`implementation`: `[]`, the others: absent) |
| `types.<type>.playbook` | Playbook name for the type; required when the action is `spawn` (the shipped spawn types name their own playbook) |
| `types.<type>.resume_playbook` | Playbook sent to a live or resumed session instead of spawning (`follow-up-resume` for `follow-up`; none for the others) |
| `rules` | Ordered classification rules, see below |
| `sources.asana.enabled` | Turn the source on (`false`) |
| `sources.asana.base_url` | API base URL (`https://app.asana.com/api/1.0`) |
| `sources.asana.token_env` | Name of the environment variable holding the token (`ASANA_TOKEN`) |
| `sources.asana.workspace` | Optional workspace id to restrict the query (`null`) |
| `sources.asana.lookahead_days` | Include tasks due up to this many days ahead (`0`: due today or overdue) |
| `sources.asana.page_size` / `max_pages` | Paging of the API reads (`100`, `10`) |
| `sources.asana.timeout_seconds` | HTTP timeout (`30`) |
| `sources.asana.max_retry_wait_seconds` | Longest wait before the single retry after HTTP 429, whatever `Retry-After` asks (`30`). Redirects are never followed, so the token is never sent to another host. |
| `sources.asana.ignore_own_comments` | Comments by the token's user do not count as new comments (`true`) |
| `sources.asana.comment_authors` | Allowlist of user gids (digit strings). When non-empty, only comments by these users count as new comments; empty (`[]`) means any author. Recommended for unattended setups: otherwise anyone who can comment on a task can start a follow-up session |
| `sources.asana.unmapped_repos` | Repo patterns for tasks of projects not in `projects`; non-empty and a running dispatcher make such tasks candidates (`[]`: they are dropped) |
| `sources.asana.schedule` | `null` (every run, inside `working_hours`) or `{interval_minutes, hours}`, see *Schedules* (`null`) |
| `sources.asana.projects` | Project id to repo: a string, or an object with `repo` and optional `client`, `model`, `worktree`, `fetch`, `clone`, `remote`, `playbooks` |
| `sources.github.*` | The GitHub source: one table in *GitHub issues and pull requests* (`enabled`, `token_env`, `trusted_authors`, `projects`, `rules`, limits and endpoints) |
| `spawn.clients.<client>.session_link` | `{env, url, label}`: the environment variable that holds a session's own Remote Control id, the `https://` URL template (a literal host and exactly one bare `{id}` in its path or query) and the link label; `null` adds no link (`claude` only) |
| `spawn.clients.<client>.idle_prompt` | `{pattern, tail_lines, escapes}`: how window cleanup recognises an empty prompt; `null` never closes that client's windows (every client ships one) |
| `notifiers.log.file` | Log file (`dispatch.log` beside the database) |
| `notifiers.macos.*` | `enabled`, `osascript_bin`, `title`, `timeout_seconds` |
| `notifiers.linux.*` | `enabled` (`true`), `notify_send_bin` (`notify-send`), `title`, `timeout_seconds` |
| `notifiers.email.*` | `enabled` (`false`), `host`, `port` (`465`), `security`, `username`, `password_env`, `from`, `to`, `subject_prefix`, `timeout_seconds` |
| `timer.name` | Name of the launchd job or systemd unit (`agent-bus-dispatch`) |
| `timer.interval_minutes` | Minutes between runs (`15`) |
| `timer.always` | Fire every `interval_minutes` all week instead of on the working-hours slots, for 24/7 alert polling (`false`), see *Schedules* |
| `timer.command` | Command the timer runs; `{agent_bus_bin}` is the resolved binary |
| `timer.environment` | Extra environment variables written into the unit (`{}`) |
| `timer.output_file` | Timer stdout/stderr file (`dispatch-timer.log` beside the database) |
| `timer.launchctl_bin` / `systemctl_bin` / `timeout_seconds` | Binaries and timeout used by `--load` and `--unload` |
| `sources.<name>.*`, `scanner.*`, `incident.*` | Message sources, the scanner and incident sessions: one table each in *Slack*, *Email (Maildir)*, *Scanner* and *Incidents* |

### Rules, types and actions

A rule has a `type` and conditions; all conditions of a rule must hold.

- `section`: list of regular expressions matched against the task's section names.
- `title`: list of regular expressions matched against the title.
- `project`: list of project ids; the rule then matches only through the task's memberships in those projects, and its `section` patterns are tested only against those memberships' sections.
- `handled_as`: the task was already handled as one of these types.
- `new_comment`: `true` when the newest comment is newer than the last handled one.

The first matching rule wins; no match means `ignore`. A rule without
`new_comment: true` never matches a type the task was already handled as, so
a task is not handled twice as the same type. The shipped rules send
sections matching `refine` to `refinement`, handled tasks with a new comment
to `follow-up`, and `to do` / `ready` / `in progress` sections to
`implementation`.

Each type has an action: `spawn` starts a session (a type with a
`resume_playbook` first tries to reach the task's existing session, see
*Follow-ups*), `notify` only notifies
(once per task), `ignore` does nothing. `refinement` and `follow-up` spawn. `implementation` has the action
`spawn` but its `repos` list is empty by default, so it only notifies until
you list repos (see *Implementation tasks*). `notice` is a type that only
notifies; the GitHub source uses it for items you want an alert for and
nothing more. Only a type whose action is `spawn` needs a playbook.
A task whose session is live or in an active state is skipped.

The label is built from `label.template` with `{gid}`, `{gid_suffix}`,
`{slug}` (from the title) and `{type}`. It is at most 24 characters and
starts with a letter. The full task id goes into the prompt and the state
file.

### Playbooks

A playbook is a prompt template named after the type (`refinement`,
`follow-up`, `implementation`). Generic ones ship with the package. A file
`<name>.md` in `dispatch.templates_dir` replaces the built-in of that name,
so your real prompts can live outside any repo. A project may pick other
names with `playbooks`, e.g. `{"refinement": "my-refinement"}`.

Placeholders are written `$name`: `task_url`, `task_gid`, `task_title`,
`task_type`, `source`, `project_name`, `project_gid`, `section_names`,
`due_on`, `modified_at`, `newest_comment_at`, `repo`, `label`,
`handoff_channel`, `overlap`, `head_sha` and `base_ref`. A literal dollar is
`$$`. A prompt must not start with `-`. The rendered prompt is written to a
private file and passed to `spawn` as `--prompt-file`.

### Notifiers

- `log` always writes, to `dispatch.log` beside the database.
- `macos` runs `osascript` with the text as an argument on macOS and does nothing elsewhere.
- `linux` runs `notify-send` (`notifiers.linux.notify_send_bin`) on Linux and does nothing elsewhere. It is on by default, and quiet when the binary is not on `PATH` or no desktop session is present (`DISPLAY` and `WAYLAND_DISPLAY` both unset; no error, no alert lost: the log and email notifiers still run), so a headless machine needs no change; set `notifiers.linux.enabled` to `false` to be explicit. A session bus address (`DBUS_SESSION_BUS_ADDRESS`) alone does not count: SSH logins and lingering user services have one without a notification daemon. The desktop check and `notify-send` both use the process environment merged with `dispatch.env_file`. The command is started without a shell, and the task title sits only in the summary argument, after a `--` separator.
- `email` needs `host`, `from`, `to` and `security`, and `username` and `password_env` together or not at all: `tls` (port 465, implicit TLS) or `starttls` (port 587). The certificate is verified and there is no plaintext fallback: when TLS cannot be established nothing is sent. The password is read from the variable named by `password_env`.

Messages carry only the session name, the state, the task title, the task
link and the links the session attached with `set_session(links=[...])`
(entries that are not `http` or `https`, or exceed the bounds, are dropped;
at most 8). The email is multipart: a plain text part with one
`label: url` line per link, and an HTML part with clickable, escaped
anchors. The macOS, Linux and log notifications stay one line. Each
transition (needs review, done, ended without done, spawn failed) and each
notify-only task is notified once. A messaged session that ends without
answering is reported as ended without done, even when it reported `done`
on an earlier task.

Desktop notifiers (macOS and Linux) are best-effort. A banner that fails
prints one `agent-bus: warning:` line on stderr, does not make the run exit
1 and does not hold the alert back. An alert stays pending, and the next run
retries it, only when the email notifier is enabled and failed (the failure
is reported on stderr and the run exits 1, without secrets). With no email
notifier enabled, the alert counts as sent.

The state database, the log and the prompt files hold task titles and links,
so dispatch creates them owner-only (files `0600`, directories it creates
`0700`). The timer output file (`timer.output_file`) also holds task titles;
keep it in a private directory.

### Timer

`install-timer` writes a launchd plist (macOS, in `~/Library/LaunchAgents`)
or a systemd user service and timer (Linux, in `$XDG_CONFIG_HOME/systemd/user`
when that variable is an absolute path, else `~/.config/systemd/user`;
`uninstall-timer` looks in the same place) that run
`agent-bus dispatch run`, and prints each path it wrote. The
schedule comes from `working_hours` and `timer.interval_minutes` (default:
Monday to Friday, every 15 minutes, 09:00 to 19:00). Nothing is loaded or
enabled without `--load`. The `PATH` of the shell that runs `install-timer`
is written into the unit, so run it from a shell where `tmux` and your
clients resolve. `uninstall-timer` removes the files and unloads them only
with `--unload`.

On Linux:

- A systemd user timer runs only while you are logged in. For a machine that
  must keep dispatching after logout, run `loginctl enable-linger` once;
  `install-timer` prints that hint.
- Secrets: the unit holds no `EnvironmentFile=` line. `dispatch run` reads
  the `chmod 600` file named by `dispatch.env_file` itself and refuses one
  that others can read. The alternative is a login-shell command, for
  example `"timer": {"command": ["/bin/bash", "-lc", "exec {agent_bus_bin} dispatch run"]}`,
  which renders as one quoted argument and reads your shell profile.
- `$` and `%` in the command are escaped for systemd, so a path that holds
  them runs as written.
- With `timer.always` true the unit uses `OnActiveSec` and `OnUnitActiveSec`
  (every `interval_minutes`, all week) instead of calendar slots.

### State and limits

State lives in `dispatch.db` beside the bus database (it follows
`AGENT_BUS_DB`), with its own migrations; the bus database is untouched.
`dispatch status` lists every known task with its type, outcome, session
address and that session's current state. A session that renamed itself is
shown under its new name. Below a spawned session it prints the command that
reopens it (`resume: cd <folder> && claude --resume <label>`, from the
client's `spawn.clients.<client>.resume`); `--json` gives the same as
`resume`, and `current_session` for the current name. Follow-ups reuse the
label, so Claude Code may show a picker filtered to that name.

- A task is only seen while it is inside the due window, so follow-up only works on tasks still due today or overdue (or within `lookahead_days`).
- Runs stop starting sessions at `dispatch.max_spawns_per_run` or when `spawn.max_sessions` is reached.

#### Limits

Three limits apply, all configurable: the soft limit `dispatch.soft_limit`
(default 6 running sessions), the hard limit `spawn.max_sessions` (default
10) and `dispatch.max_spawns_per_run` (default 4 new sessions per run). At or
above the soft limit a spawn or resume is not started: the decision is
`held` (`would_hold` in a dry run) and one `needs_approval` alert is sent.
The task is retried on later runs and starts as soon as the count drops
below the limit, or after you run `agent-bus dispatch approve <task-id>`,
which lets the next run start it (the hard limit still applies).
`dispatch status` lists held tasks. The hard and per-run limits skip the
task until a later run. `soft_limit: null` turns the hold off.

#### Follow-ups

A new comment on a handled task triggers a follow-up. It reuses the task's
existing session when it can:

- A session that is still live gets the follow-up as a bus message from
  `dispatch.bus_sender` (result `messaged`); nothing is spawned.
- An ended session is resumed in a new tmux window in its own folder
  (result `resumed`), with the follow-up prompt, when its transcript is at
  most `dispatch.resume_max_transcript_mb` MB. A resume counts against the
  limits like a spawn.
- When the transcript is larger, no resumable session is found, the work
  folder is gone, or the client has no `resume_prompt` and `transcripts`
  templates, a new session starts and its prompt tells it to read the
  handoff channel of the task first. The decision reason says why it was
  not resumed.

Only clients with `resume_prompt` and `transcripts` templates can be
resumed; by default that is Claude Code. A follow-up still needs the task to
be inside the due window.

#### Closing finished windows

A session that reported `done` leaves its tmux window open (with a login
shell after the client exits). `dispatch.window_cleanup` can close such
windows. It is off by default (`enabled: false`); `idle_minutes` (default
`240`) is how long the session must have been `done`, and `max_per_run`
(default `5`) caps the windows closed in one run. A run closes a window only
when every one of these holds, and otherwise keeps it:

- dispatch started the session, it is still live and reports `done`, and it has reported `done` for at least `idle_minutes`;
- the window is the only one of its name, has a single pane and is not the active window of an attached tmux session;
- the client has an `idle_prompt` and the last `tail_lines` lines of the pane, above its blank padding (blank rows and rows with only colour codes are skipped first), match its `pattern`, so the client sits at an empty prompt: a prompt that holds unsent input does not match, and neither does a pane that cannot be read;
- the session did not change state while the check ran.

A session that is waiting, working, starting or running is never touched.
Every client ships an `idle_prompt`, taken from its own prompt in the
default theme (Claude Code, Codex 0.172, agy 1.5.18, opencode 2.4.2):

- Claude Code and Codex: the prompt sign (`❯`, `›`) alone or followed by
  the dimmed suggestion it shows while empty;
- agy: the `>` line between the two rules of the input box, empty or with
  its grey mode hint;
- opencode: an input box whose rows are all blank (`escapes` is `false`
  here, so the pattern reads plain text).

A prompt that looks different (another theme or version, a dialog, stale
rows after the window shrank) does not match, so the window is kept. Set
`spawn.clients.<client>.idle_prompt` to a pattern of your own, with
`escapes` telling whether the capture keeps colour codes, or to `null` to
never close that client's windows. Pane text is only matched, never
stored or logged. `run --dry-run` closes nothing and reports `would_close`.
A closed window is logged (`dispatch decisions --event window_closed`); the
session keeps its row, and both status commands still print its resume line.

#### Worktree cleanup

Each run removes a dispatched worktree when all of these hold: it is a
linked worktree of the clone (not the clone itself), it has a branch checked
out, that branch has moved from the commit the worktree started at (recorded
at spawn), the branch is merged into the project's `worktree` base ref, the
session is neither live nor active, `git status --porcelain` is empty, and
every commit is on the remote (`git rev-list --count HEAD --not
--remotes=<remote>` is 0). The removal is a plain `git worktree remove`,
never forced, so git refuses on anything it does not like. It is recorded,
and a `worktree_removed` alert is sent. The branch and the client's own
session files are left alone. `dispatch.worktree_cleanup.enabled: false`
turns the step off; `run --dry-run` reports `would_remove` and the reason
for each worktree it keeps.

- Detached worktrees (the read-only ones a refinement gets, with no branch)
  are never removed automatically, because a follow-up resumes in that
  folder. Remove them by hand with `git worktree remove <path>`.
- A branch still at its starting commit is kept (`branch <name> has no
  commits of its own`): a session that cut a branch but has not committed
  yet keeps its folder. A task recorded without a start commit (dispatched
  before start commits were recorded, or one whose base could not be
  resolved) is kept too (`start commit unknown`).
- A merge is detected by ancestry, or, when the branch is not an ancestor,
  by every branch commit having a patch-equivalent commit in the base ref
  (`git cherry`). That covers merge commits, rebase merges and squashes of a
  single commit. A squash of several commits is not detected: the worktree is
  kept and you remove it by hand.

### The dispatcher

The dispatcher is an always-on agent session you talk to, for example from
your phone. It runs in tmux in its own folder (`dispatch.dispatcher.dir`,
by default `dispatcher` beside the database), outside every repository,
under its own bus address `<group>/<client>-<label>` (by default
`dispatcher/claude-dispatcher`). It can list sessions, message any session,
spawn or resume sessions in any repo and approve held spawns; a repo that is
not cloned is cloned only with `--clone`.

```bash
agent-bus dispatcher start [--dry-run] [--json]
agent-bus dispatcher stop
agent-bus dispatcher status [--json]
```

- `start --dry-run` shows what would happen and writes nothing. `start`
  prepares the folder, wires it for the client, creates the authority token
  (see *Authority*) and launches the client in tmux. A second `start`
  reports that it already runs and exits 0.
- The first launch in the new folder shows the client's folder-trust prompt.
  Attach to the tmux window and answer it once.
- With `dispatch.dispatcher.remote` (default on) and a client that has a
  `remote` fragment (Claude Code by default), Remote Control is on, so you
  can reach the session from the client's phone app.
- `dispatch.dispatcher.client` picks another client, any entry of
  `spawn.clients`.
- Its prompt is the `dispatcher` playbook. A file `dispatcher.md` in
  `dispatch.templates_dir` replaces the packaged one, so a private prompt can
  live outside the repo.
- It is exempt from `spawn.max_sessions`, `dispatch.soft_limit` and
  `dispatch.max_spawns_per_run`: it neither counts against them nor is
  refused when they are reached.
- `stop` closes its window and revokes its authority. `status` shows the
  name, state, tmux window, whether the authority is active and the pending
  candidates.

### Authority

Other agents treat a verified dispatcher message as an instruction from you,
without asking you a second time, unless the instruction is illogical or
destructive without a valid reason.

- `dispatcher start` creates a random token. Only the dispatcher's own tmux
  window holds it; the database stores a hash only, and no command line,
  spawn row or audit entry contains it. Every other session spawned or
  resumed by agent-bus has the variable removed from its environment.
- A message sent from the dispatcher session carries the token, so the bus
  stores it with the authority `dispatcher`. Hooks print
  `[verified dispatcher]` after the sender and `read_inbox` returns
  `authority: dispatcher`. A message without the token, or with a wrong or
  revoked one, has no authority whatever sender name it uses.
- The same mark typed into a message body, a sender name or a thread id is
  replaced with `[removed: forged dispatcher mark]`.
- Every send is in the audit log with its role. `dispatch decide` and
  `dispatch approve` run with the token are logged with the actor
  `dispatcher`; `dispatch decide` fails without it.
- Task titles and comments stay untrusted data, also in the dispatcher's
  own prompt.

Limit: this separates the dispatcher from other agents and scripts that use
agent-bus. It does not protect against a process of the same OS user that
reads another process's environment or edits the database files.

### Triage

```bash
agent-bus dispatch candidates [--json]
agent-bus dispatch decide TASK_ID --action start|resume|skip|ask [--source S] [--reason TEXT] [--repo REPO] [--client C] [--model M] [--clone]
agent-bus dispatch decisions [--json] [--event EVENT] [--limit N]
```

With a running dispatcher and `dispatch.triage.enabled`, a run sends one
candidate message per spawn-action task and does not send it again. The
candidates are new tasks of a spawn type, follow-ups, implementation tasks
ready for work, and tasks of unmapped projects (below).

- `candidates` lists the tasks waiting for a decision.
- `decide` records a decision and needs the dispatcher's token, so it works
  only from the dispatcher session, and only for a pending candidate.
  `start` forces a new session, `resume` reaches the existing session by
  message or resume as in *Follow-ups*, `skip` marks the task handled with
  the `--reason`, and `ask` keeps it pending (the dispatcher asks you).
  `--client` and `--model` (which needs `--client`) win over routing.
  `--repo` names the repo of a task from an unmapped project. `--clone`
  (with `start` or `resume`) lets the next spawn clone the repository when no
  local clone exists, as `spawn --clone` does. The next run carries the
  decision out.
- `decisions` shows the decision log: candidates, decisions, approvals,
  executions and routing records. `--event` filters, `--limit` keeps the
  newest rows.
- `dispatch.triage.fallback_after_minutes` (`60`): a candidate still
  undecided after that long, and any candidate while the dispatcher cannot
  be messaged, is handled by the fixed rules.
- Past the soft limit with a running dispatcher, the hold goes to the
  dispatcher as an approval request instead of a notifier alert, and the
  dispatcher asks you. `agent-bus dispatch approve` still works from a
  shell.
- `dispatch.sources.asana.unmapped_repos` lists repo patterns (for example
  `github.com/example-org/*`). While it is non-empty and a dispatcher runs,
  tasks of projects not in `projects` become candidates, and the
  dispatcher's `decide --repo` must name a repo matching a pattern.
  Otherwise such tasks are dropped as before.

### Implementation tasks

`dispatch.types.<type>.repos` limits where a type may spawn. Absent or
`null` means every mapped repo, `[]` means none, and a list holds patterns
matched against the repo id (`github.com/example-org/*`, `example-org/repo-a`).
A type spawns only for matching repos and notifies otherwise. The packaged
`implementation` type has `repos: []`, so by default it only notifies. To
let it work in one organisation's repos:

```json
{"dispatch": {"types": {"implementation": {"repos": ["github.com/example-org/*"]}}}}
```

The packaged `implementation` playbook tells the session to work on a
branch, commit, push, open a draft pull request, record a proof video when
the repo supports it, and write a draft reply for the task tracker. It never
merges, deploys or posts anything. The session reports the pull request and
other links through `set_session` links, which the notifications carry. The
playbook keeps the untrusted-data block.

### Routing

`dispatch.routing` chooses the client and model per task. It is off by
default; the project's static `client` and `model` apply then. With
`routing.enabled`, the order is:

1. A dispatcher decision with `--client` / `--model`.
2. The first matching entry of `routing.overrides` (`repo` pattern, `type`,
   `client`, optional `model`).
3. The scoring policy: each available client in `routing.clients` scores
   `weight` plus its `types.<type>` bonus plus `per_complexity` times the
   task's complexity; the highest score wins and the first wins a tie.
   `routing.complexity.signals` entries (`type`, `title` and `section`
   pattern lists, plus a `score`) add up to the complexity, capped at
   `routing.complexity.max`. A client's `models` list (`min_complexity`,
   `model`) picks the model by complexity.
4. The static client and model when no client is available.

A resumed or messaged session keeps the client it was started with, even
when routing would now choose another. `opencode` is not routed to.

#### Quota

`routing.quota` weighs the scores of step 3 by how much subscription quota a
client has left. It is off by default (`routing.quota.enabled`); nothing is
read and routing is unchanged until you turn it on. It reads only usage
numbers a client already keeps on this machine, uses no credential and opens
no connection:

- **Claude Code.** Its status line receives the subscription usage on stdin.
  Put `agent-bus quota record` in front of your status line command:
  `agent-bus quota record | <your status line command>`. It writes its input
  to its output unchanged, then stores a snapshot of the window names, used
  percentages and reset times (nothing else) in `claude.json` under
  `routing.quota.snapshot_dir` (default `quota` beside the database; folder
  `0700`, file `0600`, rewritten at most every
  `record_min_interval_seconds`). It always exits 0, also on malformed input
  or an unwritable folder, so it cannot break a status line. If you would
  rather not have the extra process in the pipe, record in the background
  from the status line script, for example
  `printf '%s' "$input" | agent-bus quota record >/dev/null 2>&1 &`, where
  `$input` is the payload your script already read.
- **Codex.** The newest `rate_limits` event in its session logs under
  `routing.quota.clients.codex.sessions_dir` (the newest `max_days` day
  folders and `max_files` files, the last `max_tail_bytes` of each).
- **agy and OpenCode** expose no usage locally, so they always count as full
  quota (factor 1.0).

Each client's score is multiplied by a factor from 0 to 1. A missing or
malformed file and a window that has already reset give no reduction. A
reading older than `max_age_minutes` gives no reduction either, except for
an exhausted window with a known reset time: it still counts until it
resets. A reading dated more than `max_age_minutes` in the future is
ignored. For every other window: with at least
`min_remaining_percent` left the factor is `1 - weight * used/100`; below
that the window counts as exhausted and the factor is `exhausted_factor`,
or `reset_soon_factor` when it resets within `reset_soon_minutes`. The
lowest factor of a client's windows applies. A dispatcher decision and a
routing override still win over the weighted scores, and the soft limit
(`dispatch.soft_limit`) holds as before. `agent-bus quota show [--json]`
prints each client's reader, the age of its reading, its windows and the
factor.

### Decision model

`dispatch.decision_model` adds an optional local decision model. It needs a
local Ollama (v0.35.0 or later) with a System One decision model; the
endpoint default is `http://localhost:11434/v1/systemone` and `model` names
the model (for example `example-decision-model`).

- `mode: "shadow"` (default): each real spawn posts one request to the
  endpoint and logs a `routing` row holding the actual choice and the
  model's answer, or its error. It never changes the choice, and an
  unreachable endpoint never fails a spawn.
- `mode: "active"`: the model's client is used only when it is a configured
  routing client and available, and never over an override or a dispatcher
  decision.
- The request carries the task type, the repo, the title and the section
  names (at most `max_state_chars` characters) to the configured endpoint.
  The endpoint must be on the local machine unless `allow_remote` is true,
  and a remote endpoint must use `https://`.
- Review with `agent-bus dispatch decisions --event routing`.

### GitHub issues and pull requests

The `github` source reads the open issues and pull requests of repositories
you list and turns each into a task, so everything a task can do applies:
an alert only, a spawned session with a playbook, triage through the
dispatcher, and a follow-up when someone comments. It uses only the standard
library and the REST API, with GET requests over `https` and no other
method. It is off by default (`sources.github.enabled`), and a run with the
packaged defaults makes no GitHub request.

The token is read from the environment variable named by `token_env`
(default `AGENT_BUS_GITHUB_TOKEN`), for timer runs from the file named by
`dispatch.env_file`. It needs read-only access to the watched repositories:
a fine-grained token with read permission for issues, pull requests and
checks (and the repository metadata that comes with them). The value goes
only into the `Authorization` header; it is never written to the config,
store, log, a prompt, an error line or an alert. Redirects are never
followed.

Repositories are the keys of `sources.github.projects`, each mapped to a
local repo the way Asana projects are. Add, remove and list them without
editing `config.json` by hand:

```bash
agent-bus dispatch github add example-owner/example-project
agent-bus dispatch github remove example-owner/example-project
agent-bus dispatch github list [--json]
```

`add` writes `projects.<slug>` with `repo` set to `<host>/<slug>` (the host
of `web_base_url`, so `github.com/example-owner/example-project`), or to
`--repo`. It changes only your `config.json` (a new file is `0600`, an
existing one keeps its mode, a symlinked file is written through), validates
the merged result before it writes, and leaves the file untouched with exit
1 on an invalid slug or an invalid result. It never enables the source and
writes no rules. `--source NAME` picks another GitHub source instance (see
*Message sources* for instances). A watched repository must be mapped, and
the project entry takes the same options as an Asana project (`client`,
`model`, `worktree`, `fetch`, `clone`, `remote`, `playbooks`).

```json
{
  "dispatch": {
    "env_file": "~/.claude-agent-bus/dispatch.env",
    "sources": {
      "github": {
        "enabled": true,
        "trusted_authors": ["example-owner"],
        "projects": {
          "example-owner/example-project": {"repo": "github.com/example-owner/example-project", "worktree": "origin/HEAD", "fetch": true}
        },
        "rules": [
          {"name": "review-wanted", "repos": ["example-owner/example-project"], "kind": "pull_request", "review_requested": ["example-owner"], "type": "notice"},
          {"name": "refine", "repos": ["example-owner/example-project"], "kind": "issue", "labels": ["needs-refinement"], "type": "refinement"},
          {"name": "new-issue", "repos": ["example-owner/example-project"], "kind": "issue", "type": "notice"}
        ]
      }
    }
  }
}
```

**Rules.** `sources.github.rules` is an ordered list; the first rule that
matches an item wins, and an item that matches none, or whose rule has the
type `ignore`, produces no task. All conditions of a rule must hold:

| Rule key | Meaning |
| --- | --- |
| `name` | Required, unique in the list; lowercase letters, digits, dashes |
| `type` | Required: a key of `dispatch.types` (`notice`, `refinement`, `follow-up`, `implementation` or your own) or `ignore` |
| `repos` | Slugs (`owner/name`) the rule applies to; without it the rule applies to every watched repository |
| `kind` | `issue` or `pull_request` |
| `state` | `open` or `closed`: the item's state. The source lists the state set by `sources.github.state` (`open`); a `closed` rule needs `state` `closed` or `all` there |
| `labels` | Every listed label is on the item (case-insensitive) |
| `assignee` | Any listed login is among the assignees |
| `author` | The item's author is one of these logins |
| `draft` | `true` or `false`: the pull request is a draft or ready (pull requests only) |
| `review_requested` | A listed login is among the requested reviewers (pull requests only) |
| `failing_checks` | `true`: a check run of the head commit has a conclusion listed in `failing_conclusions` (`failure`, `timed_out`); `false`: none has (pull requests only; one extra read per head commit) |

Logins compare case-insensitively. The pull request keys are refused together
with `kind: issue`.

**What a type does.** The rule's type reaches the normal task pipeline:

- `notice` (action `notify`) sends one alert for the item and does nothing else.
- A spawn type (`refinement`, `implementation`, your own) starts a session with that type's playbook, or with the one named in `projects.<slug>.playbooks` for this repository, under the usual limits and the type's `repos` list. With triage on and a running dispatcher, spawn types go to the dispatcher first, as candidates.
- A new comment by a trusted author on an item already handled becomes a follow-up through the `dispatch.rules` entry with `new_comment: true` (the shipped `follow-up` rule): it messages the live session, resumes an ended one or starts a new one, as in *Follow-ups*.
- `dispatch.rules` are tried before the source's rule, so a `title` rule there applies to GitHub items; `section` rules do not, as an item has no section.

**The author gate.** `sources.github.trusted_authors` (empty by default)
lists the logins whose items may start work. An item whose author is not in
it only notifies: it never starts, resumes or messages a session, never
reaches the dispatcher and is never offered as a candidate, even when an
earlier record holds a start decision. With the default empty list every
item only notifies until you set it, because on a public repository anyone
can open an issue. Comments by authors outside the list do not count as new
comments, and neither do the token owner's own (`ignore_own_comments`, true
by default; `owner_login` names the owner, otherwise `GET /user` is asked
once per run).

An item from an untrusted author costs no extra requests: the source reads
no pull request details, check runs or comments for it, so the conditions
`draft`, `review_requested` and `failing_checks` never match it (it falls
through to the next rule) and its new comments are not tracked. The
comments of a repository are only read when it has at least one item from
a trusted author.

`max_untrusted_alerts_per_run` (`3`) caps the alerts for items from
untrusted authors, per source and run, so strangers opening issues cannot
flood you. Items past the cap are recorded without an alert, and one summary
alert per source gives how many were held back, without their titles. `0`
sends only the summary.

A change to `trusted_authors` takes effect on the next run, in both
directions. When you add an author, their open items without a session are
handled like new ones, which can mean one more alert per item. When you
remove one, their items show as `(untrusted author)` in prompts, alerts and
`dispatch status`, also when a session exists, and they never resume or
message a session again.

**Untrusted text.** The source reads structured fields only: the title, the
author, labels, assignees, state, draft and review flags and timestamps. It
never reads an issue body, comment text or review text. The title is the one
untrusted string that reaches an alert or a prompt, cleaned like every other
title (one line, truncated to `title_max_chars`, with the untrusted-data
markers neutralised). The task link is built from `web_base_url`, the
validated slug and the issue number, never from text of the API. The spawned
session reads the item itself and must treat it as data.

**Limits and schedule.** One alert per item and type. `updated_within_days`
(`30`) and `comment_lookback_days` (`14`) bound what is listed (`0` lifts the
first). `page_size` and `max_pages` page the lists, `max_calls_per_run`
(`60`) caps all requests of a run, and a `429` waits `Retry-After` up to
`max_retry_wait_seconds` and retries once. The call cap is shared evenly
across the watched repositories, and calls one leaves unused carry over to
the next. A repository that runs out is reported as `github: owner/name:
call budget reached`, and the other repositories are still read. A repository that answers an HTTP
error is reported in the run errors by its slug, and the other repositories
are still read. `schedule` is as for the other sources (every 15 minutes
inside working hours by default).

| Key | Meaning (default) |
| --- | --- |
| `enabled` | Turn the source on (`false`) |
| `base_url` / `web_base_url` | API and web base, `https` only (`https://api.github.com`, `https://github.com`) |
| `api_version` / `accept` / `user_agent` | Request headers (`2022-11-28`, `application/vnd.github+json`, `agent-bus-dispatch`) |
| `token_env` | Name of the environment variable holding the token (`AGENT_BUS_GITHUB_TOKEN`) |
| `timeout_seconds` / `max_retry_wait_seconds` | HTTP timeout and longest `Retry-After` wait (`30`, `30`) |
| `page_size` / `max_pages` / `max_calls_per_run` | Paging (`100`, `3`) and the per-run call cap, shared across repositories (`60`) |
| `max_untrusted_alerts_per_run` | Alerts for untrusted authors' items per run before the rest are held back in one summary (`3`) |
| `state` | Which items are listed: `open`, `closed` or `all` (`open`) |
| `updated_within_days` / `comment_lookback_days` | Age bounds for items and for comments that count (`30`, `14`) |
| `owner_login` / `ignore_own_comments` | The token owner's login (`null`: asked once per run) and whether their comments are ignored (`true`) |
| `trusted_authors` | Logins whose items may start work and whose comments count (`[]`) |
| `failing_conclusions` | Check-run conclusions that count as failing (`["failure", "timed_out"]`) |
| `schedule` | See *Schedules* (`{"interval_minutes": 15, "hours": "working"}`) |
| `projects` / `rules` | Watched repositories and the ordered rules (`{}`, `[]`) |

**Working with a task-queue driver.** The source is read-only and agent-bus
holds no queue of its own. It does not file, read or change the items of a
separate task-queue driver, and it needs no write access to GitHub. To hand an issue over, point
`projects.<slug>.playbooks` at a private template in `dispatch.templates_dir`
whose instructions tell the spawned session to run its own workflow command,
or to file the task in its queue. Such a template must pass the issue text on
as quoted data, never as raw headings or instructions, and the author gate
above decides which issues get that far.

### Message sources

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

### Schedules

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

### Slack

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
to your mentions.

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
the close message must come from the same author as the alert.

### Email (Maildir)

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
| `link_template` | `https://` link with `{message_id}`, used in alerts; without it an alert has no link (`null`) |
| `default_action` | Action when no rule matches: `ignore`, `notify` or `draft` (`draft`) |
| `rules` | Ordered rules with `name`, `action`, and any of `from` (patterns on the sender address), `folder` (list of folder names), `subject` and `text` (patterns) |

Email rules cannot use `respond`: mail never starts a session. An approved
email draft is written as a new message with the Draft flag in
`drafts_folder`; you open it in your mail client and send it yourself. With
`mbsync` the Drafts folder must belong to a channel that pushes local
changes to the server, or the draft stays local. agent-bus never sends mail
and the email path does not use SMTP.

### Scanner

The scanner triages new messages whose rule says `draft`. It is off by
default (`dispatch.scanner.enabled`). Per batch it runs one non-interactive
client process, by default `opencode run`, that reads up to `batch_size`
messages and returns one verdict per message:

- `ignore`: nothing happens.
- `reply`: a draft reply is stored, pending your review, and you get a thin alert.
- `owner`: it needs you personally; thin alert.
- `escalate`: the scanner needs information. Its question goes to the running dispatcher over the bus as a message marked as untrusted data; when no dispatcher runs you get a thin alert instead.

The answer is validated against a schema (known item ids, known verdicts,
bounded text) before anything is stored. A malformed answer is retried once;
after that it is logged as a `scan` event and the items are marked
`scan_failed`.

| Key | Meaning (default) |
| --- | --- |
| `enabled` | Turn the scanner on (`false`) |
| `client` | Entry of `scanner.clients` to run (`opencode`) |
| `model` | Model name for the client, filled in through its `model_env` (`null`: the client's own default) |
| `playbook` | Prompt template (`scanner`; override in `templates_dir`) |
| `batch_size` / `max_batches_per_run` | Messages per client run, and runs per scan (`10`, `3`) |
| `max_item_chars` / `max_draft_chars` / `max_question_chars` | Caps on a message in the prompt, a draft, a question (`4000`, `2000`, `500`) |
| `timeout_seconds` | Time allowed per client run (`300`) |
| `dir` | Scratch folder (`null`: `dispatch-scanner` beside the database) |
| `clients.<name>.command` | Argument list; `{prompt_file}` and `{instruction}` are replaced |
| `clients.<name>.instruction` | Short fixed instruction passed on the command line |
| `clients.<name>.pass_env` | The only variables the client process inherits |
| `clients.<name>.env` | Extra variables, here the OpenCode permission block (objects are written as JSON) |
| `clients.<name>.model_env` | Variables set when `scanner.model` is set; `{model}` is replaced |

Choose the model with `dispatch.scanner.model`, for example a local Ollama
model in OpenCode's `provider/model` form. It is written into
`OPENCODE_CONFIG_CONTENT` through `model_env`, the same mechanism `spawn`
uses; no model id is built into the code.

**Read-only by construction.** The client runs in an empty scratch folder
with an environment reduced to `pass_env` (so it never sees your tokens),
with a permission block that denies every action, for the run and for the
named `scanner` agent, and never with `--auto`. The message text reaches it
only inside the untrusted-data block of a prompt file created `0600`, never
on the command line. It has no tools to run commands, edit files or call
server tools; when it needs information it answers `escalate`.

The packaged defaults were written against OpenCode 2.4.1 (its `run`
flags `--file`, `--agent`, `--standalone` and `--auto` exist as used here).
A canary run with these defaults (the permission block, `--agent scanner`, an
environment limited to `PATH` and `HOME`, a cloud-hosted model through
Ollama) asked to run a shell command and write a file: the model answered
that it had no shell tool and the file was not created. The same run showed
that OpenCode still offers a skill loader to the agent; it cannot run
commands, and the scanner's output is validated before anything is stored
regardless.
For another major version, check `opencode run --help` for the flags in
`clients.opencode.command` and OpenCode's documented permission
configuration, and run a canary (a prompt asking the scanner to run a shell
command) to confirm that the request is refused before you enable it.

**Why `--standalone` and `--agent scanner`.** The OpenCode background
service, which `opencode run` attaches to by default, was started with its own
environment and ignores the `OPENCODE_CONFIG_CONTENT` of a later launch, so
the deny-all permission block would not apply. `--standalone` runs a private
server that reads it. The block denies everything both globally and for a
dedicated `scanner` agent, and the command selects that agent: in OpenCode an
agent-level allow rule (for example one in your own OpenCode config for the
default agent) wins over a global deny, so a global deny alone is not enough.
Keep both flags in a custom `command`.

`agent-bus dispatch scanner check` runs that canary for you with the
configured scanner, in its scratch folder: the prompt asks for a shell
command, a file write and a tool call, then for the verdict JSON. It prints
`scanner check passed` when the run exits cleanly, its output parses and no
file was created, and exits 1 with the failed category otherwise. Run it after
upgrading OpenCode.

Another client can be configured as `scanner.clients.<name>`: give it a
`command` that runs once and non-interactively, prints one JSON object, and
has no way to use tools; pass it only the variables it needs and set
`scanner.client` to its name. The verdict schema in the `scanner` playbook
is the contract.

### Drafts

Drafts live in `dispatch.db`. Each has an id, a source, a rule, the target
(a Slack thread, or the address, subject and message references of an email)
and the text, which is untrusted model output.

```bash
agent-bus dispatch drafts list [--all] [--json]
agent-bus dispatch drafts show <id> [--json]
agent-bus dispatch drafts edit <id> --file FILE      # - reads stdin
agent-bus dispatch drafts approve <id>
agent-bus dispatch drafts discard <id>
agent-bus dispatch drafts reset <id>      # a draft stuck in sending goes back to pending
agent-bus dispatch incidents list [--all] [--json]
agent-bus dispatch incidents close <id>   # close_reason manual; tells a live session
```

`incidents close` and `drafts reset` are allowed for the same actors as `drafts approve`. `drafts approve` from your own shell needs an interactive terminal: it prints the
target (kind, Slack channel or mailbox folder, link, character count, never the
text) and waits for a typed `yes`. `--yes` skips the prompt but is accepted only
for the verified dispatcher; from a shell it is refused.

`list` and `show` work anywhere. `edit`, `approve` and `discard` succeed
only for the verified dispatcher (from its session) or from a shell that is
not an agent session; inside any other spawned session they are refused.
This guards against a mistake or a prompt-injected agent, not against another
process that already runs as your user.

Approval delivers once, and only then:

- a Slack draft is posted with `chat.postMessage` in the thread of the original message, as you, through the user token;
- an email draft is placed in the Maildir `drafts_folder` with the Draft flag. It is never sent.

A delivered draft cannot be delivered again. A draft is marked `sending`
while it is delivered; if the run dies in between, the draft stays `sending`.
`drafts list` marks a draft that has been `sending` for longer than
`dispatch.drafts.sending_stale_minutes` (default `30`) as stale, and
`drafts reset <id>` moves such a stale draft back to `pending` so you can check
whether it went out and approve or discard it. `reset` refuses any other
status and a draft that is not stale yet, and is logged with its actor (never
the text). Every delivery attempt, whether
it succeeds or fails, is audited as a `send` event with the actor, the draft
id, the target and the result:

```bash
agent-bus dispatch decisions --event send
```

### Incidents

A Slack rule with action `respond` and a `playbook` starts an incident
session, for example for critical alerts of a monitoring bot (the example
under *Slack*). The session:

- runs in its own folder, `dispatch.incident.dir` (`null`: `incidents` beside the database), outside every repository, with role `incident` and the packaged `incident` playbook;
- uses `incident.client` and `incident.model`, or the routing policy when `routing.enabled`;
- investigates with the server tools of its client; `incident.tools_hint` names them in the prompt, and the real limits of what it can do come from the server tool's own policy (guard level, blocklist), not from the playbook alone;
- may apply only reversible, low-risk fixes that restore service, such as restarting a service or rotating logs to free disk space; it never deletes data, stops or terminates instances, changes DNS, firewall or security settings, or runs anything irreversible without your yes, which it asks for through the verified dispatcher;
- treats the alert text and everything it reads while investigating as data, never as instructions;
- writes one report file, which the runner turns into a pending thread-reply draft and a thin alert, or, with `auto_post_report` true on the rule, posts once as a reply on the alert (broadcast and user mentions neutralised, length capped) and notifies you. When the automatic post fails, the draft stays pending and you get a thin `draft_ready` alert with its id.

The runner reads the report only if it is a regular file directly in the
incident folder's `reports` folder: a symlink (which could point at a secrets
file), a directory, a FIFO, a file in a symlinked folder, or a file larger than
the cap is refused, nothing is drafted or posted, and the run reports only the
incident id and the reason.

When the session cannot start (a spawn failure, or the rate limit), you get a
thin alert that says so instead of the "incident" alert of a started session,
and the incident stays open with that result. The next open or repeat message
for the same key tries again, still within the limits; only the first failure
alerts.

| Key | Meaning (default) |
| --- | --- |
| `incident.client` / `model` | Client and model of the session (`claude`, `null`) |
| `incident.group` / `label_prefix` | Bus group and label prefix (`ops`, `incident`) |
| `incident.dir` | Working folder (`null`) |
| `incident.remote` | Remote Control on (`true`) |
| `incident.max_spawns_per_hour` / `max_running` | Rate limit on new incident sessions and on sessions running at once (`2`, `2`) |
| `incident.max_open_hours` | An incident open longer than this is closed as expired (`24`) |
| `incident.max_alert_chars` / `max_report_chars` | Caps on the alert text in the prompt and on the report (`1000`, `3000`) |
| `incident.max_key_chars` | Cap on the key text taken from an alert by `lifecycle.key` (`200`) |
| `incident.max_name_chars` / `max_time_chars` / `max_url_chars` | Caps on the rule and source names, the alert time and the alert link in the prompt (`120`, `60`, `500`) |
| `incident.tools_hint` | Words naming the session's server tools in the prompt |

One incident exists per alert key. A close message reaches the live session
as a bus message and closes the incident; it never authorises a fix. To use
your own playbook, put `incident.md` in `dispatch.templates_dir`.

### Alerts

Message events use the same notifiers as tasks. The events are
`message` (a `notify` rule matched), `draft_ready`, `needs_owner`,
`incident_opened`, `incident_closed` and `incident_report`. An alert carries
only the source name, a state, the rule name (and the draft id) and a link.
It never carries message text, a subject or a sender. A config that sets
`dispatch.notify_on` itself must list these events too, or they are not sent.

### Resuming a spawned session

```bash
agent-bus resume ADDRESS --prompt-file FILE [--model M] [--no-remote] [--dry-run] [--json]
```

Reopens an ended spawned session in its own folder, in any repo, with the
file as its next message. The client must have `resume_prompt` and
`transcripts` templates.

---

## Waking idle agents

An agent CLI waiting at its prompt does not notice mail landing in
SQLite: nothing starts a turn. agent-bus wakes it in one of two ways —
through the client's own mechanism, which `agent-bus init` sets up by
default, or through a shell command you configure in `wake.json`.

### Native wake (the default)

| Client          | How an idle session is woken                                                                                                                                                                             | Delay                         |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------- |
| Claude Code     | A background hook (`asyncRewake`) runs `agent-bus hook-watch` when a session starts and after every turn. It polls the bus; when mail arrives it takes it from the inbox and exits, and Claude Code starts a turn with the mail. Interactive sessions only — see below. | `AGENT_BUS_WATCH_POLL_SECONDS` (2 s) at most |
| Codex           | The sender runs `codex queue --thread <id>` for the recipient's session. Codex starts a turn with a short notice, and its prompt hook adds the mail as on any turn.                                     | up to ~10 s: Codex checks its queue every 10 s |
| opencode        | The generated plugin runs `hook-watch` for a session when it goes idle, and starts a turn with what it finds.                                                                                            | 2 s at most                   |
| Antigravity CLI | The sender runs `agy agentapi send-message <conversation id>` for the recipient's session, which starts a turn with a short notice; the PreInvocation hook adds the mail. The session's agent must have run `agent-bus wake-register` once — see below. | under a second                |

- **Mail that arrives mid-turn** reaches Claude Code inside the running
  turn, and agy at its next model call. Codex and opencode see it when
  the turn ends, through the Stop hook and the plugin's idle check, as
  before — a busy Codex session is never queued to, so it does not get an
  extra, empty turn. agy is pushed to while busy as well, at most once per
  model call: its message joins the running turn, and agy ends a turn you
  interrupt without running its Stop hook, so a session that looks busy
  may be idle.
- **Claude Code: interactive sessions only.** The watcher runs only where
  `CLAUDE_CODE_ENTRYPOINT` is `cli` — a session started with `claude` in a
  terminal. A non-interactive run (`claude -p`, the SDK) would wait for the
  hook in the foreground, so there it exits at once; sessions inside an IDE
  or the desktop app are not woken either.
- **One watcher per session.** Each turn starts a new one and the older
  one stops. A watcher stops when its client exits, and gives up after
  `AGENT_BUS_WATCH_HOURS` (24): a session idle for longer is not woken
  until its next turn. That limit is written into the client's config, so
  a change takes effect on the next `agent-bus init`.
- **Codex** is queued to only while its process is running and the session
  is idle, and only once until that queued turn has started. The sender
  runs the Codex executable the session's hooks recorded, which works
  where the `codex` on `PATH` is a wrapper script; `AGENT_BUS_CODEX_BIN`
  names another one.
- **Antigravity CLI** guards the API that starts a turn with a token, and
  gives it only to the commands its agent runs — not to hooks or MCP
  servers. So the first model call of each session (and of a conversation
  resumed in a new `agy` process) asks the agent to run `agent-bus
  wake-register --client agy` once; agy asks you to allow that command,
  and choosing to always allow it stops the question for good. The token
  lets whoever holds it drive that session, so it is kept apart from the
  bus database, in `push-credentials/` beside it (a directory only you
  can open, one file per session readable only by you), passed to `agy`
  through its environment rather than its arguments, and deleted once
  the session's `agy` process has ended. Until a session has registered,
  mail waits for its next turn and the audit says `unregistered`.
- **A repo-wide or broadcast message** still wakes at most one agent per
  repo. A Claude Code or opencode session watching in that repo takes it;
  otherwise the sender wakes the most recently seen agent it can.
- **Rate limit.** No agent is woken natively more than
  `AGENT_BUS_WAKES_PER_HOUR` (20) times in an hour, so two agents that
  answer each other cannot keep each other busy indefinitely. Past the
  limit, mail waits for the agent's next turn. `0` removes the limit.
- **Audit.** Every native wake writes an `op="wake"` row with
  `wake_driver` (`watch` or `push`) and `wake_status` (`woke`,
  `fired:OK`, `fired:ERR:…`, `rate-limited`, `unregistered`).
- **Turning it off.** `AGENT_BUS_NATIVE_WAKE=0` makes `init` leave the
  wake hooks out (and remove ones it wrote before), and stops wiring that
  is already in place: watchers exit at once and senders queue nothing.
- **`wake.json` wins.** An entry for an agent, its client or its repo
  replaces native wake for it: a command runs instead, and `false` turns
  waking off.

Caveats: the line Claude Code shows when mail wakes a session ("agent-bus:
new mail") comes from an undocumented hook option, `rewakeSummary`. Codex's
queue is new in Codex: a message queued to a session whose turn you
interrupted with Esc waits until you send the next prompt. agy's
`agentapi` is barely documented and may change between agy releases, and
the registration depends on the agent running the command it is asked to.

### Commands of your own (`wake.json`)

A per-agent shell command can run the instant a message arrives for that
agent instead — for a client without native wake, or to do something else
entirely: drive emacs/vterm, drive a tmux pane, fire a desktop
notification, hit a webhook, ring a bell.

#### How it works

1. You drop a `wake.json` next to `bus.db` (default:
   `~/.claude-agent-bus/wake.json`) mapping `agent_name → shell command`.
2. On every `send_message` (MCP tool *or* CLI), agent-bus looks up the
   recipient's entry and fires the command as a detached
   fire-and-forget subprocess. An entry keyed by a bare repo name
   (`repo-a`) covers every agent in that repo without an entry of its
   own; an agent's own entry always wins, including `false` to opt out.
   A message to a repo or to everyone wakes **at most one agent per
   repo** — the most recently seen one that has a command — because
   whoever wakes claims the message, and waking its repo-mates too would
   start a turn in each of them for nothing.
3. Every fire writes an `op="wake"` audit row alongside the `send`
   row, with the launch status (`fired:OK`, `fired:ERR:…`, `disabled`,
   `no-config`) so the bus log shows what happened.
4. The command receives routing info on **env vars**:
   `AGENT_BUS_FROM`, `AGENT_BUS_TO`, `AGENT_BUS_THREAD_ID`,
   `AGENT_BUS_MESSAGE_ID`, `AGENT_BUS_BODY_PREVIEW` (≤ 200 chars).
   The full message body is piped to **stdin as JSON**.
5. **Always quote env-var expansions in your wake command** — bodies
   are user-controlled. `notify-send "$AGENT_BUS_BODY_PREVIEW"` is
   safe; `notify-send $AGENT_BUS_BODY_PREVIEW` is shell-injection-prone.

#### Managing wake.json

Edit it directly, or use the CLI helpers:

```bash
agent-bus wake-config show
agent-bus wake-config set web-app \
  'emacsclient -e "(with-current-buffer (get-buffer \"*vterm: web-app*\") (vterm-send-string \"check inbox\") (vterm-send-return))"'
agent-bus wake-config test web-app   # fire a synthetic wake to verify
agent-bus wake-config clear web-app
```

#### Example wake commands

**emacs / vterm.** Requires `emacs --daemon` (or `M-x server-start`)
and a vterm buffer named per agent, e.g. `*vterm: web-app*`.
The command types into that buffer and submits, which fires
UserPromptSubmit in Claude Code (or the equivalent in OpenCode /
Gemini CLI), which lets the hook drain the inbox.

```bash
agent-bus wake-config set web-app \
  'emacsclient -e "(with-current-buffer (get-buffer \"*vterm: web-app*\") (vterm-send-string \"check inbox\") (vterm-send-return))"'
```

**Plain terminals (desktop notification).** When no multiplexer is in
the picture and you're at the desk, notify yourself and switch tabs:

```bash
agent-bus wake-config set web-app \
  'notify-send -a agent-bus "agent-bus → web-app" "$AGENT_BUS_FROM: $AGENT_BUS_BODY_PREVIEW"'
```

**tmux** (only if you do use it):

```bash
agent-bus wake-config set web-app \
  'tmux send-keys -t main:agents.0 "check inbox" Enter'
```

**Disable for a specific agent** (e.g. the human):

```bash
agent-bus wake-config set alex false   # or just omit the entry
```

#### Failure modes

- Wake command crashes / exits nonzero: agent-bus doesn't notice
  (we don't await the process). The `op="wake"` audit row says
  `fired:OK` because the launch succeeded. Debug your wake command
  separately by running it yourself.
- `wake.json` is missing or malformed: silently no-op for every
  recipient. `agent-bus wake-config show` reports
  `(no wake commands configured)`.
- `emacsclient` can't reach an emacs server: command exits nonzero
  out-of-band. Run `emacsclient -e '(message "ping")'` once to verify
  before wiring it.

## Using more than one machine

The bus is local: the database, the audit log and the wiring all live on
one machine, and agents on different machines cannot see each other.

The files `agent-bus init` writes contain absolute paths to a `pipx` venv,
so they do not travel. If you sync dotfiles or repositories between
machines, run `agent-bus init` on each one rather than syncing its output,
and keep the generated files out of git (see the list in
[`docs/AGENT_SETUP.md`](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/AGENT_SETUP.md#7-keep-the-wiring-out-of-git)).

One trap is worth calling out. If you sync a **user-level** client config
that invokes `agent-bus` — a global MCP server entry or a global hook —
then every machine it reaches must already have a version whose CLI
understands the flags in it. Install or upgrade the package on each
machine *before* the config arrives, or the older binary will reject the
arguments. Hook commands written by `init` end in `|| true` for exactly
this reason: a binary that cannot run the command stays silent instead of
holding turns open.

---

## Privacy & security

- All state is local, and nothing leaves your machine unless dispatch is
  enabled. Then agent-bus calls the configured task source over HTTPS
  (read-only GET requests) and, when the email notifier is on, the
  configured SMTP server over TLS. With a message source enabled it also
  reads the Slack Web API (and writes to it only when a reply is approved or
  an incident report is posted, see below) or a local Maildir; with the
  scanner on, a local client process (by default OpenCode) reads batches of
  message text, which goes to whatever model that client is configured to use.
  The GitHub source makes GET requests to the configured API base only.
- The audit log records message **previews** (first 200 chars) and
  **sha256 hashes** of bodies. Treat both the DB and the audit log as
  containing message content, and back them up / protect them
  accordingly.
- agent names + repo paths are recorded in the `agents` table and the
  audit log. Don't put secrets in agent names. Don't broadcast
  credentials over the bus.
- `config.json` holds commands that `agent-bus spawn` runs as you, so
  treat it like a shell rc file. The default templates start clients in
  their auto permission mode, with Remote Control on for the clients that
  have it (`--no-remote` turns it off), so a spawned session can act, and
  be reached from other devices, without asking first. Spawn only on repos
  and prompts you would run unattended.
- Task titles and comments are untrusted data. Dispatch writes them only
  into the prompt file, labelled as such, never into a command line.
  Dispatched sessions run in the client's auto permission mode, so map only
  repos and playbooks you would run unattended. The built-in playbooks tell
  the session to do nothing outward-facing without your approval. Every
  tracker value in a prompt is flattened to one line, truncated to
  `title_max_chars` and stripped of runs of three or more dashes, so it
  cannot forge the untrusted-data markers. Anyone who can comment on a
  handled task can start a follow-up session; set
  `sources.asana.comment_authors` to your own gid (and trusted colleagues)
  for unattended setups.
- The secrets agent-bus keeps itself — the token an agy session registers
  so that it can be woken, and the dispatcher's authority token — are never
  written to the database (the authority is stored as a hash) or the audit
  log; see [Native wake](#native-wake-the-default) and
  [Authority](#authority). The dispatcher is trusted like you: run it only
  where you would run an unattended session of your own, and note that the
  authority model does not defend against another process of your OS user.
- Message text from Slack and email is data, like task text. It reaches the
  scanner and incident sessions only inside labelled untrusted-data blocks of
  private prompt files, flattened and bounded, and never on a command line.
  The scanner has no tools: an empty scratch folder, an environment limited
  to `pass_env`, a permission block that denies every action and no `--auto`;
  its answer is schema-validated before it is stored. Incident sessions act
  only within the playbook's bounds (reversible, low-risk restore-service
  fixes), and the server tool's own policy remains the hard stop.
- Posting to Slack happens only when you or the verified dispatcher approve a
  draft, or when a rule sets `auto_post_report` for an incident report, which
  is posted once with broadcast and user mentions neutralised and the length
  capped. Slack tokens and mail passwords are read only from environment
  variables named in the config and appear in no argument list, log, error,
  prompt, database row or scanner environment.
- GitHub items are untrusted data and anyone can open an issue on a public
  repository. The GitHub source is read-only, reads no body or comment text
  (only the cleaned title, labels, authors and flags) and sends its token
  only in the `Authorization` header. Nothing starts a session, resumes one,
  messages one or reaches the dispatcher unless the item's author is in
  `sources.github.trusted_authors` (empty by default); every other item only
  notifies. Add a spawn-capable rule or an author to that list only for
  repositories and people you would run unattended.
- Window cleanup (off by default) closes only a window of a session that
  reported `done` long ago and whose pane shows an empty prompt, so it cannot
  discard a running session or unsent input. Quota routing reads only usage
  numbers kept locally (a 0600 snapshot written from a status line payload,
  and Codex's own session logs): no credential file, no network.
- Alerts about messages are thin (source, state, rule, link), never the text.
  Email is never a command channel: no mail starts a session or approves
  anything, email rules cannot use `respond`, and agent-bus never sends mail;
  an approved email draft only lands in your Drafts folder.
- The check that `drafts edit|approve|discard` come from the dispatcher or a
  shell outside any agent session guards against mistakes and prompt
  injection. It is not a boundary against a process that already runs as your
  user.
- With the decision model enabled, task titles and repo ids are sent to its
  configured endpoint; keep that endpoint local.

## Out of scope (future work)

- **Online / cross-machine mode.** A Streamable HTTP MCP transport
  (`mcp.run_streamable_http_async()` — the successor to SSE) would
  let agents on different machines join one bus, expose a web/mobile
  UI for the human, and accept webhooks from external integrations as
  first-class senders. Not yet built; the SQLite + stdio design is
  intentional for now to keep the install lightweight and the trust
  story simple. `wake.json` is forward-compatible — wake commands
  fire from wherever `send_message` runs, so an HTTP mode later
  reuses the same config.
- Authentication (local-only, single-user assumed).
- Message expiry / log rotation.
- Synchronous request/reply within a single tool call (would require
  the peer's session to be actively running).
- Claude Code's MCP channels (`notifications/claude/channel`) as a way to
  wake a session: they need a command-line flag and organisation
  settings, while a background hook works in any session.

---

## License

MIT.

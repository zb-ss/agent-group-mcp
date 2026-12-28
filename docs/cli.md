# Companion CLI

_Part of the [agent-bus documentation](../README.md#documentation)._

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

`agent-bus --help` lists the top-level commands only. Each command has its own
`--help` with its options and subcommands: `agent-bus dispatch --help` lists
the dispatch commands (reply drafts, messages, incidents, the decision log),
and `agent-bus dispatch drafts --help` goes one level further.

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

## Chat TUI (`agent-bus chat`)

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

## Non-chat subcommands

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
[Dispatching tasks](dispatch.md):
`dispatch run`, `dispatch status`, `dispatch approve`, `dispatch candidates`,
`dispatch decide`, `dispatch drafts`, `dispatch incidents`, `dispatch scanner`,
`dispatch decisions`, `dispatch messages` (refused inside any agent session except the verified dispatcher), `dispatch github`, `dispatch install-timer` and
`dispatch uninstall-timer`. `agent-bus quota
record|show` feeds and shows quota-aware routing. The always-on dispatcher session has
`dispatcher start|stop|status`, and `agent-bus resume` reopens an ended
spawned session.

`agent-bus dispatch decide TASK_ID --action resume --session REF` (dispatcher
only) continues the existing session a candidate listed under that reference:
a live session gets the task as a bus message, an ended Claude Code session
is reopened in its own folder. `agent-bus dispatch status` prints a
`continued:` line under a task whose existing session dispatch continued
(`continued` in `--json`). See [Dispatching tasks](dispatch.md#existing-work).

By default `tail -f` renders one-line summaries instead of raw JSON, so
it stays readable while still being scriptable via `--json`.

## Environment variables

| Variable                          | Used by            | Meaning                                                                                  |
| --------------------------------- | ------------------ | ---------------------------------------------------------------------------------------- |
| `AGENT_BUS_NAME`                  | server, hooks, CLI | The agent's full name. Wins over everything else.                                        |
| `AGENT_BUS_REPO`                  | server, hooks      | The repo this agent works in.                                                            |
| `AGENT_BUS_CLIENT`                | server, hooks      | Client id, same as `--client`; used to derive the name when `AGENT_BUS_NAME` is unset.   |
| `AGENT_BUS_SESSION`               | server, hooks      | A label this session asks for: it becomes `<repo>/<client>-<label>`.                    |
| `AGENT_BUS_INSTANCE`              | server, hooks      | `1`..`99`: the session number this session asks for.                                     |
| `AGENT_BUS_SPAWN_TOKEN`           | server             | Set by `agent-bus spawn` in the command it launches; proves the session is the one that spawn started, however late it joins. Not for hand use. |
| `AGENT_BUS_AUTHORITY_TOKEN`       | server, CLI `send` | Set only by `agent-bus dispatcher start`, in the dispatcher's window. Marks the dispatcher's sends as verified. Not for hand use. |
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
| `AGENT_BUS_WATCH_HOURS`           | `init`             | How long each watcher waits before giving up (Claude Code) or being replaced by a new one (opencode). Default `24`. |
| `AGENT_BUS_WAKES_PER_HOUR`        | wake paths         | Native wakes allowed per agent per hour. Default `20`, `0` removes the limit.            |
| `AGENT_BUS_CLAUDE_BIN`            | `init`             | The Claude Code executable asked for its version. Default `claude`.                      |
| `AGENT_BUS_CLIENT_VERSION_TIMEOUT`| `init`             | Seconds to wait for that answer. Default `10`.                                           |
| `AGENT_BUS_CODEX_BIN`             | senders            | The Codex executable that queues a turn. Default: the one the session runs.              |
| `AGENT_BUS_AGY_BIN`               | senders            | The agy executable that starts a turn. Default: the one the session runs.                |

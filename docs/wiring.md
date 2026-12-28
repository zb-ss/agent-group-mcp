# Wiring with `agent-bus init`

_Part of the [agent-bus documentation](../README.md#documentation)._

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

How idle agents are woken is described in [Waking idle agents](wake.md).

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
  environment, so `AGENT_BUS_SESSION`, `AGENT_BUS_SPAWN_TOKEN`,
  `AGENT_BUS_AUTHORITY_TOKEN`, `AGENT_BUS_INSTANCE`, `AGENT_BUS_DB` and
  `AGENT_BUS_AUDIT_LOG` are passed through with `env_vars`. Each server binds
  its address to the Codex thread id on its first tool call, so several
  threads in one Codex process get their own addresses. Its hooks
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
  the agent to run `agent-bus wake-register` once, and again after agy
  restarts, and agy asks you to allow that command — allow it always, and
  it stops asking.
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
  starts a turn when mail arrives; a watcher that runs out its time is
  replaced while the session stays idle. Mail the watcher took just as the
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

## Upgrading an existing install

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

## Using more than one machine

The bus is local: the database, the audit log and the wiring all live on
one machine, and agents on different machines cannot see each other.

The files `agent-bus init` writes contain absolute paths to a `pipx` venv,
so they do not travel. If you sync dotfiles or repositories between
machines, run `agent-bus init` on each one rather than syncing its output,
and keep the generated files out of git (see the list in
[`docs/AGENT_SETUP.md`](AGENT_SETUP.md#7-keep-the-wiring-out-of-git)).

One trap is worth calling out. If you sync a **user-level** client config
that invokes `agent-bus` — a global MCP server entry or a global hook —
then every machine it reaches must already have a version whose CLI
understands the flags in it. Install or upgrade the package on each
machine *before* the config arrives, or the older binary will reject the
arguments. Hook commands written by `init` end in `|| true` for exactly
this reason: a binary that cannot run the command stays silent instead of
holding turns open.

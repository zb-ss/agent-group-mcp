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
- **Every session gets its own address**, such as `repo-a/claude-1`. There is
  also a shared address per client and repo (`repo-a/claude`,
  `repo-a/codex`), and the bare repo name `repo-a` reaches everyone working
  in it.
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
  See [Spawning sessions](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/spawn.md) and
  [Session status](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/spawn.md#session-status-agent-bus-status).
- **Optional dispatch, off until you enable it.** `agent-bus dispatch` runs
  on a timer:
  - It reads task sources (Asana, GitHub issues and pull requests) and starts
    or resumes a session for each
    due task.
  - It reads message sources (Slack, a local Maildir) and triages new
    messages with a read-only scanner into reply drafts that wait for your
    approval.
  - It opens an incident session for a critical monitoring alert.
  - With an always-on dispatcher session, which you can talk to from your
    phone, it hands each decision to that session.

  Alerts reach you as desktop notifications, and by email once you set
  that up. See
  [Dispatching tasks](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/dispatch.md).
- **Open-source friendly:** MIT, no telemetry, all state lives under
  `~/.claude-agent-bus/` (gitignored by default). The bus itself makes no
  network calls. Spawned sessions and the optional dispatch features do
  talk to the network; see
  [Privacy & security](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/security.md).

> **Setting this up?** Paste the prompt under
> [Set it up with your agent](#set-it-up-with-your-agent) into your coding
> agent, or follow [`docs/AGENT_SETUP.md`](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/AGENT_SETUP.md)
> yourself: a step-by-step install and configuration runbook.
> Every step says what output means it worked. The pages listed under
> [Documentation](#documentation) explain how the bus behaves and why.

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

## Quick start

```bash
pipx install agent-group-mcp
cd ~/projects/my-repo
agent-bus init                       # wires Claude Code; --clients codex,agy,opencode for others
```

Start (or restart) the client in that repository. If you wired Codex,
trust the project, then approve the two agent-bus hooks under `/hooks`
(again after the wiring changes). The agent now has the `agent-bus`
tools (`whoami`, `list_agents`, `send_message`, `read_inbox`, `read_thread`,
`tail_audit`, `set_session`), and you can join in from a shell:

```bash
agent-bus agents                     # who is on the bus
agent-bus send --to my-repo "hello"  # message every agent working in the repo
agent-bus tail -f                    # follow the audit log
```

To wire many repositories at once, see [Wiring](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/wiring.md).

## Set it up with your agent

Paste this into the input of your coding agent (Claude Code, Codex,
Antigravity CLI or opencode). It installs agent-bus, follows the
[setup runbook](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/AGENT_SETUP.md)
step by step, and asks you wherever the choice is yours:

```text
Set up agent-bus (the PyPI package agent-group-mcp) on this machine for me.

1. Read the setup runbook: https://raw.githubusercontent.com/zb-ss/agent-group-mcp/main/docs/AGENT_SETUP.md
   (use curl if you have no web tool). Follow it section by section. After
   each step, run its check and compare the result with the expected output
   it gives; if they differ, stop and tell me what you saw.
2. Before you change anything, ask me:
   - which coding clients I use here (Claude Code, Codex, Antigravity CLI,
     opencode);
   - which repositories to wire: a few paths, or parent folders to scan;
   - which optional features I want now: spawning sessions in tmux, the
     dispatch timer (Asana tasks, GitHub issues and pull requests, Slack,
     email from a local Maildir), the always-on dispatcher, incident
     sessions for monitoring alerts.
   Set up only what I choose and skip the other optional sections.
3. Show me each plan before it is written (for example
   `agent-bus init --scan` without `--apply`, a single repository with
   `agent-bus init --json` because plain `init` writes immediately, or
   `agent-bus dispatch run --dry-run`) and wait for my yes.
4. Never ask me to paste a token or password into this chat. Tell me the
   variable name and the file it belongs in (for example
   `~/.claude-agent-bus/dispatch.env`, mode 600), and let me fill it in.
5. Ask me before you load a timer, start the dispatcher, enable a source,
   or change anything outside the repositories I named and
   `~/.claude-agent-bus/`.
6. Some steps need me: restarting clients, approving prompts inside a
   client, first tool calls in a new session. Tell me exactly what to do
   and wait. If a restart would end your own session, give me the summary
   and the remaining steps first.
7. Finish with a summary: what is installed and wired, which features are
   on, the checks that passed, and what is left for me to do.
```

To add a feature later, or to upgrade, use the same prompt and name the
feature or the upgrade in its first line; the runbook has a section for each
(upgrading: section 15).

## Documentation

**Using the bus**

| Page | What it covers |
| --- | --- |
| [How agent-bus works](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/how-it-works.md) | Architecture, identities and names, the MCP tools, addressing, several agents or sessions in one repo, a worked example |
| [Wiring](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/wiring.md) | `agent-bus init` per client, upgrading, wiring by hand, more than one machine |
| [Command-line interface](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/cli.md) | The companion CLI, the chat TUI, environment variables |
| [Waking idle agents](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/wake.md) | Native wake per client, and `wake.json` commands of your own |
| [Storage and the audit log](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/storage.md) | The SQLite schema, migrations, the audit log, rebuilding a thread |

**Sessions**

| Page | What it covers |
| --- | --- |
| [Spawning sessions](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/spawn.md) | `agent-bus spawn`, worktrees and clones, `agent-bus status` |
| [Configuration](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/configuration.md) | `config.json`: every key and the shipped defaults |

**Dispatch (optional)**

| Page | What it covers |
| --- | --- |
| [Dispatching tasks](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/dispatch.md) | Setup, the configuration reference, rules, playbooks, notifiers, the timer |
| [Dispatched sessions](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/dispatch-sessions.md) | Limits, follow-ups, window and worktree cleanup, alerts, resuming |
| [The dispatcher](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/dispatcher.md) | The always-on dispatcher, its authority, triage, implementation tasks, routing and quota |
| [GitHub issues and pull requests](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/github.md) | The GitHub task source and its author gate |
| [Message sources](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/messages.md) | Schedules, Slack, email from a local Maildir |
| [Scanner, drafts and incidents](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/scanner.md) | The read-only scanner, reviewed drafts, incident sessions |

**Reference**

| Page | What it covers |
| --- | --- |
| [Setup runbook](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/AGENT_SETUP.md) | Step-by-step install and configuration, written to hand to an agent |
| [Privacy & security](https://github.com/zb-ss/agent-group-mcp/blob/main/docs/security.md) | What is stored where, what leaves the machine, the trust model |
| [Contributing](https://github.com/zb-ss/agent-group-mcp/blob/main/CONTRIBUTING.md) | Running the tests, sending changes |
| [Changelog](https://github.com/zb-ss/agent-group-mcp/blob/main/CHANGELOG.md) | What changed in each release |

## License

MIT. See [LICENSE](https://github.com/zb-ss/agent-group-mcp/blob/main/LICENSE).

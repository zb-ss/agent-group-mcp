# Contributing

_Part of the [agent-bus documentation](README.md#documentation)._

PRs welcome. The codebase stays as lean as it can.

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
  `*.db`, `audit.log` and `.claude-agent-bus/`.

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
- dispatch: the Asana, GitHub, Slack and Maildir sources, rules, playbooks, state file, notifiers, timer files, the runner and its settings, driven with fake HTTP, SMTP, tmux and timers (no network)
- the scanner, reviewed drafts, incident sessions, and window and worktree cleanup
- quota recording and quota-aware routing
- authority: token hashing and revocation, verified and forged marks in hook output and `read_inbox`, the audit role, token secrecy in spawn commands and the database, and the dispatcher's start, stop and status
- dispatch triage: candidates, decisions, fallbacks and dry runs, approvals through the dispatcher, unmapped repos, implementation repo patterns, routing policy and the decision model in shadow and active mode (fake HTTP, no Ollama), and `agent-bus resume`
- state reporting: `set_session(state=...)`, the hooks' `working` / `waiting`, and renames carrying the state
- status: states, liveness, `--all`, the `--json` keys
- native wake: `hook-watch` waking, giving up, handing over to a newer watcher, following a session's address, standing down for `wake.json`, the rate limit, a stop signal; the Claude Code hook command's exit codes run for real; Codex routes kept by the hooks and `codex queue` run by senders (with a stand-in `codex`); agy's registration request, private credential store and `agy agentapi send-message` run by senders (with a stand-in `agy`); the opencode plugin's watcher under Node

# Changelog

Notable changes per release. This project is pre-1.0: minor versions may
change behaviour, and each release says what to expect.

## Unreleased

`agent-bus serve` starts on a system without SIGHUP, idle opencode sessions
stay wakeable past the watch time, and agy sessions are wakeable again after
a restart.

### Fixed

- `agent-bus serve` failed at start on Windows because it asked for a signal
  Windows does not have (issue #33). It now installs only the stop signals
  the platform has. The wake watcher no longer checks its client with signal
  0 there, which Windows delivers as Ctrl+C. Windows is still not a supported
  platform: only the server start and that probe changed.
- opencode: an idle session was no longer woken once its watcher had waited
  `AGENT_BUS_WATCH_HOURS` (24 by default), until its next turn. The plugin
  now starts a new watcher when one runs out its time and the session is
  still idle. A watcher that ends early (native wake off, a `wake.json`
  entry, an error) is not started again.
- agy: a conversation continued after agy was restarted could not be woken,
  because the agent had been told never to run `agent-bus wake-register`
  again and declined the repeated request, so every send reported
  `unregistered`. The request after a restart now says that agy restarted
  and the earlier registration no longer applies, and the first request and
  the command's own output no longer forbid running it again. A second agy
  process on a conversation that is still open in a running one is not asked
  and does not replace its registration.
- A push to a Codex or agy session, or a `wake.json` command, no longer
  leaves a defunct process behind under a long-running `agent-bus serve`.

### Upgrading

- Re-run `agent-bus init` in every repo wired for opencode: the fix is in the
  generated plugin, and an existing plugin keeps the old behaviour until it
  is rewritten.
- No migration, no config change, no new dependencies.

## 0.8.4

A conversation switch is written to the audit log once.

### Fixed

- A conversation switch was written to the audit log twice when the hooks of
  one turn recorded it at the same time. The second one now finds the new id
  already stored and changes and logs nothing.

### Upgrading

- No migration, no config change, no new dependencies. Both databases stay
  at the steps 0.8.3 left them at.

## 0.8.3

Dispatch no longer reopens a conversation you are still working in after you
switched to it with `/resume` or `/clear`, and `agent-bus --help` points to
the commands under each command, such as `dispatch drafts`.

### Fixed

- A Claude Code session that changes conversation without restarting
  (`/resume`, `/clear`) kept its old session id on the bus, so dispatch could
  take the conversation in use for an ended one and reopen it in a second
  window. The prompt and stop hooks (and session start, where the wake
  watcher runs) now record the new id for the session (`session rekey` in the
  audit log) and the session keeps its address. The address reservation
  follows the id: a conversation the process left gets a new number when it
  is resumed in a new process.
- Dispatch no longer reopens an ended session of yours while a running
  session of the same client works in the same folder. The dispatcher is
  asked or you get the `existing work found` alert, and a candidate lists
  such a session as `possibly running session`.

### Changed

- `agent-bus --help` now says that each command has its own `--help` with
  its subcommands, and the `dispatch` line names reply drafts, messages,
  incidents and decisions, which were hard to find from the top level.
  Every option and argument now has a description, including what each
  `dispatch decide --action` does.

### Upgrading

- No migration: `dispatch.db` and the bus database stay at the steps 0.8.2
  left them at, and 0.8.2 still runs against them.
- No config change, no re-wiring, no new dependencies. A session that is
  running when you upgrade records its current conversation id at its next
  prompt or stop hook.

## 0.8.2

Dispatch no longer starts a second session for a task you already work on:
it finds your existing session and continues it. An idle dispatcher is also
woken when dispatch mail stays unread, and dispatched sessions are named with
the full task title.

### Added

- Existing-work check before a session start (`dispatch.duplicates`): the
  task id is searched in bus session names, topics and links, handoff channel
  names and Claude Code session titles. Sessions, channels and titles dispatch
  made itself do not count.
- Dispatch continues the owner's existing session instead of starting a
  duplicate: a live session gets a bus message, an ended Claude Code session
  is reopened in its own folder with the client's `resume_prompt` template.
- `agent-bus dispatch decide TASK_ID --action resume --session REF` continues
  a session a candidate listed.
- `agent-bus dispatch status` prints a `continued:` line for a continued
  session, and `dispatch decisions` an `existing_work` row.
- The `existing_work` alert: existing work was found and dispatch could not
  continue it (only a handoff channel, several sessions, folder gone, still
  running or unknown). It is sent once per set of matches.
- Dispatcher nudge: when dispatch mail to the dispatcher stays unread, a real
  run types one fixed line into its tmux window at its idle prompt
  (`dispatcher.nudge_after_minutes`, `dispatcher.nudge_every_minutes`).
- Dispatched sessions get a full session title: `dispatch.session_title`
  (`{source}-{gid}-{slug}`, 80 characters) built from the whole task title, for
  example `asana-1200000000000001-report-export-for-the-finance-team`. The
  short label stays the bus address, tmux window, worktree folder and branch.
- A `{title}` placeholder for client command templates; it is the label
  wherever no dispatch title exists (`agent-bus spawn`, the dispatcher, older
  configs), so templates that use `{name}` keep working.
- Candidates list existing work (`existing_work` lines, `existing_work` and
  `existing_sessions` in `candidates --json`).

### Changed

- The default Claude Code template names the session and its Remote Control
  entry with `{title}` instead of `{name}`. A config that overrides the
  `claude` template keeps `{name}` (the short label) until you change it.
- The default `dispatch.duplicates.continue_playbook` is the new `continue`
  template, the prompt a continued session gets.
- A task with existing work no longer gets a second session from the fixed
  rules or the fallback.
- Dispatch may message or reopen sessions it did not start. Reopened ones run
  with the `resume_prompt` template, which includes `--permission-mode auto`
  by default.
- A `start` decided before a match was shown is reopened and the candidate is
  sent again with the matches.
- `dispatch run --json` has a `nudges` list.
- If you set your own `notify_on`, add `existing_work` to get the alert.
- `dispatch.db` step 8 adds six columns (a database at the previous step is
  still readable without migrating).
- Dispatch stores the exact session title of each session it starts, and
  `dispatch` follow-ups, `agent-bus resume` and the `resume:` line of `status`
  find a Claude Code session by that title (or by the label for a session
  started before titles were stored). The default `resume` template is
  `claude --resume {title}`.

### Upgrading

- `dispatch.db` migrates on the next real dispatch run (step 7 to 8,
  additive). 0.8.1 still runs against the migrated database.
- The bus database migrates to step 9 on first use (a nullable
  `spawns.session_title` column). A copy is kept next to it as
  `bus.db.pre-migrate-<version>`, and an older build keeps working against the
  migrated database.
- No config change is needed. Two cases need a look: a config that overrides
  the `claude` spawn template keeps naming sessions with the short label until
  it uses `{title}`, and a config that sets its own `dispatch.notify_on` must
  add `existing_work` to get that alert. No re-wiring, no new dependencies.

## 0.8.1

Message alerts say which email they mean, and a backlog of messages
arrives as one summary alert instead of one alert per message.

### Changed

- Message alerts are titled with the email subject (one line, capped at
  `title_max_chars` like a task title) instead of the rule name. Slack alerts
  keep the rule name. A reply-draft alert starts with the draft id
  (`#3: subject`).
  Alerts still never carry a body, a sender or Slack text.
- Several message alerts of one source and state in the same run arrive as
  one summary (`3 messages`) that lists up to
  `dispatch.alert_digest_max_items` titles in the email and the log. Incident
  alerts are still sent at once, one each.
- The email notifier no longer prints empty brackets after a title that has
  no link.

### Added

- `agent-bus dispatch messages` lists the recorded messages that alerted you,
  with sender, subject and link (`--all`, `--source`, `--limit`, `--json`).
  It is refused inside any agent session except the verified dispatcher.
- `dispatch.alert_digest_max_items` (default `20`).
- `dispatch.db` step 7: the subject and sender of each recorded message
  (owner-only, like the rest of the database).

### Upgrading

- `dispatch.db` migrates on the next real dispatch run (step 6 to 7,
  additive). 0.8.0 still runs against the migrated database.
- No config change is needed; `dispatch.alert_digest_max_items` defaults
  to 20. No re-wiring, no new dependencies.

## 0.8.0

agent-bus can now start, track and resume agent sessions, and an optional
dispatch layer starts them for due work: tasks from Asana or GitHub,
messages from Slack or a local mail folder, and alerts that need an
incident session. Everything new is opt-in. With an unchanged config the
bus behaves as in 0.7.2, plus the new commands.

### Added

- **Spawning sessions.** `agent-bus spawn` starts Claude Code, Codex,
  Antigravity CLI or OpenCode in its own tmux window, with a prompt file as
  the first message.
  - Per-client command templates come from `config.json`, merged over the
    packaged defaults.
  - `--worktree <ref>` starts the session in a detached worktree at
    `<clone>/.worktrees/<label>`, hidden from git. Folder trust, the repo's
    wiring and per-client `worktree_links` (Claude Code project memory by
    default, as relative links) are carried over; agy gets copies of its
    workspace plugin files.
  - `--clone` clones a missing repository; without it, spawn prints the
    `git clone` command and suggests `repos.roots`.
  - Remote Control is on by default where the client supports it
    (`--no-remote` turns it off), and a spawned Claude Code session reports
    its Remote Control link.
  - `spawn.max_sessions` (10) is a hard cap (exit 4), `--dry-run` writes
    nothing, and a tmux failure rolls back what the spawn wrote.
- **Session state and status.**
  - Sessions report `working`, `waiting` and `done` through
    `set_session(state=...)`; the prompt and stop hooks and mail wakes keep
    it current. A spawned session proves itself with a per-spawn token
    (`AGENT_BUS_SPAWN_TOKEN`), however late it joins.
  - `set_session(links=[...])` attaches up to 8 http/https links, shown by
    `whoami`, `list_agents` and `status`.
  - `agent-bus status [--all] [--json]` lists sessions per repo with
    client, state, last seen and tmux location, and a resume command under
    an ended spawned session.
  - `agent-bus resume` reopens an ended spawned session by name.
- **Repo identity** by normalised git remote URL (`host/path`), stored next
  to the existing group names, which do not change. `--repo` accepts an
  alias, an id, a URL or an id suffix, and `repos.roots` names the folders
  to find clones in.
- **`agent-bus dispatch`** (off by default, standard library only): a
  timer-driven runner that reads due work, classifies it with ordered rules,
  and starts or reports a session with a playbook prompt.
  - **Task sources:** Asana (incomplete tasks assigned to you, with their
    sections and newest comment) and GitHub (open issues and pull requests
    of watched repositories, managed with `dispatch github add|remove|list`).
    A GitHub item from an author outside `trusted_authors` only notifies.
  - **Message sources:** Slack (mentions, plus per-channel rules on bots,
    users, text and `<!channel>`) and Maildir (a local mail folder synced by
    a tool such as mbsync). A source type can run as several instances,
    each on its own schedule.
  - **Playbooks:** packaged prompt templates (refinement, implementation,
    follow-up, dispatcher, scanner, incident) with an untrusted-data block.
    A private template folder overrides them by name.
  - **Follow-ups:** a new comment messages the live session, resumes an
    ended one (transcripts up to `dispatch.resume_max_transcript_mb`, 20)
    or starts a new one.
  - **Limits:** `dispatch.soft_limit` (6) holds new spawns until
    `dispatch approve`; `dispatch.max_spawns_per_run` (4).
  - **Cleanup:** a dispatched worktree is removed with a plain
    `git worktree remove` once its branch is merged, the tree is clean and
    pushed, and its session is not active. `dispatch.window_cleanup` (off by
    default) closes the tmux window of a finished session that sits idle at
    its prompt; every client ships an idle-prompt pattern, and a window
    whose state is unclear is kept.
  - **Notifications** on session state changes and failed spawns: log,
    macOS, Linux (`notify-send`) and email (TLS only, with an HTML part that
    shows links). Alerts stay thin: names, states, links and a task's
    cleaned title; never descriptions, comments or message text.
  - **Timer:** `dispatch install-timer|uninstall-timer` writes a launchd
    plist or systemd user units and loads them only with `--load`;
    `dispatch.timer.always` polls around the clock.
  - `dispatch status`, `dispatch decisions`, and `dispatch run --dry-run`,
    which makes read-only requests and changes nothing.
- **Dispatcher session.** `agent-bus dispatcher start|stop|status` keeps an
  always-on session you talk to. Its messages carry `[verified dispatcher]`,
  backed by a token only its window holds. With triage on, spawn candidates
  go to the dispatcher, which answers with `dispatch candidates` and
  `dispatch decide`; without one, the rules decide as before.
- **Scanner and drafts.** A model run without tools (OpenCode by default,
  in an empty folder with a filtered environment) triages messages into
  ignore, reply, owner or escalate. Replies become drafts, handled with
  `dispatch drafts list|show|edit|approve|discard|reset`. Approval posts a
  Slack thread reply or places an email in the Maildir `Drafts` folder;
  email is never sent. `dispatch scanner check` re-runs the no-tools canary.
- **Incident response.** A `respond` rule, which must name a bot or user
  author, starts an incident session with a packaged playbook: investigate,
  apply only reversible fixes, ask through the dispatcher for anything else,
  and write a report that becomes a draft. Spawns are limited per hour;
  `dispatch incidents list|close`.
- **Routing.** An optional scoring policy picks client and model per task.
  `dispatch.routing.quota` weighs remaining subscription quota:
  `agent-bus quota record` stores the usage a status line reports, Codex
  usage comes from its local session logs, and `agent-bus quota show`
  displays both. An optional local decision model runs in shadow mode.
- `agent-bus config show` prints the effective config.

### Changed

- `agent-bus init` for Claude Code also enables the server in the untracked
  `.claude/settings.local.json`, so a newly wired repository starts it
  without an approval prompt. Codex wiring passes `AGENT_BUS_SPAWN_TOKEN`
  and `AGENT_BUS_AUTHORITY_TOKEN` through to the server.
- The README is now a short overview with a quick start, a prompt to hand
  the setup to your agent, and a map of the documentation, which moved into
  topic pages under `docs/`.
- The package license metadata is now an SPDX expression (`MIT`).

### Security

- Task, comment and message text is untrusted data. It never reaches a
  command line: only a slug of a title appears in a session label, and the
  rest goes into the prompt file inside an untrusted-data block, flattened
  so it cannot add lines or forge the markers.
- Tokens and passwords are read from environment variables, or from a
  `0600` env file for timer runs, named in the config. They never enter the
  config, logs, the databases, prompts, errors or alerts, and a token with
  whitespace or control characters is refused. Sources only read, and the
  network ones use https without following redirects; a reply is written
  only when you or the verified dispatcher approve its draft, or when an
  incident rule sets `auto_post_report`.
- Only the verified dispatcher or a shell outside a spawned session can
  edit, discard, approve or reset a draft; approve and reset also need a
  terminal and a typed `yes`. Refused attempts are logged.
- The dispatcher token reaches only its own window (a `0600` file read and
  deleted at launch), never argv. The bus stores its sha256 and revokes it
  on `dispatcher stop`; a forged `[verified dispatcher]` mark is removed.
- Hook output indents each continuation line of a message body with
  `  | `, so a body cannot pass for a header, and marks a message that
  claims dispatcher authority without it as `[unverified: not the dispatcher]`.
- Spawn refuses names, models and prompt files that start with `-`,
  ambiguous repo URLs and unsafe clone folder names, and passes `--` before
  the arguments of `git clone` and `git worktree add`.

### Upgrading

- The bus database migrates on first use (schema 1004 to 1008, additive:
  session state and links, repos, spawns, dispatcher authorities), and a
  `bus.db.pre-migrate-<version>` copy is kept next to it. Wiring written by
  0.7.x keeps working.
- Run `agent-bus init` again with your usual paths and `--clients` (setup
  guide, section 15), then restart long-running clients to get state
  reporting.
- Dispatch keeps its own owner-only `dispatch.db`, created by the first real
  run.
- No new dependencies; Python 3.11 or newer, as before.

## 0.7.2

Idle Antigravity CLI sessions are now woken natively as well, so every
client agent-bus wires can be woken without a `wake.json` command.

### Added

- **Native wake for Antigravity CLI.** A sender starts a turn in an idle
  agy session with `agy agentapi send-message <conversation id>`, and the
  PreInvocation hook adds the mail, as on any model call. agy gives the
  credentials that command needs only to the commands its agent runs, so
  the first model call of each session asks the agent to run the new
  `agent-bus wake-register --client agy` once; agy asks the user to allow
  it, and allowing it always stops the question. Until a session has
  registered, mail waits for its next turn and the audit row says
  `unregistered`.
- agy sessions are pushed to while busy too, at most once per model call:
  the message joins the running turn instead of starting another, and agy
  ends a turn the user interrupts without running its Stop hook, so a
  session marked busy may in fact be idle. Codex is unchanged.
- `AGENT_BUS_AGY_BIN` names the agy executable senders run; by default it
  is the one the session runs.
- New `wake_status`: `unregistered`.

### Security

- The token an agy session registers lets whoever holds it drive that
  session, so it is never written to the database or the audit log. It is
  kept in `push-credentials/` beside the database — a directory only the
  user can open, one file per session readable only by the user — handed
  to `agy` through its environment, never its arguments, and deleted once
  the session's agy process has ended.

### Compatibility

- No schema change, and no wiring change: repositories wired for agy by
  an earlier `init` are woken natively once the package is upgraded.
- A `wake.json` entry for an agy agent keeps replacing native wake for it.

## 0.7.1

### Fixed

- Codex threads under one app-server process now have separate session
  addresses and can be labelled independently. MCP tool-call thread metadata
  binds each address to its conversation, including after a restart.
- Codex hooks and resumed servers no longer select another thread's address
  merely because they share a parent process.

## 0.7.0

An idle agent now wakes up when mail arrives, without a terminal
multiplexer or a `wake.json` command: Claude Code, Codex and opencode are
woken through their own mechanisms, and `agent-bus init` sets this up by
default.

### Added

- **Native wake.**
  - **Claude Code:** a background `asyncRewake` hook runs the new
    `agent-bus hook-watch` when a session starts and after every turn.
    It waits for mail, takes it from the inbox, and Claude Code starts a
    turn with it — also mid-turn, inside the running turn. Written only
    for Claude Code 2.1.290 or later, which `init` checks with
    `claude --version`, and active only in interactive sessions: under
    `claude -p` or the SDK the watcher exits at once.
  - **Codex:** the sender runs `codex queue --thread <id>` for an idle
    session whose Codex is still running, and the prompt hook delivers
    the mail in the turn that starts. A busy session is not queued to;
    its Stop hook delivers as before.
  - **opencode:** the generated plugin runs `hook-watch` for a session
    when it goes idle, and starts a turn with what it finds.
- A repo-wide or broadcast message still wakes at most one agent per
  repo; a session watching there for mail takes it.
- At most `AGENT_BUS_WAKES_PER_HOUR` (default 20) native wakes per agent
  per hour, so two agents answering each other cannot keep each other
  busy indefinitely.
- `AGENT_BUS_NATIVE_WAKE=0` turns native wake off, both for `init` and for
  wiring already in place. Also new: `AGENT_BUS_WATCH_POLL_SECONDS`,
  `AGENT_BUS_WATCH_HOURS`, `AGENT_BUS_CLAUDE_BIN`,
  `AGENT_BUS_CLIENT_VERSION_TIMEOUT`, `AGENT_BUS_CODEX_BIN`.
- `op="wake"` audit rows for native wakes carry `wake_driver` (`watch` or
  `push`), and `wake_status` gains `woke` and `rate-limited`.

### Changed

- A `wake.json` entry for an agent, its client or its repo takes
  precedence over native wake: its command runs instead, and `false`
  turns waking off for that agent.
- A repo-wide or broadcast send no longer fires a `wake.json` command in a
  repo where a session is watching for mail itself.
- Re-run `agent-bus init` to add the wake hooks. Codex asks to approve its
  hooks again only if their commands changed; they did not.

### Compatibility

- The database gains `wake_routes` and `wakes` tables; the migration is
  additive, and older versions keep working against it.
- The Claude Code hook command maps `hook-watch`'s exit code itself, so an
  older `agent-bus` that does not know `hook-watch` stays silent instead
  of waking the model with a usage error.

## 0.6.0

Several sessions of the same client can now work in the same repository
at once without sharing an inbox, and can message each other.

### Added

- **Session addresses.** Each MCP server claims an address of its own when
  it starts: `my-repo/claude-1`, `my-repo/claude-2`, … The hooks find
  their session through the client process that started both them and the
  server (and, for Claude Code, its session id), so each session surfaces
  its own mail. A hook that cannot tell which session it belongs to
  surfaces only mail for the client's shared address — never another
  session's.
- **`set_session(label, topic)`** names a session after its work
  (`my-repo/claude-frontend`) and sets a topic shown in the roster. Unread
  mail moves with it. `AGENT_BUS_SESSION=<label>` asks for a label at
  start-up.
- A labelled session that ends keeps its address and unread mail, so a
  session that takes the same label again picks up where it left off. Any
  ended session's address stays reserved for an hour
  (`AGENT_BUS_SESSION_RESUME_HOURS`) for the same client process or
  session id, so a restarted MCP server keeps its address.
- `list_agents` and `agent-bus agents` show sessions under their client,
  with whether each is running and its topic. `send_message` adds a `note`
  when no running session is there to read the message.
- `AGENT_BUS_SESSIONS=0` turns session addresses off.
- New audit operation: `session`.

### Changed

- **`my-repo/claude` is now the address every session of that client
  shares:** a message sent there is taken by whichever session reads it
  first, and a session never receives what it sent there itself. With one
  session running this behaves as before.
- A repo-wide or broadcast message costs one copy per client, at that
  shared address, rather than one per session.
- A session sends as its session address, so replies reach that session.
- Session numbers start at 1: `my-repo/claude-1` is the first session, not
  another name for `my-repo/claude`. `AGENT_BUS_INSTANCE=1` now asks for
  session 1.
- Session handles may be labels (`-frontend`, `-release-notes`) as well as
  numbers. A name such as `my-repo/codex-docs`, previously filed as a repo of
  its own, now belongs to `my-repo`; the database migration files existing
  rows accordingly.
- Re-run `agent-bus init` to pre-approve the new `set_session` tool for
  Claude Code and to pass `AGENT_BUS_SESSION` through to Codex.

### Compatibility

- The database gains a `sessions` table and an `agents.topic` column; the
  migration is additive, and older versions keep working against it. An
  older version sharing the database sends to `my-repo/claude` as before,
  which the sessions now share, and the duplicate copies its repo-wide
  sends leave are cleared once a session reads its own.
- Until every MCP server has restarted on the new version, an older
  server answering as `my-repo/claude` can miss a repo-wide message sent
  by a session of the same client while no other session is running.
- A name with a dash after the client, such as `my-repo/claude-desktop`
  set by hand, is now read as a session of `claude`: it shares mail sent
  to `my-repo/claude`. Rename such an agent if that is not what it is.

## 0.5.1

### Fixed

- **opencode turns no longer hang.** The generated opencode plugin runs the
  hooks without redirecting their input, so they inherited opencode's
  terminal — which never signals end-of-input — and waited on it forever,
  holding every model request. A hook now reads nothing from a terminal and
  waits at most `AGENT_BUS_HOOK_PAYLOAD_TIMEOUT` seconds (default 5) for a
  payload on a pipe. This protects every client, and upgrading the package is
  enough: existing opencode plugins do not need regenerating.
- The opencode plugin now also bounds each hook call
  (`AGENT_BUS_HOOK_TIMEOUT_MS`, default 10000) and does not start a hook again
  while an earlier call is still stuck, so a broken or outdated `agent-bus`
  costs one delay instead of a hung session. Re-run
  `agent-bus init --clients opencode` to pick this up.

## 0.5.0

Several MCP clients can now work in the same repository at once, each with
its own inbox, and one message can reach every agent in a repository.

### Added

- **Per-client identities.** An agent is `<repo>/<client>` —
  `my-repo/claude`, `my-repo/codex`. A name with no client part is still
  valid and behaves as a repository with one agent in it.
- **Repository-wide addressing.** `send_message(to="my-repo", ...)` reaches
  every agent working in that repository except the sender. Full names
  reach one agent; `*` still reaches everyone.
- **Claiming.** The first agent of a repository to read a repository-wide
  or broadcast message takes responsibility for it; its repo-mates see the
  same message marked as already picked up, and it does not hold their
  turn open. Attention therefore scales with repositories, not clients.
- **`agent-bus init --clients`** wires Claude Code, Codex CLI, Antigravity
  CLI (`agy`) and opencode. Each client's config files, hook events and
  output format live behind an adapter, so adding a fifth is additive.
- **Identity from a client id.** `serve` and the hooks accept `--client`
  and work the name out from the repository, so a client whose config is
  written once per user still uses the right inbox in every repository —
  and stays silent in repositories that are not on the bus.
- **`AGENT_BUS_INSTANCE=2`** gives a second concurrent session of the same
  client in the same repository an inbox of its own.
- **Schema migrations**, versioned through `PRAGMA user_version` and
  applied automatically, saving a copy of an existing database first.
- `agent-bus --version`, `agent-bus forget --group`, a `group` filter on
  `list_agents`, and richer `whoami` output (group, client, instance,
  repo-mates, the connected client's own name, wiring warnings).
- `.agent-bus-ignore` is now honoured at run time, not only by `init`: the
  server refuses to start in such a repository and the hooks stay quiet.
- Repository-level keys in `wake.json`: an entry named after a repository
  covers every agent in it that has no entry of its own. A repository-wide
  send wakes at most one agent per repository.
- New audit operations: `claim`, `retire`, and `wake` is now declared.

### Changed

- **An unknown recipient is an error.** `send_message` to a name nobody
  holds raises instead of queueing a message that can never be read; the
  error lists the repository's agents or close matches.
- **`send_message` always returns** `to`, `kind` (`direct`, `group` or
  `broadcast`), `message_ids`, `recipients`, `thread_id` and `sent_at`.
  `message_id` is present when exactly one agent received it. Callers that
  inferred a broadcast from the absence of `message_id` should read `kind`.
- `read_inbox` entries gained `addressed_to`, `kind` and `claimed_by`.
- `agent-bus agents` groups a repository's agents under one line for the
  repository. `--json` remains a flat list, with `group` and `client` added.
- `agent-bus forget` refuses a bare repository name that several agents
  share, and names them; use `--group` to remove them all.
- Hook commands written by `init` carry `--client`, which selects the
  output format that client expects, and end in `|| true` so an
  uninstalled or half-upgraded binary stays silent rather than holding
  every turn open.
- `init` reports and skips a config file it cannot parse instead of
  treating it as empty and overwriting it.
- Hooks now count as activity, so a client that never calls an MCP tool
  between turns is not treated as idle.

### Fixed

- **Mail addressed to a renamed agent is no longer stranded.** A broadcast
  or repository-wide message that reached an agent under its old name
  stayed unread forever once `init` renamed it, and the unread count
  reported zero. Any agent in that repository now picks it up, and never
  twice for one message.
- **Several clients opening a pre-0.5 database at once no longer fail**
  with `database is locked`. Converting a database to WAL takes an
  exclusive lock, and the busy timeout was being set after that attempt —
  so the first upgrade, with every client restarting, was the likeliest
  moment to hit it.
- `init` no longer crashes on a config file it cannot decode, no longer
  abandons the remaining repositories when one repository's config is
  surprising, and refuses to touch a Codex config whose managed markers
  are duplicated or out of order rather than deleting what sits between
  them. Config files are written through a temporary file and renamed, so
  an interrupted write cannot truncate one.
- A wake command that does not read its stdin no longer stalls the send
  that triggered it.
- `agent-bus send --name X` and `agent-bus chat --name X` no longer move
  agent `X` to the caller's working directory. Only the identity described
  by `AGENT_BUS_NAME` / `AGENT_BUS_REPO` is authoritative.
- Audit appends that `os.write` cut short are now finished instead of
  leaving a truncated line that readers silently skip.
- Agent names are sanitised before they reach a terminal style class, and
  both renderers derive an agent's colour the same way.

### Upgrading

Existing agents keep their names and their unread mail; upgrading the
package alone changes nothing. Re-run `agent-bus init` to move a
repository onto per-client names — the old name is retired and its mail is
picked up by the first agent in that repository to read. Full steps:
[`docs/AGENT_SETUP.md`](docs/AGENT_SETUP.md#11-upgrading-from-04x).

An older agent-bus keeps working against a migrated database; it simply
does not expand a repository name into its agents.

## 0.4.3 and earlier

See the [release notes](https://github.com/zb-ss/agent-group-mcp/releases).

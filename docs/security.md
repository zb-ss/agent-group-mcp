# Privacy & security

_Part of the [agent-bus documentation](../README.md#documentation)._

## What leaves your machine

The bus itself is local: SQLite plus an append-only log under
`~/.claude-agent-bus/`, with no network calls. agent-bus reaches the network
only for the features you use:

- **Spawned sessions.** `spawn --clone`, and a worktree whose project sets
  `fetch`, talk to your git remote. Remote Control is on by default for
  spawned Claude Code and Antigravity CLI sessions, the dispatcher and
  incident sessions (`--no-remote`, or `remote: false` in the config, turns it
  off), so those sessions are relayed through the client's own service and can
  be reached from your other devices.
- **Mail between agents** becomes part of each recipient's context and goes
  wherever that client sends its prompts, like anything else it reads.
- **Dispatch** (off by default):
  - Task sources make read-only GET requests over HTTPS to the configured API
    base and never follow redirects: Asana, and GitHub, which reads no body or
    comment text, only the cleaned title, labels, authors and flags.
  - The Slack source reads the Web API and writes to it only when a reply
    draft is approved or an incident report is posted (see below). The Maildir
    source reads a local folder.
  - The email notifier sends alerts (session, state, task title or email subject, and links) to
    your configured address, over TLS only.
  - With the scanner on, a local client process (OpenCode by default) reads
    batches of message text, which goes to whatever model that client is
    configured to use. A cloud model receives that text.
  - With the decision model on, task titles, the task type, section names and
    repo ids go to its endpoint. agent-bus refuses a non-local endpoint unless
    `allow_remote` is set, and then accepts only `https`.

## What is stored where

- `bus.db` holds the messages, agents and sessions; `audit.log` records
  message **previews** (the first 200 characters) and **sha256 hashes** of
  bodies. Treat both as message content and back them up and protect them
  accordingly. They are created with your umask, so other local users may be
  able to read them; on a shared machine run `chmod 700 ~/.claude-agent-bus`.
- A hook can move only the session of its own client process to the session
  id it reports. It cannot change another session's row, and it cannot take
  an id that any other running session on the bus holds, whatever that
  session's client address. An id that is not UUID-like is refused. A
  session that has ended does not hold its id. The change is written to the
  audit log as `session rekey` without the id.
- Owner-only whatever the umask: `dispatch.db` (task titles, draft reply
  text, and the subject and sender of each recorded message), playbook prompt files, the scanner's folder and prompts, the push
  credentials of agy sessions, the dispatcher's token file, quota snapshots,
  the notify log (task titles and email subjects), incident reports, and email drafts placed in your Maildir.
  A `config.json` that agent-bus writes is `0600` (an existing file keeps its
  mode), and an env file that others can read is refused.
- To look for existing work on a task, dispatch reads, locally and only on
  this machine, the handoff channel directory names, Claude Code session
  titles (the `custom-title` records in the last part of recent session
  files) and, for a matched session, the `cwd` values of its file. Only lines
  that contain `"cwd"` or `"custom-title"` are JSON-parsed, transiently, and
  only those records' fields (the title, the `cwd`) are kept; it never
  stores or sends conversation content. Matched names are shown to
  the dispatcher only inside the labelled untrusted block, cleaned and
  capped, and in the owner alert. `dispatch.db` keeps only hashes, kinds, the
  session id and the folder of a continued session.
- Agent names and repo paths are recorded in the `agents` table and the audit
  log. Don't put secrets in agent names, and don't send credentials over the
  bus.

## Sessions you start

- `config.json` and `wake.json` hold commands that agent-bus runs as you, so
  treat them like a shell rc file. The default templates start Claude Code,
  Antigravity CLI and opencode in their auto permission mode and Codex with
  its own default, so a spawned session can act, and be reached from other
  devices, without asking first. Spawn only on repos and prompts you would run
  unattended.
- Task titles and comments are untrusted data. Dispatch writes them only into
  the prompt file, labelled as such, never into a command line. Every tracker
  value in a prompt is flattened to one line, truncated to `title_max_chars`
  and stripped of runs of three or more dashes, so it cannot forge the
  untrusted-data markers.
- The built-in playbooks forbid merging, deploying, and posting to trackers,
  chat or email without your approval. The `implementation` playbook does push
  a branch and open a draft pull request on its own, so list in
  `types.implementation.repos` only the repos where that is acceptable.
- Anyone who can comment on a handled task can start a follow-up session; set
  `sources.asana.comment_authors` to your own gid (and trusted colleagues) for
  unattended setups.
- Dispatch may message or reopen sessions you started yourself. When a task
  already has such a session, dispatch continues it instead of starting a
  second one: the session gets the same prompt files and untrusted-data
  labelling as dispatch's own follow-ups, and no title or task text reaches a
  command line (the session id must be a UUID-like token, the folder an
  existing absolute directory that matches the session file's project
  directory). A reopened session runs with the client's `resume_prompt`
  template, which by default includes `--permission-mode auto`, even if you
  ran it in a stricter mode. Items from authors outside `trusted_authors`
  never reach this path. `dispatch.duplicates.continue_sessions: false` turns
  it off.
- The running check has limits. A session counts as ended when no live bus
  session holds its id, so a Claude Code process that ran `/clear`, or a
  running session whose bus registration is missing, can be opened a second
  time once it has been idle longer than `duplicates.resume_quiet_minutes`.
- Any bus session can make a task look claimed by putting the task id in its
  topic or links. Bus sessions are your own processes, and the dispatcher
  still sees the match and decides.
- Dispatch types one fixed line into the dispatcher's tmux pane when its mail
  stays unread: constant text, never task or message text, and only when the
  client process runs in the pane and its prompt is idle and empty. A small
  race remains if you start typing at the same moment.
- Window cleanup (off by default) closes only a window of a session that
  reported `done` long ago and whose pane shows an empty prompt, so it cannot
  discard a running session or unsent input. Quota routing reads only usage
  numbers kept locally (a `0600` snapshot written from a status line payload,
  and Codex's own session logs): no credential file, no network.

## Secrets

- The secrets agent-bus keeps itself, the token an agy session registers so
  that it can be woken and the dispatcher's authority token, are never written
  to the database (the authority is stored as a hash) or the audit log; see
  [Native wake](wake.md#native-wake-the-default) and
  [Authority](dispatcher.md#authority).
- Slack, Asana and GitHub tokens and mail passwords are read only from
  environment variables named in the config (or from the env file for timer
  runs). They appear in no argument list, log, error, prompt, database row or
  scanner environment; the GitHub token is sent only in the `Authorization`
  header.

## Untrusted input and who may act

- Message text from Slack and email is data, like task text. It reaches the
  scanner and incident sessions only inside labelled untrusted-data blocks of
  private prompt files, flattened and bounded, and never on a command line.
  The scanner has no tools: an empty scratch folder, an environment limited to
  `pass_env`, a permission block that denies every action and no `--auto`; its
  answer is schema-validated before it is stored. Incident sessions act only
  within the playbook's bounds (reversible, low-risk restore-service fixes),
  and the server tool's own policy remains the hard stop.
- Posting to Slack happens only when you or the verified dispatcher approve a
  draft, or when a rule sets `auto_post_report` for an incident report, which
  is posted once with broadcast and user mentions neutralised and the length
  capped.
- Email is never a command channel: no mail starts a session or approves
  anything, and email rules cannot use `respond`. agent-bus never replies by
  email; an approved email draft only lands in your Drafts folder.
- GitHub items are untrusted data, and anyone can open an issue on a public
  repository. Nothing starts a session, resumes one, messages one or reaches
  the dispatcher unless the item's author is in
  `sources.github.trusted_authors` (empty by default); every other item only
  notifies. Add a spawn-capable rule or an author to that list only for
  repositories and people you would run unattended.
- Alerts are thin: names, states, task titles, email subjects and links. An
  email subject is cleaned and capped like a task title (one line,
  `title_max_chars`). Alerts never carry descriptions, comments, email
  bodies, senders or Slack message text. `dispatch messages`, which lists
  subjects and senders, is refused inside any agent session except the
  verified dispatcher; it is allowed from your own shell.
- Email subjects also appear in the notify log, which no retention setting
  prunes. `dispatch.db` keeps the subject and sender of every recorded item,
  including ignored ones, so `dispatch messages --all` can show what was
  ignored.
- The dispatcher is trusted like you: run it only where you would run an
  unattended session of your own. The authority model does not defend
  against another process of your OS user, and neither does the check that
  `drafts edit|approve|discard` come from the dispatcher or a shell outside
  any agent session; that check guards against mistakes and prompt injection.

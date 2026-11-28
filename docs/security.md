# Privacy & security

_Part of the [agent-bus documentation](../README.md#documentation)._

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
  log; see [Native wake](wake.md#native-wake-the-default) and
  [Authority](dispatcher.md#authority). The dispatcher is trusted like you: run it only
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

# Dispatched sessions: limits, follow-ups and cleanup

_Part of the [agent-bus documentation](../README.md#documentation)._

## State and limits

State lives in `dispatch.db` beside the bus database (it follows
`AGENT_BUS_DB`), with its own migrations; the bus database is untouched.
`dispatch status` lists every known task with its type, outcome, session
address and that session's current state. A session that renamed itself is
shown under its new name. Below a spawned session it prints the command that
reopens it (`resume: cd <folder> && claude --resume <title>`, from the
client's `spawn.clients.<client>.resume`; `<title>` is the session title
dispatch stored when it started the session, the label for a session
started before titles were stored); `--json` gives the same as
`resume`, and `current_session` for the current name. Follow-ups reuse the
label as the bus address and window name and the stored title as the
Claude Code session name.

- An Asana task is only seen while it is inside the due window, so follow-up only works on Asana tasks still due today or overdue (or within `lookahead_days`). The window does not limit other sources.
- Runs stop starting sessions at `dispatch.max_spawns_per_run` or when `spawn.max_sessions` is reached.

### Limits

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

### Follow-ups

A new comment on a handled task triggers a follow-up. It reuses the task's
existing session when it can:

- A session that is still live gets the follow-up as a bus message from
  `dispatch.bus_sender` (result `messaged`); nothing is spawned.
- An ended session is resumed in a new tmux window in its own folder
  (result `resumed`), with the follow-up prompt, when its transcript is at
  most `dispatch.resume_max_transcript_mb` MB. A resume counts against the
  limits like a spawn.
- When the transcript is larger, no resumable session is found, the work
  folder is gone, or the client cannot be resumed by name, a new session starts and its prompt tells it to read the
  handoff channel of the task first. The decision reason says why it was
  not resumed.

Only Claude Code can be resumed by name: it is the only client with a
transcript finder. The session is looked up by the title dispatch stored
for it (its Claude Code session name, which survives a rename of the task
in the tracker), or by the label for a session started before titles were
stored. Setting `resume_prompt` or `transcripts` for another
client has no effect. For Asana, a follow-up still needs the task to be
inside the due window.

#### Sessions you started yourself

When a task already has a session you started yourself (found by the task id
in its bus name, topic or links, or in its Claude Code title; see *Existing
work* in [Dispatching tasks](dispatch.md#existing-work)), dispatch continues
that one instead of starting a second:

- A live session gets the task as a bus message from `dispatch.bus_sender`.
- An ended Claude Code session is reopened with the client's `resume_prompt`
  template in a new tmux window. Its folder is read from the session file,
  not from the project map, and the `continue` prompt file
  (`dispatch.duplicates.continue_playbook`) is its next message. Only Claude Code can be reopened; Codex, agy and opencode
  sessions count only while live.
- The same limits apply as for dispatch's own sessions (soft limit, per-run
  limit, spawn cap, `dispatch.resume_max_transcript_mb`). An ended session is
  not reopened when its folder opted out of the bus or is not wired for that
  client; run `agent-bus init` there to allow it. The difference:
  when the session cannot be reopened, no fresh session is started (dispatch's
  own sessions fall back to a new one). The task waits, a dispatcher is asked,
  or you get an `existing work found` alert.
- An ended session is not reopened while a running session of the same
  client works in the same folder (the same repository root; a git worktree
  is a folder of its own). Claude Code can change conversation inside a
  running process, and until the bus has recorded the new id the running
  session may hold the conversation that looks ended. The task then waits, a
  dispatcher is asked, or you get an `existing work found` alert; close the
  running session or continue the work yourself to go on. A session dispatch
  itself started or reopened in that folder counts as a running session too,
  so it blocks reopening until it ends. This folder rule applies to ended
  sessions of yours; dispatch's own follow-ups to its own sessions are
  decided by their bus rows, not by this rule.
- The reopened session joins the bus under the dispatch label and you get the
  usual session alerts for it. Its folder is never removed by worktree
  cleanup.

### Closing finished windows

A session that reported `done` leaves its tmux window open (with a login
shell after the client exits). `dispatch.window_cleanup` can close such
windows. It is off by default (`enabled: false`); `idle_minutes` (default
`240`) is how long the session must have been `done`, and `max_per_run`
(default `5`) caps the windows closed in one run. A run closes a window only
when every one of these holds, and otherwise keeps it:

- dispatch started the session, it is still live and reports `done`, and it has reported `done` for at least `idle_minutes`;
- the session is not the dispatcher, has no unread mail, and has no follow-up waiting for an answer;
- the session was not messaged, resumed or spawned in this run;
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

### Worktree cleanup

Each run removes a dispatched worktree when all of these hold: it is a
linked worktree of the clone (not the clone itself), it has a branch checked
out, that branch has moved from the commit the worktree started at (recorded
at spawn), the branch is merged into the project's `worktree` base ref, the
session is neither live nor active, `git status --porcelain` is empty, and
every commit is on the remote (`git rev-list --count HEAD --not
--remotes=<remote>` is 0). The removal is a plain `git worktree remove`,
never forced, so git refuses on anything it does not like. It is recorded,
and a `worktree_removed` alert is sent. The branch and the client's own
session files are left alone. For an Antigravity CLI session with
`worktree_trust` on, removing the worktree also drops its path from agy's
trusted folders. `dispatch.worktree_cleanup.enabled: false`
turns the step off; `run --dry-run` reports `would_remove` and the reason
for each worktree it keeps.

- Detached worktrees (the read-only ones a refinement gets, with no branch)
  are never removed automatically, because a follow-up resumes in that
  folder. Remove them by hand with `git worktree remove <path>`.
- A branch still at its starting commit is kept (`branch <name> has no
  commits of its own`): a session that cut a branch but has not committed
  yet keeps its folder. A task recorded without a start commit (or one whose base could not be
  resolved) is kept too (`start commit unknown`).
- A merge is detected by ancestry, or, when the branch is not an ancestor,
  by every branch commit having a patch-equivalent commit in the base ref
  (`git cherry`). That covers merge commits, rebase merges and squashes of a
  single commit. A squash of several commits is not detected: the worktree is
  kept and you remove it by hand.

## Alerts

Message events use the same notifiers as tasks. The events are
`message` (a `notify` rule matched), `draft_ready`, `needs_owner`,
`incident_opened`, `incident_closed`, `incident_report` and `existing_work`
(existing work found for a task that dispatch could not continue). An alert is
titled with the email subject when the source gives one (Maildir), cleaned to
one line and capped at `title_max_chars` like a task title; otherwise it is
titled with the rule name, or `message`. A `draft_ready` alert for a reply
draft starts with the draft id (`#<id>: <subject>`), so a subject cannot show
a false id; an incident report draft keeps `<rule> #<id>`. Slack messages
have no subject, so their alerts keep the rule name. An alert never carries an email body, a sender, a comment or Slack
message text. Several alerts of one source and one state in the same run
arrive as one summary titled `<N> messages`; the email and the notify log
list up to `dispatch.alert_digest_max_items` titles, each with its link when
it has one, then `<count> more: agent-bus dispatch messages`. Desktop banners
show only the summary title. An alert that could not be delivered is retried
on the next run, grouped the same way. Incident alerts are always sent at
once, one each. See `agent-bus dispatch messages` to find which messages an
alert meant. A config that sets
`dispatch.notify_on` itself must list these events too, or they are not sent.

## Resuming a spawned session

```bash
agent-bus resume ADDRESS --prompt-file FILE [--model M] [--no-remote] [--dry-run] [--json]
```

Reopens an ended spawned session in its own folder, in any repo, with the
file as its next message. The client must have `resume_prompt` and
`transcripts` templates.

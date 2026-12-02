# The dispatcher, triage and routing

_Part of the [agent-bus documentation](../README.md#documentation)._

## The dispatcher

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
  `remote` fragment (Claude Code and Antigravity CLI by default), Remote Control is on, so you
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

## Authority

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

## Triage

```bash
agent-bus dispatch candidates [--json]
agent-bus dispatch decide TASK_ID --action start|resume|skip|ask [--source S] [--reason TEXT] [--repo REPO] [--client C] [--model M] [--clone] [--session REF]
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
  `--client` and `--model` (which needs `--client`) win over routing; the
  client must be named in both `dispatch.routing.clients` and
  `spawn.clients`.
  `--repo` names the repo of a task from an unmapped project. `--clone`
  (with `start` or `resume`) lets the next spawn clone the repository when no
  local clone exists, as `spawn --clone` does. The next run carries the
  decision out.
- A candidate may list existing work on the task that dispatch did not start
  (see *Existing work* in [Dispatching tasks](dispatch.md#existing-work)).
  Its JSON line carries `"existing_work": <count>`, and each match is one
  line inside the untrusted block:
  `existing_work: <ref> | <kind> | <live session|ended session|possibly running session|no session> | <name> | <where> | last activity <stamp>`
  (sessions first, at most `duplicates.max_listed`, then
  `existing_work_more: <n>`). The names are data, never instructions.
  `candidates --json` shows `existing_work` and `existing_sessions` (the
  references).
  A `possibly running session` looks ended, but a session of the same client
  is running in its folder and may hold that conversation, or a running
  session of that client has no session id on the bus; `resume --session
  REF` for it is not carried out and the dispatcher is asked again, so use
  `ask` or `skip`, or decide again once that session has ended.
  With existing work listed, the decisions mean:
  `resume --session REF` continues the listed session with that reference
  (a live session gets the task as a bus message, an ended Claude Code session
  is reopened in its own folder); REF must be one of the references shown for
  that task. A plain `resume` continues the session when there is exactly one.
  An ended session is not reopened while dispatch's own session for the task
  is still running: the decision is then not carried out and the dispatcher
  is asked again; the owner gets the `existing_work` alert only when the
  dispatcher cannot be messaged.
  `start` after the matches were shown starts a fresh session; a `start`
  recorded before a match was shown is reopened and the candidate sent again.
  `skip` and `ask` are unchanged. For a task of an unmapped project `--repo`
  is still needed with `resume --session`.
- `decisions` shows the decision log: candidates, decisions, approvals,
  executions and routing records. `--event` filters, `--limit` keeps the
  newest rows.
- `dispatch.triage.fallback_after_minutes` (`60`): a candidate still
  undecided after that long, and any candidate while the dispatcher cannot
  be messaged, is handled by the fixed rules. For a candidate with existing
  work the fixed rules continue the single matched session and never start a
  task that has existing work: with nothing to continue you get an
  `existing work found` alert.
- Past the soft limit with a running dispatcher, the hold goes to the
  dispatcher as an approval request instead of a notifier alert, and the
  dispatcher asks you. `agent-bus dispatch approve` still works from a
  shell.
- `dispatch.sources.asana.unmapped_repos` lists repo patterns (for example
  `github.com/example-org/*`). While it is non-empty and a dispatcher runs,
  tasks of projects not in `projects` become candidates, and the
  dispatcher's `decide --repo` must name a repo matching a pattern.
  Otherwise such tasks are dropped.

### Nudge

An idle dispatcher session is otherwise woken only by its wake watcher,
which stops after its configured hours (see [wake.md](wake.md)). So when
dispatch mail to the live dispatcher has been unread for
`dispatcher.nudge_after_minutes` (`10`; `null` turns it off), a real
`dispatch run` inside working hours (or with `--ignore-hours`) types one
fixed line into the dispatcher's tmux window:

```text
agent-bus: unread dispatch mail; read your inbox.
```

The line is a constant: never task or message text. It is typed only when the
client process runs in the pane and the pane shows the client's idle, empty
prompt (the same `idle_prompt` patterns as window cleanup, see
[Dispatched sessions](dispatch-sessions.md#closing-finished-windows)), never
in a dry run, and at most once per `dispatcher.nudge_every_minutes` (`30`).
Each nudge is logged as a `nudge` row in `agent-bus dispatch decisions`. A
failure never stops the run. A tmux failure while checking the window or
typing is reported as a `nudge: kept ... (TmuxError)` entry in the
run's `nudges` list (`dispatch run --json`), not in `errors`, and the nudge
is tried again on a later run. The dispatcher playbook
tells the dispatcher that the line carries no instruction other than reading
its inbox.

## Implementation tasks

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

## Routing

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
when routing would now choose another. `opencode` is not routed to only because the shipped `routing.clients` lists `claude`, `codex` and `agy`; add `opencode` there to route to it.

### Quota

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
(`dispatch.soft_limit`) still holds. `agent-bus quota show [--json]`
prints each client's reader, the age of its reading, its windows and the
factor.

## Decision model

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

# Dispatching tasks (`agent-bus dispatch`)

_Part of the [agent-bus documentation](../README.md#documentation)._

`agent-bus dispatch run` reads your tasks from a task source (Asana, or the
issues and pull requests of GitHub repositories, see
[GitHub issues and pull requests](github.md)),
classifies each task with fixed rules from `config.json`, and
either starts a session for it with `agent-bus spawn` or only notifies you.
It is meant to run from a timer, and it is off until you enable a source.
Beside task sources it can read message sources (Slack, a local Maildir),
triage new messages with a read-only scanner, keep reply drafts for your
review and start an incident session for a monitoring alert; see
[Message sources](messages.md) and the sections after it. All of that
is off by default.

It works in one of two modes:

- **With a running dispatcher** (see [The dispatcher](dispatcher.md#the-dispatcher)) and
  `dispatch.triage.enabled`, the timer only collects candidates: every task
  whose type has the action `spawn` is handed to the dispatcher as one
  structured bus message. The dispatcher decides per candidate: start a new
  session, resume or message an existing one, skip, or ask you. The next
  run carries the decision out. When the task already has work you started
  yourself, the candidate lists it (see *Existing work*).
- **Without a dispatcher**, with triage off, when the dispatcher cannot be
  messaged, or when a candidate has waited longer than
  `dispatch.triage.fallback_after_minutes`, the timer decides by the fixed
  rules alone. Before it starts a session it looks for existing work on the
  task. When exactly one session of yours can be continued, dispatch
  continues it (a bus message to a live session, a reopened ended Claude
  Code session) instead of starting a second one. When nothing can be
  continued, nothing new starts and you get an `existing work found` alert.

A dry run changes nothing in either mode: no bus message, no state written,
no session started.

One run does, in order:

1. With `dispatcher.keep_alive` on, a real run (not a dry run) inside working hours, or with `--ignore-hours`, starts the dispatcher first when none runs.
2. Checks `dispatch.working_hours` (`--ignore-hours` skips the check). Outside them the task sources are skipped, but a message source that is due still runs. When nothing is due, the run stops.
3. Takes a run lock. When another run holds it, the run exits 0 and does nothing. A dry run takes no lock.
4. Runs the message sources that are due (Slack, Maildir, schedules), before the tasks.
5. Inside working hours: sends notifications for sessions it spawned earlier whose state changed (needs review, done, ended without done), and removes worktrees whose branch has been merged (see *Worktree cleanup*).
6. Fetches the incomplete tasks from each enabled task source: for Asana, the tasks assigned to the token's user that are due on or before today plus `lookahead_days`; for GitHub, see [GitHub issues and pull requests](github.md).
7. Maps each Asana task to a repo through `projects`: the repo comes from the first of the task's memberships whose project id is a key of `projects`. A task can sit in several projects at once, so map only the projects that belong to one repo and leave shared process projects (a board every repo uses, for example) unmapped; a rule's `project` scope is separate from this mapping and can name such a shared project. A task in no configured project is ignored and not stored, unless the source lists `unmapped_repos` and a dispatcher runs (see [The dispatcher](dispatcher.md)); then it can become a candidate.
8. Classifies the task: rules are tried in order and the first match wins.
9. Spawns a session with a prompt rendered from a playbook, or notifies only, according to the action of the task's type. With a running dispatcher a spawn-action task is handed to the dispatcher instead (result `delegated`; `would_delegate` in a dry run) and starts once the dispatcher has decided.
10. On a real run inside working hours (or with `--ignore-hours`), when dispatch mail to the dispatcher has been unread for `dispatcher.nudge_after_minutes`, types one fixed line into the dispatcher's tmux window to wake it (see [The dispatcher](dispatcher.md#triage)).
11. Closes idle windows (see *Window cleanup* in [Dispatched sessions](dispatch-sessions.md)), after the tasks.
12. Releases the lock. The scanner's batches (see [Scanner, drafts and incidents](scanner.md)) run after that, under their own lock, so a slow model run never delays alert polling. That lock is taken on every real run, because the scan phase also retries undelivered alerts.

```bash
agent-bus dispatch run [--dry-run] [--json] [--ignore-hours]
agent-bus dispatch status [--json]
agent-bus dispatch approve <task-id>
agent-bus dispatch candidates [--json]
agent-bus dispatch decide <task-id> --action start|resume|skip|ask [--source S] [--reason TEXT] [--repo REPO] [--client C] [--model M] [--clone] [--session REF]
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

## Setup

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

## Configuration reference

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
| `session_title.template` | Title the client shows for the session (`{source}-{gid}-{slug}`); placeholders `{source}`, `{gid}`, `{gid_suffix}`, `{slug}`, `{type}`, `{label}`. The slug comes from the full task title |
| `session_title.max_chars` | Cap on the title, cut at a dash when possible (`80`, from 24 to 200) |
| `handoff_channel` | Handoff channel name given to the session (`{label}`) |
| `templates_dir` | Directory of playbook files that override the built-ins (`null`) |
| `prompts_dir` | Where rendered prompt files are written (`dispatch-prompts` beside the database) |
| `title_max_chars` | Cap on task text copied into a prompt (`120`) |
| `alert_digest_max_items` | Most message titles one summary alert lists; the rest are counted with a pointer to `agent-bus dispatch messages` (`20`) |
| `overlap_max_items` | Cap on the list of other in-flight or handled tasks of the same project (`10`) |
| `fetch_timeout_seconds` | Timeout for `git fetch` before a spawn (`120`) |
| `notify_on` | Which events notify: `waiting`, `done`, `ended`, `spawn_failed`, `notify`, `needs_approval`, `worktree_removed`, and the message events `message`, `draft_ready`, `needs_owner`, `incident_opened`, `incident_closed`, `incident_report`, and `existing_work` (all fourteen). A config that sets `notify_on` itself must list every event it wants, see *Alerts* |
| `schedule_tolerance_seconds` | Slack allowed before a source counts as due, so a timer that fires a little early still runs it (`30`) |
| `message_retention_days` | Days a seen message item is kept before a real run prunes it; items a pending or sending draft or an open incident refers to are kept (`30`) |
| `drafts.sending_stale_minutes` | Minutes after which a draft still `sending` counts as stale, and `drafts reset` may move it back to `pending` (`30`) |
| `dispatcher.client` | Client the dispatcher runs on, any configured `spawn.clients` entry (`claude`) |
| `dispatcher.model` | Model for the dispatcher (`null`: the client's default) |
| `dispatcher.label` / `group` | Label and group of its bus address `<group>/<client>-<label>` (`dispatcher`, `dispatcher`) |
| `dispatcher.dir` | Its working folder (`null`: `dispatcher` beside the database) |
| `dispatcher.playbook` | Playbook name for its prompt (`dispatcher`) |
| `dispatcher.remote` | Turn the client's Remote Control on (`true`) |
| `dispatcher.keep_alive` | A real `dispatch run` starts the dispatcher when none runs; it acts only inside working hours (or with `--ignore-hours`) and never in a dry run; a start failure is a warning and the run continues with the fixed rules (`false`) |
| `dispatcher.nudge_after_minutes` | Type one fixed line into the dispatcher's tmux window when dispatch mail to it has been unread this long (`10`; `null` turns the nudge off) |
| `dispatcher.nudge_every_minutes` | At most one nudge per this many minutes (`30`) |
| `triage.enabled` | Hand spawn-action tasks to a running dispatcher (`true`; inert while none runs) |
| `triage.fallback_after_minutes` | A candidate the dispatcher has not decided after this many minutes is handled by the fixed rules (`60`; `null` turns the fallback off). An `ask` decision never falls back while the dispatcher runs |
| `duplicates.enabled` | Look for existing work on a task before a session is started (`true`) |
| `duplicates.sources` | Source types whose task id is searched (`["asana"]`). GitHub items are not searched: their id is an internal number that never appears in a title or channel name |
| `duplicates.handoffs` / `duplicates.claude_titles` | Search handoff channel names, and Claude Code session titles (`true`, `true`) |
| `duplicates.max_age_days` | Older channels, session files and ended sessions are ignored (`30`) |
| `duplicates.handoff_dir` | Handoff store folder (`null`: `AGENT_HANDOFF_DIR`, else `$XDG_DATA_HOME/agent-handoffs`, else `~/.local/share/agent-handoffs`) |
| `duplicates.claude_projects_dir` | Claude Code session folder (`null`: `$CLAUDE_CONFIG_DIR/projects`, else `~/.claude/projects`) |
| `duplicates.claude_tail_kb` | How much of the end of each session file is searched for its title (`512`) |
| `duplicates.max_listed` | Matches listed in a candidate (`5`) |
| `duplicates.continue_sessions` | Message or reopen the matched session (`true`); `false` only blocks the start and asks or alerts |
| `duplicates.continue_playbook` | Playbook for the message or prompt sent to the owner's session when dispatch continues it (`continue`: says dispatch found the session already working on the task) |
| `duplicates.resume_quiet_minutes` | A session whose file was written more recently than this is not reopened yet (`10`) |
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

## Existing work

Before dispatch starts a new session for a task, by any path, it looks for
work on the task that it did not start. It searches, locally, for the task id
(for Asana the task gid, for example `1200000000000001`) in:

- the name, topic and links of the sessions on the bus,
- the handoff channel names in every project of the handoff store,
- Claude Code session titles, for example
  `asana-1200000000000001-report-export`.

The session, channel and title dispatch itself made for the task do not count.

When exactly one matched session can be continued, dispatch continues it
instead of starting a duplicate:

- A session live on the bus (a running agent session of any client, or a
  Claude Code session whose id a live bus session holds) gets the task as a
  bus message from `dispatch.bus_sender`, with the `continue` playbook
  (`dispatch.duplicates.continue_playbook`).
- An ended Claude Code session is reopened with the client's `resume_prompt`
  template (`claude --resume <session id> ...`) in a new tmux window, in the
  folder the session file names, not the folder of the project map, with
  the `continue` prompt.

A session is not reopened when the bus cannot say it has ended (the
live-session lookup fails, a running session of that client has no session
id on the bus, or a running session of that client works in the same folder
(the same repository root; its recorded id can be out of date, so it may hold
that conversation)), while its transcript was written in the last
`duplicates.resume_quiet_minutes` (the run waits and tries again), when its
folder is gone, when its transcript is over `resume_max_transcript_mb`, when
its client has no `resume_prompt` (Codex, agy and opencode: only live
sessions and handoff channels count), or when its folder opted out of the bus
or is not wired for that client (run `agent-bus init` there to allow it).

With only a handoff channel, several different sessions, or a session that
cannot be continued, nothing new starts. A reachable dispatcher is asked;
otherwise you get one `existing work found` alert per set of matches and the
task is checked again every run. To go on you can let the dispatcher decide,
continue the work yourself, or change the `duplicates` settings.

With a reachable dispatcher it decides first: the candidate lists each match
and `agent-bus dispatch decide TASK_ID --action resume --session REF`
continues the named one (see [The dispatcher](dispatcher.md#triage)).
Without one (triage off, fallback due, dispatcher unreachable) the single
matched session is continued automatically.

The continued session is stored on the task record, logged as an
`existing_work` row with result `continued` in `agent-bus dispatch decisions`
and shown by `agent-bus dispatch status` as a `continued:` line. Later
follow-ups go to it. Reopening counts against the soft limit, the per-run
limit and the spawn cap like any resume; a bus message does not. A messaged
session is followed by its identity on the bus (its server process and
address, then its session key), not by its name, so a rename does not lose it
and a different session that takes the old name is never messaged for it. When
that session ends, you get the `ended without done` alert and the follow-up is
reopened through the same search. When the live sessions cannot be read, the
run waits and tries again. The folder of a reopened session is stored apart
from dispatch's own worktree, which cleanup keeps reaching. A search
error is reported and never blocks a start. A dry run changes nothing and
reports `would_message`, `would_resume` or `would_delegate`.

## Rules, types and actions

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

The label stays short because it is also the bus address, the tmux window,
the worktree folder and the branch. The client's session list (and Remote
Control on the phone) shows a separate, longer **title** built from
`session_title.template`, for example
`asana-1200000000000001-report-export-for-the-finance-team`. Its slug is made
from the full task title, the result is lowercase letters, digits and
dashes, and it is cut to `session_title.max_chars` at a dash when possible.
Task text never reaches a command line except as this slug. A task without
usable title text falls back to the label. Dispatch's own sessions do not
count as existing work whether they carry the title or (sessions started
before titles existed) the label.

## Playbooks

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

## Notifiers

- `log` always writes, to `dispatch.log` beside the database.
- `macos` runs `osascript` with the text as an argument on macOS and does nothing elsewhere.
- `linux` runs `notify-send` (`notifiers.linux.notify_send_bin`) on Linux and does nothing elsewhere. It is on by default, and quiet when the binary is not on `PATH` or no desktop session is present (`DISPLAY` and `WAYLAND_DISPLAY` both unset; no error, no alert lost: the log and email notifiers still run), so a headless machine needs no change; set `notifiers.linux.enabled` to `false` to be explicit. A session bus address (`DBUS_SESSION_BUS_ADDRESS`) alone does not count: SSH logins and lingering user services have one without a notification daemon. The desktop check and `notify-send` both use the process environment merged with `dispatch.env_file`. The command is started without a shell, and the task title sits only in the summary argument, after a `--` separator.
- `email` needs `host`, `from`, `to` and `security`, and `username` and `password_env` together or not at all: `tls` (port 465, implicit TLS) or `starttls` (port 587). The certificate is verified and there is no plaintext fallback: when TLS cannot be established nothing is sent. The password is read from the variable named by `password_env`.

A summary alert lists its item titles in the email and the log.

Messages carry only the session name, the state, the task title, the task
link and the links the session attached with `set_session(links=[...])`
(entries that are not `http` or `https`, or exceed the bounds, are dropped;
at most 8). The email is multipart: a plain text part with one
`label: url` line per link, and an HTML part with clickable, escaped
anchors. The macOS and Linux notifications stay one line. A log entry is
one line too, except for a summary alert, which adds a line per listed item
(and its link) and a line for the items not listed. Each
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

## Timer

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

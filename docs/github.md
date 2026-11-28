# GitHub issues and pull requests

_Part of the [agent-bus documentation](../README.md#documentation)._

The `github` source reads the open issues and pull requests of repositories
you list and turns each into a task, so everything a task can do applies:
an alert only, a spawned session with a playbook, triage through the
dispatcher, and a follow-up when someone comments. It uses only the standard
library and the REST API, with GET requests over `https` and no other
method. It is off by default (`sources.github.enabled`), and a run with the
packaged defaults makes no GitHub request.

The token is read from the environment variable named by `token_env`
(default `AGENT_BUS_GITHUB_TOKEN`), for timer runs from the file named by
`dispatch.env_file`. It needs read-only access to the watched repositories:
a fine-grained token with read permission for issues, pull requests and
checks (and the repository metadata that comes with them). The value goes
only into the `Authorization` header; it is never written to the config,
store, log, a prompt, an error line or an alert. Redirects are never
followed.

Repositories are the keys of `sources.github.projects`, each mapped to a
local repo the way Asana projects are. Add, remove and list them without
editing `config.json` by hand:

```bash
agent-bus dispatch github add example-owner/example-project
agent-bus dispatch github remove example-owner/example-project
agent-bus dispatch github list [--json]
```

`add` writes `projects.<slug>` with `repo` set to `<host>/<slug>` (the host
of `web_base_url`, so `github.com/example-owner/example-project`), or to
`--repo`. It changes only your `config.json` (a new file is `0600`, an
existing one keeps its mode, a symlinked file is written through), validates
the merged result before it writes, and leaves the file untouched with exit
1 on an invalid slug or an invalid result. It never enables the source and
writes no rules. `--source NAME` picks another GitHub source instance (see
*Message sources* for instances). A watched repository must be mapped, and
the project entry takes the same options as an Asana project (`client`,
`model`, `worktree`, `fetch`, `clone`, `remote`, `playbooks`).

```json
{
  "dispatch": {
    "env_file": "~/.claude-agent-bus/dispatch.env",
    "sources": {
      "github": {
        "enabled": true,
        "trusted_authors": ["example-owner"],
        "projects": {
          "example-owner/example-project": {"repo": "github.com/example-owner/example-project", "worktree": "origin/HEAD", "fetch": true}
        },
        "rules": [
          {"name": "review-wanted", "repos": ["example-owner/example-project"], "kind": "pull_request", "review_requested": ["example-owner"], "type": "notice"},
          {"name": "refine", "repos": ["example-owner/example-project"], "kind": "issue", "labels": ["needs-refinement"], "type": "refinement"},
          {"name": "new-issue", "repos": ["example-owner/example-project"], "kind": "issue", "type": "notice"}
        ]
      }
    }
  }
}
```

The `review-wanted` rule matches only pull requests by a trusted author:
`review_requested`, `draft` and `failing_checks` never match an item whose
author is not in `trusted_authors`.

**Rules.** `sources.github.rules` is an ordered list; the first rule that
matches an item wins, and an item that matches none, or whose rule has the
type `ignore`, produces no task. All conditions of a rule must hold:

| Rule key | Meaning |
| --- | --- |
| `name` | Required, unique in the list; lowercase letters, digits, dashes |
| `type` | Required: a key of `dispatch.types` (`notice`, `refinement`, `follow-up`, `implementation` or your own) or `ignore` |
| `repos` | Slugs (`owner/name`) the rule applies to; without it the rule applies to every watched repository |
| `kind` | `issue` or `pull_request` |
| `state` | `open` or `closed`: the item's state. The source lists the state set by `sources.github.state` (`open`); a `closed` rule needs `state` `closed` or `all` there |
| `labels` | Every listed label is on the item (case-insensitive) |
| `assignee` | Any listed login is among the assignees |
| `author` | The item's author is one of these logins |
| `draft` | `true` or `false`: the pull request is a draft or ready (pull requests only) |
| `review_requested` | A listed login is among the requested reviewers (pull requests only) |
| `failing_checks` | `true`: a check run of the head commit has a conclusion listed in `failing_conclusions` (`failure`, `timed_out`); `false`: none has (pull requests only; one extra read per head commit) |

Logins compare case-insensitively. The pull request keys are refused together
with `kind: issue`.

**What a type does.** The rule's type reaches the normal task pipeline:

- `notice` (action `notify`) sends one alert for the item and does nothing else.
- A spawn type (`refinement`, `implementation`, your own) starts a session with that type's playbook, or with the one named in `projects.<slug>.playbooks` for this repository, under the usual limits and the type's `repos` list. With triage on and a running dispatcher, spawn types go to the dispatcher first, as candidates.
- A new comment by a trusted author on an item already handled becomes a follow-up, but only for an item handled as refinement or follow-up (the shipped rule's `handled_as`), through the `dispatch.rules` entry with `new_comment: true` (the shipped `follow-up` rule): it messages the live session, resumes an ended one or starts a new one, as in *Follow-ups*.
- `dispatch.rules` are tried before the source's rule, so a `title` rule there applies to GitHub items; `section` rules do not, as an item has no section.

**The author gate.** `sources.github.trusted_authors` (empty by default)
lists the logins whose items may start work. An item whose author is not in
it only notifies: it never starts, resumes or messages a session, never
reaches the dispatcher and is never offered as a candidate, even when an
earlier record holds a start decision. With the default empty list every
item only notifies until you set it, because on a public repository anyone
can open an issue. Comments by authors outside the list do not count as new
comments, and neither do the token owner's own (`ignore_own_comments`, true
by default; `owner_login` names the owner, otherwise `GET /user` is asked
once per run).

An item from an untrusted author costs no extra requests: the source reads
no pull request details, check runs or comments for it, so the conditions
`draft`, `review_requested` and `failing_checks` never match it (it falls
through to the next rule) and its new comments are not tracked. The
comments of a repository are only read when it has at least one item from
a trusted author.

`max_untrusted_alerts_per_run` (`3`) caps the alerts for items from
untrusted authors, per source and run, so strangers opening issues cannot
flood you. Items past the cap are recorded without an alert, and one summary
alert per source gives how many were held back, without their titles. `0`
sends only the summary.

A change to `trusted_authors` takes effect on the next run, in both
directions. When you add an author, their open items without a session are
handled like new ones, which can mean one more alert per item. When you
remove one, their items show as `(untrusted author)` instead of the title in the
dispatcher's task lists, the `dispatch run` lines and `dispatch status`, also
when a session exists (alerts keep the cleaned title), and they never resume or
message a session again.

**Untrusted text.** The source reads structured fields only: the title, the
author, labels, assignees, state, draft and review flags and timestamps. It
never reads an issue body, comment text or review text. The title is the one
untrusted string that reaches an alert or a prompt, cleaned like every other
title (one line, truncated to `title_max_chars`, with the untrusted-data
markers neutralised). The task link is built from `web_base_url`, the
validated slug and the issue number, never from text of the API. The spawned
session reads the item itself and must treat it as data.

**Limits and schedule.** One alert per item and type. `updated_within_days`
(`30`) and `comment_lookback_days` (`14`) bound what is listed (`0` lifts the
first). `page_size` and `max_pages` page the lists, `max_calls_per_run`
(`60`) caps all requests of a run, and a `429` waits `Retry-After` up to
`max_retry_wait_seconds` and retries once. The call cap is shared evenly
across the watched repositories, and calls one leaves unused carry over to
the next. A repository that runs out is reported as `github: owner/name:
call budget reached`, and the other repositories are still read. A repository that answers an HTTP
error is reported in the run errors by its slug, and the other repositories
are still read. `schedule` is as for the other sources (every 15 minutes
by default). GitHub is a task source, so it is read only inside
`dispatch.working_hours`, whatever `schedule` or `timer.always` say; widen
`working_hours` to watch longer.

| Key | Meaning (default) |
| --- | --- |
| `enabled` | Turn the source on (`false`) |
| `base_url` / `web_base_url` | API and web base, `https` only (`https://api.github.com`, `https://github.com`) |
| `api_version` / `accept` / `user_agent` | Request headers (`2022-11-28`, `application/vnd.github+json`, `agent-bus-dispatch`) |
| `token_env` | Name of the environment variable holding the token (`AGENT_BUS_GITHUB_TOKEN`) |
| `timeout_seconds` / `max_retry_wait_seconds` | HTTP timeout and longest `Retry-After` wait (`30`, `30`) |
| `page_size` / `max_pages` / `max_calls_per_run` | Paging (`100`, `3`) and the per-run call cap, shared across repositories (`60`) |
| `max_untrusted_alerts_per_run` | Alerts for untrusted authors' items per run before the rest are held back in one summary (`3`) |
| `state` | Which items are listed: `open`, `closed` or `all` (`open`) |
| `updated_within_days` / `comment_lookback_days` | Age bounds for items and for comments that count (`30`, `14`) |
| `owner_login` / `ignore_own_comments` | The token owner's login (`null`: asked once per run) and whether their comments are ignored (`true`) |
| `trusted_authors` | Logins whose items may start work and whose comments count (`[]`) |
| `failing_conclusions` | Check-run conclusions that count as failing (`["failure", "timed_out"]`) |
| `schedule` | See *Schedules* (`{"interval_minutes": 15, "hours": "working"}`) |
| `projects` / `rules` | Watched repositories and the ordered rules (`{}`, `[]`) |

**Working with a task-queue driver.** The source is read-only and agent-bus
holds no queue of its own. It does not file, read or change the items of a
separate task-queue driver, and it needs no write access to GitHub. To hand an issue over, point
`projects.<slug>.playbooks` at a private template in `dispatch.templates_dir`
whose instructions tell the spawned session to run its own workflow command,
or to file the task in its queue. Such a template must pass the issue text on
as quoted data, never as raw headings or instructions, and the author gate
above decides which issues get that far.

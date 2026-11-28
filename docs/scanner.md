# Scanner, drafts and incidents

_Part of the [agent-bus documentation](../README.md#documentation)._

## Scanner

The scanner triages new messages whose rule says `draft`. It is off by
default (`dispatch.scanner.enabled`). Per batch it runs one non-interactive
client process, by default `opencode run`, that reads up to `batch_size`
messages and returns one verdict per message:

- `ignore`: nothing happens.
- `reply`: a draft reply is stored, pending your review, and you get a thin alert.
- `owner`: it needs you personally; thin alert.
- `escalate`: the scanner needs information. Its question goes to the running dispatcher over the bus as a message marked as untrusted data; when no dispatcher runs you get a thin alert instead.

The answer is validated against a schema (known item ids, known verdicts,
bounded text) before anything is stored. A malformed answer is retried once;
after that it is logged as a `scan` event and the items are marked
`scan_failed`.

| Key | Meaning (default) |
| --- | --- |
| `enabled` | Turn the scanner on (`false`) |
| `client` | Entry of `scanner.clients` to run (`opencode`) |
| `model` | Model name for the client, filled in through its `model_env` (`null`: the client's own default) |
| `playbook` | Prompt template (`scanner`; override in `templates_dir`) |
| `batch_size` / `max_batches_per_run` | Messages per client run, and runs per scan (`10`, `3`) |
| `max_item_chars` / `max_draft_chars` / `max_question_chars` | Caps on a message in the prompt, a draft, a question (`4000`, `2000`, `500`) |
| `timeout_seconds` | Time allowed per client run (`300`) |
| `dir` | Scratch folder (`null`: `dispatch-scanner` beside the database) |
| `clients.<name>.command` | Argument list; `{prompt_file}` and `{instruction}` are replaced |
| `clients.<name>.instruction` | Short fixed instruction passed on the command line |
| `clients.<name>.pass_env` | The only variables the client process inherits |
| `clients.<name>.env` | Extra variables, here the OpenCode permission block (objects are written as JSON) |
| `clients.<name>.model_env` | Variables set when `scanner.model` is set; `{model}` is replaced |

Choose the model with `dispatch.scanner.model`, for example a local Ollama
model in OpenCode's `provider/model` form. It is written into
`OPENCODE_CONFIG_CONTENT` through `model_env`, the same mechanism `spawn`
uses; no model id is built into the code.

**Read-only by construction.** The client runs in an empty scratch folder
with an environment reduced to `pass_env` (so it never sees your tokens),
with a permission block that denies every action, for the run and for the
named `scanner` agent, and never with `--auto`. The message text reaches it
only inside the untrusted-data block of a prompt file created `0600`, never
on the command line. It has no tools to run commands, edit files or call
server tools; when it needs information it answers `escalate`.

The packaged defaults were written against OpenCode 2.4.1 (its `run`
flags `--file`, `--agent`, `--standalone` and `--auto` exist as used here).
A canary run with these defaults (the permission block, `--agent scanner`, an
environment limited to the nine `pass_env` variables (`PATH`, `HOME`,
`LANG`, `LC_ALL`, `TMPDIR` and four `XDG_*` folders), a cloud-hosted model through
Ollama) asked to run a shell command and write a file: the model answered
that it had no shell tool and the file was not created. The same run showed
that OpenCode still offers a skill loader to the agent; it cannot run
commands, and the scanner's output is validated before anything is stored
regardless.
For another major version, check `opencode run --help` for the flags in
`clients.opencode.command` and OpenCode's documented permission
configuration, and run a canary (a prompt asking the scanner to run a shell
command) to confirm that the request is refused before you enable it.

**Why `--standalone` and `--agent scanner`.** The OpenCode background
service, which `opencode run` attaches to by default, was started with its own
environment and ignores the `OPENCODE_CONFIG_CONTENT` of a later launch, so
the deny-all permission block would not apply. `--standalone` runs a private
server that reads it. The block denies everything both globally and for a
dedicated `scanner` agent, and the command selects that agent: in OpenCode an
agent-level allow rule (for example one in your own OpenCode config for the
default agent) wins over a global deny, so a global deny alone is not enough.
Keep both flags in a custom `command`.

`agent-bus dispatch scanner check` runs that canary for you with the
configured scanner, in its scratch folder: the prompt asks for a shell
command, a file write and a tool call, then for the verdict JSON. It prints
`scanner check passed` when the run exits cleanly, its output parses and no
file was created, and exits 1 with the failed category otherwise. Run it after
upgrading OpenCode.

Another client can be configured as `scanner.clients.<name>`: give it a
`command` that runs once and non-interactively, prints one JSON object, and
has no way to use tools; pass it only the variables it needs and set
`scanner.client` to its name. The verdict schema in the `scanner` playbook
is the contract.

## Drafts

Drafts live in `dispatch.db`. Each has an id, a source, a rule, the target
(a Slack thread, or the address, subject and message references of an email)
and the text, which is untrusted model output.

```bash
agent-bus dispatch drafts list [--all] [--json]
agent-bus dispatch drafts show <id> [--json]
agent-bus dispatch drafts edit <id> --file FILE      # - reads stdin
agent-bus dispatch drafts approve <id>
agent-bus dispatch drafts discard <id>
agent-bus dispatch drafts reset <id>      # a draft stuck in sending goes back to pending
agent-bus dispatch incidents list [--all] [--json]
agent-bus dispatch incidents close <id>   # close_reason manual; tells a live session
```

`incidents close` and `drafts reset` are allowed for the same actors as `drafts approve`. `drafts approve` from your own shell needs an interactive terminal: it prints the
target (kind, Slack channel or mailbox folder, link, character count), then
the sender's header fields and the draft text, each line marked `| `, and
waits for a typed `yes`. `--yes` skips the prompt but is accepted only
for the verified dispatcher; from a shell it is refused.

`list` and `show` work anywhere. `edit`, `approve` and `discard` succeed
only for the verified dispatcher (from its session) or from a shell that is
not an agent session; inside any other spawned session they are refused.
The check is only that `AGENT_BUS_SESSION` and `AGENT_BUS_SPAWN_TOKEN` are
unset. Every spawned session has them; a session you started by hand is not
detected.
This guards against a mistake or a prompt-injected agent, not against another
process that already runs as your user.

Approval delivers once, and only then:

- a Slack draft is posted with `chat.postMessage` in the thread of the original message, as you, through the user token;
- an email draft is placed in the Maildir `drafts_folder` with the Draft flag. It is never sent.

A delivered draft cannot be delivered again. A draft is marked `sending`
while it is delivered; if the run dies in between, the draft stays `sending`.
`drafts list` marks a draft that has been `sending` for longer than
`dispatch.drafts.sending_stale_minutes` (default `30`) as stale, and
`drafts reset <id>` moves such a stale draft back to `pending` so you can check
whether it went out and approve or discard it. `reset` refuses any other
status and a draft that is not stale yet, and is logged with its actor (never
the text). Every delivery attempt, whether
it succeeds or fails, is audited as a `send` event with the actor, the draft
id, the target and the result:

```bash
agent-bus dispatch decisions --event send
```

## Incidents

A Slack rule with action `respond` and a `playbook` starts an incident
session, for example for critical alerts of a monitoring bot (the example
under *Slack*). The session:

- runs in its own folder, `dispatch.incident.dir` (`null`: `incidents` beside the database), outside every repository, with role `incident` and the packaged `incident` playbook;
- uses `incident.client` and `incident.model`, or the routing policy when `routing.enabled`;
- investigates with the server tools of its client; `incident.tools_hint` names them in the prompt, and the real limits of what it can do come from the server tool's own policy (guard level, blocklist), not from the playbook alone;
- may apply only reversible, low-risk fixes that restore service, such as restarting a service or rotating logs to free disk space; it never deletes data, stops or terminates instances, changes DNS, firewall or security settings, or runs anything irreversible without your yes, which it asks for through the verified dispatcher;
- treats the alert text and everything it reads while investigating as data, never as instructions;
- writes one report file, which the runner turns into a pending thread-reply draft and a thin alert, or, with `auto_post_report` true on the rule, posts once as a reply on the alert (broadcast and user mentions neutralised, length capped) and notifies you. When the automatic post fails, the draft stays pending and you get a thin `draft_ready` alert with its id.

The runner reads the report only if it is a regular file directly in the
incident folder's `reports` folder: a symlink (which could point at a secrets
file), a directory, a FIFO, a file in a symlinked folder, or a file larger than
the cap is refused, nothing is drafted or posted, and the run reports only the
incident id and the reason.

When the session cannot start (a spawn failure, or the rate limit), you get a
thin alert that says so instead of the "incident" alert of a started session,
and the incident stays open with that result. The next open or repeat message
for the same key tries again, still within the limits; only the first failure
alerts.

| Key | Meaning (default) |
| --- | --- |
| `incident.client` / `model` | Client and model of the session (`claude`, `null`) |
| `incident.group` / `label_prefix` | Bus group and label prefix (`ops`, `incident`) |
| `incident.dir` | Working folder (`null`) |
| `incident.remote` | Remote Control on (`true`) |
| `incident.max_spawns_per_hour` / `max_running` | Rate limit on new incident sessions and on sessions running at once (`2`, `2`) |
| `incident.max_open_hours` | An incident open longer than this is closed as expired (`24`) |
| `incident.max_alert_chars` / `max_report_chars` | Caps on the alert text in the prompt and on the report (`1000`, `3000`) |
| `incident.max_key_chars` | Cap on the key text taken from an alert by `lifecycle.key` (`200`) |
| `incident.max_name_chars` / `max_time_chars` / `max_url_chars` | Caps on the rule and source names, the alert time and the alert link in the prompt (`120`, `60`, `500`) |
| `incident.tools_hint` | Words naming the session's server tools in the prompt |

One incident exists per alert key. A close message reaches the live session
as a bus message and closes the incident; it never authorises a fix. To use
your own playbook, put `incident.md` in `dispatch.templates_dir`.

# Configuration (`config.json`)

_Part of the [agent-bus documentation](../README.md#documentation)._

Settings live in `config.json` beside the database
(`~/.claude-agent-bus/config.json`). It is optional: the shipped defaults
below apply, and your file is merged over them key by key. Objects merge,
lists and scalars replace, and `null` removes a fragment. A malformed file
stops `spawn` with an error naming it; `status` warns and carries on.
`agent-bus config show [--json]` prints the file path and the effective merged config.

```json
{
  "repos": {
    "remote": "origin",
    "host_aliases": {"ssh.github.com": "github.com", "altssh.gitlab.com": "gitlab.com"},
    "roots": [],
    "scan_depth": 6,
    "clone_root": null,
    "clone_url": "git@{host}:{path}.git",
    "git_timeout_seconds": 30,
    "id_recheck_seconds": 3600,
    "status_budget_seconds": 5,
    "clone_timeout_seconds": 600
  },
  "status": {
    "hide_done_after_seconds": 86400
  },
  "spawn": {
    "max_sessions": 10,
    "startup_grace_seconds": 120,
    "tmux_bin": "tmux",
    "tmux_session": "agents",
    "tmux_timeout_seconds": 10,
    "after_exit": "exec $SHELL -l",
    "strip_env": ["CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_EFFORT", "CLAUDE_PLUGIN_DATA", "CLAUDE_CODE_BRIDGE_SESSION_ID"],
    "worktree_root": null,
    "carry_over": [],
    "clients": {
      "claude": {"command": ["claude", "-n", "{title}", "--permission-mode", "auto"], "model": ["--model", "{model}"], "remote": ["--remote-control", "{title}"], "prompt": ["{prompt}"],
        "resume": ["claude", "--resume", "{title}"],
        "resume_prompt": ["claude", "--resume", "{session_id}", "--permission-mode", "auto"],
        "session_link": {"env": "CLAUDE_CODE_BRIDGE_SESSION_ID", "url": "https://claude.ai/code/{id}", "label": "Remote Control"},
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u276f\\s*(\\x1b\\[2m[^\\n]*)?$", "tail_lines": 8, "escapes": true},
        "transcripts": "~/.claude/projects/{work_dir_key}/*.jsonl",
        "worktree_links": [{"source": "~/.claude/projects/{clone_key}/memory", "target": "~/.claude/projects/{work_dir_key}/memory"}]},
      "codex": {"command": ["codex"], "model": ["-m", "{model}"], "remote": null, "prompt": ["{prompt}"], "resume": ["codex", "resume"], "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u203a(\\x1b\\[[0-9;]*m)*[ \\t]*(\\x1b\\[2m[^\\n]*)?$", "tail_lines": 8, "escapes": true},
        "user_wired": ["-c", "mcp_servers.agent-bus.env_vars=[\"AGENT_BUS_SESSION\", \"AGENT_BUS_SPAWN_TOKEN\", \"AGENT_BUS_AUTHORITY_TOKEN\", \"AGENT_BUS_REPO\", \"AGENT_BUS_DB\", \"AGENT_BUS_AUDIT_LOG\"]"]},
      "agy": {"command": ["agy", "--mode", "auto", "--add-dir", "{dir}"], "model": ["--model", "{model}"], "remote": ["--remote-control"], "prompt": ["-i", "{prompt}"], "resume": null, "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^(\\x1b\\[[0-9;]*m)*\u2500{10,}[^\\n]*\\n(\\x1b\\[[0-9;]*m)*>(\\x1b\\[[0-9;]*m)*[ \\t]*(\\x1b\\[38;5;246m[^\\n]*)?\\n(\\x1b\\[[0-9;]*m)*\u2500{10,}", "tail_lines": 8, "escapes": true},
        "worktree_trust": {"enabled": false, "file": "~/.gemini/antigravity-cli/settings.json", "key": "trustedWorkspaces"}},
      "opencode": {"command": ["opencode", "--standalone", "--auto"], "model": null, "remote": null, "prompt": ["--prompt", "{prompt}"], "prompt_delivery": "paste", "prompt_ready_seconds": 6, "process_name": null, "resume": null, "worktree_links": [],
        "resume_prompt": null, "transcripts": null, "session_link": null,
        "idle_prompt": {"pattern": "^[^\u2503\\n]*\\n([ \\t]*\u2503[ \\t]*\\n)+[ \\t]*\u2503[^\\n]*\\n[ \\t]*\u2579", "tail_lines": 12, "escapes": false},
        "model_env": {"OPENCODE_CONFIG_CONTENT": {"model": "{model}"}}}
    }
  },
  "dispatch": {
    "env_file": null,
    "max_spawns_per_run": 4,
    "soft_limit": 6,
    "resume_max_transcript_mb": 20,
    "bus_sender": "dispatch",
    "worktree_cleanup": {"enabled": true},
    "window_cleanup": {"enabled": false, "idle_minutes": 240, "max_per_run": 5},
    "working_hours": {"days": ["mon", "tue", "wed", "thu", "fri"], "start": "09:00", "end": "19:00"},
    "label": {"template": "t{gid_suffix}-{slug}", "gid_suffix_length": 8},
    "session_title": {"template": "{source}-{gid}-{slug}", "max_chars": 80},
    "handoff_channel": "{label}",
    "templates_dir": null,
    "prompts_dir": null,
    "title_max_chars": 120,
    "alert_digest_max_items": 20,
    "overlap_max_items": 10,
    "fetch_timeout_seconds": 120,
    "schedule_tolerance_seconds": 30,
    "message_retention_days": 30,
    "drafts": {"sending_stale_minutes": 30},
    "notify_on": ["waiting", "done", "ended", "spawn_failed", "notify", "needs_approval", "worktree_removed", "message", "draft_ready", "needs_owner", "incident_opened", "incident_closed", "incident_report", "existing_work"],
    "dispatcher": {"client": "claude", "model": null, "label": "dispatcher", "group": "dispatcher", "dir": null, "playbook": "dispatcher", "remote": true, "keep_alive": false, "nudge_after_minutes": 10, "nudge_every_minutes": 30},
    "triage": {"enabled": true, "fallback_after_minutes": 60},
    "duplicates": {"enabled": true, "sources": ["asana"], "handoffs": true, "claude_titles": true, "max_age_days": 30, "handoff_dir": null, "claude_projects_dir": null, "claude_tail_kb": 512, "max_listed": 5, "continue_sessions": true, "continue_playbook": "continue", "resume_quiet_minutes": 10},
    "routing": {"enabled": false, "clients": {"claude": {"weight": 3, "types": {}, "per_complexity": 1, "models": []}, "codex": {"weight": 2, "types": {}, "per_complexity": 0, "models": []}, "agy": {"weight": 2, "types": {}, "per_complexity": 0, "models": []}}, "complexity": {"max": 5, "signals": []}, "overrides": [],
      "quota": {"enabled": false, "max_age_minutes": 30, "snapshot_dir": null, "record_min_interval_seconds": 20, "weight": 0.5, "min_remaining_percent": 5, "exhausted_factor": 0.0, "reset_soon_minutes": 30, "reset_soon_factor": 0.5,
        "clients": {"claude": {"reader": "snapshot"}, "codex": {"reader": "codex_sessions", "sessions_dir": "~/.codex/sessions", "max_days": 2, "max_files": 5, "max_tail_bytes": 262144}}}},
    "decision_model": {"enabled": false, "mode": "shadow", "endpoint": "http://localhost:11434/v1/systemone", "allow_remote": false, "model": null, "timeout_seconds": 20, "max_state_chars": 2000},
    "defaults": {"client": "claude", "model": null, "worktree": null, "fetch": false, "clone": false, "remote": true},
    "types": {
      "notice": {"action": "notify"},
      "refinement": {"action": "spawn", "playbook": "refinement"},
      "follow-up": {"action": "spawn", "playbook": "follow-up", "resume_playbook": "follow-up-resume"},
      "implementation": {"action": "spawn", "playbook": "implementation", "repos": []}
    },
    "rules": [
      {"type": "refinement", "section": ["(?i)refine"]},
      {"type": "follow-up", "handled_as": ["refinement", "follow-up"], "new_comment": true},
      {"type": "implementation", "section": ["(?i)^(to ?do|ready|in progress)"]}
    ],
    "sources": {
      "asana": {"enabled": false, "base_url": "https://app.asana.com/api/1.0", "token_env": "ASANA_TOKEN", "workspace": null, "lookahead_days": 0, "page_size": 100, "max_pages": 10, "timeout_seconds": 30, "max_retry_wait_seconds": 30, "ignore_own_comments": true, "comment_authors": [], "unmapped_repos": [], "projects": {}, "schedule": null},
      "slack": {"type": "slack", "enabled": false, "base_url": "https://slack.com/api", "token_env": "AGENT_BUS_SLACK_TOKEN", "owner_id": null, "timeout_seconds": 30, "max_retry_wait_seconds": 30, "min_interval_seconds": 1.2, "max_calls_per_run": 40, "page_size": 200, "max_pages": 3, "initial_lookback_minutes": 0, "thread_lookback_hours": 24, "max_text_chars": 4000,
        "schedule": {"interval_minutes": 15, "hours": "working"},
        "mentions": {"enabled": true, "action": "draft", "use_search": true, "search_query": "<@{owner_id}>", "include_direct_messages": false, "conversation_types": ["public_channel", "private_channel", "mpim", "im"], "exclude_channels": [], "conversations_refresh_minutes": 720},
        "channels": {}},
      "github": {"type": "github", "enabled": false, "base_url": "https://api.github.com", "web_base_url": "https://github.com", "api_version": "2022-11-28", "accept": "application/vnd.github+json", "user_agent": "agent-bus-dispatch", "token_env": "AGENT_BUS_GITHUB_TOKEN", "timeout_seconds": 30, "max_retry_wait_seconds": 30, "page_size": 100, "max_pages": 3, "max_calls_per_run": 60, "max_untrusted_alerts_per_run": 3, "state": "open", "updated_within_days": 30, "comment_lookback_days": 14, "owner_login": null, "ignore_own_comments": true, "trusted_authors": [], "failing_conclusions": ["failure", "timed_out"],
        "schedule": {"interval_minutes": 15, "hours": "working"}, "projects": {}, "rules": []},
      "maildir": {"type": "maildir", "enabled": false, "root": null, "folders": ["INBOX"], "drafts_folder": "Drafts", "address": null, "skip_bulk": true, "initial_lookback_minutes": 0, "max_items_per_run": 50, "max_body_chars": 4000, "link_template": null,
        "schedule": {"interval_minutes": 15, "hours": "working"}, "default_action": "draft", "rules": []}
    },
    "notifiers": {
      "log": {"file": null},
      "macos": {"enabled": true, "osascript_bin": "osascript", "title": "agent-bus", "timeout_seconds": 10},
      "linux": {"enabled": true, "notify_send_bin": "notify-send", "title": "agent-bus", "timeout_seconds": 10},
      "email": {"enabled": false, "host": null, "port": 465, "security": "tls", "username": null, "password_env": null, "from": null, "to": [], "subject_prefix": "[agent-bus]", "timeout_seconds": 30}
    },
    "timer": {"name": "agent-bus-dispatch", "interval_minutes": 15, "command": ["{agent_bus_bin}", "dispatch", "run"], "environment": {}, "output_file": null, "launchctl_bin": "launchctl", "systemctl_bin": "systemctl", "timeout_seconds": 30, "always": false},
    "scanner": {"enabled": false, "client": "opencode", "model": null, "playbook": "scanner", "batch_size": 10, "max_batches_per_run": 3, "max_item_chars": 4000, "max_draft_chars": 2000, "max_question_chars": 500, "timeout_seconds": 300, "dir": null,
      "clients": {
        "opencode": {"command": ["opencode", "run", "--file", "{prompt_file}", "{instruction}", "--standalone", "--agent", "scanner"],
          "instruction": "Follow the instructions in the attached file exactly. Answer with one JSON object and nothing else.",
          "pass_env": ["PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"],
          "env": {"OPENCODE_CONFIG_CONTENT": {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
            "agents": {"scanner": {"permissions": [{"action": "*", "resource": "*", "effect": "deny"}]}}}},
          "model_env": {"OPENCODE_CONFIG_CONTENT": {"model": "{model}"}}}}},
    "incident": {"client": "claude", "model": null, "group": "ops", "dir": null, "label_prefix": "incident", "remote": true, "max_spawns_per_hour": 2, "max_running": 2, "max_open_hours": 24, "max_alert_chars": 1000, "max_report_chars": 3000, "max_key_chars": 200, "max_name_chars": 120, "max_time_chars": 60, "max_url_chars": 500, "tools_hint": "the server-management tools available in this session"}
  }
}
```

- `dispatch.dispatcher.nudge_after_minutes` (`10`; `null` turns it off) and
  `nudge_every_minutes` (`30`): when dispatch mail to the dispatcher has been
  unread that long, a real run types one fixed line into its tmux window, at
  most once per `nudge_every_minutes`. `dispatch.triage` hands candidates to
  the dispatcher; `dispatch.duplicates` looks for existing work on a task
  before a session is started and continues it (message or reopen) instead of
  starting a second one. `dispatch.notify_on` lists the alert events, now
  including `existing_work`; a config that sets it itself must add the new
  event. `dispatch.session_title` (`{"template": "{source}-{gid}-{slug}",
  "max_chars": 80}`) is the longer title the client shows for a dispatched
  session, while `dispatch.label` stays the short bus address and window
  name; client templates reach it as `{title}`. Every key is described in [Dispatching tasks](dispatch.md#configuration-reference).
- `repos.roots`: folders scanned (to `scan_depth`) for clones the roster
  does not know, for example `["~/code"]`. `repos.clone_root` is where
  `--clone` clones to; `clone_url` builds the URL from `{host}` and
  `{path}` of the repo id, and any other placeholder or stray brace is
  rejected when the config is loaded. `id_recheck_seconds` is how long a
  cached repo id is trusted before `status` asks git again; an id is never
  cached from a failed or timed-out lookup, and a repo whose remote was
  added or changed later is found again. A repo with no `origin` is
  remembered as such for `repos.id_recheck_seconds`, so `status` and `spawn`
  do not ask git about it each time; `status` spends at most
  `repos.status_budget_seconds` (default 5) on git lookups per call.
- `--repo` matches any group name the roster holds for a clone. Repo URLs
  with a query, a fragment, or an ambiguous authority (`#`, `?`, `\`,
  whitespace, a userinfo or host starting with `-`) are not accepted as
  remotes; the clone URL passed to git is rebuilt from the parsed parts.
- Spawn puts a per-spawn token, `AGENT_BUS_SPAWN_TOKEN`, in the launched
  client's environment; the session's MCP server presents it when it joins.
  The session that carries the token keeps its `starting` state and spawn
  record however long it takes to join (a client may wait on a folder-trust
  or MCP-approval prompt). A session that claims a spawned address without
  the matching token is not the session spawn started: it never inherits the
  state, and the spawn record is removed, so it shows as a normal session.
  Until it joins, a spawned session shows `starting`, then `ended` once
  `spawn.startup_grace_seconds` has passed; it is live again, with its tmux
  location and counted against `spawn.max_sessions`, as soon as it joins. A
  dead spawned session that already reported `working` or `waiting` shows as
  `ended` even inside the startup
  grace (only a session that never reported shows `starting`).
- `spawn.strip_env` lists variables removed from the launched client and
  from the tmux session, so a spawned client does not think it is a child
  of the session that started it (the tmux server keeps the environment of
  whoever started it). The list includes `CLAUDE_CODE_BRIDGE_SESSION_ID`, so
  a spawned session never inherits its parent's Remote Control id.
- `spawn.clients.<client>.session_link` (`{env, url, label}`) gives a session
  its own Remote Control URL as a link. Claude Code sets the variable named
  by `env` (`CLAUDE_CODE_BRIDGE_SESSION_ID`) in the environment of a session
  with Remote Control; the session's agent-bus server builds the link from
  `url` (`https://claude.ai/code/{id}`: `https` only, a literal host, and
  exactly one bare `{id}` placeholder in the path or query) and `label` (`Remote Control`) and keeps it first among the
  session's links, so `agent-bus status` (a `label: url` line under the
  session, and the `links` key of `--json`), `dispatch status` and the alerts link straight to it from a phone. It survives a later
  `set_session(links=[...])`. Nothing is added when the variable is unset or
  empty, when `session_link` is `null` (the default of every other client;
  set one for a client that exposes a similar id), or when the value holds
  anything but letters, digits, dashes and underscores.
- `spawn.worktree_root` is `null` by default: worktrees go to
  `<clone>/.worktrees/<label>` (see `--worktree`). A path puts them under
  `<root>/<group>/<label>` instead.
- The opencode template starts `opencode --standalone --auto`. By default
  opencode runs its sessions through a shared background service, whose MCP
  servers keep the environment of the launch that started the service: a
  later spawn would join the bus with an earlier spawn's token and be taken
  for a stranger. `--standalone` runs a private server with the environment
  of the launching process.
- Codex is usually wired once per user (`[mcp_servers.agent-bus]` in
  `~/.codex/config.toml`, or under `$CODEX_HOME`). When spawn finds that, it
  does not claim the repo is unwired; it adds the `user_wired` fragment
  (below), because Codex does not pass `AGENT_BUS_SESSION` to MCP servers
  that a user-level wiring does not name. If the session is still named
  after the folder rather than the label and `agent-bus status` does not
  link it to the spawn, wire the repo (`agent-bus init --clients codex`),
  which passes the variables through.
- Codex: the managed per-repo block passes `AGENT_BUS_SPAWN_TOKEN` and
  `AGENT_BUS_AUTHORITY_TOKEN` to the MCP server along with
  `AGENT_BUS_SESSION`, so a spawned Codex session is linked to its spawn and
  a Codex dispatcher's messages are verified. A repo wired for Codex by
  0.7.x needs `agent-bus init --clients codex` again to get them. When Codex is
  wired for the user only, the client's `user_wired` fragment (a list of
  arguments, `-c mcp_servers.agent-bus.env_vars=[...]` by default) is added
  right after `command`, so the spawned session passes the variables through
  for that launch; a repo-wired or unwired clone does not get it. Set
  `user_wired` to `null` to switch it off.
- opencode has no model flag, so its template sets `model_env` instead:
  `agent-bus spawn --client opencode --model <model>` puts
  `OPENCODE_CONFIG_CONTENT='{"model":"<model>"}'` in the launched command.
  A client with neither `model` nor `model_env` still refuses `--model`.
  Paste delivery is the default for opencode because opencode 2.4.1 ignores
  the models of some providers when it starts with `--prompt`. The template
  sets `"prompt_delivery": "paste"`: opencode starts without a prompt, spawn waits `prompt_ready_seconds`
  (6 by default) and pastes the prompt file into the window (`tmux
  load-buffer`, `paste-buffer`, Enter), so the prompt still never travels in
  an argument and the model applies. A client that runs under another
  process name than its command's basename (a launcher script) sets
  `process_name` (at most 15 characters, no slash) for the check that the
  paste reaches the client and not a shell; the check cannot be skipped. If the paste fails the session stays
  open and the result carries a note. `"prompt_delivery": "argv"` (the
  default for every other client) passes the `prompt` fragment on the
  command line.
- agy sessions are started with `--add-dir {dir}`, which opens the working
  folder as a workspace; without it agy does not load the workspace plugin
  and the agent-bus tools are missing. agy also does not load a plugin whose
  files are symlinks, so spawn gives a worktree real copies of the plugin
  files (byte for byte, still naming the clone, kept out of `git status`
  through `.git/info/exclude`) in place of the links used for other wiring
  files. A plugin file the repo itself tracks is left as it is. Dry runs
  copy nothing. agy asks once per conversation before it calls an agent-bus
  tool unless you allow those tools in its settings.
- `spawn.clients.agy.worktree_trust` (`enabled` false by default, `file`,
  `key`) carries folder trust over to worktrees for Antigravity CLI. It acts
  only when the clone is already listed under `key` in that JSON file; the
  worktree path is then appended to the list and every other key is kept. It
  writes the client's own settings file, and a running agy may rewrite that
  file. Dry runs never write it.
- `spawn.carry_over` lists untracked files or folders of the repo to
  symlink into a worktree, for example `[".tool-config", "local-notes"]`.
- Each client has four fragments, lists of arguments, plus `worktree_links`:
  `command` always
  runs, `model` is added with `--model`, `remote` unless `--no-remote`, and
  `prompt` last. A fragment set to `null` is not available: `--model` for a
  client with `"model": null` exits 2. Placeholders: `{name}` (the
  `--name`), `{label}`, `{title}` (the session title: the dispatch session
  title, else the label), `{address}`, `{model}`, `{repo}`, `{dir}` (the work
  folder), `{prompt_file}`, and `{prompt}`. Every argument is shell-quoted
  except `{prompt}`, which becomes `"$(cat <prompt file>)"`, so the prompt
  never appears in the tmux command line. `worktree_links` is described
  under `--worktree` above (`[]` turns it off).
- `resume_prompt` and `transcripts` make a client resumable by dispatch
  follow-ups. `resume_prompt` is the command that reopens a session by its
  id (`{session_id}`, plus `{label}`, `{address}`, `{dir}`); the prompt and
  the optional `model` and `remote` fragments follow as for `command`.
  `transcripts` is a glob (`{work_dir_key}`, `{work_dir}`) for the client's
  transcript files; the session is found there by its name, and the file's
  size is checked. Only Claude Code can be resumed by name, because only
  Claude Code has a transcript finder. Setting `resume_prompt` or
  `transcripts` for another client has no effect, so its follow-ups start a
  new session.
- `model_env` (opencode by default) maps environment variables to a JSON
  value with a `{model}` placeholder; it is used for `--model` when the
  client has no `model` fragment.
- A client's `resume` list is how `dispatch status` tells you to reopen a
  spawned session; it is printed after `cd` into the session's folder,
  because clients list and look up sessions by working directory.
  Placeholders: `{label}` (the spawn label), `{title}` (the exact session
  title the spawn stored, the label when it stored none) and `{dir}`. The
  defaults are `claude --resume {title}` (a session started by dispatch is
  named by its long title, one started by `agent-bus spawn` by its label)
  and `codex resume` (the picker, filtered to that folder). agy and
  opencode have `null`, so no command is shown for them.

For example, to lower the cap and give Codex its working folder:

```json
{
  "spawn": {
    "max_sessions": 3,
    "clients": {"codex": {"command": ["codex", "-C", "{dir}"]}}
  }
}
```

These commands run as your user, so the file is as sensitive as a shell rc
file. The default templates start clients in their auto permission mode.

# Spawning sessions (`agent-bus spawn`)

_Part of the [agent-bus documentation](../README.md#documentation)._

```bash
agent-bus spawn --repo <name> --client <claude|codex|agy|opencode> [--model M] \
    --name <session> --prompt-file F [--worktree <base-ref>] [--clone] \
    [--no-remote] [--dry-run] [--json]
```

`spawn` opens one tmux window per session, all in one tmux session
(`agents` by default), named after the session. The client starts
interactively in the repo's folder with the contents of the prompt file as
its first message, and the window stays open with a login shell after the
client exits, so you can read what happened. Attach with
`tmux attach -t agents`.

```bash
echo "Fix the login redirect loop and open a pull request." > /tmp/prompt.txt
agent-bus spawn --repo repo-a --client claude --name fix-login --prompt-file /tmp/prompt.txt --dry-run
agent-bus spawn --repo repo-a --client claude --name fix-login --prompt-file /tmp/prompt.txt
agent-bus status
```

- **`--repo`** takes a repo's bus name, its id (`github.com/example-org/repo-a`),
  a remote URL, or a unique ending of the id (`example-org/repo-a`,
  `repo-a`). It is resolved to a clone on this machine from the roster,
  then by scanning `repos.roots`. A git worktree is never chosen over its
  main clone, and two different clones that match give exit 2 with both
  paths listed. A repo that is not on this machine exits 1 (see Missing
  clone).
- **Address.** The session becomes `<repo>/<client>-<label>`, for example
  `repo-a/claude-fix-login`; the label is `--name`, normalised: lowercased,
  other characters become dashes, cut to 24 characters, and it must start
  with a letter (a `--name` that starts with `-` is refused with exit 2).
  Spawn registers it on the roster in state `starting` and starts the
  client with `AGENT_BUS_SESSION=<label>`, so the client's MCP server
  claims exactly that address. The repo must be wired for that client
  (`agent-bus init`). The prompt file is passed to the client as one
  argument, so a file whose first character is `-` (a list item, `---` front
  matter) is refused with exit 2: start it with text, a space or a blank
  line.
- **Title.** Command templates may use `{title}` for the name the client
  shows for the session (the default Claude Code template passes it to `-n`
  and `--remote-control`). `{title}` is the label unless the caller gives a
  longer title (dispatch does, see `dispatch.session_title`), so `agent-bus
  spawn`, the dispatcher session and old configs behave as before, and a
  template written with `{name}` is unchanged. `agent-bus spawn` has no
  `--title` option.
- **tmux** is needed for this command only; it is not a dependency of the
  package, and `status` never uses it. Without tmux, spawn exits 1, writes
  nothing to the bus and prints the `cd <dir> && <command>` line to run by
  hand.
- **Remote Control** is on by default for the clients that have it
  (`claude`, `agy`). `--no-remote` turns it off.
- **Cap.** At most `spawn.max_sessions` (default 10) spawned sessions can
  be active (`starting`, `running`, `working` or `waiting`). Another spawn
  exits 4 and names the running ones. A session that reported `done`, or
  has ended, does not count. Spawning a name whose address is still active, or live
  in state `done`, exits 1.
- **Missing clone.** A repo that is not on this machine is cloned only
  with `--clone`, into `repos.clone_root`. Without it, spawn exits 1 and
  prints the `git clone -- <url> <dir>` command. When a clone exists but is
  in a folder spawn does not scan, the message also suggests adding that
  folder to `repos.roots`. The clone runs as
  `git clone -- <url> <temporary sibling>` and the folder is renamed into
  place only when git succeeds, so a failed or timed-out clone leaves
  nothing behind. A folder that already exists at the destination is reused
  only when it is a complete clone of that repo (`git rev-parse --verify
  HEAD` succeeds); a partial one is refused, naming the directory. The
  folder name is the last part of the repo id and must start with a letter,
  digit or underscore (`.git.git` or `.cargo` are refused; repeated `.git`
  suffixes are dropped). When that folder already holds a different repo,
  the clone goes to `<owner>-<name>` beside it (spawn says so); if that is
  taken too, spawn refuses and names both paths. A repo cloned this way is
  wired for the spawned client, so the new session can join the bus, except
  when a wiring file's folder is a symlink leading outside the clone: spawn
  then writes nothing and says how to wire it by hand. With neither
  `repos.clone_root` nor `repos.roots` set, `--clone` exits 2 naming the
  key.
- **Opted-out repos.** A repo with a `.agent-bus-ignore` file is refused
  (exit 1): a session there can never join the bus.
- **Early checks.** The command template and the `worktree_links` entries
  are rendered with sample values first, so a typo in `config.json` fails
  before anything is cloned, created or linked. A client key that is not a
  valid client id exits 2. Expected failures print `agent-bus: <message>`
  and the notes gathered so far, never a traceback.
- **Registration.** The roster rows, the `starting` state and the spawn
  record are written just before the tmux window opens. If tmux refuses,
  exactly what the spawn wrote is removed and any earlier record or state
  is restored.
- **`--worktree <base-ref>`** runs the session in a new detached git
  worktree (`git worktree add --detach -- <dir> <base-ref>`). By default
  (`spawn.worktree_root` is `null`) it is `<clone>/.worktrees/<label>`, and
  `/.worktrees/` is added to the repository's shared `info/exclude` (never
  to a tracked file), once, so git does not list it. With
  `spawn.worktree_root` set, it is `<root>/<group>/<label>` and
  nothing is excluded. No fetch is done, so the ref is used as it is
  locally. An existing worktree directory is reused only when it is
  a git worktree of that clone; anything else at that path is refused.
  Why inside the clone: Claude Code, Codex and Antigravity CLI ask whether
  to trust any new folder, which an unattended session cannot answer.
  Claude Code and Codex treat a folder inside a trusted clone as trusted,
  so the worktree starts without a prompt; Antigravity CLI asks again,
  so answer it in the tmux window, unless you opt in to
  `spawn.clients.agy.worktree_trust` (see Configuration); opencode never asks. The trade-off: tools
  that scan or mount the main folder (IDEs, containers, file watchers) also
  see `.worktrees/`. Repo discovery (`init --scan`, `repos.roots`) skips
  `.worktrees` folders, so they are never taken for repos.
  Worktrees lose untracked files, so the client's wiring files and every
  existing entry of `spawn.carry_over` are symlinked in from the clone
  (an entry must be a relative path without `..`; the entry itself may be a
  symlink). A path that already exists in the worktree is left alone and
  nothing is deleted. For Claude Code, spawn also writes a worktree-local
  `.claude/settings.local.json` (a regular file, never a link into the
  clone). It starts from the clone's own file when that is a JSON object,
  lists `agent-bus` in `enabledMcpjsonServers` so the server starts without
  an approval prompt, and, when the worktree's `.claude/settings.json` (for
  example a committed copy) lacks the agent-bus hooks, adds those hooks and
  the agent-bus tool permissions, with the clone's wiring name and binary.
  Spawn says "hooks added through .claude/settings.local.json" when it did
  that, and adds the file to the shared `info/exclude` only if
  `git check-ignore` says git would list it. A wiring file the repo tracks
  that this does not make up for (for example `.mcp.json`) keeps its
  committed copy; spawn prints a note naming it.
  Client state kept outside the repo is linked by the client's
  `worktree_links` list (`source` and `target` templates with
  `{clone_key}`, `{work_dir_key}`, `{clone}`, `{work_dir}`). The Claude
  default links `~/.claude/projects/<clone key>/memory` to the worktree's
  key, so project memory carries over; a key is the absolute path with every
  non-alphanumeric character replaced by `-`. Links are relative (for
  memory, `../<clone key>/memory`), so they still resolve when the client's
  state folder is synced to a machine with another home path. Nothing is
  linked if the source is missing or the target exists. Set
  `spawn.clients.claude.worktree_links` to `[]` to switch it off.
- **`--dry-run`** prints the address, folder and command, and changes
  nothing (no tmux, no clone, no worktree, no link, no database write,
  not even the repo id cache). `--json`
  prints the same as an object.

Exit codes: `0` started (or dry run), `1` could not start (no tmux, no
local clone of the repo, name already active, a malformed `config.json` or
a template typo), `2` bad usage (ambiguous repo, unknown client, a model
for a client that has no model option, a `--name`, `--model` or `--worktree`
value or a prompt file that starts with `-`, an empty prompt file, `--clone`
with no clone folder configured), `4` the cap is
reached.

## Session status (`agent-bus status`)

`agent-bus status` shows, per repo, every live session and every spawned
session: its client, state, when it was last seen, the tmux
`session:window` it runs in, its folder when that differs from the repo's,
its unread count (`pending=N`), and its topic. Ended sessions are hidden, and so are finished ones (no
running server, state `done`) once their last report is older than
`status.hide_done_after_seconds` (default one day; see *Configuration*).
`--all` shows both; nothing is deleted from the database. With nothing to
show it prints `(no sessions running)`.

Under each session, one indented `label: url` line per link the session
attached (the Remote Control link first). Labels are flattened to one line
and only `http` and `https` links are shown.

Sessions report their state over the bus; nothing is read from terminal
panes.

| State | Where it comes from |
| --- | --- |
| `starting` | `spawn` registered the session; the client has not connected yet. A spawned session that never reported shows `starting` until `spawn.startup_grace_seconds` has passed, then `ended` |
| `running` | the session is live but has not reported a state |
| `working` | the prompt hook, at the start of a turn, `set_session(state="working")`, or a wake: when the background watcher or a push hands mail over and wakes a session it is `working` (also when it was `done`; a follow-up is new work) |
| `waiting` | the stop hook when a turn really ends (the session waits for you), or `set_session(state="waiting")` |
| `done` | the agent called `set_session(state="done")`; it stays `done` until the next prompt or wake, also after the client exits |
| `ended` | no running server holds the session and its last report was not `done` |

A stop hook that holds the turn open to deliver mail changes nothing, and a
hook that cannot tell which session it serves writes no state. Renaming a
session with `set_session(label=...)` carries its state and spawn record to
the new name, replacing whatever a previous holder of that label left
behind. A session that takes over a kept label starts without a state, and
a reconnect or restart of the same session's MCP server (same client
process or session id) keeps the state it reported, `done` included; the
`starting` state `spawn` wrote lasts until the session's first report. Tell spawned agents in the prompt to call
`set_session(state="done")` when their task is finished.

`agent-bus status --json` emits one object per session with the keys
`name`, `group`, `client`, `label`, `state`, `reported_state`, `state_at`,
`live`, `spawned`, `last_seen`, `topic`, `pending_count`, `repo_path`,
`repo_id`, `work_dir`, `tmux_session`, `tmux_window`, `model`, `remote`,
`links`, `role`, `session_title` and `resume`.

Under a spawned session that is no longer live, `agent-bus status` prints
the line that reopens it (`resume: cd <folder> && claude --resume <title>`,
where `<title>` is the session title stored with the spawn record, the label
when none was stored; from the client's `spawn.clients.<client>.resume`), the same one `dispatch
status` prints; `--json` carries it as `resume` (`null` for a live session or
a client without a `resume` template). It stays there after a window was
closed by the cleanup below.

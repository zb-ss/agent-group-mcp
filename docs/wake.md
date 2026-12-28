# Waking idle agents

_Part of the [agent-bus documentation](../README.md#documentation)._

An agent CLI waiting at its prompt does not notice mail landing in
SQLite: nothing starts a turn. agent-bus wakes it in one of two ways —
through the client's own mechanism, which `agent-bus init` sets up by
default, or through a shell command you configure in `wake.json`.

## Native wake (the default)

| Client          | How an idle session is woken                                                                                                                                                                             | Delay                         |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------- |
| Claude Code     | A background hook (`asyncRewake`) runs `agent-bus hook-watch` when a session starts and after every turn. It polls the bus; when mail arrives it takes it from the inbox and exits, and Claude Code starts a turn with the mail. Interactive sessions only — see below. | `AGENT_BUS_WATCH_POLL_SECONDS` (2 s) at most |
| Codex           | The sender runs `codex queue --thread <id>` for the recipient's session. Codex starts a turn with a short notice, and its prompt hook adds the mail as on any turn.                                     | up to ~10 s: Codex checks its queue every 10 s |
| opencode        | The generated plugin runs `hook-watch` for a session when it goes idle, and starts a turn with what it finds.                                                                                            | 2 s at most                   |
| Antigravity CLI | The sender runs `agy agentapi send-message <conversation id>` for the recipient's session, which starts a turn with a short notice; the PreInvocation hook adds the mail. The session's agent must have run `agent-bus wake-register` once per `agy` process — see below. | under a second                |

- **Mail that arrives mid-turn** reaches Claude Code inside the running
  turn, and agy at its next model call. Codex and opencode see it when
  the turn ends, through the Stop hook and the plugin's idle check, as
  before — a busy Codex session is never queued to, so it does not get an
  extra, empty turn. agy is pushed to while busy as well, at most once per
  model call: its message joins the running turn, and agy ends a turn you
  interrupt without running its Stop hook, so a session that looks busy
  may be idle.
- **Claude Code: interactive sessions only.** The watcher runs only where
  `CLAUDE_CODE_ENTRYPOINT` is `cli` — a session started with `claude` in a
  terminal. A non-interactive run (`claude -p`, the SDK) would wait for the
  hook in the foreground, so there it exits at once; sessions inside an IDE
  or the desktop app are not woken either.
- **One watcher per session.** Each turn starts a new one and the older
  one stops. A watcher stops when its client exits, and waits at most
  `AGENT_BUS_WATCH_HOURS` (24). In Claude Code it then gives up: a
  session idle for longer is not woken until its next turn. The opencode
  plugin instead starts a new watcher when one runs out its time, so an
  idle opencode session stays reachable for as long as opencode runs; this
  needs a plugin written by this version's `agent-bus init`. The limit is
  written into the client's config, so a change takes effect on the next
  `agent-bus init`.
- **Codex** is queued to only while its process is running and the session
  is idle, and only once until that queued turn has started. The sender
  runs the Codex executable the session's hooks recorded, which works
  where the `codex` on `PATH` is a wrapper script; `AGENT_BUS_CODEX_BIN`
  names another one.
- **Antigravity CLI** guards the API that starts a turn with a token, and
  gives it only to the commands its agent runs — not to hooks or MCP
  servers. So the agent is asked to run `agent-bus wake-register --client
  agy` once per conversation and `agy` process, at the first model call. A
  conversation resumed in a new `agy` process is asked again, with a
  message saying that agy restarted and the earlier registration no longer
  applies. agy asks you to allow that command, and choosing to always
  allow it stops the question for good. When the same conversation is open
  in two running `agy` processes, the one that registered first keeps the
  registration and the other is not asked; mail then wakes the
  conversation only while the registered process ran the conversation's
  last hook, otherwise the audit says `unregistered`. The token
  lets whoever holds it drive that session, so it is kept apart from the
  bus database, in `push-credentials/` beside it (a directory only you
  can open, one file per session readable only by you), passed to `agy`
  through its environment rather than its arguments, and deleted once
  the session's `agy` process has ended. Until a session has registered,
  mail waits for its next turn and the audit says `unregistered`.
- **A repo-wide or broadcast message** still wakes at most one agent per
  repo. A Claude Code or opencode session watching in that repo takes it;
  otherwise the sender wakes the most recently seen agent it can.
- **Rate limit.** No agent is woken natively more than
  `AGENT_BUS_WAKES_PER_HOUR` (20) times in an hour, so two agents that
  answer each other cannot keep each other busy indefinitely. Past the
  limit, mail waits for the agent's next turn. `0` removes the limit.
- **Audit.** Every native wake writes an `op="wake"` row with
  `wake_driver` (`watch` or `push`) and `wake_status` (`woke`,
  `fired:OK`, `fired:ERR:…`, `rate-limited`, `unregistered`).
- **Turning it off.** `AGENT_BUS_NATIVE_WAKE=0` makes `init` leave the
  wake hooks out (and remove ones it wrote before), and stops wiring that
  is already in place: watchers exit at once and senders queue nothing.
- **`wake.json` wins.** An entry for an agent, its client or its repo
  replaces native wake for it: a command runs instead, and `false` turns
  waking off.

Caveats: the line Claude Code shows when mail wakes a session ("agent-bus:
new mail") comes from an undocumented hook option, `rewakeSummary`. Codex's
queue is new in Codex: a message queued to a session whose turn you
interrupted with Esc waits until you send the next prompt. agy's
`agentapi` is barely documented and may change between agy releases, and
the registration depends on the agent running the command it is asked to.

## Commands of your own (`wake.json`)

A per-agent shell command can run the instant a message arrives for that
agent instead — for a client without native wake, or to do something else
entirely: drive emacs/vterm, drive a tmux pane, fire a desktop
notification, hit a webhook, ring a bell.

### How it works

1. You drop a `wake.json` next to `bus.db` (default:
   `~/.claude-agent-bus/wake.json`) mapping `agent_name → shell command`.
2. On every `send_message` (MCP tool *or* CLI), agent-bus looks up the
   recipient's entry and fires the command as a detached
   fire-and-forget subprocess. An entry keyed by a bare repo name
   (`repo-a`) covers every agent in that repo without an entry of its
   own; an agent's own entry always wins, including `false` to opt out.
   A message to a repo or to everyone wakes **at most one agent per
   repo** — the most recently seen one that has a command — because
   whoever wakes claims the message, and waking its repo-mates too would
   start a turn in each of them for nothing.
3. Every fire writes an `op="wake"` audit row alongside the `send`
   row, with the launch status (`fired:OK` or `fired:ERR:…`), so the bus log shows
   what happened. A wake that is rate limited (`rate-limited`) or whose
   agent is not registered (`unregistered`) is logged too. Nothing is
   written when wake is `disabled` or there is no config (`no-config`).
4. The command receives routing info on **env vars**:
   `AGENT_BUS_FROM`, `AGENT_BUS_TO`, `AGENT_BUS_THREAD_ID`,
   `AGENT_BUS_MESSAGE_ID`, `AGENT_BUS_BODY_PREVIEW` (≤ 200 chars).
   The full message body is piped to **stdin as JSON**.
5. **Always quote env-var expansions in your wake command** — bodies
   are user-controlled. `notify-send "$AGENT_BUS_BODY_PREVIEW"` is
   safe; `notify-send $AGENT_BUS_BODY_PREVIEW` is shell-injection-prone.

### Managing wake.json

Edit it directly, or use the CLI helpers:

```bash
agent-bus wake-config show
agent-bus wake-config set web-app \
  'emacsclient -e "(with-current-buffer (get-buffer \"*vterm: web-app*\") (vterm-send-string \"check inbox\") (vterm-send-return))"'
agent-bus wake-config test web-app   # fire a synthetic wake to verify
agent-bus wake-config clear web-app
```

### Example wake commands

**emacs / vterm.** Requires `emacs --daemon` (or `M-x server-start`)
and a vterm buffer named per agent, e.g. `*vterm: web-app*`.
The command types into that buffer and submits, which fires
UserPromptSubmit in Claude Code (or the equivalent in OpenCode), which lets the hook drain the inbox.

```bash
agent-bus wake-config set web-app \
  'emacsclient -e "(with-current-buffer (get-buffer \"*vterm: web-app*\") (vterm-send-string \"check inbox\") (vterm-send-return))"'
```

**Plain terminals (desktop notification).** When no multiplexer is in
the picture and you're at the desk, notify yourself and switch tabs:

```bash
agent-bus wake-config set web-app \
  'notify-send -a agent-bus "agent-bus → web-app" "$AGENT_BUS_FROM: $AGENT_BUS_BODY_PREVIEW"'
```

**tmux** (only if you do use it):

```bash
agent-bus wake-config set web-app \
  'tmux send-keys -t main:agents.0 "check inbox" Enter'
```

**Disable for a specific agent** (e.g. the human):

```bash
agent-bus wake-config set alex false   # or just omit the entry
```

### Failure modes

- Wake command crashes / exits nonzero: agent-bus doesn't notice
  (we don't await the process). The `op="wake"` audit row says
  `fired:OK` because the launch succeeded. Debug your wake command
  separately by running it yourself.
- `wake.json` is missing or malformed: silently no-op for every
  recipient. `agent-bus wake-config show` reports
  `(no wake commands configured)`.
- `emacsclient` can't reach an emacs server: command exits nonzero
  out-of-band. Run `emacsclient -e '(message "ping")'` once to verify
  before wiring it.

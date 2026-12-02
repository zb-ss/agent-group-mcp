"""Claude Code wiring of the background wake hooks."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from agent_bus import clients
from agent_bus.clients import claude
from agent_bus.clients.base import WAKE_EXIT_CODE

# the real check, from before the autouse fixture stands it in
real_rewake_unsupported_reason = claude.rewake_unsupported_reason
BIN = "/opt/agent-bus/bin/agent-bus"


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "acme"
    (repo / ".git").mkdir(parents=True)
    return repo


def _settings(repo: Path) -> dict:
    return json.loads((repo / ".claude" / "settings.json").read_text())


def _watch_hooks(repo: Path, event: str) -> list[dict]:
    return [
        h for block in _settings(repo)["hooks"].get(event, [])
        for h in block["hooks"] if h.get("asyncRewake")
    ]


def _wire(repo: Path) -> None:
    clients.wiring("claude").apply(repo, name="acme/claude", bin_path=BIN)


def test_a_watcher_starts_with_each_session_and_after_each_turn(tmp_path):
    repo = _repo(tmp_path)
    _wire(repo)
    for event in ("SessionStart", "Stop"):
        (hook,) = _watch_hooks(repo, event)
        assert hook["asyncRewake"] is True
        assert hook["rewakeSummary"] == claude.REWAKE_SUMMARY
        assert "hook-watch --client claude" in hook["command"]
        assert hook["command"].startswith(f"AGENT_BUS_NAME=acme/claude {BIN} ")
    assert _watch_hooks(repo, "UserPromptSubmit") == []


def test_claude_code_kills_the_watcher_only_after_it_gave_up(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_BUS_WATCH_HOURS", "2")
    repo = _repo(tmp_path)
    _wire(repo)
    (hook,) = _watch_hooks(repo, "Stop")
    assert "--max-seconds 7200 " in hook["command"]
    assert hook["timeout"] == 7200 + claude.WATCH_TIMEOUT_MARGIN_SECONDS


def test_the_watch_time_stays_within_what_claude_code_can_time(monkeypatch):
    monkeypatch.setenv("AGENT_BUS_WATCH_HOURS", str(24 * 365))
    seconds = claude.watch_seconds()
    assert (seconds + claude.WATCH_TIMEOUT_MARGIN_SECONDS) * 1000 <= 2**31 - 1


def test_turning_native_wake_off_removes_the_watchers(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    _wire(repo)
    monkeypatch.setenv("AGENT_BUS_NATIVE_WAKE", "0")
    _wire(repo)
    assert _watch_hooks(repo, "Stop") == []
    assert "SessionStart" not in _settings(repo)["hooks"]
    assert any("hook-stop" in h["command"]
               for b in _settings(repo)["hooks"]["Stop"] for h in b["hooks"])
    assert "AGENT_BUS_NATIVE_WAKE" in clients.wiring("claude").limitations[0]


def test_a_users_own_session_start_hook_is_kept(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    mine = {"hooks": [{"type": "command", "command": "echo hello"}]}
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [mine]}}))
    _wire(repo)
    monkeypatch.setenv("AGENT_BUS_NATIVE_WAKE", "0")
    _wire(repo)
    assert _settings(repo)["hooks"]["SessionStart"] == [mine]


def test_no_watchers_for_a_claude_code_that_cannot_wake(tmp_path, monkeypatch):
    monkeypatch.setattr(claude, "rewake_unsupported_reason", lambda: "Claude Code 2.0.1 is older")
    repo = _repo(tmp_path)
    _wire(repo)
    assert _watch_hooks(repo, "Stop") == []
    assert "older" in clients.wiring("claude").limitations[0]


# ----------------------------- version check --------------------------------


def _fake_claude(tmp_path: Path, monkeypatch, script: str) -> None:
    path = tmp_path / "claude"
    path.write_text("#!/bin/sh\n" + script + "\n")
    path.chmod(0o755)
    monkeypatch.setenv("AGENT_BUS_CLAUDE_BIN", str(path))
    real_rewake_unsupported_reason.cache_clear()


@pytest.fixture(autouse=True)
def _forget_versions():
    yield
    real_rewake_unsupported_reason.cache_clear()


def test_a_recent_claude_code_can_wake(tmp_path, monkeypatch):
    _fake_claude(tmp_path, monkeypatch, 'echo "2.1.303 (Claude Code)"')
    assert real_rewake_unsupported_reason() is None


def test_the_first_version_that_can_wake(tmp_path, monkeypatch):
    version = ".".join(map(str, claude.MIN_REWAKE_VERSION))
    _fake_claude(tmp_path, monkeypatch, f'echo "{version} (Claude Code)"')
    assert real_rewake_unsupported_reason() is None


def test_an_older_claude_code_cannot(tmp_path, monkeypatch):
    _fake_claude(tmp_path, monkeypatch, 'echo "2.1.200 (Claude Code)"')
    assert "2.1.200 is older" in real_rewake_unsupported_reason()


def test_a_missing_claude_code_cannot(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_BUS_CLAUDE_BIN", str(tmp_path / "nowhere"))
    real_rewake_unsupported_reason.cache_clear()
    assert "could not ask" in real_rewake_unsupported_reason()


def test_a_claude_code_that_does_not_say_its_version_cannot(tmp_path, monkeypatch):
    _fake_claude(tmp_path, monkeypatch, "echo hello")
    assert "did not report" in real_rewake_unsupported_reason()


# ----------------------------- the command, run for real --------------------


def _run_watch_command(tmp_path: Path, exit_code: int | None) -> subprocess.CompletedProcess:
    """Run the written hook command with a stand-in binary that exits
    `exit_code`; None means no binary at all."""
    binary = tmp_path / "agent-bus"
    if exit_code is not None:
        binary.write_text(f"#!/bin/sh\necho 'mail for you' >&2\nexit {exit_code}\n")
        binary.chmod(0o755)
    repo = _repo(tmp_path)
    clients.wiring("claude").apply(repo, name="acme/claude", bin_path=str(binary))
    (hook,) = _watch_hooks(repo, "Stop")
    return subprocess.run(
        ["sh", "-c", hook["command"]], capture_output=True, text=True, timeout=30,
        stdin=subprocess.DEVNULL, env={**os.environ},
    )


def test_a_wake_reaches_claude_code_as_exit_2(tmp_path):
    done = _run_watch_command(tmp_path, WAKE_EXIT_CODE)
    assert done.returncode == 2
    assert "mail for you" in done.stderr


@pytest.mark.parametrize("exit_code", [0, 1, 2, 3])
def test_anything_else_is_silent_success(tmp_path, exit_code):
    """In particular 2: an agent-bus too old to know `hook-watch` fails in
    its argument parser with exit 2, which must not wake the model."""
    assert _run_watch_command(tmp_path, exit_code).returncode == 0


def test_a_missing_binary_does_not_wake(tmp_path):
    assert _run_watch_command(tmp_path, None).returncode == 0


def test_inspect_reports_the_wired_binary(tmp_path):
    repo = _repo(tmp_path)
    _wire(repo)
    state = clients.wiring("claude").inspect(repo)
    assert state.name == "acme/claude" and state.bin_path == BIN


def test_prepare_worktree_is_a_no_op_for_clients_without_one(tmp_path):
    prep = clients.prepare_worktree(
        "codex", tmp_path, tmp_path / "wt", name="acme/codex", bin_path=BIN
    )
    assert prep.notes == [] and prep.written == [] and prep.covered == []


def test_has_agent_bus_hooks_needs_both_events():
    assert not claude.has_agent_bus_hooks({})
    assert not claude.has_agent_bus_hooks({"hooks": {"Stop": "not a list"}})
    block = claude.build_hook_block(name="acme/claude", bin_path=BIN, subcommand="hook-stop")
    assert not claude.has_agent_bus_hooks({"hooks": {"Stop": [block]}})
    full = {"hooks": {"Stop": [block], "UserPromptSubmit": [block]}}
    assert claude.has_agent_bus_hooks(full)


def test_prepare_worktree_adds_hooks_with_the_clones_name_and_binary(tmp_path):
    clone, worktree = _repo(tmp_path), tmp_path / "wt"
    (worktree / ".claude").mkdir(parents=True)
    (worktree / ".claude" / "settings.json").write_text('{"model": "m"}')
    prep = clients.prepare_worktree("claude", clone, worktree, name="acme/claude", bin_path=BIN)
    local = json.loads((worktree / ".claude" / "settings.local.json").read_text())
    assert local["enabledMcpjsonServers"] == ["agent-bus"]
    assert f"AGENT_BUS_NAME=acme/claude {BIN} hook-stop" in json.dumps(local["hooks"])
    assert prep.written == [claude.LOCAL_SETTINGS_REL]
    assert (worktree / ".claude" / "settings.json").read_text() == '{"model": "m"}'


def test_prepare_worktree_is_idempotent(tmp_path):
    clone, worktree = _repo(tmp_path), tmp_path / "wt"
    worktree.mkdir()
    for _ in range(2):
        clients.prepare_worktree("claude", clone, worktree, name="acme/claude", bin_path=BIN)
    local = json.loads((worktree / ".claude" / "settings.local.json").read_text())
    assert local["enabledMcpjsonServers"] == ["agent-bus"]
    assert len(local["hooks"]["UserPromptSubmit"]) == 1
    assert local["permissions"]["allow"].count("mcp__agent-bus__whoami") == 1


# ------------------------------ find_session --------------------------------


def _transcript(path: Path, *titles: str, extra: tuple[str, ...] = ()) -> Path:
    lines = [json.dumps({"type": "user", "message": "hello"})]
    lines += [json.dumps({"type": "custom-title", "customTitle": t}) for t in titles]
    lines += list(extra)
    path.write_text("\n".join(lines) + "\n")
    return path


def _age(path: Path, seconds: int) -> Path:
    os.utime(path, (1_900_000_000 + seconds, 1_900_000_000 + seconds))
    return path


def test_find_session_picks_the_newest_matching_file(tmp_path):
    old = _age(_transcript(tmp_path / "aaa.jsonl", "fix-login"), 1)
    new = _age(_transcript(tmp_path / "bbb.jsonl", "fix-login"), 2)
    other = _age(_transcript(tmp_path / "ccc.jsonl", "other-task"), 3)
    found = claude.find_session([old, new, other], label="fix-login")
    assert found is not None
    assert (found.session_id, found.path) == ("bbb", new)
    assert found.size_bytes == new.stat().st_size


def test_find_session_last_title_wins(tmp_path):
    renamed = _transcript(tmp_path / "aaa.jsonl", "fix-login", "fix-login-2")
    assert claude.find_session([renamed], label="fix-login") is None
    assert claude.find_session([renamed], label="fix-login-2").session_id == "aaa"


def test_find_session_ignores_broken_lines_and_unreadable_files(tmp_path):
    broken = _transcript(
        tmp_path / "aaa.jsonl", "fix-login", extra=('{"custom-title": oops', "not json")
    )
    missing = tmp_path / "gone.jsonl"
    found = claude.find_session([missing, broken], label="fix-login")
    assert found is not None and found.session_id == "aaa"


def test_find_session_without_a_match(tmp_path):
    assert claude.find_session([_transcript(tmp_path / "a.jsonl", "x-y")], label="fix-login") is None
    assert claude.find_session([], label="fix-login") is None


def test_registry_finds_sessions_for_claude_only(tmp_path):
    path = _transcript(tmp_path / "aaa.jsonl", "fix-login")
    assert clients.find_session("claude", [path], label="fix-login").session_id == "aaa"
    assert clients.find_session("codex", [path], label="fix-login") is None


def test_find_session_matches_the_title_or_the_label(tmp_path):
    long = _transcript(tmp_path / "aaa.jsonl", "asana-1-report-export")
    short = _transcript(tmp_path / "bbb.jsonl", "t0000101-fix")
    _age(long, 1)
    _age(short, 2)
    found = claude.find_session([long, short], label="t0000101-fix", title="asana-1-report-export")
    assert found.session_id == "bbb"  # the newest of the two names
    assert claude.find_session([long], label="t0000101-fix") is None
    assert claude.find_session(
        [long], label="t0000101-fix", title="asana-1-report-export"
    ).session_id == "aaa"


def test_find_session_survives_a_deeply_nested_title_line(tmp_path):
    nested = '{"type": "custom-title", "customTitle": ' + "[" * 100000 + "]" * 100000 + "}"
    path = _transcript(tmp_path / "aaa.jsonl", "fix-login", extra=(nested,))
    assert claude.find_session([path], label="fix-login").session_id == "aaa"

"""The dispatcher nudge, with a fake Runner: it types the constant line only at
an idle, empty prompt of a single-pane window whose client is running."""

from __future__ import annotations

import subprocess

import pytest

from agent_bus import config, status
from agent_bus.dispatch import nudge

IDLE_PANE = "some output\n> \n"
PROMPT = {"pattern": r"^> $", "tail_lines": 5, "escapes": False}
SECRET_PANE = "secret pane words\n> typed\n"


def _row(**kw):
    base = dict(
        name="repo-a/claude-chief", group="repo-a", client="claude", label="chief",
        state="done", reported_state="done", state_at=None, live=True, spawned=True,
        last_seen=None, topic=None, pending_count=1, repo_path="/x", repo_id=None,
        work_dir="/x", tmux_session="agents", tmux_window="chief", model=None,
        remote=None, role="dispatcher",
    )
    base.update(kw)
    return status.StatusRow(**base)


class FakeTmux:
    def __init__(self, listing="@1\tchief\t1\t0\t0\n", pane=IDLE_PANE, running=True, fail=None):
        self.listing, self.pane, self.running, self.fail = listing, pane, running, fail
        self.calls: list[list[str]] = []

    def __call__(self, argv, *, timeout, env=None, cwd=None):
        self.calls.append(list(argv))
        verb = argv[0] if argv[0] == "pgrep" else argv[1]
        if self.fail == verb:
            return subprocess.CompletedProcess(argv, 1, "", "boom")
        if verb == "list-windows":
            return subprocess.CompletedProcess(argv, 0, self.listing, "")
        if verb == "capture-pane":
            return subprocess.CompletedProcess(argv, 0, self.pane, "")
        if verb == "display-message":
            return subprocess.CompletedProcess(argv, 0, "4242\n", "")
        if verb == "pgrep":
            ok = self.running
            return subprocess.CompletedProcess(argv, 0 if ok else 1, "4243\n" if ok else "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def keys(self):
        return [c for c in self.calls if c[0] == "tmux" and c[1] == "send-keys"]


@pytest.fixture
def cfg():
    c = config.defaults()
    c["spawn"]["clients"]["claude"]["idle_prompt"] = dict(PROMPT)
    return c


def _kept(cfg, fake, row=None):
    result = nudge.nudge(row or _row(), cfg=cfg, run=fake)
    assert result["result"] == "kept", result
    assert fake.keys() == []
    return result


def test_an_idle_prompt_gets_the_constant_line_and_enter(cfg):
    fake = FakeTmux()
    result = nudge.nudge(_row(), cfg=cfg, run=fake)
    assert result == {"session": "repo-a/claude-chief", "window": "chief", "result": "nudged"}
    assert [k[-1] for k in fake.keys()] == [nudge.NUDGE_LINE, "Enter"]
    assert fake.keys()[0][4:6] == ["-l", "--"]


def test_a_prompt_with_input_or_a_running_turn_is_kept(cfg):
    _kept(cfg, FakeTmux(pane="working...\n"))
    result = _kept(cfg, FakeTmux(pane=SECRET_PANE))
    assert "secret" not in str(result)


def test_an_attached_active_window_is_still_nudged(cfg):
    fake = FakeTmux(listing="@1\tchief\t1\t1\t1\n")
    assert nudge.nudge(_row(), cfg=cfg, run=fake)["result"] == "nudged"


@pytest.mark.parametrize("listing", ["", "@1\tchief\t1\t0\t0\n@2\tchief\t1\t0\t0\n", "@1\tchief\t2\t0\t0\n"])
def test_a_missing_shared_or_multi_pane_window_is_kept(cfg, listing):
    _kept(cfg, FakeTmux(listing=listing))


def test_a_client_without_an_idle_pattern_is_kept_without_tmux(cfg):
    cfg["spawn"]["clients"]["claude"]["idle_prompt"] = None
    fake = FakeTmux()
    _kept(cfg, fake)
    assert fake.calls == []


def test_a_missing_window_record_is_kept_without_tmux(cfg):
    fake = FakeTmux()
    _kept(cfg, fake, _row(tmux_window=None))
    assert fake.calls == []


def test_a_gone_client_process_is_kept(cfg):
    _kept(cfg, FakeTmux(running=False))


def test_a_tmux_failure_is_kept_with_the_exception_class(cfg):
    result = _kept(cfg, FakeTmux(fail="list-windows"))
    assert result["reason"] == "TmuxError"

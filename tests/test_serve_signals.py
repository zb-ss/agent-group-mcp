"""`agent-bus serve`: the stop signals it handles, with and without SIGHUP."""

from __future__ import annotations

import signal
import types

import pytest

from agent_bus import server, watch


class FakeMe:
    def __init__(self) -> None:
        self.released = False

    def release(self) -> None:
        self.released = True


@pytest.fixture
def installed(monkeypatch) -> list:
    """The handlers `main()` installs, recorded so that the test process
    keeps its own."""
    handlers: list = []
    monkeypatch.setattr(signal, "signal", lambda signum, handler: handlers.append((signum, handler)))
    return handlers


@pytest.fixture
def me(monkeypatch) -> FakeMe:
    """`main()` with no database, no registration and no stdio transport."""
    fake = FakeMe()
    monkeypatch.setattr(server, "Storage", lambda: object())
    monkeypatch.setattr(server, "start", lambda **kwargs: fake)
    monkeypatch.setattr(
        server, "build_mcp", lambda me, store: types.SimpleNamespace(run=lambda: None)
    )
    return fake


def test_the_server_starts_where_there_is_no_sighup(installed, me, monkeypatch):
    """Windows has no SIGHUP; naming it there stopped the server from starting."""
    monkeypatch.delattr(signal, "SIGHUP")

    server.main()

    assert installed == [(signal.SIGTERM, server._exit_on_signal)]
    assert me.released


def test_the_server_ends_on_both_stop_signals_where_they_exist(installed, me):
    """Either one must release the session address rather than leave it behind."""
    server.main()

    assert [signum for signum, _ in installed] == [signal.SIGTERM, signal.SIGHUP]


def test_stop_signals_leaves_out_one_the_platform_lacks(monkeypatch):
    """The watcher and the server both take their signals from here."""
    monkeypatch.delattr(signal, "SIGHUP")

    assert watch.stop_signals() == (signal.SIGTERM,)

"""Existing-work finders: bus rows, handoff channels, Claude Code titles."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from agent_bus import config
from agent_bus.dispatch import duplicates as dup
from agent_bus.status import StatusRow

GID = "1200000000000001"
TITLE = f"asana-{GID}-report-export"
SID = "00000000-0000-4000-8000-000000000001"
SID2 = "00000000-0000-4000-8000-000000000002"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def cfg(**duplicates) -> dict:
    dispatch = config.defaults()["dispatch"]
    dispatch["duplicates"].update(duplicates)
    return dispatch


def row(name="repo-b/claude-1", *, topic=None, links=(), live=True, role=None,
        state_at="2026-06-01T11:00:00.000000Z", client="claude") -> StatusRow:
    return StatusRow(
        name=name, group=name.split("/")[0], client=client, label=None, state="working",
        reported_state=None, state_at=state_at, live=live, spawned=False, last_seen=None,
        topic=topic, pending_count=0, repo_path="/x", repo_id=None, work_dir="/x",
        tmux_session=None, tmux_window=None, model=None, remote=None,
        links=tuple(links), role=role,
    )


def bus(rows, **kw):
    kw.setdefault("exclude", frozenset())
    return dup.bus_matches(rows, GID, now=NOW, max_age_days=30, **kw)


def touch(path, when: datetime) -> None:
    os.utime(path, (when.timestamp(), when.timestamp()))


def title_line(title: str) -> str:
    return json.dumps({"type": "custom-title", "customTitle": title, "sessionId": SID}) + "\n"


def filler(n: int) -> str:
    return "".join(json.dumps({"type": "assistant", "message": "x" * 200, "n": i}) + "\n" for i in range(n))


# bus ---------------------------------------------------------------------

def test_bus_matches_by_name_topic_and_links():
    rows = [
        row(f"repo-b/claude-{GID}"),
        row("repo-b/claude-2", topic=f"work on {GID}"),
        row("repo-b/claude-3", links=[{"label": "x", "url": f"https://example.test/{GID}"}]),
        row("repo-b/claude-4", links=[{"label": f"task {GID}", "url": "https://example.test/"}]),
        row("repo-b/claude-5", topic="1200000000000009", links=["junk", {"label": 5}]),
    ]
    found = bus(rows)
    assert [m.name for m in found] == [r.name for r in rows[:4]]
    assert all(m.kind == dup.KIND_BUS and m.live and m.client == "claude" for m in found)
    assert found[0].where == "repo-b"


def test_bus_skips_own_session_dispatcher_and_old_ended_rows():
    old = "2026-01-01T00:00:00.000000Z"
    rows = [
        row(f"repo-b/claude-{GID}"),
        row(f"repo-b/claude-{GID}-d", role="dispatcher"),
        row(f"repo-b/claude-{GID}-old", live=False, state_at=old),
        row(f"repo-b/claude-{GID}-oldlive", live=True, state_at=old),
        row(f"repo-b/claude-{GID}-recent", live=False),
    ]
    found = bus(rows, exclude={f"repo-b/claude-{GID}"})
    assert [m.name for m in found] == [f"repo-b/claude-{GID}-oldlive", f"repo-b/claude-{GID}-recent"]


# handoffs ----------------------------------------------------------------

def make_channel(root, project, channel, when=None):
    folder = root / project / "channels" / channel
    folder.mkdir(parents=True)
    note = folder / "current.md"
    note.write_text("x")
    if when:
        touch(note, when)
        touch(folder, when)
    return folder


def test_handoff_channels_found_per_project(tmp_path):
    make_channel(tmp_path, "repo-a-0123456789ab", TITLE)
    make_channel(tmp_path, "repo-c-0123456789ab", f"{TITLE}-more")
    make_channel(tmp_path, "repo-c-0123456789ab", "unrelated")
    found, errors = dup._scan_handoffs(cfg(handoff_dir=str(tmp_path)), now=datetime.now(timezone.utc), env={})
    assert errors == []
    keyed = {(m.where, m.name) for m in found if GID in m.name}
    assert keyed == {("repo-a-0123456789ab", TITLE), ("repo-c-0123456789ab", f"{TITLE}-more")}
    assert all(m.kind == dup.KIND_HANDOFF for m in found)


def test_old_handoff_channel_is_skipped(tmp_path):
    make_channel(tmp_path, "repo-a-0123456789ab", TITLE, when=NOW - timedelta(days=90))
    found, _ = dup._scan_handoffs(cfg(handoff_dir=str(tmp_path)), now=NOW, env={})
    assert found == []


def test_missing_handoff_root_is_no_match_and_no_error(tmp_path):
    assert dup._scan_handoffs(cfg(handoff_dir=str(tmp_path / "none")), now=NOW, env={}) == ([], [])


def test_handoff_root_resolution(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    make_channel(a, "p", TITLE)
    make_channel(b, "p", TITLE)
    make_channel(c / "agent-handoffs", "p", TITLE)
    now = datetime.now(timezone.utc)
    env = {"AGENT_HANDOFF_DIR": str(b), "XDG_DATA_HOME": str(c)}
    assert dup._scan_handoffs(cfg(handoff_dir=str(a)), now=now, env=env)[0]
    assert dup._scan_handoffs(cfg(), now=now, env=env)[0]
    assert dup._scan_handoffs(cfg(), now=now, env={"XDG_DATA_HOME": str(c)})[0]
    assert dup._scan_handoffs(cfg(), now=now, env={"XDG_DATA_HOME": str(tmp_path / "zz")}) == ([], [])


def test_channels_that_is_a_file_is_never_raised(tmp_path):
    (tmp_path / "p" / "channels").parent.mkdir(parents=True)
    (tmp_path / "p" / "channels").write_text("x")
    found, errors = dup._scan_handoffs(cfg(handoff_dir=str(tmp_path)), now=NOW, env={})
    assert found == []
    assert len(errors) == 1 and "1 handoff project(s) unreadable (NotADirectoryError)" in errors[0]


# claude titles -----------------------------------------------------------

def scan_titles(root, **kw):
    now = kw.pop("now", datetime.now(timezone.utc))
    return dup._scan_claude_titles(cfg(claude_projects_dir=str(root), **kw), now=now, env={})


def session_file(root, folder, name, text):
    path = root / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_title_at_end_of_small_file(tmp_path):
    session_file(tmp_path, "-home-user-repo-a", f"{SID}.jsonl", filler(3) + title_line(TITLE))
    found, errors = scan_titles(tmp_path)
    assert errors == []
    (match,) = found
    assert (match.kind, match.name, match.where, match.client) == (dup.KIND_TITLE, TITLE, "-home-user-repo-a", "claude")
    assert match.session_id == SID
    assert match.path == str(tmp_path / "-home-user-repo-a" / f"{SID}.jsonl")


def test_title_near_end_of_multi_megabyte_file(tmp_path):
    session_file(tmp_path, "d", f"{SID}.jsonl", filler(15000) + title_line(TITLE) + filler(5))
    assert (tmp_path / "d" / f"{SID}.jsonl").stat().st_size > 3_000_000
    assert [m.name for m in scan_titles(tmp_path)[0]] == [TITLE]


def test_last_title_record_wins(tmp_path):
    session_file(tmp_path, "d", f"{SID}.jsonl", title_line("old-name") + filler(2) + title_line(TITLE))
    assert [m.name for m in scan_titles(tmp_path)[0]] == [TITLE]


def test_a_deeply_nested_title_line_does_not_stop_the_scan(tmp_path):
    nested = '{"type": "custom-title", "customTitle": ' + "[" * 100000 + "]" * 100000 + "}\n"
    session_file(tmp_path, "d", f"{SID}.jsonl", title_line(TITLE) + nested)
    found, errors = scan_titles(tmp_path)  # the nested line is skipped, the real one found
    assert errors == [] and [m.name for m in found] == [TITLE]


def test_title_before_the_tail_window_is_not_found(tmp_path):
    session_file(tmp_path, "d", f"{SID}.jsonl", title_line(TITLE) + filler(4000))
    assert scan_titles(tmp_path, claude_tail_kb=16)[0] == []


def test_conversation_text_naming_marker_and_gid_is_no_match(tmp_path):
    line = json.dumps({"type": "user", "message": f'"custom-title" {GID}'}) + "\n"
    session_file(tmp_path, "d", f"{SID}.jsonl", line + filler(2))
    assert scan_titles(tmp_path) == ([], [])


def test_invalid_json_marker_line_is_skipped(tmp_path):
    session_file(tmp_path, "d", f"{SID}.jsonl", title_line(TITLE) + '{"type": "custom-title", bad\n')
    assert [m.name for m in scan_titles(tmp_path)[0]] == [TITLE]


def test_old_file_is_not_opened(tmp_path):
    path = tmp_path / "d" / f"{SID}.jsonl"
    path.mkdir(parents=True)
    touch(path, NOW - timedelta(days=90))
    assert scan_titles(tmp_path, now=NOW) == ([], [])


def test_unreadable_entry_is_reported_once_and_others_match(tmp_path):
    (tmp_path / "d" / "0000.jsonl").mkdir(parents=True)
    (tmp_path / "d" / "0001.jsonl").mkdir()
    session_file(tmp_path, "d", f"{SID}.jsonl", title_line(TITLE))
    found, errors = scan_titles(tmp_path)
    assert [m.name for m in found] == [TITLE]
    assert len(errors) == 1
    assert "2 Claude session file(s) unreadable (IsADirectoryError)" in errors[0]


def test_nested_session_files_are_ignored(tmp_path):
    session_file(tmp_path, f"d/{SID}/subagents", "x.jsonl", title_line(TITLE))
    assert scan_titles(tmp_path) == ([], [])


def test_claude_root_resolution(tmp_path):
    session_file(tmp_path / "cfg" / "projects", "d", f"{SID}.jsonl", title_line(TITLE))
    now = datetime.now(timezone.utc)
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfg")}
    assert dup._scan_claude_titles(cfg(), now=now, env=env)[0]
    other = tmp_path / "other"
    assert dup._scan_claude_titles(cfg(claude_projects_dir=str(other)), now=now, env=env) == ([], [])


def test_session_id_only_from_a_uuid_file_stem(tmp_path):
    session_file(tmp_path, "d", "notes.jsonl", title_line(TITLE))
    (match,) = scan_titles(tmp_path)[0]
    assert match.session_id is None


# session_dir -------------------------------------------------------------

def cwd_record(folder, **extra) -> str:
    record = {"parentUuid": None, "cwd": str(folder), "type": "user",
              "message": {"role": "user", "content": "hello"}, **extra}
    return json.dumps(record) + "\n"


def project_name(folder) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(folder.resolve()))


def test_session_dir_from_the_tail(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", cwd_record(folder) + title_line(TITLE))
    assert dup.session_dir(path, project_name(folder), 4096) == str(folder)


def test_session_dir_from_the_head_of_a_large_file(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", cwd_record(folder) + filler(200))
    assert dup.session_dir(path, project_name(folder), 2048) == str(folder)


def test_session_dir_ignores_cwd_of_another_folder(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    other = tmp_path / "repo-z"
    other.mkdir()
    text = cwd_record(folder) + cwd_record(other)
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", text)
    assert dup.session_dir(path, project_name(folder), 65536) == str(folder)


def test_session_dir_does_not_take_cwd_inside_message_text(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    text = json.dumps({"type": "user", "message": 'say "cwd":"/elsewhere" now'}) + "\n"
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", text + cwd_record(folder))
    assert dup.session_dir(path, project_name(folder), 65536) == str(folder)
    only_text = session_file(tmp_path, "-elsewhere", f"{SID2}.jsonl", text)
    assert dup.session_dir(only_text, "-elsewhere", 65536) is None


def test_session_dir_takes_only_a_top_level_cwd(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    nested = json.dumps({"type": "user", "message": {"content": {"cwd": str(folder)}}}) + "\n"
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", nested)
    assert dup.session_dir(path, project_name(folder), 65536) is None


def test_session_dir_skips_nul_surrogate_and_garbage_values(tmp_path):
    folder = tmp_path / "repo-a"
    folder.mkdir()
    lines = [
        '{"cwd": "/a\\u0000b"}\n',
        '{"cwd": "/a\\ud800b"}\n',
        '{"cwd": [1, 2]}\n',
        '{"cwd": "/trunc\n',
        b'{"cwd": "\xff\xfe"}\n'.decode("latin-1"),
    ]
    path = session_file(tmp_path, project_name(folder), f"{SID}.jsonl", "".join(lines) + cwd_record(folder))
    assert dup.session_dir(path, project_name(folder), 65536) == str(folder)
    bad_only = session_file(tmp_path, "-x", f"{SID2}.jsonl", "".join(lines))
    assert dup.session_dir(bad_only, "-x", 65536) is None


def test_session_dir_rejects_relative_and_missing(tmp_path):
    path = session_file(tmp_path, "rel", f"{SID}.jsonl", json.dumps({"cwd": "rel"}) + "\n")
    assert dup.session_dir(path, "rel", 4096) is None
    none = session_file(tmp_path, "d", f"{SID2}.jsonl", filler(2))
    assert dup.session_dir(none, "d", 4096) is None
    assert dup.session_dir(tmp_path / "gone.jsonl", "d", 4096) is None


# liveness and targets ----------------------------------------------------

def live_row(name, key, address):
    return SimpleNamespace(name=name, session_key=key, client_address=address)


def test_liveness_keys_and_keyless():
    found = dup.liveness([
        live_row("repo-b/claude-1", SID, "repo-b/claude-1"),
        live_row("repo-b/claude-2", None, "repo-b/claude-2"),
        live_row("x", "", "not an address!"),
    ])
    assert dict(found.keys) == {SID: "repo-b/claude-1"}
    assert found.keyless == frozenset({"claude"})


def test_liveness_folders_and_runs_in(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    link = tmp_path / "link"
    link.symlink_to(work)
    other = tmp_path / "o"
    other.mkdir()

    def row(name, key, address, path):
        found = live_row(name, key, address)
        if path is not None:
            found.repo_path = str(path)
        return found

    found = dup.liveness([
        row("repo-b/claude-1", SID, "repo-b/claude-1", work),
        row("repo-b/claude-2", None, "repo-b/claude-2", other),
        row("repo-b/codex-1", "t", "repo-b/codex-1", other),
        row("repo-b/claude-3", SID2, "repo-b/claude-3", None),
    ])
    assert found.folders == {
        "claude": frozenset({str(work.resolve()), str(other.resolve())}),
        "codex": frozenset({str(other.resolve())}),
    }
    assert found.runs_in("claude", str(work)) and found.runs_in("claude", str(link))
    assert not found.runs_in("codex", str(work))
    assert not found.runs_in("claude", str(tmp_path / "none"))
    assert not found.runs_in("claude", None) and not found.runs_in(None, str(work))


def title_match(name=TITLE, sid=SID, where="d", at="2026-06-01T10:00:00.000000Z"):
    return dup.Match(dup.KIND_TITLE, name, where, at, client="claude", session_id=sid, path=f"/x/{sid}.jsonl")


def bus_match(name="repo-b/claude-1", live=True):
    return dup.Match(dup.KIND_BUS, name, "repo-b", "2026-06-01T11:00:00.000000Z", client="claude", live=live)


def live(*pairs):
    return dup.Liveness(dict(pairs), frozenset())


def test_live_bus_match_is_a_message_target():
    (target,) = dup.targets([bus_match()], liveness=None, exclude=frozenset())
    assert (target.mode, target.name, target.keys) == (dup.MODE_MESSAGE, "repo-b/claude-1", (bus_match().key,))


def test_ended_bus_and_handoff_matches_are_no_target():
    handoff = dup.Match(dup.KIND_HANDOFF, TITLE, "p", None)
    assert dup.targets([bus_match(live=False), handoff], liveness=None, exclude=frozenset()) == []


def test_title_of_a_live_session_is_messaged_and_exclusion_drops_it():
    state = live((SID, "repo-b/claude-1"))
    (target,) = dup.targets([title_match()], liveness=state, exclude=frozenset())
    assert (target.mode, target.name, target.session_id) == (dup.MODE_MESSAGE, "repo-b/claude-1", SID)
    assert dup.targets([title_match()], liveness=state, exclude={"repo-b/claude-1"}) == []


def test_title_without_a_live_key_is_a_resume_target():
    (target,) = dup.targets([title_match()], liveness=live(), exclude=frozenset())
    assert (target.mode, target.session_id, target.path, target.where) == (dup.MODE_RESUME, SID, f"/x/{SID}.jsonl", "d")
    assert dup.targets([title_match(sid=None)], liveness=live(), exclude=frozenset()) == []
    assert dup.targets([title_match()], liveness=None, exclude=frozenset())[0].mode == dup.MODE_RESUME


def test_bus_and_title_of_the_same_live_session_merge():
    state = live((SID, "repo-b/claude-1"))
    found = dup.targets([bus_match(), title_match()], liveness=state, exclude=frozenset())
    assert len(found) == 1
    assert set(found[0].keys) == {bus_match().key, title_match().key}
    assert found[0].session_id == SID


def test_same_title_in_one_folder_is_one_session_newest_wins():
    older = title_match(sid=SID, at="2026-06-01T09:00:00.000000Z")
    newer = title_match(sid=SID2, at="2026-06-01T10:00:00.000000Z")
    (target,) = dup.targets([older, newer], liveness=None, exclude=frozenset())
    assert target.session_id == SID2
    assert set(target.keys) == {older.key, newer.key}


def test_live_session_supersedes_an_older_ended_transcript_with_its_title():
    state = live((SID, "repo-b/claude-1"))
    live_one = title_match(sid=SID, at="2026-06-01T10:00:00.000000Z")
    older = title_match(sid=SID2, at="2026-06-01T09:00:00.000000Z")
    (target,) = dup.targets([live_one, older], liveness=state, exclude=frozenset())
    assert (target.mode, target.name) == (dup.MODE_MESSAGE, "repo-b/claude-1")
    assert set(target.keys) == {live_one.key, older.key}


def test_a_newer_ended_transcript_beside_a_live_session_stays_ambiguous():
    state = live((SID, "repo-b/claude-1"))
    live_one = title_match(sid=SID, at="2026-06-01T09:00:00.000000Z")
    newer = title_match(sid=SID2, at="2026-06-01T10:00:00.000000Z")
    found = dup.targets([live_one, newer], liveness=state, exclude=frozenset())
    assert sorted(t.mode for t in found) == [dup.MODE_MESSAGE, dup.MODE_RESUME]


def test_different_titles_are_two_targets_newest_first():
    a = title_match(name=TITLE, sid=SID, at="2026-06-01T09:00:00.000000Z")
    b = title_match(name=f"{TITLE}-b", sid=SID2, at="2026-06-01T10:00:00.000000Z")
    found = dup.targets([a, b], liveness=None, exclude=frozenset())
    assert [t.session_id for t in found] == [SID2, SID]


def test_session_states():
    state = live((SID, "repo-b/claude-1"))
    found = dup.targets([title_match(), title_match(name="o", sid=SID2)], liveness=state, exclude=frozenset())
    states = dup.session_states(found)
    assert states[title_match().key] == dup.STATE_LIVE
    assert states[title_match(name="o", sid=SID2).key] == dup.STATE_ENDED


def test_session_states_possibly_running():
    state = live((SID, "repo-b/claude-1"))
    found = dup.targets([title_match(), title_match(name="o", sid=SID2)], liveness=state, exclude=frozenset())
    other = title_match(name="o", sid=SID2).key
    both = dup.session_states(found, {other, title_match().key})
    assert both[other] == dup.STATE_POSSIBLY_RUNNING
    assert both[title_match().key] == dup.STATE_LIVE
    assert dup.session_states(found)[other] == dup.STATE_ENDED


# scan, find, stored values -----------------------------------------------

def test_scan_honours_toggles(tmp_path):
    make_channel(tmp_path / "h", "p", TITLE)
    session_file(tmp_path / "c", "d", f"{SID}.jsonl", title_line(TITLE))
    base = {"handoff_dir": str(tmp_path / "h"), "claude_projects_dir": str(tmp_path / "c")}
    now = datetime.now(timezone.utc)
    both = dup.scan(cfg(**base), now=now, env={})
    assert {m.kind for m in both.matches} == {dup.KIND_HANDOFF, dup.KIND_TITLE}
    only = dup.scan(cfg(handoffs=False, **base), now=now, env={})
    assert {m.kind for m in only.matches} == {dup.KIND_TITLE}
    assert dup.scan(cfg(handoffs=False, claude_titles=False, **base), now=now, env={}) == dup.Index()


def test_find_filters_by_key_and_exact_excluded_name_and_sorts():
    old = dup.Match(dup.KIND_HANDOFF, TITLE, "p", "2026-05-01T00:00:00.000000Z")
    new = title_match(name=f"{TITLE}-x")
    none = dup.Match(dup.KIND_HANDOFF, f"{TITLE}-y", "p", None)
    wrong = dup.Match(dup.KIND_HANDOFF, "asana-1200000000000009", "p", None)
    index = dup.Index((none, old, wrong, new))
    found = dup.find(GID, rows=[], index=index, exclude_sessions=frozenset(),
                     exclude_names=frozenset(), now=NOW, max_age_days=30)
    assert found == [new, old, none]
    found = dup.find(GID, rows=[], index=index, exclude_sessions=frozenset(),
                     exclude_names={TITLE}, now=NOW, max_age_days=30)
    assert old not in found and new in found


def test_own_titles_are_excluded_only_in_their_own_folders():
    mine = dup.Match(dup.KIND_TITLE, TITLE, "-own-wt", "2026-05-01T00:00:00.000000Z")
    elsewhere = dup.Match(dup.KIND_TITLE, TITLE, "-owners-folder", "2026-05-02T00:00:00.000000Z")
    channel = dup.Match(dup.KIND_HANDOFF, TITLE, "p", None)
    index = dup.Index((mine, elsewhere, channel))
    found = dup.find(GID, rows=[], index=index, exclude_sessions=frozenset(),
                     exclude_names=frozenset(), own_titles=frozenset({TITLE}),
                     own_folders=frozenset({"-own-wt"}), now=NOW, max_age_days=30)
    assert found == [elsewhere, channel]
    found = dup.find(GID, rows=[], index=index, exclude_sessions=frozenset(),
                     exclude_names={TITLE}, own_titles=frozenset({TITLE}),
                     own_folders=frozenset(), now=NOW, max_age_days=30)
    assert found == [elsewhere, mine]  # no own folder: no title is dispatch's own


def test_folder_keys_cover_the_path_and_its_resolved_form(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    keys = dup.folder_keys(str(link))
    assert re.sub(r"[^A-Za-z0-9]", "-", str(link)) in keys
    assert re.sub(r"[^A-Za-z0-9]", "-", str(real.resolve())) in keys
    assert dup.folder_keys(None) == frozenset() == dup.folder_keys("")


def test_fingerprint_shown_and_readers():
    a, b = title_match(), bus_match()
    assert dup.fingerprint([a, b]) == dup.fingerprint([b, a, a])
    (target,) = dup.targets([a], liveness=None, exclude=frozenset())
    stored = dup.shown([a, b], [target])
    assert dup.shown_keys(stored) == {a.key, b.key}
    assert dup.session_refs(stored) == {a.key}
    assert dup.shown_keys(dup.fingerprint([a])) == {a.key}
    assert dup.all_shown([a], stored) and dup.all_shown([], None)
    assert not dup.all_shown([a], None) and not dup.all_shown([a], "{broken")
    assert dup.shown_keys("{broken") == frozenset() and dup.shown_keys('{"a": 1}') == frozenset()
    assert dup.session_refs(None) == frozenset()
    assert dup.kinds([a, b, a]) == "bus_session, claude_title"


def test_continued_round_trip():
    (target,) = dup.targets([title_match()], liveness=None, exclude=frozenset())
    value = dup.continued_value(target, name="repo-b/claude-x", work_dir="/w", at="t")
    info = dup.continued(value)
    assert info["session_id"] == SID and TITLE not in value
    assert dup.is_continued(target, info)
    assert not dup.is_continued(target, None)
    message = dup.targets([bus_match()], liveness=None, exclude=frozenset())[0]
    assert dup.is_continued(message, {"name": "repo-b/claude-1"})
    assert not dup.is_continued(message, {"name": "other"})
    assert dup.continued(None) is None and dup.continued("[1]") is None and dup.continued("x") is None


def test_is_session_id():
    assert dup.is_session_id(SID)
    for bad in ("../x", "", "with space", "-rf", None, SID + "x"):
        assert not dup.is_session_id(bad)


def test_search_key():
    task = SimpleNamespace(source="asana", task_id=GID)
    assert dup.search_key(task, cfg()) == GID
    assert dup.search_key(task, cfg(enabled=False)) is None
    assert dup.search_key(task, cfg(sources=["github"])) is None
    assert dup.search_key(SimpleNamespace(source="asana", task_id=""), cfg()) is None


def test_no_error_string_carries_a_path_title_or_gid(tmp_path):
    (tmp_path / "d" / f"{GID}.jsonl").mkdir(parents=True)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "channels").write_text("x")
    errors = scan_titles(tmp_path)[1] + dup._scan_handoffs(cfg(handoff_dir=str(tmp_path)), now=NOW, env={})[1]
    assert errors
    for text in errors:
        assert GID not in text and str(tmp_path) not in text

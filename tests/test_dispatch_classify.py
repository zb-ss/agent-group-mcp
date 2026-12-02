from __future__ import annotations

import pytest

from agent_bus import config, identity
from agent_bus.dispatch.classify import (
    build_label,
    build_title,
    classify,
    has_new_comment,
    slug,
)
from agent_bus.dispatch.model import Membership, Task
from agent_bus.dispatch.store import TaskRecord

DISPATCH = config.defaults()["dispatch"]
RULES = DISPATCH["rules"]
LABEL = DISPATCH["label"]
GID = "1000000012345678"
T1 = "2026-01-01T10:00:00Z"
T2 = "2026-01-01T11:00:00Z"


def make_task(section="Refinement", comment=None, title="Fix login page!!",
              project="p1", memberships=None):
    if memberships is None:
        memberships = (Membership(project, "Proj", section),)
    return Task("asana", GID, title, "https://example.test/t", None, None,
                comment, tuple(memberships))


def make_record(types=("refinement",), handled_at=T1, last_comment=None):
    return TaskRecord("asana", GID, "t", "u", T1, tuple(types),
                      handled_at=handled_at,
                      last_comment_handled_at=last_comment)


def run(task, record=None, rules=RULES):
    return classify(task, record, rules=rules)


def test_fresh_refinement():
    assert run(make_task()) == "refinement"


def test_handled_refinement_without_comment_ignored():
    assert run(make_task(), make_record()) == "ignore"


def test_newer_comment_is_follow_up():
    assert run(make_task(comment=T2), make_record(last_comment=T1)) == "follow-up"


def test_follow_up_repeats():
    rec = make_record(types=("refinement", "follow-up"), last_comment=T1)
    assert run(make_task(comment=T2), rec) == "follow-up"


def test_comment_not_newer():
    task = make_task(comment=T1)
    assert not has_new_comment(task, make_record(last_comment=T1))
    assert run(task, make_record(last_comment=T1)) == "ignore"


def test_handled_without_comment_marker_and_comment_present():
    assert run(make_task(comment=T1), make_record(last_comment=None)) == "follow-up"


def test_unhandled_record_not_follow_up():
    rec = make_record(types=(), handled_at=None)
    assert not has_new_comment(make_task(comment=T2), rec)
    assert run(make_task(section="Backlog", comment=T2), rec) == "ignore"


def test_implementation_once():
    assert run(make_task(section="To do")) == "implementation"
    rec = make_record(types=("implementation",))
    assert run(make_task(section="To do"), rec) == "ignore"


def test_no_matching_section():
    assert run(make_task(section="Backlog")) == "ignore"
    assert run(make_task(section=None)) == "ignore"


def test_first_match_wins():
    rules = [{"type": "a", "section": ["^X$"]}, {"type": "b", "section": ["X"]}]
    assert run(make_task(section="X"), rules=rules) == "a"


def test_title_condition():
    rules = [{"type": "bug", "title": ["(?i)^fix"]}]
    assert run(make_task(), rules=rules) == "bug"
    assert run(make_task(title="Add thing"), rules=rules) == "ignore"


PROJECT_RULE = [{"type": "timebox", "project": ["P1"],
                 "section": ["^Ready for estimate$"]}]


def test_project_scoped_rule_matches():
    task = make_task(memberships=(
        Membership("P1", "One", "Ready for estimate"),
        Membership("P2", "Two", "Customer Feedback"),
    ))
    assert run(task, rules=PROJECT_RULE) == "timebox"


def test_project_scoped_rule_ignores_other_project_section():
    task = make_task(memberships=(
        Membership("P1", "One", "Customer Feedback"),
        Membership("P2", "Two", "Ready for estimate"),
    ))
    assert run(task, rules=PROJECT_RULE) == "ignore"


def test_project_rule_without_membership():
    assert run(make_task(project="P3"), rules=PROJECT_RULE) == "ignore"


def test_rule_without_project_uses_any_membership():
    task = make_task(memberships=(
        Membership("P1", "One", "Backlog"),
        Membership("P2", "Two", "Refinement"),
    ))
    assert run(task) == "refinement"


def test_slug():
    assert slug("  Hello, World! ") == "hello-world"


def test_label_basic():
    assert build_label(make_task(), "refinement", LABEL) == "t12345678-fix-login-page"


def test_label_long_title():
    label = build_label(make_task(title="word " * 40), "refinement", LABEL)
    assert len(label) <= 24 and not label.endswith("-")
    assert "12345678" in label


@pytest.mark.parametrize("title", ["", "日本語のタイトル"])
def test_label_empty_or_non_latin(title):
    assert build_label(make_task(title=title), "x", LABEL) == "t12345678"


def test_label_shell_metacharacters():
    label = build_label(make_task(title="$(echo hi); `id` | a&b > c"), "x", LABEL)
    assert set(label) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")


def test_label_must_start_with_letter():
    with pytest.raises(identity.InvalidNameError):
        build_label(make_task(), "x", {"template": "{gid_suffix}", "gid_suffix_length": 8})


# ------------------------------ source type hint -----------------------------


def make_hinted(hint="refinement", section=None, comment=None):
    memberships = (Membership("example-owner/example-project", "x", section),)
    return Task("github", "12", "A title", "https://example.test/12", None, None,
                comment, memberships, type_hint=hint)


def test_hint_is_returned_when_no_rule_matches():
    assert run(make_hinted("notice")) == "notice"
    assert run(make_hinted("notice"), make_record(types=("refinement",))) == "notice"


def test_hint_is_ignored_once_handled():
    assert run(make_hinted("notice"), make_record(types=("notice",))) == "ignore"


def test_follow_up_rule_wins_for_a_handled_hinted_task_with_a_new_comment():
    record = make_record(types=("refinement",), last_comment=T1)
    assert run(make_hinted("refinement", comment=T2), record) == "follow-up"


def test_hinted_task_without_a_section_is_not_matched_by_a_section_rule():
    rules = [{"type": "implementation", "section": ["(?i).*"]}]
    assert run(make_hinted("notice", section=None), rules=rules) == "notice"


def test_task_without_a_hint_is_unchanged():
    task = Task("asana", GID, "t", "u", None, None, None, ())
    assert run(task) == "ignore"
    assert run(task, make_record()) == "ignore"


TITLE = DISPATCH["session_title"]


def _title(task=None, **cfg):
    return build_title(task or make_task(), "refinement", "t12345678-fix-login-p",
                       {**TITLE, **cfg}, LABEL)


def test_title_uses_the_full_task_title():
    task = make_task(title="Report export for the finance team")
    assert _title(task) == "asana-1000000012345678-report-export-for-the-finance-team"


def test_title_is_cut_at_a_dash_boundary():
    title = _title(make_task(title="word " * 40), max_chars=40)
    assert len(title) <= 40 and not title.endswith("-")
    assert title.startswith("asana-1000000012345678-word")
    assert title.endswith("-word") and "wor-" not in title


def test_title_cut_without_a_dash_is_a_plain_cut():
    title = _title(make_task(title="x" * 300), max_chars=30, template="{slug}")
    assert len(title) == 30


def test_title_odd_characters_are_normalised():
    title = _title(make_task(title="$(echo hi); `id` | A&b > c"))
    assert set(title) <= set("abcdefghijklmnopqrstuvwxyz0123456789-")
    assert "--" not in title and not title.startswith("-")


@pytest.mark.parametrize("text", ["", "   ", "日本語のタイトル"])
def test_title_without_usable_text_falls_back_to_the_label(text):
    assert _title(make_task(title=text)) == "t12345678-fix-login-p"


def test_title_template_placeholders():
    cfg = {"template": "{type}-{gid_suffix}-{label}-{slug}", "max_chars": 200}
    title = build_title(make_task(title="Hi"), "refinement", "lbl", cfg, LABEL)
    assert title == "refinement-12345678-lbl-hi"

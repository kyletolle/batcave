"""Tests for `todoist update --description` / `--append-description`.

Replacing a description is lossy: search output and the audit log both
truncate descriptions, so a replace built from what search showed can wipe
text nobody saw. `--append-description` adds to the end instead, and a
replace prints the full old text before writing.
"""

from types import SimpleNamespace

import pytest

import todoist


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(todoist, "AUDIT_LOG", tmp_path / "audit.jsonl")
    state = {"task": {"id": "t1", "content": "Task", "project_id": "p1",
                      "section_id": None, "parent_id": None, "due": None,
                      "deadline": None, "priority": 1, "labels": [],
                      "description": "Line one\nLine two"}}
    posted = []

    def fake_get(endpoint, params=None):
        return [state["task"]]

    def fake_post(endpoint, payload):
        posted.append(payload)
        return {**state["task"], **payload}

    monkeypatch.setattr(todoist, "api_get", fake_get)
    monkeypatch.setattr(todoist, "api_post", fake_post)
    monkeypatch.setattr(todoist, "project_map", lambda: {"p1": "Batcave"})
    return SimpleNamespace(state=state, posted=posted)


def args(**kw):
    base = dict(task_id="t1", due=None, content=None, priority=None,
                description=None, append_description=None, labels=None,
                deadline=None, no_deadline=False, force=False)
    base.update(kw)
    return SimpleNamespace(**base)


def test_append_keeps_existing_text(api):
    todoist.cmd_update(args(append_description="Added note"))
    assert api.posted[-1]["description"] == "Line one\nLine two\n\nAdded note"


def test_append_to_empty_description(api):
    api.state["task"]["description"] = ""
    todoist.cmd_update(args(append_description="First note"))
    assert api.posted[-1]["description"] == "First note"


def test_replace_prints_old_text(api, capsys):
    todoist.cmd_update(args(description="New text"))
    out = capsys.readouterr().out
    assert "Previous text:" in out
    assert "  | Line one" in out and "  | Line two" in out
    assert api.posted[-1]["description"] == "New text"


def test_replace_of_empty_description_prints_nothing_extra(api, capsys):
    api.state["task"]["description"] = ""
    todoist.cmd_update(args(description="New text"))
    assert "Previous text:" not in capsys.readouterr().out


def test_flags_are_mutually_exclusive(monkeypatch):
    monkeypatch.setattr("sys.argv", ["todoist", "update", "t1",
                                     "--description", "a", "--append-description", "b"])
    with pytest.raises(SystemExit) as exc:
        todoist.main()
    assert exc.value.code == 2

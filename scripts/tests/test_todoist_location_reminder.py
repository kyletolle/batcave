"""Tests for `todoist add-location-reminder`.

Location reminders live under their own API resource (/location_reminders),
not /reminders, so these pin the endpoint, the payload, coordinate
validation, and the audit entry.
"""

import json
from types import SimpleNamespace

import pytest

import todoist


@pytest.fixture
def audit_log(tmp_path, monkeypatch):
    log_path = tmp_path / "audit.jsonl"
    monkeypatch.setattr(todoist, "AUDIT_LOG", log_path)
    return log_path


@pytest.fixture
def fake_api(monkeypatch):
    calls = []

    def api_get(endpoint, params=None):
        if endpoint == "tasks":
            return [{"id": "t1", "content": "Pick up car", "project_id": "p1"}]
        return []

    def api_post(endpoint, payload=None):
        calls.append((endpoint, payload))
        return dict(payload, id="r1", radius=payload.get("radius", 100))

    monkeypatch.setattr(todoist, "api_get", api_get)
    monkeypatch.setattr(todoist, "api_post", api_post)
    monkeypatch.setattr(todoist, "project_map", lambda: {"p1": "Batcave"})
    return calls


def args(**kw):
    base = dict(task_id="t1", name="Garage", lat="51.5", lon="-0.12",
                trigger="on_enter", radius=None)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("value,limit,expected", [
    ("51.5", 90, "51.5"),
    ("-0.12", 180, "-0.12"),
    ("91", 90, None),
    ("-181", 180, None),
    ("north", 90, None),
])
def test_parse_coordinate(value, limit, expected):
    assert todoist.parse_coordinate(value, limit) == expected


def test_posts_to_location_endpoint_and_logs(fake_api, audit_log):
    todoist.cmd_add_location_reminder(args(radius=150))
    endpoint, payload = fake_api[0]
    assert endpoint == "location_reminders"
    assert payload == {"task_id": "t1", "name": "Garage", "loc_lat": "51.5",
                       "loc_long": "-0.12", "loc_trigger": "on_enter", "radius": 150}
    entry = json.loads(audit_log.read_text().splitlines()[-1])
    assert entry["action"] == "add-location-reminder"
    assert entry["extra"]["reminder_id"] == "r1"


def test_radius_omitted_uses_server_default(fake_api, audit_log):
    todoist.cmd_add_location_reminder(args())
    assert "radius" not in fake_api[0][1]


def test_bad_coordinates_exit_before_any_write(fake_api, audit_log):
    with pytest.raises(SystemExit):
        todoist.cmd_add_location_reminder(args(lat="99"))
    assert fake_api == []
    assert not audit_log.exists()

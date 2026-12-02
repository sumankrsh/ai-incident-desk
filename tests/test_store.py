import json

import pytest

from incident_desk.store import DeskError
from incident_desk.timeutil import parse_time

from .conftest import base_fields


def test_log_and_replay(desk):
    incident = desk.open_incident(base_fields(), "Alex Doe")
    assert incident.id == "INC-0001"
    assert desk.open_incident(base_fields(title="Second"), "Alex Doe").id == "INC-0002"
    again = desk.get("inc-0001")
    assert again.title == "Test incident" and again.timeline[0].text == "Logged: Test incident"


def test_required_fields_and_validation(desk):
    with pytest.raises(DeskError, match="aware_at is required"):
        desk.open_incident(base_fields(aware_at=""), "Alex")
    with pytest.raises(DeskError, match="unknown harm"):
        desk.open_incident(base_fields(harms=["embarrassment"]), "Alex")
    with pytest.raises(DeskError, match="unknown category"):
        desk.open_incident(base_fields(category="weird"), "Alex")
    with pytest.raises(DeskError, match="not an ISO 8601"):
        desk.open_incident(base_fields(aware_at="last tuesday"), "Alex")
    assert desk.events() == []


def test_update_is_logged_and_retriaged(desk):
    desk.open_incident(base_fields(harms=[], category="outage"), "Alex")
    changes = desk.update("INC-0001", {"harms": ["death"], "owner": "Sam Roe"}, "Sam Roe")
    assert "harms +death" in changes and "severity S3 -> S1" in changes
    timeline = desk.get("INC-0001").timeline
    assert timeline[-1].text.startswith("Updated: harms +death")
    with pytest.raises(DeskError, match="nothing changed"):
        desk.update("INC-0001", {"owner": "Sam Roe"}, "Sam Roe")


def test_report_cannot_predate_awareness(desk):
    desk.open_incident(base_fields(), "Alex")
    with pytest.raises(DeskError, match="before the incident was known"):
        desk.report("INC-0001", "authority", "initial", "Alex", parse_time("2026-11-01T00:00Z"))
    with pytest.raises(DeskError, match="--to must be"):
        desk.report("INC-0001", "newspaper", "initial", "Alex")


def test_close_is_refused_until_everything_is_done(desk):
    desk.open_incident(base_fields(), "Alex")
    with pytest.raises(DeskError) as refused:
        desk.close("INC-0001", "Alex")
    message = str(refused.value)
    assert "no root cause" in message and "corrective action" in message and "art73-15d" in message

    desk.report("INC-0001", "authority", "initial", "Alex", parse_time("2026-11-12T10:00Z"))
    desk.set_root_cause("INC-0001", "Bad feature mapping", "Alex")
    action_id = desk.add_action("INC-0001", "Fix the mapping", "Kim", "Alex", due="2026-11-30")
    with pytest.raises(DeskError, match="complete report"):
        desk.close("INC-0001", "Alex")
    desk.report("INC-0001", "authority", "complete", "Alex", parse_time("2026-11-19T10:00Z"))
    with pytest.raises(DeskError, match="A1 is not done"):
        desk.close("INC-0001", "Alex")
    with pytest.raises(DeskError, match="--effective"):
        desk.complete_action("INC-0001", action_id, "Kim", " ")
    desk.complete_action("INC-0001", action_id, "Kim", "Regression test passes")
    desk.close("INC-0001", "Alex")
    assert desk.get("INC-0001").status == "closed"

    with pytest.raises(DeskError, match="is closed"):
        desk.note("INC-0001", "late thought", "Alex")
    desk.reopen("INC-0001", "Regulator asked for more detail", "Alex")
    assert desk.get("INC-0001").is_open


def test_minor_incident_closes_without_actions(desk):
    desk.open_incident(base_fields(harms=[], category="outage", high_risk=False), "Alex")
    desk.set_root_cause("INC-0001", "Expired certificate", "Alex")
    desk.close("INC-0001", "Alex")
    assert not desk.get("INC-0001").is_open


def test_verify_detects_edits_and_deletions(desk):
    desk.open_incident(base_fields(), "Alex")
    desk.note("INC-0001", "first note", "Alex")
    desk.note("INC-0001", "second note", "Alex")
    result = desk.verify()
    assert result.ok and result.events == 3 and result.incidents == 1

    lines = desk.log_path.read_text().splitlines()
    event = json.loads(lines[1])
    event["data"]["text"] = "nothing to see"
    desk.log_path.write_text("\n".join([lines[0], json.dumps(event), lines[2]]) + "\n")
    problems = desk.verify().problems
    assert any("event 2 (INC-0001, note): content was changed" in p for p in problems)

    desk.log_path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    problems = desk.verify().problems
    assert any("sequence number is 3, expected 2" in p for p in problems)
    assert any("does not link" in p for p in problems)


def test_events_record_rules_version_and_chain(desk):
    desk.open_incident(base_fields(), "Alex")
    desk.note("INC-0001", "n", "Alex")
    first, second = desk.events()
    assert first["prev"] == "0" * 64 and second["prev"] == first["hash"]
    assert first["rules_version"] == "2026.12" and first["logged_at"] == "2026-11-20T09:00:00Z"

from datetime import timedelta

import pytest

from incident_desk.models import Incident, Report
from incident_desk.rules import (
    DUE_SOON,
    LATE,
    MET,
    NO_START,
    OVERDUE,
    RUNNING,
    SUPERSEDED,
    RulesError,
    parse_rules,
    triage,
)
from incident_desk.timeutil import parse_time

from .conftest import AS_OF


def make(**kw) -> Incident:
    base = dict(
        id="INC-1",
        title="t",
        system="s",
        high_risk=True,
        role="provider",
        aware_at=parse_time("2026-11-10T12:00Z"),
        harms=["fundamental_rights"],
    )
    base.update(kw)
    return Incident(**base)


def clock(result, clock_id):
    return next(c for c in result.clocks if c.rule.id == clock_id)


def test_default_rules_load(rules):
    assert {c.id for c in rules.clocks} == {
        "art73-15d",
        "art73-10d-death",
        "art73-2d",
        "deployer-inform-provider",
        "gdpr-33-72h",
    }
    assert rules.sha256 and rules.version == "2026.12"


def test_serious_high_risk_starts_15_day_clock(rules):
    result = triage(make(), rules, AS_OF)
    assert result.level == "S1" and result.serious
    c = clock(result, "art73-15d")
    assert c.deadline == parse_time("2026-11-25T12:00Z")
    assert c.state == RUNNING and c.left == timedelta(days=5, hours=3)
    assert [x.rule.id for x in result.clocks] == ["art73-15d"]


def test_death_clock_runs_from_causal_link_and_supersedes_15_days(rules):
    incident = make(harms=["death"], causal_link="suspected", causal_link_at=parse_time("2026-11-12T08:00Z"))
    result = triage(incident, rules, AS_OF)
    assert clock(result, "art73-10d-death").deadline == parse_time("2026-11-22T08:00Z")
    assert clock(result, "art73-15d").state == SUPERSEDED
    assert result.next_deadline().rule.id == "art73-10d-death"


def test_widespread_infringement_gives_two_day_clock(rules):
    incident = make(flags=["widespread_infringement"], aware_at=parse_time("2026-11-19T10:00Z"))
    result = triage(incident, rules, AS_OF)
    two_day = clock(result, "art73-2d")
    assert two_day.state == DUE_SOON and two_day.deadline == parse_time("2026-11-21T10:00Z")
    assert clock(result, "art73-15d").state == SUPERSEDED


def test_critical_infrastructure_without_report_goes_overdue(rules):
    incident = make(harms=["critical_infrastructure"], aware_at=parse_time("2026-11-17T09:00Z"))
    result = triage(incident, rules, AS_OF)
    c = clock(result, "art73-2d")
    assert c.state == OVERDUE and c.describe() == "overdue by 1d 0h"


def test_serious_but_not_high_risk_starts_no_article_73_clock(rules):
    result = triage(make(high_risk=False, harms=["serious_health_harm"]), rules, AS_OF)
    assert result.level == "S1" and result.clocks == []
    assert any("not marked high-risk" in n for n in result.notes)


def test_ruled_out_causal_link_stops_clocks(rules):
    result = triage(make(causal_link="ruled-out"), rules, AS_OF)
    assert result.clocks == []
    assert any("ruled out" in n for n in result.notes)


def test_deployer_must_inform_provider(rules):
    provider = triage(make(role="provider"), rules, AS_OF)
    deployer = triage(make(role="deployer"), rules, AS_OF)
    assert "deployer-inform-provider" not in [c.rule.id for c in provider.clocks]
    assert clock(deployer, "deployer-inform-provider").state == OVERDUE


def test_personal_data_breach_starts_gdpr_clock(rules):
    incident = make(high_risk=False, harms=[], category="data-leak", flags=["personal_data_breach"])
    result = triage(incident, rules, AS_OF)
    assert result.level == "S2" and not result.serious
    assert [c.rule.id for c in result.clocks] == ["gdpr-33-72h"]


def test_reports_meet_or_miss_the_deadline(rules):
    on_time = make(reports=[Report("authority", "initial", parse_time("2026-11-20T08:00Z"), "A")])
    late = make(
        aware_at=parse_time("2026-11-01T00:00Z"),
        reports=[Report("authority", "complete", parse_time("2026-11-17T00:00Z"), "A")],
    )
    met = clock(triage(on_time, rules, AS_OF), "art73-15d")
    missed = clock(triage(late, rules, AS_OF), "art73-15d")
    assert met.state == MET and "before the deadline" in met.describe()
    assert missed.state == LATE and missed.describe() == "filed 1d 0h late"
    assert any("complete report is still outstanding" in n for n in triage(on_time, rules, AS_OF).notes)


def test_report_after_as_of_is_not_counted(rules):
    incident = make(reports=[Report("authority", "initial", parse_time("2026-11-21T08:00Z"), "A")])
    assert clock(triage(incident, rules, AS_OF), "art73-15d").state == RUNNING


def test_severity_levels(rules):
    assert triage(make(harms=[], people_affected=150), rules, AS_OF).level == "S2"
    assert triage(make(harms=[], category="outage"), rules, AS_OF).level == "S3"
    assert triage(make(harms=[], category="security"), rules, AS_OF).level == "S2"


def test_missing_awareness_time(rules):
    result = triage(make(aware_at=None), rules, AS_OF)
    assert clock(result, "art73-15d").state == NO_START


@pytest.mark.parametrize(
    "bad, message",
    [
        ({"severity": [{"level": "S1", "when": {"severity_is": 1}}]}, "unknown condition key"),
        ({"severity": []}, "at least one severity level"),
        (
            {"severity": [{"level": "S1"}], "clocks": [{"id": "x", "label": "x", "hours": 1, "satisfied_by": "press"}]},
            "satisfied_by",
        ),
        (
            {"severity": [{"level": "S1"}], "clocks": [{"id": "x", "label": "x", "hours": 0, "satisfied_by": "dpa"}]},
            "hours must be positive",
        ),
    ],
)
def test_invalid_rules_are_rejected(bad, message):
    with pytest.raises(RulesError, match=message):
        parse_rules(bad)


def test_custom_rules_change_the_clock():
    rules = parse_rules(
        {
            "serious_harms": {"death": "Death"},
            "severity": [{"level": "S1", "when": {"serious": True}}, {"level": "S3"}],
            "clocks": [{"id": "uk-48h", "label": "Tell the regulator", "hours": 48, "satisfied_by": "authority"}],
        }
    )
    result = triage(make(harms=["death"]), rules, AS_OF)
    assert result.level == "S1" and clock(result, "uk-48h").state == OVERDUE

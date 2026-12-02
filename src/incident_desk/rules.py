"""Rules: severity levels and reporting clocks, read from YAML.

Conditions are small mappings whose keys are ANDed:

    serious: true                      any Article 3(49) harm is flagged
    high_risk: true                    the AI system is marked high-risk
    role: deployer                     the organisation's role for this system
    harms_any: [death]                 at least one of these harms is flagged
    flags_any: [personal_data_breach]  at least one of these flags is set
    category_in: [data-leak]
    people_affected_at_least: 100
    causal_link_not_in: [ruled-out]
    any_of: [{...}, {...}]             at least one sub-condition matches
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .models import REPORT_TARGETS, Incident
from .timeutil import fmt_span

CONDITION_KEYS = {
    "serious",
    "high_risk",
    "role",
    "harms_any",
    "flags_any",
    "category_in",
    "people_affected_at_least",
    "causal_link_not_in",
    "any_of",
}
STARTS = ("aware_at", "causal_link_at_or_aware_at", "occurred_at")

# Clock states
MET, LATE, OVERDUE, DUE_SOON, RUNNING, SUPERSEDED, NO_START = (
    "met",
    "late",
    "overdue",
    "due-soon",
    "running",
    "superseded",
    "no-start-time",
)


class RulesError(ValueError):
    """The rules file is invalid."""


@dataclass
class ClockRule:
    id: str
    group: str
    label: str
    basis: str
    hours: int
    start: str
    satisfied_by: str
    when: dict[str, Any]


@dataclass
class SeverityLevel:
    level: str
    label: str
    when: dict[str, Any]


@dataclass
class Rules:
    name: str
    version: str
    serious_harms: dict[str, str]
    flags: dict[str, str]
    categories: list[str]
    severity: list[SeverityLevel]
    clocks: list[ClockRule]
    due_soon_hours: int = 48
    source: str = "built-in"
    sha256: str = ""

    def harm_label(self, key: str) -> str:
        return self.serious_harms.get(key) or self.flags.get(key) or key


@dataclass
class Clock:
    rule: ClockRule
    start: datetime | None
    deadline: datetime | None
    state: str
    satisfied_at: datetime | None = None
    left: timedelta | None = None

    @property
    def binding(self) -> bool:
        return self.state != SUPERSEDED

    @property
    def is_open(self) -> bool:
        return self.state in (OVERDUE, DUE_SOON, RUNNING, NO_START)

    def detail(self) -> str:
        """The description without the state word, for places that show the state as a tag."""
        if self.state == OVERDUE:
            return f"by {fmt_span(self.left)}"
        if self.state == SUPERSEDED:
            return "a shorter clock applies"
        return self.describe()

    def describe(self) -> str:
        if self.state == NO_START:
            return "no awareness time recorded"
        if self.state == MET:
            return f"met, filed {fmt_span(self.deadline - self.satisfied_at)} before the deadline"
        if self.state == LATE:
            return f"filed {fmt_span(self.satisfied_at - self.deadline)} late"
        if self.state == OVERDUE:
            return f"overdue by {fmt_span(self.left)}"
        if self.state == SUPERSEDED:
            return "superseded by a shorter clock"
        return f"{fmt_span(self.left)} left"


@dataclass
class Triage:
    level: str
    label: str
    serious: bool
    reasons: list[str] = field(default_factory=list)
    clocks: list[Clock] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def open_clocks(self) -> list[Clock]:
        return [c for c in self.clocks if c.binding and c.is_open]

    def next_deadline(self) -> Clock | None:
        pending = [c for c in self.open_clocks if c.deadline]
        return min(pending, key=lambda c: c.deadline) if pending else None


# --- loading -------------------------------------------------------------


def _check_condition(cond: Any, where: str) -> dict[str, Any]:
    if cond is None:
        return {}
    if not isinstance(cond, dict):
        raise RulesError(f"{where}: a condition must be a mapping")
    unknown = set(cond) - CONDITION_KEYS
    if unknown:
        raise RulesError(f"{where}: unknown condition key(s) {', '.join(sorted(unknown))}")
    for sub in cond.get("any_of", []) or []:
        _check_condition(sub, where)
    return cond


def parse_rules(data: Any, source: str = "built-in", raw: bytes = b"") -> Rules:
    if not isinstance(data, dict):
        raise RulesError(f"{source}: the rules file must be a mapping")
    try:
        severity = [
            SeverityLevel(str(s["level"]), str(s.get("label", s["level"])), _check_condition(s.get("when"), "severity"))
            for s in data.get("severity", [])
        ]
        clocks = []
        for c in data.get("clocks", []):
            rule = ClockRule(
                id=str(c["id"]),
                group=str(c.get("group", c["id"])),
                label=str(c["label"]),
                basis=str(c.get("basis", "")),
                hours=int(c["hours"]),
                start=str(c.get("start", "aware_at")),
                satisfied_by=str(c["satisfied_by"]),
                when=_check_condition(c.get("when"), f"clock {c['id']}"),
            )
            if rule.start not in STARTS:
                raise RulesError(f"clock {rule.id}: start must be one of {', '.join(STARTS)}")
            if rule.satisfied_by not in REPORT_TARGETS:
                raise RulesError(f"clock {rule.id}: satisfied_by must be one of {', '.join(REPORT_TARGETS)}")
            if rule.hours <= 0:
                raise RulesError(f"clock {rule.id}: hours must be positive")
            clocks.append(rule)
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, RulesError):
            raise
        raise RulesError(f"{source}: invalid rules ({exc})") from exc
    if not severity:
        raise RulesError(f"{source}: at least one severity level is needed")
    ids = [c.id for c in clocks]
    if len(ids) != len(set(ids)):
        raise RulesError(f"{source}: clock ids must be unique")
    return Rules(
        name=str(data.get("name", "rules")),
        version=str(data.get("version", "")),
        serious_harms={str(k): str(v) for k, v in (data.get("serious_harms") or {}).items()},
        flags={str(k): str(v) for k, v in (data.get("flags") or {}).items()},
        categories=[str(c) for c in data.get("categories") or []],
        severity=severity,
        clocks=clocks,
        due_soon_hours=int(data.get("due_soon_hours", 48)),
        source=source,
        sha256=hashlib.sha256(raw).hexdigest() if raw else "",
    )


def default_rules_text() -> str:
    return resources.files("incident_desk").joinpath("default_rules.yaml").read_text(encoding="utf-8")


def load_rules(path: Path | None = None) -> Rules:
    if path is None:
        raw = default_rules_text().encode()
        source = "built-in"
    else:
        try:
            raw = Path(path).read_bytes()
        except OSError as exc:
            raise RulesError(f"cannot read rules file {path}: {exc}") from exc
        source = str(path)
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise RulesError(f"{source}: not valid YAML ({exc})") from exc
    return parse_rules(data, source, raw)


# --- evaluation ----------------------------------------------------------


def is_serious(incident: Incident, rules: Rules) -> bool:
    return any(h in rules.serious_harms for h in incident.harms)


def matches(cond: dict[str, Any], incident: Incident, rules: Rules) -> bool:
    for key, want in cond.items():
        if key == "serious" and is_serious(incident, rules) != bool(want):
            return False
        if key == "high_risk" and incident.high_risk != bool(want):
            return False
        if key == "role" and incident.role != want:
            return False
        if key == "harms_any" and not set(incident.harms) & set(want):
            return False
        if key == "flags_any" and not set(incident.flags) & set(want):
            return False
        if key == "category_in" and incident.category not in want:
            return False
        if key == "people_affected_at_least" and incident.people_affected < int(want):
            return False
        if key == "causal_link_not_in" and incident.causal_link in want:
            return False
        if key == "any_of" and not any(matches(sub, incident, rules) for sub in want):
            return False
    return True


def _start(rule: ClockRule, incident: Incident) -> datetime | None:
    if rule.start == "occurred_at":
        return incident.occurred_at
    if rule.start == "causal_link_at_or_aware_at" and incident.causal_link_at:
        return incident.causal_link_at
    return incident.aware_at


def compute_clock(rule: ClockRule, incident: Incident, rules: Rules, as_of: datetime) -> Clock:
    start = _start(rule, incident)
    if start is None:
        return Clock(rule, None, None, NO_START)
    deadline = start + timedelta(hours=rule.hours)
    filed = incident.reports_to(rule.satisfied_by)
    if filed and filed[0].at <= as_of:
        at = filed[0].at
        return Clock(rule, start, deadline, MET if at <= deadline else LATE, satisfied_at=at)
    if not incident.is_open:
        # Closed without the report: it stays visible as overdue.
        return Clock(rule, start, deadline, OVERDUE, left=as_of - deadline)
    left = deadline - as_of
    if left.total_seconds() < 0:
        return Clock(rule, start, deadline, OVERDUE, left=-left)
    if left <= timedelta(hours=rules.due_soon_hours):
        return Clock(rule, start, deadline, DUE_SOON, left=left)
    return Clock(rule, start, deadline, RUNNING, left=left)


def triage(incident: Incident, rules: Rules, as_of: datetime) -> Triage:
    serious = is_serious(incident, rules)
    level = next((s for s in rules.severity if matches(s.when, incident, rules)), rules.severity[-1])
    result = Triage(level.level, level.label, serious)

    for harm in incident.harms:
        result.reasons.append(rules.harm_label(harm))
    for flag in incident.flags:
        result.reasons.append(rules.harm_label(flag))
    if not serious:
        result.reasons.append("No Article 3(49) harm flagged: not a serious incident under the EU AI Act")
    if incident.people_affected:
        result.reasons.append(f"{incident.people_affected:,} people affected")

    clocks = [compute_clock(r, incident, rules, as_of) for r in rules.clocks if matches(r.when, incident, rules)]
    by_group: dict[str, list[Clock]] = {}
    for clock in clocks:
        by_group.setdefault(clock.rule.group, []).append(clock)
    for group in by_group.values():
        dated = [c for c in group if c.deadline]
        if len(dated) > 1:
            binding = min(dated, key=lambda c: c.deadline)
            for c in dated:
                if c is not binding:
                    c.state = SUPERSEDED
    result.clocks = clocks

    if serious and not incident.high_risk:
        result.notes.append(
            "Serious harm on a system not marked high-risk: the Article 73 clocks do not start. "
            "Confirm the classification and any other reporting duties."
        )
    if serious and incident.high_risk and incident.causal_link == "ruled-out":
        result.notes.append("Causal link recorded as ruled out: the Article 73 clocks are stopped.")
    authority = incident.reports_to("authority")
    if authority and not any(r.kind == "complete" for r in authority):
        result.notes.append("Initial report filed; the complete report is still outstanding (Art. 73(5)).")
    return result

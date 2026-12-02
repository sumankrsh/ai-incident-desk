"""The incident record, as rebuilt from the event log."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

ROLES = ("provider", "deployer")
CAUSAL_LINKS = ("unknown", "suspected", "established", "ruled-out")
REPORT_TARGETS = ("authority", "provider", "dpa")
REPORT_KINDS = ("initial", "complete")
OPEN, CLOSED = "open", "closed"

# Fields that `log`, `update` and imported YAML may set directly.
EDITABLE_FIELDS = (
    "title",
    "system",
    "category",
    "role",
    "high_risk",
    "description",
    "owner",
    "occurred_at",
    "aware_at",
    "member_states",
    "people_affected",
    "harms",
    "flags",
    "causal_link",
    "causal_link_at",
    "immediate_measures",
)


@dataclass
class Report:
    to: str
    kind: str
    at: datetime
    by: str
    recipient: str = ""
    reference: str = ""


@dataclass
class Action:
    id: str
    text: str
    owner: str
    due: datetime | None
    added_at: datetime
    done_at: datetime | None = None
    done_by: str = ""
    effectiveness: str = ""

    @property
    def done(self) -> bool:
        return self.done_at is not None

    def state(self, as_of: datetime) -> str:
        if self.done_at is not None:
            return "done"
        if self.due is not None and self.due < as_of:
            return "overdue"
        return "open"


@dataclass
class TimelineEntry:
    at: datetime
    seq: int
    kind: str
    by: str
    text: str


@dataclass
class Incident:
    id: str
    title: str = ""
    system: str = ""
    category: str = "other"
    role: str = "provider"
    high_risk: bool = False
    description: str = ""
    owner: str = ""
    occurred_at: datetime | None = None
    aware_at: datetime | None = None
    member_states: list[str] = field(default_factory=list)
    people_affected: int = 0
    harms: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    causal_link: str = "unknown"
    causal_link_at: datetime | None = None
    immediate_measures: str = ""
    root_cause: str = ""
    status: str = OPEN
    opened_at: datetime | None = None
    closed_at: datetime | None = None
    reports: list[Report] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    timeline: list[TimelineEntry] = field(default_factory=list)
    hashes: list[str] = field(default_factory=list)

    @property
    def is_open(self) -> bool:
        return self.status == OPEN

    def action(self, action_id: str) -> Action | None:
        for action in self.actions:
            if action.id.lower() == action_id.lower():
                return action
        return None

    def reports_to(self, target: str) -> list[Report]:
        return sorted((r for r in self.reports if r.to == target), key=lambda r: r.at)

    def to_dict(self) -> dict[str, Any]:
        from .timeutil import iso

        def t(value: datetime | None) -> str | None:
            return iso(value) if value else None

        return {
            "id": self.id,
            "title": self.title,
            "system": self.system,
            "category": self.category,
            "role": self.role,
            "high_risk": self.high_risk,
            "description": self.description,
            "owner": self.owner,
            "occurred_at": t(self.occurred_at),
            "aware_at": t(self.aware_at),
            "member_states": self.member_states,
            "people_affected": self.people_affected,
            "harms": self.harms,
            "flags": self.flags,
            "causal_link": self.causal_link,
            "causal_link_at": t(self.causal_link_at),
            "immediate_measures": self.immediate_measures,
            "root_cause": self.root_cause,
            "status": self.status,
            "closed_at": t(self.closed_at),
            "reports": [
                {
                    "to": r.to,
                    "kind": r.kind,
                    "at": t(r.at),
                    "by": r.by,
                    "recipient": r.recipient,
                    "reference": r.reference,
                }
                for r in self.reports
            ],
            "actions": [
                {
                    "id": a.id,
                    "text": a.text,
                    "owner": a.owner,
                    "due": t(a.due),
                    "done_at": t(a.done_at),
                    "done_by": a.done_by,
                    "effectiveness": a.effectiveness,
                }
                for a in self.actions
            ],
            "timeline": [{"at": t(e.at), "kind": e.kind, "by": e.by, "text": e.text} for e in self.timeline],
        }

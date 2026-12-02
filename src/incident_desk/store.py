"""The desk: one append-only, hash-chained event log. Every incident is rebuilt from it.

Nothing is ever edited in place. Logging, updating, reporting, adding actions and
closing all append an event, so the timeline of an incident is its log, and
`verify` can show whether any line was changed after it was written.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .models import (
    CAUSAL_LINKS,
    CLOSED,
    EDITABLE_FIELDS,
    OPEN,
    REPORT_KINDS,
    REPORT_TARGETS,
    ROLES,
    Action,
    Incident,
    Report,
    TimelineEntry,
)
from .rules import Rules, triage
from .timeutil import TimeError, fmt_time, iso, now, parse_time

GENESIS = "0" * 64
LOG_NAME = "log.jsonl"
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
TIME_FIELDS = ("occurred_at", "aware_at", "causal_link_at")


class DeskError(Exception):
    """A command was refused, or the log could not be read."""


def _canonical(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def event_hash(event: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical({k: v for k, v in event.items() if k != "hash"})).hexdigest()


@dataclass
class VerifyResult:
    events: int
    incidents: int
    problems: list[str] = field(default_factory=list)
    last_hash: str = GENESIS

    @property
    def ok(self) -> bool:
        return not self.problems


# --- field validation ----------------------------------------------------


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    return [str(v).strip() for v in value if str(v).strip()]


def clean_fields(raw: dict[str, Any], rules: Rules) -> dict[str, Any]:
    """Validate and normalise incident fields into their stored (JSON) form."""
    unknown = set(raw) - set(EDITABLE_FIELDS)
    if unknown:
        raise DeskError(f"unknown field(s): {', '.join(sorted(unknown))}")
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key in TIME_FIELDS:
            try:
                out[key] = iso(parse_time(value)) if value not in (None, "") else None
            except TimeError as exc:
                raise DeskError(f"{key}: {exc}") from exc
        elif key == "high_risk":
            if isinstance(value, str):
                value = value.strip().lower() in ("true", "yes", "1", "y")
            out[key] = bool(value)
        elif key == "people_affected":
            try:
                out[key] = int(value or 0)
            except (TypeError, ValueError) as exc:
                raise DeskError(f"people_affected must be a whole number, not {value!r}") from exc
            if out[key] < 0:
                raise DeskError("people_affected cannot be negative")
        elif key == "member_states":
            out[key] = [s.upper() for s in _as_list(value)]
        elif key == "harms":
            harms = _as_list(value)
            bad = [h for h in harms if h not in rules.serious_harms]
            if bad:
                raise DeskError(f"unknown harm(s) {', '.join(bad)}; known: {', '.join(rules.serious_harms)}")
            out[key] = sorted(set(harms))
        elif key == "flags":
            flags = _as_list(value)
            bad = [f for f in flags if f not in rules.flags]
            if bad:
                raise DeskError(f"unknown flag(s) {', '.join(bad)}; known: {', '.join(rules.flags)}")
            out[key] = sorted(set(flags))
        elif key == "category":
            value = str(value).strip()
            if rules.categories and value not in rules.categories:
                raise DeskError(f"unknown category {value!r}; known: {', '.join(rules.categories)}")
            out[key] = value
        elif key == "role":
            if value not in ROLES:
                raise DeskError(f"role must be one of {', '.join(ROLES)}")
            out[key] = value
        elif key == "causal_link":
            if value not in CAUSAL_LINKS:
                raise DeskError(f"causal_link must be one of {', '.join(CAUSAL_LINKS)}")
            out[key] = value
        else:
            out[key] = "" if value is None else str(value).strip()
    return out


def _apply_fields(incident: Incident, data: dict[str, Any]) -> None:
    for key, value in data.items():
        if key in TIME_FIELDS:
            value = parse_time(value) if value else None
        setattr(incident, key, value)


def _describe_change(key: str, old: Any, new: Any) -> str:
    if isinstance(new, list):
        added = [v for v in new if v not in (old or [])]
        removed = [v for v in (old or []) if v not in new]
        parts = [f"+{v}" for v in added] + [f"-{v}" for v in removed]
        return f"{key} {' '.join(parts) or 'unchanged'}"
    if isinstance(old, datetime):
        old = fmt_time(old)
    if isinstance(new, str) and key in TIME_FIELDS and new:
        new = fmt_time(parse_time(new))
    return f"{key}: {old if old not in (None, '') else '-'} -> {new if new not in (None, '') else '-'}"


# --- the desk ------------------------------------------------------------


class Desk:
    def __init__(self, root: Path, rules: Rules, clock: Callable[[], datetime] = now):
        self.root = Path(root)
        self.rules = rules
        self.clock = clock
        self.log_path = self.root / LOG_NAME

    # reading

    def events(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        events = []
        for n, line in enumerate(self.log_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DeskError(f"{self.log_path} line {n} is not valid JSON: {exc}") from exc
        return events

    def incidents(self) -> dict[str, Incident]:
        return replay(self.events())

    def get(self, incident_id: str) -> Incident:
        incidents = self.incidents()
        for key, incident in incidents.items():
            if key.lower() == incident_id.lower():
                return incident
        raise DeskError(f"no incident {incident_id!r} on this desk")

    def next_id(self) -> str:
        numbers = [int(m.group(1)) for i in self.incidents() if (m := re.fullmatch(r"INC-(\d+)", i))]
        return f"INC-{(max(numbers) + 1 if numbers else 1):04d}"

    # writing

    def _append(self, incident_id: str, kind: str, by: str, data: dict[str, Any], at: datetime | None = None) -> dict:
        events = self.events()
        prev = events[-1]["hash"] if events else GENESIS
        logged = self.clock()
        event = {
            "seq": len(events) + 1,
            "incident": incident_id,
            "type": kind,
            "at": iso(at or logged),
            "by": by,
            "data": data,
            "logged_at": iso(logged),
            "rules_version": self.rules.version,
            "tool_version": __version__,
            "prev": prev,
        }
        event["hash"] = event_hash(event)
        self.root.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
        return event

    def _require_open(self, incident_id: str) -> Incident:
        incident = self.get(incident_id)
        if not incident.is_open:
            raise DeskError(f"{incident.id} is closed; reopen it first")
        return incident

    def open_incident(
        self, fields: dict[str, Any], by: str, incident_id: str | None = None, at: datetime | None = None
    ) -> Incident:
        if not by.strip():
            raise DeskError("say who is logging the incident (--by)")
        incident_id = incident_id or self.next_id()
        if not ID_PATTERN.match(incident_id):
            raise DeskError(f"invalid incident id {incident_id!r}")
        if incident_id.lower() in (i.lower() for i in self.incidents()):
            raise DeskError(f"{incident_id} already exists")
        data = clean_fields(fields, self.rules)
        for required in ("title", "system", "aware_at"):
            if not data.get(required):
                raise DeskError(f"{required} is required to log an incident")
        self._append(incident_id, "opened", by, data, at)
        return self.get(incident_id)

    def update(self, incident_id: str, fields: dict[str, Any], by: str, at: datetime | None = None) -> list[str]:
        incident = self._require_open(incident_id)
        data = clean_fields(fields, self.rules)
        changes = {}
        for key, value in data.items():
            current = getattr(incident, key)
            current_cmp = iso(current) if isinstance(current, datetime) else current
            if current_cmp != value:
                changes[key] = value
        if not changes:
            raise DeskError("nothing changed")
        before = triage(incident, self.rules, self.clock())
        self._append(incident.id, "updated", by, changes, at)
        after = triage(self.get(incident.id), self.rules, self.clock())
        lines = [_describe_change(k, getattr(incident, k), v) for k, v in changes.items()]
        if before.level != after.level:
            lines.append(f"severity {before.level} -> {after.level}")
        return lines

    def note(self, incident_id: str, text: str, by: str, at: datetime | None = None) -> None:
        if not text.strip():
            raise DeskError("a note needs text")
        self._require_open(incident_id)
        self._append(self.get(incident_id).id, "note", by, {"text": text.strip()}, at)

    def report(
        self,
        incident_id: str,
        to: str,
        kind: str,
        by: str,
        at: datetime | None = None,
        recipient: str = "",
        reference: str = "",
    ) -> Incident:
        if to not in REPORT_TARGETS:
            raise DeskError(f"--to must be one of {', '.join(REPORT_TARGETS)}")
        if kind not in REPORT_KINDS:
            raise DeskError(f"--kind must be one of {', '.join(REPORT_KINDS)}")
        incident = self._require_open(incident_id)
        when = at or self.clock()
        if incident.aware_at and when < incident.aware_at:
            raise DeskError("a report cannot be filed before the incident was known")
        data = {"to": to, "kind": kind, "recipient": recipient, "reference": reference}
        self._append(incident.id, "report", by, data, when)
        return self.get(incident.id)

    def add_action(
        self, incident_id: str, text: str, owner: str, by: str, due: str | None = None, at: datetime | None = None
    ) -> str:
        incident = self._require_open(incident_id)
        if not text.strip() or not owner.strip():
            raise DeskError("a corrective action needs text and an owner")
        action_id = f"A{len(incident.actions) + 1}"
        try:
            due_iso = iso(parse_time(due)) if due else None
        except TimeError as exc:
            raise DeskError(f"--due: {exc}") from exc
        data = {"id": action_id, "text": text.strip(), "owner": owner.strip(), "due": due_iso}
        self._append(incident.id, "action_added", by, data, at)
        return action_id

    def complete_action(
        self, incident_id: str, action_id: str, by: str, effectiveness: str, at: datetime | None = None
    ) -> None:
        incident = self._require_open(incident_id)
        action = incident.action(action_id)
        if action is None:
            raise DeskError(f"{incident.id} has no action {action_id}")
        if action.done:
            raise DeskError(f"{action.id} is already done")
        if not effectiveness.strip():
            raise DeskError("record how you checked the action worked (--effective)")
        self._append(incident.id, "action_done", by, {"id": action.id, "effectiveness": effectiveness.strip()}, at)

    def set_root_cause(self, incident_id: str, text: str, by: str, at: datetime | None = None) -> None:
        if not text.strip():
            raise DeskError("a root cause needs text")
        incident = self._require_open(incident_id)
        self._append(incident.id, "root_cause", by, {"text": text.strip()}, at)

    def close_blockers(self, incident: Incident) -> list[str]:
        result = triage(incident, self.rules, self.clock())
        blockers = []
        if not incident.root_cause:
            blockers.append("no root cause recorded")
        if result.level != self.rules.severity[-1].level and not incident.actions:
            blockers.append(f"an {result.level} incident needs at least one corrective action")
        for action in incident.actions:
            if not action.done:
                blockers.append(f"corrective action {action.id} is not done")
        for clock in result.clocks:
            if clock.binding and clock.is_open:
                blockers.append(f"no report filed for: {clock.rule.label} ({clock.rule.id})")
        authority = incident.reports_to("authority")
        if authority and not any(r.kind == "complete" for r in authority):
            blockers.append("the complete report to the authority has not been filed (Art. 73(5))")
        return blockers

    def close(self, incident_id: str, by: str, at: datetime | None = None) -> None:
        incident = self._require_open(incident_id)
        blockers = self.close_blockers(incident)
        if blockers:
            raise DeskError(f"{incident.id} cannot be closed: " + "; ".join(blockers))
        self._append(incident.id, "closed", by, {}, at)

    def reopen(self, incident_id: str, reason: str, by: str, at: datetime | None = None) -> None:
        incident = self.get(incident_id)
        if incident.is_open:
            raise DeskError(f"{incident.id} is already open")
        if not reason.strip():
            raise DeskError("say why the incident is reopened (--reason)")
        self._append(incident.id, "reopened", by, {"reason": reason.strip()}, at)

    # checking

    def verify(self) -> VerifyResult:
        events = self.events()
        result = VerifyResult(len(events), 0)
        prev = GENESIS
        for n, event in enumerate(events, start=1):
            label = f"event {n}"
            if event.get("seq") != n:
                result.problems.append(f"{label}: sequence number is {event.get('seq')}, expected {n}")
            if event.get("prev") != prev:
                result.problems.append(f"{label}: does not link to the event before it")
            if event_hash(event) != event.get("hash"):
                result.problems.append(f"{label} ({event.get('incident')}, {event.get('type')}): content was changed")
            prev = event.get("hash", "")
        result.last_hash = prev
        try:
            result.incidents = len(replay(events))
        except DeskError as exc:
            result.problems.append(str(exc))
        return result


# --- replay --------------------------------------------------------------


def replay(events: list[dict[str, Any]]) -> dict[str, Incident]:
    incidents: dict[str, Incident] = {}
    for event in events:
        try:
            _apply(incidents, event)
        except (KeyError, TypeError, ValueError, TimeError) as exc:
            raise DeskError(f"event {event.get('seq')} cannot be read: {exc}") from exc
    return incidents


def _apply(incidents: dict[str, Incident], event: dict[str, Any]) -> None:
    iid, kind, data, by = event["incident"], event["type"], event.get("data") or {}, event.get("by", "")
    at = parse_time(event["at"])
    if kind == "opened":
        incident = Incident(id=iid, opened_at=at)
        _apply_fields(incident, data)
        incidents[iid] = incident
        text = f"Logged: {incident.title}"
    else:
        incident = incidents[iid]
        if kind == "updated":
            text = "Updated: " + "; ".join(_describe_change(k, getattr(incident, k), v) for k, v in data.items())
            _apply_fields(incident, data)
        elif kind == "note":
            text = data["text"]
        elif kind == "report":
            incident.reports.append(
                Report(data["to"], data["kind"], at, by, data.get("recipient", ""), data.get("reference", ""))
            )
            who = data.get("recipient") or data["to"]
            ref = f" (ref {data['reference']})" if data.get("reference") else ""
            text = f"{data['kind'].capitalize()} report filed to {who}{ref}"
        elif kind == "action_added":
            due = parse_time(data["due"]) if data.get("due") else None
            incident.actions.append(Action(data["id"], data["text"], data["owner"], due, at))
            text = f"Corrective action {data['id']} added: {data['text']} (owner {data['owner']})"
        elif kind == "action_done":
            action = incident.action(data["id"])
            if action is None:
                raise ValueError(f"unknown action {data['id']}")
            action.done_at, action.done_by, action.effectiveness = at, by, data["effectiveness"]
            text = f"Corrective action {action.id} done. Effectiveness: {data['effectiveness']}"
        elif kind == "root_cause":
            incident.root_cause = data["text"]
            text = f"Root cause: {data['text']}"
        elif kind == "closed":
            incident.status, incident.closed_at = CLOSED, at
            text = "Closed"
        elif kind == "reopened":
            incident.status, incident.closed_at = OPEN, None
            text = f"Reopened: {data['reason']}"
        else:
            raise ValueError(f"unknown event type {kind!r}")
    incident.timeline.append(TimelineEntry(at, int(event["seq"]), kind, by, text))
    incident.timeline.sort(key=lambda e: (e.at, e.seq))
    incident.hashes.append(event["hash"])

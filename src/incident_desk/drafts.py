"""Markdown drafts: a serious-incident report and an ISO/IEC 42001 nonconformity record.

Both are drafts for a person to complete and sign off. Anything the desk does not
know is written as [to complete], never guessed.
"""

from __future__ import annotations

from datetime import datetime

from .models import Incident
from .rules import Rules, Triage, triage
from .timeutil import fmt_time

TODO = "[to complete]"


def _t(value: datetime | None) -> str:
    return fmt_time(value) if value else TODO


def _v(value: str) -> str:
    return value.strip() if value and value.strip() else TODO


def _clock_lines(result: Triage) -> list[str]:
    if not result.clocks:
        return ["No reporting clock applies under the current rules."]
    lines = ["| Clock | Basis | Deadline | Status |", "|---|---|---|---|"]
    for c in result.clocks:
        lines.append(f"| {c.rule.label} | {c.rule.basis} | {_t(c.deadline)} | {c.describe()} |")
    return lines


def _actions(incident: Incident, as_of: datetime) -> list[str]:
    if not incident.actions:
        return [f"- {TODO}"]
    out = []
    for a in incident.actions:
        due = f", due {fmt_time(a.due)}" if a.due else ""
        state = (
            f"done {fmt_time(a.done_at)}, effectiveness: {a.effectiveness.rstrip('.')}" if a.done else a.state(as_of)
        )
        out.append(f"- **{a.id}** {a.text} (owner {a.owner}{due}). Status: {state}.")
    return out


def incident_report(incident: Incident, rules: Rules, as_of: datetime) -> str:
    result = triage(incident, rules, as_of)
    authority = incident.reports_to("authority")
    kind = "complete" if authority else "initial"
    harms = [rules.harm_label(h) for h in incident.harms] or ["None flagged"]
    flags = [rules.harm_label(f) for f in incident.flags]
    lines = [
        f"# Serious incident report ({kind}): {incident.id}",
        "",
        f"> Draft prepared {fmt_time(as_of)} from the incident desk. A person must check and complete every",
        "> section before it is sent. The structure follows the duties in EU AI Act Article 73; use the",
        "> template your market surveillance authority asks for if it differs.",
        "",
        "## 1. Reporting party",
        "",
        f"- Role for this AI system: {incident.role}",
        "- Organisation and contact: " + TODO,
        f"- Incident owner: {_v(incident.owner)}",
        "",
        "## 2. AI system",
        "",
        f"- System: {_v(incident.system)}",
        f"- Marked high-risk on the desk: {'yes' if incident.high_risk else 'no'}",
        "- Annex III area, version and identifier in the EU database: " + TODO,
        "",
        "## 3. Dates",
        "",
        f"- Occurred: {_t(incident.occurred_at)}",
        f"- Became aware: {_t(incident.aware_at)}",
        f"- Causal link: {incident.causal_link}"
        + (f" (from {_t(incident.causal_link_at)})" if incident.causal_link_at else ""),
        f"- Member States where it occurred: {', '.join(incident.member_states) or TODO}",
        "",
        "## 4. What happened",
        "",
        _v(incident.description),
        "",
        "## 5. Why it is a serious incident",
        "",
        f"Severity on the desk: {result.level} ({result.label}).",
        "",
        *[f"- {h}" for h in harms + flags],
        f"- People affected: {incident.people_affected:,}"
        if incident.people_affected
        else f"- People affected: {TODO}",
        "",
        "## 6. Reporting deadlines",
        "",
        *_clock_lines(result),
        "",
        "## 7. Immediate measures",
        "",
        _v(incident.immediate_measures),
        "",
        "## 8. Investigation and corrective action (Art. 73(6))",
        "",
        f"Root cause: {_v(incident.root_cause)}",
        "",
        *_actions(incident, as_of),
        "",
        "Until the authority has been informed, do not carry out any investigation that alters the AI system",
        "in a way that could affect a later evaluation of the causes of the incident (Art. 73(6)).",
        "",
        "## 9. Reports already made",
        "",
    ]
    if incident.reports:
        for r in sorted(incident.reports, key=lambda r: r.at):
            ref = f", reference {r.reference}" if r.reference else ""
            lines.append(f"- {fmt_time(r.at)}: {r.kind} report to {r.recipient or r.to} by {r.by}{ref}")
    else:
        lines.append("- None yet.")
    lines += ["", "## 10. Timeline", ""]
    lines += [f"- {fmt_time(e.at)} {e.text} ({e.by})" for e in incident.timeline]
    lines += ["", f"Log hash of the latest event: `{incident.hashes[-1]}`", ""]
    return "\n".join(lines)


def similar_incidents(incident: Incident, others: dict[str, Incident]) -> list[Incident]:
    return [
        o
        for o in others.values()
        if o.id != incident.id and (o.system == incident.system or o.category == incident.category)
    ]


def nonconformity_record(incident: Incident, rules: Rules, as_of: datetime, others: dict[str, Incident]) -> str:
    result = triage(incident, rules, as_of)
    similar = similar_incidents(incident, others)
    done = [a for a in incident.actions if a.done]
    lines = [
        f"# Nonconformity and corrective action record: {incident.id}",
        "",
        f"> Draft prepared {fmt_time(as_of)} for the AI management system, structured on ISO/IEC 42001:2023",
        "> clause 10.2. A person must review and approve it.",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Incident | {incident.id}: {incident.title} |",
        f"| AI system | {_v(incident.system)} |",
        f"| Severity | {result.level} ({result.label}) |",
        f"| Owner | {_v(incident.owner)} |",
        f"| Raised | {_t(incident.opened_at)} |",
        f"| Status | {incident.status}{' ' + fmt_time(incident.closed_at) if incident.closed_at else ''} |",
        "",
        "## a) Nonconformity",
        "",
        _v(incident.description),
        "",
        "## b) Reaction: control, correct and deal with the consequences",
        "",
        _v(incident.immediate_measures),
        "",
        "## c) Cause",
        "",
        _v(incident.root_cause),
        "",
        "## d) Similar nonconformities",
        "",
    ]
    if similar:
        lines.append("Other incidents on the desk with the same AI system or category:")
        lines.append("")
        for o in similar:
            same = "same system" if o.system == incident.system else "same category"
            lines.append(f"- {o.id} ({same}, {o.status}): {o.title}")
    else:
        lines.append("No other incident on the desk has the same AI system or category.")
    lines += ["", "## e) Corrective actions", "", *_actions(incident, as_of), "", "## f) Effectiveness review", ""]
    if done:
        lines += [f"- {a.id}: {a.effectiveness} ({a.done_by}, {fmt_time(a.done_at)})" for a in done]
    else:
        lines.append(f"- {TODO}")
    lines += [
        "",
        "## g) Changes to the AI management system",
        "",
        TODO,
        "",
        "## Evidence retained",
        "",
        f"- {len(incident.timeline)} events in the desk log for this incident; latest hash `{incident.hashes[-1]}`",
        f"- Reports filed: {len(incident.reports)}",
        "",
    ]
    return "\n".join(lines)

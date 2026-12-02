"""The incident board: one self-contained HTML file with no scripts and no external requests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html import escape

from . import __version__
from .models import Incident
from .rules import DUE_SOON, LATE, MET, OVERDUE, RUNNING, Rules, Triage, triage
from .timeutil import fmt_time

STATE_ORDER = {OVERDUE: 0, DUE_SOON: 1, RUNNING: 2}
ACTION_TAG = {"done": "met", "overdue": "overdue", "open": ""}


@dataclass
class Row:
    incident: Incident
    triage: Triage


def rows(incidents: dict[str, Incident], rules: Rules, as_of: datetime) -> list[Row]:
    out = [Row(i, triage(i, rules, as_of)) for i in incidents.values()]
    out.sort(key=lambda r: (not r.incident.is_open, *_key(r)))
    return out


def _key(row: Row):
    nxt = row.triage.next_deadline()
    worst = min((STATE_ORDER.get(c.state, 3) for c in row.triage.open_clocks), default=3)
    return (worst, fmt_time(nxt.deadline) if nxt else "~", row.triage.level, row.incident.id)


@dataclass
class Summary:
    open: int
    closed: int
    serious_open: int
    overdue: int
    due_soon: int
    met: int
    late: int


def summarise(all_rows: list[Row]) -> Summary:
    clocks = [c for r in all_rows for c in r.triage.clocks if c.binding]
    return Summary(
        open=sum(r.incident.is_open for r in all_rows),
        closed=sum(not r.incident.is_open for r in all_rows),
        serious_open=sum(r.incident.is_open and r.triage.serious for r in all_rows),
        overdue=sum(c.state == OVERDUE for c in clocks),
        due_soon=sum(c.state == DUE_SOON for c in clocks),
        met=sum(c.state == MET for c in clocks),
        late=sum(c.state == LATE for c in clocks),
    )


CSS = """
:root{--bg:#f7f5f0;--card:#fff;--ink:#1f2328;--muted:#5f6670;--line:#e2ddd3;--bad:#b42318;--bad-bg:#fdecea;
--warn:#8a5a00;--warn-bg:#fff4d6;--ok:#1d6b3a;--ok-bg:#e6f4ea;--info:#30598f;--info-bg:#e8eef8}
@media (prefers-color-scheme:dark){:root{--bg:#16181c;--card:#1f2228;--ink:#e8e6e1;--muted:#a3a8b0;--line:#33373e;
--bad:#ff8a80;--bad-bg:#3a1f1d;--warn:#f5c26b;--warn-bg:#3a2f17;--ok:#7fd49b;--ok-bg:#183323;--info:#9dbcf0;--info-bg:#1d2a3d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 48px}h1{font-size:26px;margin:0 0 4px}
h2{font-size:18px;margin:32px 0 12px}h3{font-size:16px;margin:0}.muted{color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:20px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.stat b{display:block;font-size:26px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:16px;margin:0 0 14px}.head{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;justify-content:space-between}
.tag{display:inline-block;border-radius:999px;padding:1px 9px;font-size:12px;font-weight:600;background:var(--info-bg);color:var(--info)}
.S1,.overdue,.late{background:var(--bad-bg);color:var(--bad)}.S2,.due-soon{background:var(--warn-bg);color:var(--warn)}
.met{background:var(--ok-bg);color:var(--ok)}table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:6px 8px;border-top:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:600}
.scroll{overflow-x:auto}details{margin-top:10px}summary{cursor:pointer;color:var(--muted)}ul{margin:6px 0;padding-left:20px}
.note{border-left:3px solid var(--warn);padding:4px 10px;margin:8px 0;background:var(--warn-bg);color:var(--ink)}
footer{margin-top:32px;font-size:13px}.nowrap{white-space:nowrap}
"""


def _clock_table(row: Row) -> str:
    if not row.triage.clocks:
        return '<p class="muted">No reporting clock applies.</p>'
    body = "".join(
        f"<tr><td>{escape(c.rule.label)}<br><span class='muted'>{escape(c.rule.basis)}</span></td>"
        f"<td class='nowrap'>{escape(fmt_time(c.deadline)) if c.deadline else '-'}</td>"
        f"<td><span class='tag {escape(c.state)}'>{escape(c.state)}</span> {escape(c.detail())}</td></tr>"
        for c in row.triage.clocks
    )
    return f"<div class='scroll'><table><tr><th>Clock</th><th>Deadline</th><th>Status</th></tr>{body}</table></div>"


def _card(row: Row, as_of: datetime) -> str:
    i, t = row.incident, row.triage
    reasons = "".join(f"<li>{escape(r)}</li>" for r in t.reasons)
    notes = "".join(f"<div class='note'>{escape(n)}</div>" for n in t.notes)
    actions = "".join(
        f"<li><b>{escape(a.id)}</b> {escape(a.text)} <span class='muted'>({escape(a.owner)}"
        f"{', due ' + escape(fmt_time(a.due)) if a.due else ''})</span> "
        f"<span class='tag {ACTION_TAG[a.state(as_of)]}'>{a.state(as_of)}</span></li>"
        for a in i.actions
    )
    timeline = "".join(
        f"<li><span class='muted'>{escape(fmt_time(e.at))}</span> {escape(e.text)} "
        f"<span class='muted'>({escape(e.by)})</span></li>"
        for e in i.timeline
    )
    states = (" &middot; " + escape(", ".join(i.member_states))) if i.member_states else ""
    return f"""<section class="card" id="{escape(i.id)}">
<div class="head"><h3>{escape(i.id)} &middot; {escape(i.title)}</h3>
<span><span class="tag {escape(t.level)}">{escape(t.level)} {escape(t.label)}</span> <span class="tag">{escape(i.status)}</span></span></div>
<p class="muted">{escape(i.system)} &middot; {escape(i.category)} &middot; {escape(i.role)}{" &middot; high-risk" if i.high_risk else ""}
 &middot; owner {escape(i.owner or "-")} &middot; aware {escape(fmt_time(i.aware_at)) if i.aware_at else "-"}{states}</p>
{notes}{_clock_table(row)}
<details><summary>Why this severity ({len(t.reasons)})</summary><ul>{reasons}</ul></details>
<details><summary>Root cause and corrective actions ({len(i.actions)})</summary>
<p>{escape(i.root_cause) or "<span class='muted'>No root cause recorded yet.</span>"}</p><ul>{actions}</ul></details>
<details><summary>Timeline ({len(i.timeline)} events)</summary><ul>{timeline}</ul></details>
</section>"""


def render_board(incidents: dict[str, Incident], rules: Rules, as_of: datetime, verified: str) -> str:
    all_rows = rows(incidents, rules, as_of)
    s = summarise(all_rows)
    open_cards = (
        "".join(_card(r, as_of) for r in all_rows if r.incident.is_open) or "<p class='muted'>No open incidents.</p>"
    )
    closed = [r for r in all_rows if not r.incident.is_open]
    closed_rows = "".join(
        f"<tr><td><a href='#{escape(r.incident.id)}'>{escape(r.incident.id)}</a></td><td>{escape(r.incident.title)}</td>"
        f"<td>{escape(r.triage.level)}</td><td>{escape(fmt_time(r.incident.closed_at))}</td>"
        f"<td>{', '.join(escape(c.state) for c in r.triage.clocks if c.binding) or '-'}</td></tr>"
        for r in closed
    )
    closed_html = (
        f"<div class='scroll'><table><tr><th>ID</th><th>Title</th><th>Severity</th><th>Closed</th><th>Clocks</th></tr>"
        f"{closed_rows}</table></div>{''.join(_card(r, as_of) for r in closed)}"
        if closed
        else "<p class='muted'>None yet.</p>"
    )
    stats = [
        ("Open incidents", s.open),
        ("Serious and open", s.serious_open),
        ("Clocks overdue", s.overdue),
        ("Clocks due within " + str(rules.due_soon_hours) + "h", s.due_soon),
        ("Reports on time", s.met),
        ("Reports late", s.late),
    ]
    stat_html = "".join(f"<div class='stat'><b>{v}</b><span class='muted'>{escape(k)}</span></div>" for k, v in stats)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI incident board</title><style>{CSS}</style></head>
<body><main>
<h1>AI incident board</h1>
<p class="muted">As of {escape(fmt_time(as_of))} &middot; rules: {escape(rules.name)} {escape(rules.version)}
 &middot; log: {escape(verified)}</p>
<div class="stats">{stat_html}</div>
<h2>Open incidents, most urgent first</h2>
{open_cards}
<h2>Closed incidents</h2>
{closed_html}
<footer class="muted">Written by ai-incident-desk {escape(__version__)}. Severity, harms and clocks follow the rules file and
the facts recorded on the desk; they are not legal advice. Deadlines are counted in whole hours with no weekend or holiday extension.</footer>
</main></body></html>
"""

"""incident-desk: the command line."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from . import __version__
from .board import render_board, rows, summarise
from .drafts import incident_report, nonconformity_record
from .importer import import_path
from .rules import DUE_SOON, LATE, MET, OVERDUE, Rules, RulesError, default_rules_text, load_rules, triage
from .store import Desk, DeskError
from .timeutil import TimeError, fmt_time, now, parse_time

app = typer.Typer(
    help="Log AI incidents, triage them, and run the EU AI Act reporting clocks, with a tamper-evident log.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console(highlight=False)

STATE_STYLE = {OVERDUE: "bold red", DUE_SOON: "yellow", MET: "green", LATE: "red"}
SEV_STYLE = {"S1": "bold red", "S2": "yellow"}


class State:
    desk_dir: Path = Path(".incident-desk")
    rules_path: Path | None = None


state = State()


def paint(text: str, style: str = "") -> str:
    """Escape text for rich markup, and colour it if a style is given."""
    text = escape(str(text))
    return f"[{style}]{text}[/]" if style else text


def fail(message: str, code: int = 2) -> None:
    console.print(f"[red]Error:[/red] {escape(message)}")
    raise typer.Exit(code)


def get_rules() -> Rules:
    path = state.rules_path
    if path is None and (state.desk_dir / "rules.yaml").exists():
        path = state.desk_dir / "rules.yaml"
    try:
        return load_rules(path)
    except RulesError as exc:
        fail(str(exc))
        raise


def get_desk() -> Desk:
    return Desk(state.desk_dir, get_rules())


def when(value: str | None, name: str = "--as-of") -> datetime:
    if not value:
        return now()
    try:
        return parse_time(value)
    except TimeError as exc:
        fail(f"{name}: {exc}")
        raise


def maybe_at(value: str | None) -> datetime | None:
    return when(value, "--at") if value else None


def run(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except DeskError as exc:
        console.print(f"[red]Refused:[/red] {escape(str(exc))}")
        raise typer.Exit(1) from exc


def version_callback(value: bool) -> None:
    if value:
        console.print(f"ai-incident-desk {__version__}")
        raise typer.Exit()


@app.callback()
def main_options(
    desk: Path = typer.Option(
        Path(".incident-desk"), "--desk", envvar="INCIDENT_DESK_DIR", help="Folder holding the incident log."
    ),
    rules: Path | None = typer.Option(
        None, "--rules", envvar="INCIDENT_DESK_RULES", help="Rules YAML. Default: <desk>/rules.yaml, else built-in."
    ),
    version: bool = typer.Option(False, "--version", callback=version_callback, is_eager=True),
) -> None:
    state.desk_dir = desk
    state.rules_path = rules


# --- reading commands ----------------------------------------------------


def _summary_line(desk: Desk, as_of: datetime) -> str:
    s = summarise(rows(desk.incidents(), desk.rules, as_of))
    return (
        f"Open: {s.open} ({s.serious_open} serious) · closed: {s.closed} · "
        f"clocks overdue: {s.overdue} · due within {desk.rules.due_soon_hours}h: {s.due_soon} · "
        f"reports on time: {s.met} · late: {s.late}"
    )


@app.command("list")
def list_cmd(
    as_of: str | None = typer.Option(None, "--as-of", help="Measure clocks at this time instead of now."),
    all_: bool = typer.Option(False, "--all", "-a", help="Include closed incidents."),
) -> None:
    """Incidents, most urgent first, with the next reporting deadline."""
    desk = get_desk()
    t = when(as_of)
    table = Table(title=f"AI incidents as of {fmt_time(t)}", title_justify="left")
    table.add_column("ID", no_wrap=True)
    table.add_column("Sev", no_wrap=True)
    table.add_column("Title")
    table.add_column("Owner")
    table.add_column("Status", no_wrap=True)
    table.add_column("Next deadline", no_wrap=True)
    table.add_column("Clock")
    for row in run(rows, desk.incidents(), desk.rules, t):
        i, tr = row.incident, row.triage
        if not i.is_open and not all_:
            continue
        nxt = tr.next_deadline()
        clock = f"{nxt.rule.id}: {paint(nxt.describe(), STATE_STYLE.get(nxt.state, ''))}" if nxt else "-"
        table.add_row(
            i.id,
            f"{paint(tr.level, SEV_STYLE.get(tr.level, ''))}",
            escape(i.title),
            escape(i.owner or "-"),
            i.status,
            fmt_time(nxt.deadline) if nxt else "-",
            clock,
        )
    console.print(table)
    console.print(_summary_line(desk, t))


@app.command()
def show(
    incident_id: str = typer.Argument(..., metavar="ID"),
    as_of: str | None = typer.Option(None, "--as-of"),
) -> None:
    """Everything about one incident: triage, clocks, actions and timeline."""
    desk = get_desk()
    t = when(as_of)
    i = run(desk.get, incident_id)
    tr = triage(i, desk.rules, t)
    console.print(f"[bold]{i.id}[/bold] {escape(i.title)}")
    console.print(
        f"{paint(f'{tr.level} {tr.label}', SEV_STYLE.get(tr.level, ''))} · {i.status} · {escape(i.system)} · {i.category} · "
        f"{i.role}{' · high-risk' if i.high_risk else ''} · owner {escape(i.owner or '-')}"
    )
    console.print(
        f"Occurred {fmt_time(i.occurred_at) if i.occurred_at else '-'} · aware {fmt_time(i.aware_at)} · "
        f"causal link {i.causal_link} · Member States {', '.join(i.member_states) or '-'}"
    )
    if i.description:
        console.print(escape(i.description))
    console.print("\n[bold]Why this severity[/bold]")
    for reason in tr.reasons:
        console.print(f"  - {escape(reason)}")
    for note in tr.notes:
        console.print(f"[yellow]Note:[/yellow] {escape(note)}")
    console.print("\n[bold]Clocks[/bold]")
    if not tr.clocks:
        console.print("  No reporting clock applies.")
    for c in tr.clocks:
        deadline = fmt_time(c.deadline) if c.deadline else "-"
        console.print(f"  {c.rule.id:<26} {deadline}  {paint(c.describe(), STATE_STYLE.get(c.state, ''))}")
        console.print(f"  [dim]{escape(c.rule.basis)}[/dim]")
    console.print("\n[bold]Corrective actions[/bold]")
    console.print(f"  Root cause: {escape(i.root_cause or '-')}")
    for a in i.actions:
        due = f", due {fmt_time(a.due)}" if a.due else ""
        status = paint(a.state(t), {"done": "green", "overdue": "bold red"}.get(a.state(t), "yellow"))
        console.print(f"  {a.id} {status} {escape(a.text)} ({escape(a.owner)}{due})")
    console.print("\n[bold]Timeline[/bold]")
    for e in i.timeline:
        console.print(f"  {fmt_time(e.at)}  {escape(e.text)} [dim]({escape(e.by)})[/dim]")


@app.command()
def clocks(
    as_of: str | None = typer.Option(None, "--as-of"),
    fail_on_overdue: bool = typer.Option(False, "--fail-on-overdue", help="Exit 1 if any clock is overdue."),
) -> None:
    """Every running reporting clock on the desk, soonest deadline first."""
    desk = get_desk()
    t = when(as_of)
    found = []
    for row in rows(desk.incidents(), desk.rules, t):
        found += [(row.incident, c) for c in row.triage.open_clocks]
    found.sort(key=lambda pair: pair[1].deadline or t)
    if console.width < 80:
        # Narrow terminals get one short block per clock instead of a table.
        console.print(f"Running reporting clocks as of {fmt_time(t)}")
        for incident, c in found:
            deadline = fmt_time(c.deadline) if c.deadline else "-"
            console.print(f"{incident.id}  {c.rule.id}  {paint(c.describe(), STATE_STYLE.get(c.state, ''))}")
            console.print(f"  [dim]report to {c.rule.satisfied_by} by {deadline}[/dim]")
    else:
        table = Table(title=f"Running reporting clocks as of {fmt_time(t)}", title_justify="left")
        for col in ("Deadline", "ID", "Clock", "Report to", "Status"):
            table.add_column(col, overflow="fold")
        for incident, c in found:
            table.add_row(
                fmt_time(c.deadline) if c.deadline else "-",
                incident.id,
                c.rule.id,
                c.rule.satisfied_by,
                paint(c.describe(), STATE_STYLE.get(c.state, "")),
            )
        console.print(table)
    overdue = sum(c.state == OVERDUE for _, c in found)
    console.print(f"{len(found)} running clocks, {overdue} overdue.")
    if fail_on_overdue and overdue:
        raise typer.Exit(1)


@app.command()
def board(
    html: Path = typer.Option(..., "--html", help="Write the board to this HTML file."),
    json_out: Path | None = typer.Option(None, "--json", help="Also write every incident and clock as JSON."),
    as_of: str | None = typer.Option(None, "--as-of"),
) -> None:
    """Write the single-file HTML board of every incident."""
    desk = get_desk()
    t = when(as_of)
    result = desk.verify()
    verified = (
        f"{result.events} events, chain intact" if result.ok else f"CHAIN BROKEN ({len(result.problems)} problems)"
    )
    incidents = run(desk.incidents)
    html.write_text(render_board(incidents, desk.rules, t, verified), encoding="utf-8")
    console.print(f"Wrote {escape(str(html))}")
    if json_out:
        data = []
        for row in rows(incidents, desk.rules, t):
            item = row.incident.to_dict()
            item["severity"] = row.triage.level
            item["serious"] = row.triage.serious
            item["clocks"] = [
                {
                    "id": c.rule.id,
                    "basis": c.rule.basis,
                    "deadline": fmt_time(c.deadline) if c.deadline else None,
                    "state": c.state,
                }
                for c in row.triage.clocks
            ]
            data.append(item)
        json_out.write_text(json.dumps({"as_of": fmt_time(t), "incidents": data}, indent=2), encoding="utf-8")
        console.print(f"Wrote {escape(str(json_out))}")
    console.print(_summary_line(desk, t))


@app.command()
def draft(
    incident_id: str = typer.Argument(..., metavar="ID"),
    ncr: bool = typer.Option(False, "--ncr", help="Draft the ISO/IEC 42001 nonconformity record instead."),
    out: Path | None = typer.Option(None, "--out", "-o", help="Write to a file instead of the terminal."),
    as_of: str | None = typer.Option(None, "--as-of"),
) -> None:
    """Draft the serious-incident report, or the nonconformity record, in Markdown."""
    desk = get_desk()
    t = when(as_of)
    incidents = desk.incidents()
    i = run(desk.get, incident_id)
    text = nonconformity_record(i, desk.rules, t, incidents) if ncr else incident_report(i, desk.rules, t)
    if out:
        out.write_text(text, encoding="utf-8")
        gaps = text.count("[to complete]")
        console.print(f"Wrote {escape(str(out))} ({gaps} fields marked {escape('[to complete]')})")
    else:
        print(text)


@app.command()
def verify() -> None:
    """Check the log's hash chain. Exit 1 if any event was changed, removed or reordered."""
    desk = get_desk()
    try:
        result = desk.verify()
    except DeskError as exc:
        fail(str(exc), 1)
    if result.ok:
        console.print(
            f"[green]OK[/green] {result.events} events, {result.incidents} incidents, chain intact. "
            f"Latest hash {result.last_hash[:16]}"
        )
        return
    console.print(f"[red]FAILED[/red] {len(result.problems)} problem(s) in {escape(str(desk.log_path))}:")
    for problem in result.problems:
        console.print(f"  - {escape(problem)}")
    raise typer.Exit(1)


@app.command("rules")
def rules_cmd(
    write: Path | None = typer.Option(None, "--write", help="Write the built-in rules to this file."),
) -> None:
    """Show the rules in use, or write the built-in rules out to edit."""
    if write:
        if write.exists():
            fail(f"{write} already exists")
        write.write_text(default_rules_text(), encoding="utf-8")
        console.print(f"Wrote {escape(str(write))}")
        return
    r = get_rules()
    console.print(f"[bold]{escape(r.name)}[/bold] {escape(r.version)} ({escape(r.source)})")
    console.print("\n[bold]Serious harms[/bold] (--harm)")
    for key, label in r.serious_harms.items():
        console.print(f"  {key:<26} {escape(label)}")
    console.print("\n[bold]Flags[/bold] (--flag)")
    for key, label in r.flags.items():
        console.print(f"  {key:<26} {escape(label)}")
    console.print(f"\n[bold]Categories[/bold] {', '.join(r.categories)}")
    console.print("\n[bold]Clocks[/bold]")
    for c in r.clocks:
        console.print(f"  {c.id:<26} {c.hours:>4}h  report to {c.satisfied_by:<9} {escape(c.basis)}")


# --- writing commands ----------------------------------------------------


@app.command("import")
def import_cmd(path: Path = typer.Argument(..., help="A YAML incident file or a folder of them.")) -> None:
    """Import incidents (and their history) from YAML. Incidents already on the desk are skipped."""
    desk = get_desk()
    result = run(import_path, desk, path)
    console.print(
        f"Imported {len(result.imported)} incident(s): {', '.join(result.imported) or '-'}"
        + (f"; skipped {len(result.skipped)} already on the desk" if result.skipped else "")
    )


def _fields(**kwargs: Any) -> dict[str, Any]:
    return {k: v for k, v in kwargs.items() if v not in (None, [], "")}


@app.command()
def log(
    title: str = typer.Option(..., "--title"),
    system: str = typer.Option(..., "--system", help="The AI system involved."),
    aware: str = typer.Option(..., "--aware", help="When the organisation became aware (ISO time)."),
    by: str = typer.Option(..., "--by", help="Who is logging it."),
    category: str = typer.Option("other", "--category"),
    role: str = typer.Option("provider", "--role", help="provider or deployer"),
    high_risk: bool = typer.Option(False, "--high-risk/--not-high-risk"),
    harm: list[str] = typer.Option([], "--harm", help="An Article 3(49) harm. Repeat for several."),
    flag: list[str] = typer.Option([], "--flag", help="widespread_infringement or personal_data_breach."),
    occurred: str | None = typer.Option(None, "--occurred"),
    owner: str | None = typer.Option(None, "--owner"),
    member_state: list[str] = typer.Option([], "--member-state", help="Two-letter code. Repeat for several."),
    people: int = typer.Option(0, "--people", help="People affected."),
    description: str | None = typer.Option(None, "--description"),
    measures: str | None = typer.Option(None, "--measures", help="Immediate measures taken."),
    causal_link: str = typer.Option("unknown", "--causal-link"),
    incident_id: str | None = typer.Option(None, "--id"),
) -> None:
    """Log a new incident. Triage and clocks start straight away."""
    desk = get_desk()
    fields = _fields(
        title=title,
        system=system,
        aware_at=aware,
        category=category,
        role=role,
        high_risk=high_risk,
        harms=harm,
        flags=flag,
        occurred_at=occurred,
        owner=owner or by,
        member_states=member_state,
        people_affected=people,
        description=description,
        immediate_measures=measures,
        causal_link=causal_link,
    )
    incident = run(desk.open_incident, fields, by, incident_id)
    tr = triage(incident, desk.rules, now())
    console.print(f"Logged [bold]{incident.id}[/bold]: {tr.level} {tr.label}")
    for c in tr.clocks:
        if c.binding:
            console.print(f"  Clock {c.rule.id}: deadline {fmt_time(c.deadline)} ({c.describe()})")
    for note in tr.notes:
        console.print(f"[yellow]Note:[/yellow] {escape(note)}")


@app.command()
def update(
    incident_id: str = typer.Argument(..., metavar="ID"),
    by: str = typer.Option(..., "--by"),
    harm: list[str] = typer.Option([], "--harm", help="Add a harm."),
    drop_harm: list[str] = typer.Option([], "--drop-harm", help="Remove a harm."),
    flag: list[str] = typer.Option([], "--flag", help="Add a flag."),
    drop_flag: list[str] = typer.Option([], "--drop-flag", help="Remove a flag."),
    causal_link: str | None = typer.Option(None, "--causal-link"),
    causal_link_at: str | None = typer.Option(None, "--causal-link-at"),
    high_risk: bool | None = typer.Option(None, "--high-risk/--not-high-risk"),
    owner: str | None = typer.Option(None, "--owner"),
    people: int | None = typer.Option(None, "--people"),
    member_state: list[str] = typer.Option([], "--member-state", help="Add a Member State."),
    measures: str | None = typer.Option(None, "--measures"),
    description: str | None = typer.Option(None, "--description"),
    at: str | None = typer.Option(None, "--at", help="When this was learned. Default: now."),
) -> None:
    """Change facts on an incident. Severity and clocks are recomputed, and the change is logged."""
    desk = get_desk()
    i = run(desk.get, incident_id)
    fields: dict[str, Any] = {}
    if harm or drop_harm:
        fields["harms"] = [h for h in [*i.harms, *harm] if h not in drop_harm]
    if flag or drop_flag:
        fields["flags"] = [f for f in [*i.flags, *flag] if f not in drop_flag]
    if member_state:
        fields["member_states"] = [
            *i.member_states,
            *[m.upper() for m in member_state if m.upper() not in i.member_states],
        ]
    for key, value in (
        ("causal_link", causal_link),
        ("causal_link_at", causal_link_at),
        ("high_risk", high_risk),
        ("owner", owner),
        ("people_affected", people),
        ("immediate_measures", measures),
        ("description", description),
    ):
        if value is not None:
            fields[key] = value
    changes = run(desk.update, i.id, fields, by, maybe_at(at))
    console.print(f"Updated {i.id}: " + escape("; ".join(changes)))
    tr = triage(desk.get(i.id), desk.rules, now())
    for c in tr.clocks:
        if c.binding and c.is_open:
            console.print(f"  Clock {c.rule.id}: deadline {fmt_time(c.deadline)} ({c.describe()})")


@app.command()
def note(
    incident_id: str = typer.Argument(..., metavar="ID"),
    text: str = typer.Argument(...),
    by: str = typer.Option(..., "--by"),
    at: str | None = typer.Option(None, "--at"),
) -> None:
    """Add a timeline note."""
    desk = get_desk()
    run(desk.note, incident_id, text, by, maybe_at(at))
    console.print(f"Noted on {desk.get(incident_id).id}")


@app.command()
def report(
    incident_id: str = typer.Argument(..., metavar="ID"),
    to: str = typer.Option(..., "--to", help="authority, provider or dpa"),
    by: str = typer.Option(..., "--by"),
    kind: str = typer.Option("initial", "--kind", help="initial or complete"),
    recipient: str = typer.Option("", "--recipient", help="Who exactly received it."),
    reference: str = typer.Option("", "--ref", help="Their reference number."),
    at: str | None = typer.Option(None, "--at", help="When it was sent. Default: now."),
) -> None:
    """Record that a report was sent. This stops the matching clock."""
    desk = get_desk()
    incident = run(desk.report, incident_id, to, kind, by, maybe_at(at), recipient, reference)
    tr = triage(incident, desk.rules, now())
    stopped = [c for c in tr.clocks if c.rule.satisfied_by == to and c.binding]
    for c in stopped:
        console.print(f"{incident.id}: clock {c.rule.id} {paint(c.describe(), STATE_STYLE.get(c.state, ''))}")
    if not stopped:
        console.print(f"Recorded the {kind} report to {to} on {incident.id}. No clock was waiting for it.")
    for n in tr.notes:
        console.print(f"[yellow]Note:[/yellow] {escape(n)}")


@app.command()
def action(
    incident_id: str = typer.Argument(..., metavar="ID"),
    text: str = typer.Argument(...),
    owner: str = typer.Option(..., "--owner"),
    by: str = typer.Option(..., "--by"),
    due: str | None = typer.Option(None, "--due"),
) -> None:
    """Add a corrective action."""
    desk = get_desk()
    action_id = run(desk.add_action, incident_id, text, owner, by, due)
    console.print(f"Added {action_id} to {desk.get(incident_id).id}")


@app.command("action-done")
def action_done(
    incident_id: str = typer.Argument(..., metavar="ID"),
    action_id: str = typer.Argument(..., metavar="ACTION"),
    effective: str = typer.Option(..., "--effective", help="How you checked that it worked."),
    by: str = typer.Option(..., "--by"),
    at: str | None = typer.Option(None, "--at"),
) -> None:
    """Mark a corrective action done, with the evidence that it worked."""
    desk = get_desk()
    run(desk.complete_action, incident_id, action_id, by, effective, maybe_at(at))
    console.print(f"{action_id.upper()} done on {desk.get(incident_id).id}")


@app.command("root-cause")
def root_cause(
    incident_id: str = typer.Argument(..., metavar="ID"),
    text: str = typer.Argument(...),
    by: str = typer.Option(..., "--by"),
) -> None:
    """Record the root cause."""
    desk = get_desk()
    run(desk.set_root_cause, incident_id, text, by)
    console.print(f"Root cause recorded on {desk.get(incident_id).id}")


@app.command()
def close(incident_id: str = typer.Argument(..., metavar="ID"), by: str = typer.Option(..., "--by")) -> None:
    """Close an incident. Refused while a report, root cause or corrective action is outstanding."""
    desk = get_desk()
    run(desk.close, incident_id, by)
    console.print(f"Closed {desk.get(incident_id).id}")


@app.command()
def reopen(
    incident_id: str = typer.Argument(..., metavar="ID"),
    reason: str = typer.Option(..., "--reason"),
    by: str = typer.Option(..., "--by"),
) -> None:
    """Reopen a closed incident."""
    desk = get_desk()
    run(desk.reopen, incident_id, reason, by)
    console.print(f"Reopened {desk.get(incident_id).id}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()

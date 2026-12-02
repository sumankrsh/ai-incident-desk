# ai-incident-desk

Log AI incidents, triage them against the EU AI Act's definition of a serious incident, and keep every reporting deadline in front of the person who owns it, in a log that shows if anyone edits the history.

![incident-desk imports six synthetic AI incidents, lists three running reporting clocks (a GDPR breach notice overdue by 22 hours, a 2-day EU AI Act clock with 7 hours 30 minutes left and a 15-day clock with 4 days 5 hours left), records a report that meets the 2-day clock, refuses to close an incident whose breach notice was never filed, and verifies the log's hash chain](docs/demo.svg)

▶ [Watch the 50-second demo video](https://github.com/sumankrsh/ai-incident-desk/releases/latest/download/demo.mp4)

## The problem

When an AI system makes a wrong decision, gives harmful advice or leaks data, the response is usually run from a chat thread and a spreadsheet. That breaks down in three places:

- **Nobody starts the clock.** Article 73 of the EU AI Act gives 15 days to report a serious incident to the market surveillance authority, 10 days where someone died, and 2 days for a serious and irreversible disruption of critical infrastructure or a widespread infringement. A deployer has to tell the provider immediately (Article 26(5)). A personal data breach has its own 72-hour notice under GDPR Article 33. Which clocks apply depends on facts that change during the first days, and the deadlines run from when you became aware, not from when someone opened a ticket.
- **The classification is invisible.** Whether something is "serious" turns on specific harms in Article 3(49). Months later, nobody can say who decided that, when, or what they knew.
- **Incidents close without the follow-through.** The complete report, the root cause and proof that the fix worked are what an auditor asks for under ISO/IEC 42001 clause 10.2, and they are the first things skipped.

`ai-incident-desk` is a small command-line register for that work. A person records the facts and flags the harms. The tool works out the severity and which reporting clocks are running, shows every deadline across all open incidents, refuses to close an incident while a report, root cause or corrective action is outstanding, and drafts the serious-incident report and the nonconformity record. Every change is an event in an append-only, hash-chained log, so the timeline is the log itself.

## Quickstart

```bash
git clone https://github.com/sumankrsh/ai-incident-desk && cd ai-incident-desk
pip install .
incident-desk import examples/incidents && incident-desk board --html board.html --as-of 2026-11-20T09:00Z
```

The examples are six synthetic incidents at a made-up life and health insurer, dated in November 2026, so `--as-of` measures the clocks on 20 November 2026 at 09:00 UTC. Leave it out and the clocks are measured against the current time. With no API key and no network, the two commands together took about half a second on a Linux cloud machine. `board` prints:

```
Wrote board.html
Open: 5 (3 serious) · closed: 1 · clocks overdue: 1 · due within 48h: 1 · reports on time: 2 · late: 0
```

`board.html` is a single file with no scripts and no external requests: every open incident, most urgent first, with its clocks, the reasons for its severity, its corrective actions and its timeline.

| Incident | Severity | What the desk shows on 20 November |
|---|---|---|
| INC-0004 Broker assistant showed another customer's policy details | S2 major | GDPR Art. 33 notice overdue by 22h 00m |
| INC-0002 Vendor pricing engine applies smoker loading to non-smokers | S1 serious | 2-day Art. 73(3) clock with 7h 30m left; the provider was informed 21h 20m inside the 24-hour target; the 15-day clock is superseded |
| INC-0001 Underwriting score sends every applicant over 60 to decline | S1 serious | 15-day Art. 73(2) clock with 4d 5h left |
| INC-0003 Member chat assistant gave an unsafe medication dose | S1 serious | No Article 73 clock, because the system is not marked high-risk, and a note asking for the classification to be confirmed |
| INC-0005 Claims document reader down for six hours | S3 minor | No clock |
| INC-0006 Underwriting score used a superseded mortality table | S1, closed | Report filed on time, complete report, root cause and a checked fix |

Then work an incident through:

```bash
incident-desk clocks --as-of 2026-11-20T09:00Z
incident-desk report INC-0002 --to authority --by "Marta Oliveira" --at 2026-11-20T11:15Z
incident-desk close INC-0004 --by "Grace Ndlovu"
incident-desk draft INC-0001 --as-of 2026-11-20T09:00Z --out INC-0001-report.md
incident-desk draft INC-0006 --ncr --as-of 2026-11-20T09:00Z
incident-desk verify
```

`clocks` lists the three running clocks, soonest first. The report stops the 2-day clock ("met, filed 5h 15m before the deadline") and notes that the complete report is still outstanding. The close is refused with exit code 1, because INC-0004 has no corrective action and its breach notice was never filed. `draft` writes the serious-incident report for INC-0001 with 3 fields marked `[to complete]`, and prints the ISO/IEC 42001 nonconformity record for INC-0006, which lists INC-0001 as a similar incident on the same system. `verify` reports 25 events across 6 incidents with the chain intact. Edit any recorded value in `.incident-desk/log.jsonl` and `verify` names the event that no longer matches.

## Features

- **Severity from flagged harms, with the reasons shown.** A person flags the Article 3(49) harms (death, serious harm to health, critical infrastructure, fundamental rights, property or environment) and two other flags (widespread infringement, personal data breach). Severity levels S1 to S3 come from conditions in the rules file. `show` and the board list every reason.
- **Reporting clocks.** Five clocks in the built-in rules: Article 73(2) 15 days, 73(4) 10 days for a death (from when the causal link was established or suspected), 73(3) 2 days, a deployer's duty to inform the provider (Article 26(5) says "immediately"; the rules use a 24-hour internal target and say so), and GDPR Article 33's 72 hours. Where several clocks report to the same body, the shortest is binding and the others are shown as superseded.
- **Clocks that follow the facts.** Change a fact with `update` (add a harm, record a causal link, mark the system high-risk) and the severity and clocks are recomputed, with the change and any severity move in the timeline. A causal link recorded as ruled out stops the Article 73 clocks. A serious harm on a system not marked high-risk starts no Article 73 clock and adds a note asking for the classification to be checked.
- **Clock states.** `running`, `due-soon` (under 48 hours left by default), `overdue`, `met`, `late` and `superseded`. `clocks --fail-on-overdue` exits 1 when anything is overdue, for a scheduled job.
- **Closing has rules.** `close` is refused until there is a root cause, every corrective action is done with a note on how its effect was checked, every binding clock has its report, and an initial report to the authority has been followed by a complete one (Article 73(5)). S1 and S2 incidents need at least one corrective action. Corrective actions past their due date show as overdue.
- **Drafts.** `draft` writes a serious-incident report structured on Article 73, and `draft --ncr` a nonconformity and corrective-action record structured on ISO/IEC 42001 clause 10.2, including other incidents on the same system or in the same category. Anything the desk does not know is written as `[to complete]`.
- **A tamper-evident log.** Every command that changes something appends an event with who, when it happened, when it was logged, the rules version and the hash of the previous event. Incidents are rebuilt from the log on every read. `verify` recomputes the chain.
- **Import with history.** One YAML file per incident, with an optional history of notes, updates, reports, actions and closure. An import either applies every file or none: it is replayed on a scratch copy first. Incidents already on the desk are skipped.
- **Outputs.** Terminal tables, a single-file HTML board (light and dark, readable on a phone), JSON with every incident and clock, and Markdown drafts.

## How it works

```mermaid
flowchart LR
    P[Person records facts<br/>and flags harms] --> L[(Append-only<br/>hash-chained log)]
    Y[Incident YAML files] -->|import| L
    L --> S[Incident state<br/>rebuilt from events]
    R[rules.yaml<br/>harms, severity,<br/>clocks] --> T
    S --> T[Triage: severity,<br/>clocks, notes]
    T --> O[list, clocks, show,<br/>board, JSON]
    T --> D[Report draft and<br/>42001 NCR]
    T --> C{close allowed?}
    L --> V[verify]
```

1. Each command appends one JSON event to `.incident-desk/log.jsonl`. The event's hash covers its content and the previous event's hash.
2. Reading the desk replays the events in order to rebuild each incident: fields, reports, corrective actions, root cause, status and timeline.
3. Triage matches the incident against the rules file. Severity is the first level whose condition matches. A clock starts when its condition matches; its deadline is its start time (awareness, or the causal-link time for a death) plus a whole number of hours. The first report filed to the clock's target (`authority`, `provider` or `dpa`) meets it or misses it.
4. All times are UTC. `--as-of` sets the moment clocks are measured against, so the same log gives the same answer whenever it is run.

The numbers in this README came from running the commands above on the bundled synthetic incidents. The timing is the wall-clock time of `import` plus `board` on a fresh desk, measured three times (0.50 to 0.58 seconds) on a Linux cloud machine.

## Configuration

### Where the desk lives

| Setting | Default |
|---|---|
| `--desk DIR` or `INCIDENT_DESK_DIR` | `.incident-desk` in the current folder |
| `--rules FILE` or `INCIDENT_DESK_RULES` | `<desk>/rules.yaml` if it exists, otherwise the built-in rules |

These are options on `incident-desk` itself, so they go before the command: `incident-desk --desk /srv/ai-incidents list`.

### Rules

`incident-desk rules` shows the rules in use. `incident-desk rules --write rules.yaml` writes the built-in file, with comments, for you to edit. It holds:

| Key | What goes in it |
|---|---|
| `serious_harms`, `flags` | The harms and flags a person can set, with labels citing the article |
| `categories` | Allowed incident categories |
| `severity` | Levels in order, each with a `when` condition; the first match wins |
| `due_soon_hours` | When a clock turns `due-soon` (48) |
| `clocks` | `id`, `group`, `label`, `basis`, `hours`, `start` (`aware_at`, `causal_link_at_or_aware_at` or `occurred_at`), `satisfied_by` (`authority`, `provider` or `dpa`) and `when` |

Conditions combine `serious`, `high_risk`, `role`, `harms_any`, `flags_any`, `category_in`, `people_affected_at_least`, `causal_link_not_in` and `any_of`. Unknown keys are rejected when the file is loaded. Each event records the rules version it was written under.

### Incident files

See [examples/incidents/INC-0006.yaml](examples/incidents/INC-0006.yaml) for an incident with its full history, from logging to closure. The fields are the same as the options of `log`: `title`, `system`, `category`, `role` (`provider` or `deployer`), `high_risk`, `owner`, `occurred_at`, `aware_at`, `member_states`, `people_affected`, `harms`, `flags`, `causal_link` (`unknown`, `suspected`, `established` or `ruled-out`), `causal_link_at`, `description` and `immediate_measures`. Times are ISO 8601; a time without a zone is read as UTC.

### Commands

| Command | Does |
|---|---|
| `incident-desk log --title --system --aware --by` | Logs an incident. Also `--category`, `--role`, `--high-risk`, `--harm` and `--flag` (repeatable), `--occurred`, `--owner`, `--member-state`, `--people`, `--description`, `--measures`, `--causal-link`, `--id` |
| `incident-desk import PATH` | Imports a YAML file or a folder of them |
| `incident-desk update ID --by` | `--harm`, `--drop-harm`, `--flag`, `--drop-flag`, `--causal-link`, `--causal-link-at`, `--high-risk/--not-high-risk`, `--owner`, `--people`, `--member-state`, `--measures`, `--description`, `--at` |
| `incident-desk note ID TEXT --by` | Adds a timeline note |
| `incident-desk report ID --to authority\|provider\|dpa --by` | `--kind initial\|complete`, `--recipient`, `--ref`, `--at` |
| `incident-desk action ID TEXT --owner --by` | Adds a corrective action, `--due` |
| `incident-desk action-done ID A1 --effective TEXT --by` | Marks it done with how its effect was checked |
| `incident-desk root-cause ID TEXT --by` | Records the root cause |
| `incident-desk close ID --by` / `reopen ID --reason --by` | |
| `incident-desk list` / `show ID` / `clocks` | `--as-of`; `list --all` includes closed incidents; `clocks --fail-on-overdue` |
| `incident-desk board --html FILE` | `--json FILE`, `--as-of` |
| `incident-desk draft ID` | `--ncr`, `--out FILE`, `--as-of` |
| `incident-desk verify` | Checks the hash chain |
| `incident-desk rules` | `--write FILE` |

Exit status: 0 on success; 1 when the desk refuses a command, `verify` finds a problem or `clocks --fail-on-overdue` finds an overdue clock; 2 for a bad option, a bad `--as-of` time or an invalid rules file.

## Limitations

- This is a register and a set of reminders, not legal advice. The built-in rules are one reading of EU AI Act Articles 3(49), 26(5) and 73 and GDPR Article 33. Check them, and the dates from which each obligation applies to you, against the legal text, the Commission's guidance and your own counsel, and edit the rules file where you read them differently.
- Deadlines are counted in whole hours from the recorded time, with no extension for weekends or public holidays. That is stricter than the EU rules on counting periods, which can move a deadline to the next working day.
- The tool never decides that harm happened. Severity and clocks follow the harms, flags and facts a person records; if they are wrong, so are the clocks.
- The built-in rules start the Article 73 clocks for deployers as well as providers, because Article 26(5) asks a deployer to inform the market surveillance authority too. If your provider reports for you, record that report or change the rules.
- The drafts follow the structure of the duties, not any official form. Use the template your authority asks for.
- The log shows tampering; it doesn't prevent it. Someone who can rewrite the whole file can build a new valid chain, so keep a copy of the latest hash elsewhere. `--by` names are not authenticated. The desk is a local file with no locking, so run it from one place at a time.
- All examples are synthetic: the insurer, vendor, people, incidents and figures are invented.

## More tools

Part of a small family of open-source tools for running AI with governance built in:

- **[ai-register](https://github.com/sumankrsh/ai-register)**: scans a codebase and keeps an AI inventory for EU AI Act and ISO/IEC 42001 reviews.
- **[mcp-gatekeeper](https://github.com/sumankrsh/mcp-gatekeeper)**: permissions, approvals and a tamper-evident audit log for MCP tool calls.
- **[enterprise-data-skills](https://github.com/sumankrsh/enterprise-data-skills)**: everyday data checks (SQL review, profiling, PII scans, model cards) for people and agents.
- **[agentbreak](https://github.com/sumankrsh/agentbreak)**: tests whether an attack makes an AI agent take an unauthorised action.
- **[prompt-ci](https://github.com/sumankrsh/prompt-ci)**: keeps prompts as owned, versioned and tested code, with a CI gate on changes.
- **[ai-policy-lint](https://github.com/sumankrsh/ai-policy-lint)**: checks agent configs, MCP configs and prompts against your company's AI policy.
- **[agent-crashlab](https://github.com/sumankrsh/agent-crashlab)**: injects tool failures into an agent and counts what it does twice.
- **[model-cost-pilot](https://github.com/sumankrsh/model-cost-pilot)**: routes each kind of request to the cheapest model that still passes your checks.
- **[contextlens](https://github.com/sumankrsh/contextlens)**: shows what each LLM call's context window held and where tokens were wasted.
- **[meeting-to-actions](https://github.com/sumankrsh/meeting-to-actions)**: turns meeting transcripts into owned, dated actions with the quote behind each one.
- **[model-card-generator](https://github.com/sumankrsh/model-card-generator)**: model cards and model-risk summaries computed from your predictions, with a CI check for missing sections.
- **[underwriting-intake-agent](https://github.com/sumankrsh/underwriting-intake-agent)**: submission intake with source lines, authority checks and a named human decision.
- **ai-incident-desk**: this tool, an AI incident register with EU AI Act reporting clocks.

See [github.com/sumankrsh](https://github.com/sumankrsh) for newer tools.

## Credits

No code was adapted from other projects. Public collections such as the AI Incident Database catalogue incidents that have been reported in the news; this tool is for the incidents inside one organisation and the deadlines that follow from them.

## Licence

MIT. See [LICENSE](LICENSE).

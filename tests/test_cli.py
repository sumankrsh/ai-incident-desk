import json
import os

from typer.testing import CliRunner

from incident_desk.cli import app
from incident_desk.timeutil import fmt_span, parse_time

from .conftest import EXAMPLES

runner = CliRunner()
AS_OF = "2026-11-20T09:00Z"


def invoke(*args):
    return runner.invoke(app, list(args))


def test_examples_end_to_end(tmp_path):
    os.chdir(tmp_path)
    assert "Imported 6 incident(s)" in invoke("import", str(EXAMPLES)).output
    listed = invoke("list", "--as-of", AS_OF)
    assert "clocks overdue: 1" in listed.output and "INC-0006" not in listed.output
    assert "INC-0006" in invoke("list", "--as-of", AS_OF, "--all").output
    clocks = invoke("clocks", "--as-of", AS_OF, "--fail-on-overdue")
    assert clocks.exit_code == 1 and "3 running clocks, 1 overdue." in clocks.output
    board = invoke("board", "--html", "board.html", "--json", "board.json", "--as-of", AS_OF)
    assert board.exit_code == 0 and (tmp_path / "board.html").exists()
    data = json.loads((tmp_path / "board.json").read_text())
    assert data["incidents"][0]["id"] == "INC-0004" and data["incidents"][0]["clocks"][0]["state"] == "overdue"
    drafted = invoke("draft", "INC-0002", "--as-of", AS_OF, "--out", "INC-0002.md")
    assert "fields marked [to complete]" in drafted.output
    assert "art73-2d" in invoke("show", "INC-0002", "--as-of", AS_OF).output
    assert "chain intact" in invoke("verify").output


def test_log_report_and_close_flow(tmp_path):
    os.chdir(tmp_path)
    logged = invoke(
        "log",
        "--title",
        "Wrong [prices] shown",
        "--system",
        "Pricing model",
        "--aware",
        "2026-11-01T09:00Z",
        "--by",
        "Alex Doe",
        "--high-risk",
        "--harm",
        "fundamental_rights",
        "--flag",
        "widespread_infringement",
    )
    assert logged.exit_code == 0, logged.output
    assert "Logged INC-0001: S1 serious incident" in logged.output and "art73-2d" in logged.output
    assert "Wrong [prices] shown" in invoke("show", "INC-0001").output

    refused = invoke("close", "INC-0001", "--by", "Alex Doe")
    assert refused.exit_code == 1 and "Refused" in refused.output

    reported = invoke("report", "INC-0001", "--to", "authority", "--by", "Alex", "--at", "2026-11-02T08:00Z")
    assert "clock art73-2d met" in reported.output
    invoke("report", "INC-0001", "--to", "authority", "--kind", "complete", "--by", "Alex", "--at", "2026-11-10")
    invoke("root-cause", "INC-0001", "Feature drift", "--by", "Alex")
    assert "Added A1" in invoke("action", "INC-0001", "Retrain", "--owner", "Kim", "--by", "Alex").output
    invoke("action-done", "INC-0001", "a1", "--effective", "Back-test passed", "--by", "Kim")
    assert "Closed INC-0001" in invoke("close", "INC-0001", "--by", "Alex").output
    assert "7 events" in invoke("verify").output


def test_update_and_bad_input(tmp_path):
    os.chdir(tmp_path)
    invoke(
        "log",
        "--title",
        "Outage",
        "--system",
        "OCR",
        "--aware",
        "2026-11-19T06:00Z",
        "--by",
        "Ken",
        "--category",
        "outage",
    )
    updated = invoke("update", "INC-0001", "--by", "Ken", "--harm", "property_environment", "--high-risk")
    assert "severity S3 -> S1" in updated.output
    bad = invoke("log", "--title", "x", "--system", "y", "--aware", "soon", "--by", "Ken")
    assert bad.exit_code == 1 and "ISO 8601" in bad.output
    assert invoke("show", "INC-0404").exit_code == 1
    assert invoke("list", "--as-of", "yesterday").exit_code == 2


def test_verify_exit_code_on_tampering(tmp_path):
    os.chdir(tmp_path)
    invoke("import", str(EXAMPLES))
    log = tmp_path / ".incident-desk" / "log.jsonl"
    log.write_text(log.read_text().replace("412 applications", "41 applications"))
    result = invoke("verify")
    assert result.exit_code == 1 and "content was changed" in result.output


def test_rules_write_and_custom_rules(tmp_path):
    os.chdir(tmp_path)
    assert invoke("rules", "--write", "rules.yaml").exit_code == 0
    text = (tmp_path / "rules.yaml").read_text().replace("hours: 360", "hours: 240")
    (tmp_path / "rules.yaml").write_text(text)
    invoke("--rules", "rules.yaml", "import", str(EXAMPLES))
    shown = invoke("--rules", "rules.yaml", "show", "INC-0001", "--as-of", AS_OF)
    assert "2026-11-19T14:00Z" in shown.output and "overdue" in shown.output
    assert invoke("rules", "--write", "rules.yaml").exit_code == 2


def test_time_helpers():
    assert parse_time("2026-11-20").isoformat() == "2026-11-20T00:00:00+00:00"
    assert parse_time("2026-11-20T10:00+01:00").hour == 9
    assert fmt_span(parse_time("2026-11-22T10:30Z") - parse_time("2026-11-20T09:00Z")) == "2d 1h"


def test_clocks_on_a_narrow_terminal(tmp_path, monkeypatch):
    import io

    from rich.console import Console

    from incident_desk import cli

    os.chdir(tmp_path)
    invoke("import", str(EXAMPLES))
    out = io.StringIO()
    monkeypatch.setattr(cli, "console", Console(file=out, width=54, color_system=None))
    invoke("clocks", "--as-of", AS_OF)
    lines = out.getvalue().splitlines()
    assert lines[1] == "INC-0004  gdpr-33-72h  overdue by 22h 00m"
    assert lines[2] == "  report to dpa by 2026-11-19T11:00Z"
    assert max(len(line) for line in lines) <= 54

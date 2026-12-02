import shutil

import pytest

from incident_desk.board import render_board, rows, summarise
from incident_desk.drafts import incident_report, nonconformity_record
from incident_desk.importer import import_path
from incident_desk.store import DeskError

from .conftest import AS_OF, EXAMPLES


@pytest.fixture
def loaded(desk):
    import_path(desk, EXAMPLES)
    return desk


def test_examples_import_with_history(loaded):
    incidents = loaded.incidents()
    assert sorted(incidents) == [f"INC-000{i}" for i in range(1, 7)]
    assert incidents["INC-0006"].status == "closed"
    assert loaded.verify().ok and loaded.verify().events == 24


def test_example_summary(loaded):
    s = summarise(rows(loaded.incidents(), loaded.rules, AS_OF))
    assert (s.open, s.closed, s.serious_open, s.overdue, s.due_soon, s.met, s.late) == (5, 1, 3, 1, 1, 2, 0)
    order = [r.incident.id for r in rows(loaded.incidents(), loaded.rules, AS_OF)]
    assert order[:3] == ["INC-0004", "INC-0002", "INC-0001"] and order[-1] == "INC-0006"


def test_reimport_skips_existing(loaded):
    result = import_path(loaded, EXAMPLES)
    assert result.imported == [] and len(result.skipped) == 6


def test_failed_import_writes_nothing(desk, tmp_path):
    folder = tmp_path / "bad"
    folder.mkdir()
    shutil.copy(EXAMPLES / "INC-0001.yaml", folder)
    (folder / "INC-0099.yaml").write_text(
        "id: INC-0099\nlogged_by: A\nincident:\n  title: x\n  system: y\n  aware_at: 2026-11-10\n"
        "history:\n  - {at: 2026-11-11, by: A, action_done: {id: A9, effectiveness: yes}}\n"
    )
    with pytest.raises(DeskError, match="INC-0099.yaml history step 1"):
        import_path(desk, folder)
    assert desk.events() == []


def test_incident_report_draft(loaded):
    incident = loaded.get("INC-0001")
    text = incident_report(incident, loaded.rules, AS_OF)
    assert text.startswith("# Serious incident report (initial): INC-0001")
    assert "Art. 73(2)" in text and "2026-11-24T14:00Z" in text and "4d 5h left" in text
    assert "[to complete]" in text and "412" in text
    assert incident.hashes[-1] in text


def test_nonconformity_record_lists_similar_incidents(loaded):
    incidents = loaded.incidents()
    text = nonconformity_record(incidents["INC-0006"], loaded.rules, AS_OF, incidents)
    assert "ISO/IEC 42001:2023" in text and "clause 10.2" in text
    assert "INC-0001 (same system, open)" in text
    assert "Start-up check refused a test release" in text


def test_board_is_self_contained(loaded):
    html = render_board(loaded.incidents(), loaded.rules, AS_OF, "24 events, chain intact")
    assert "<script" not in html and "http://" not in html and "https://" not in html
    assert html.index("INC-0004") < html.index("INC-0002") < html.index("INC-0001")
    assert "overdue</span> by 22h 00m" in html and "prefers-color-scheme:dark" in html


def test_action_due_dates_go_overdue(loaded):
    from incident_desk.timeutil import parse_time

    a1, a2 = loaded.get("INC-0001").actions
    assert a1.state(AS_OF) == "open" and a1.state(parse_time("2026-11-22")) == "overdue"
    assert loaded.get("INC-0006").actions[0].state(AS_OF) == "done" and a2.due == parse_time("2026-12-05")

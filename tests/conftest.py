from datetime import UTC, datetime
from pathlib import Path

import pytest

from incident_desk.rules import load_rules
from incident_desk.store import Desk

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "incidents"
AS_OF = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)


class FixedClock:
    def __init__(self, at: datetime):
        self.at = at

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def rules():
    return load_rules()


@pytest.fixture
def clock():
    return FixedClock(AS_OF)


@pytest.fixture
def desk(tmp_path, rules, clock):
    return Desk(tmp_path / "desk", rules, clock)


def base_fields(**overrides):
    fields = {
        "title": "Test incident",
        "system": "Scoring model",
        "category": "wrong-decision",
        "role": "provider",
        "high_risk": True,
        "aware_at": "2026-11-10T12:00Z",
        "harms": ["fundamental_rights"],
        "owner": "Alex Doe",
    }
    fields.update(overrides)
    return fields

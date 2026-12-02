"""Import incidents from YAML files, including their history so far.

One file per incident:

    id: INC-0001                  # optional; the next free INC-NNNN otherwise
    logged_by: Priya Raman
    logged_at: 2026-11-12T10:00Z  # optional; defaults to aware_at
    incident:                     # the fields of `incident-desk log`
      title: ...
      aware_at: 2026-11-12T08:30Z
    history:                      # optional, replayed in order
      - {at: ..., by: ..., note: "..."}
      - {at: ..., by: ..., update: {harms: [fundamental_rights]}}
      - {at: ..., by: ..., report: {to: authority, kind: initial, recipient: ..., reference: ...}}
      - {at: ..., by: ..., action: {text: ..., owner: ..., due: ...}}
      - {at: ..., by: ..., action_done: {id: A1, effectiveness: ...}}
      - {at: ..., by: ..., root_cause: "..."}
      - {at: ..., by: ..., close: true}
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .store import Desk, DeskError
from .timeutil import TimeError, parse_time

STEP_KINDS = ("note", "update", "report", "action", "action_done", "root_cause", "close")


@dataclass
class ImportResult:
    imported: list[str]
    skipped: list[str]


def incident_files(path: Path) -> list[Path]:
    if path.is_dir():
        files = sorted(p for p in path.iterdir() if p.suffix.lower() in (".yaml", ".yml"))
        if not files:
            raise DeskError(f"no .yaml files in {path}")
        return files
    if not path.exists():
        raise DeskError(f"{path} does not exist")
    return [path]


def _time(value: Any, where: str):
    try:
        return parse_time(value)
    except TimeError as exc:
        raise DeskError(f"{where}: {exc}") from exc


def import_file(desk: Desk, path: Path) -> str | None:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DeskError(f"cannot read {path}: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("incident"), dict):
        raise DeskError(f"{path}: expected a mapping with an 'incident' section")
    incident_id = doc.get("id")
    if incident_id and str(incident_id).lower() in (i.lower() for i in desk.incidents()):
        return None
    fields = doc["incident"]
    by = str(doc.get("logged_by") or fields.get("owner") or "")
    at = _time(doc.get("logged_at") or fields.get("aware_at"), f"{path.name}: logged_at")
    try:
        incident = desk.open_incident(fields, by, str(incident_id) if incident_id else None, at)
    except DeskError as exc:
        raise DeskError(f"{path.name}: {exc}") from exc
    for n, step in enumerate(doc.get("history") or [], start=1):
        where = f"{path.name} history step {n}"
        if not isinstance(step, dict):
            raise DeskError(f"{where}: must be a mapping")
        kinds = [k for k in STEP_KINDS if k in step]
        if len(kinds) != 1:
            raise DeskError(f"{where}: needs exactly one of {', '.join(STEP_KINDS)}")
        kind, body = kinds[0], step[kinds[0]]
        when = _time(step.get("at"), where)
        who = str(step.get("by") or by)
        try:
            if kind == "note":
                desk.note(incident.id, str(body), who, when)
            elif kind == "update":
                desk.update(incident.id, dict(body), who, when)
            elif kind == "report":
                desk.report(
                    incident.id,
                    body.get("to", ""),
                    body.get("kind", "initial"),
                    who,
                    when,
                    str(body.get("recipient", "")),
                    str(body.get("reference", "")),
                )
            elif kind == "action":
                desk.add_action(incident.id, str(body["text"]), str(body["owner"]), who, body.get("due"), when)
            elif kind == "action_done":
                desk.complete_action(incident.id, str(body["id"]), who, str(body["effectiveness"]), when)
            elif kind == "root_cause":
                desk.set_root_cause(incident.id, str(body), who, when)
            elif kind == "close":
                desk.close(incident.id, who, when)
        except (DeskError, KeyError, AttributeError, TypeError) as exc:
            raise DeskError(f"{where}: {exc}") from exc
    return incident.id


def import_path(desk: Desk, path: Path) -> ImportResult:
    """Import every file, or nothing: all files are first replayed on a scratch copy of the log."""
    files = incident_files(path)
    with tempfile.TemporaryDirectory() as scratch:
        trial = Desk(Path(scratch), desk.rules, desk.clock)
        if desk.log_path.exists():
            shutil.copyfile(desk.log_path, trial.log_path)
        for file in files:
            import_file(trial, file)
    result = ImportResult([], [])
    for file in files:
        incident_id = import_file(desk, file)
        if incident_id is None:
            result.skipped.append(file.name)
        else:
            result.imported.append(incident_id)
    return result

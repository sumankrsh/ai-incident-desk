"""Record real CLI output into docs/demo.svg.

Run from the project root:  python scripts/make_demo.py

It imports the synthetic incidents, lists the running reporting clocks, files a
report that stops one of them, shows a close being refused, and checks the log.
"""

from __future__ import annotations

import io
import os
import shlex
import shutil
from pathlib import Path

from rich.console import Console
from typer.testing import CliRunner

from incident_desk import cli

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = [
    "incident-desk import examples/incidents",
    "incident-desk clocks --as-of 2026-11-20T09:00Z",
    'incident-desk report INC-0002 --to authority --by "Marta Oliveira" --at 2026-11-20T11:15Z',
    'incident-desk close INC-0004 --by "Grace Ndlovu"',
    "incident-desk verify",
]


def run(console: Console, command: str) -> None:
    console.print(f"[bold green]$[/bold green] [bold]{command}[/bold]")
    result = CliRunner().invoke(cli.app, shlex.split(command)[1:])
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    console.print()


def main() -> None:
    console = Console(record=True, width=100, file=io.StringIO(), force_terminal=True, highlight=False)
    cli.console = console
    os.chdir(ROOT)
    desk = ROOT / ".incident-desk"
    shutil.rmtree(desk, ignore_errors=True)
    try:
        for command in COMMANDS:
            run(console, command)
    finally:
        shutil.rmtree(desk, ignore_errors=True)
    (ROOT / "docs").mkdir(exist_ok=True)
    console.save_svg(str(ROOT / "docs" / "demo.svg"), title="ai-incident-desk")
    print("wrote docs/demo.svg")


if __name__ == "__main__":
    main()

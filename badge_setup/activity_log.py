"""Append usage events to a CSV file. Only names identify attendees."""

import csv
from datetime import datetime
from pathlib import Path


FIELDS = ("timestamp", "event", "first_name", "last_name", "details")


def _cell(value: str) -> str:
    # Stop spreadsheet programs from running typed or scanned text as a formula.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def record(path: Path, event: str, first_name: str = "", last_name: str = "", details: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        if stream.tell() == 0:
            writer.writerow(FIELDS)
        timestamp = datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")
        writer.writerow([timestamp, event, _cell(first_name), _cell(last_name), _cell(details)])

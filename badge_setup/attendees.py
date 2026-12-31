"""Attendee CSV loading, lookup, and contact sharing rules."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


HEADERS = (
    "First Name",
    "Last Name",
    "Email Address",
    "Company Name",
    "Title",
    "Would you like to display your LinkedIn URL or your email address on your badge as a QR code?",
    "Please provide your LinkedIn profile URL or email address to be displayed on your badge as a QR code.",
)


@dataclass
class Attendee:
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    company: str = ""
    title: str = ""
    permission: str = ""
    contact: str = ""


def load_attendees(path: Path) -> list[Attendee]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or any(header not in reader.fieldnames for header in HEADERS):
            raise ValueError("CSV is missing one or more required attendee columns.")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError("CSV contains duplicate column names.")
        attendees = []
        for line, row in enumerate(reader, start=2):
            if None in row or any(row[header] is None for header in HEADERS):
                raise ValueError(f"CSV has an incomplete or malformed row at line {line}.")
            attendees.append(Attendee(*(row[header].strip() for header in HEADERS)))
    return attendees


def normalized_name(value: str) -> str:
    return " ".join(value.split()).casefold()


def find_attendees(attendees: list[Attendee], name: str, scanned: bool = False) -> list[Attendee]:
    """Match "First, Last"; typed (not scanned) names may also omit the comma."""
    first, comma, last = name.partition(",")
    wanted = (normalized_name(first), normalized_name(last))
    if comma and all(wanted):
        matches = [
            attendee for attendee in attendees
            if (normalized_name(attendee.first_name), normalized_name(attendee.last_name)) == wanted
        ]
        if matches or scanned:
            return matches
    query = normalized_name(name)
    if scanned or not query:
        return []
    return [
        attendee for attendee in attendees
        if normalized_name(f"{attendee.first_name} {attendee.last_name}") == query
    ]


def contact_values(attendee: Attendee) -> tuple[str, str]:
    permission = attendee.permission.strip().casefold()
    if permission not in ("yes", "no"):
        raise ValueError("Choose Yes or No for permission to display contact information.")
    if permission == "no":
        return "", ""
    contact = attendee.contact.strip() or attendee.email.strip()
    if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", contact):
        return contact, ""
    parsed = urlparse(contact)
    if parsed.scheme in ("http", "https") and parsed.hostname:
        host = parsed.hostname.casefold()
        if host == "linkedin.com" or host.endswith(".linkedin.com"):
            return "", contact
    raise ValueError("Enter a LinkedIn URL or email address, or select No for contact sharing.")


def badge_values(attendee: Attendee) -> dict[str, str]:
    if not attendee.first_name.strip() or not attendee.last_name.strip():
        raise ValueError("First name and last name are required.")
    email, linkedin = contact_values(attendee)
    return {
        "first_name": attendee.first_name.strip(),
        "last_name": attendee.last_name.strip(),
        "title": attendee.title.strip(),
        "organization": attendee.company.strip(),
        "qr_email": email,
        "qr_linkedin_url": linkedin,
    }

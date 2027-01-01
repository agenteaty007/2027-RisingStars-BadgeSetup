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
    "Confirmation Number",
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
    confirmation_number: str = ""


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
    """Match a scanned confirmation number exactly, or typed text partially.

    Typed text may be part of a confirmation number, a full name, or "First, Last".
    """
    query = normalized_name(name)
    if scanned:
        return [
            attendee for attendee in attendees
            if query and normalized_name(attendee.confirmation_number) == query
        ]

    first, comma, last = (normalized_name(part) for part in name.partition(","))
    if not (first or last):
        return []

    def matches(attendee: Attendee) -> bool:
        first_name = normalized_name(attendee.first_name)
        last_name = normalized_name(attendee.last_name)
        if comma and first in first_name and last in last_name:
            return True
        return query in f"{first_name} {last_name}" or query in normalized_name(attendee.confirmation_number)

    return [attendee for attendee in attendees if matches(attendee)]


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
    first_name = attendee.first_name.strip()
    last_name = attendee.last_name.strip()
    if not first_name or not last_name:
        raise ValueError("First name and last name are required.")
    email, linkedin = contact_values(attendee)
    return {
        "first_name": first_name,
        "last_name": last_name,
        "title": attendee.title.strip(),
        "organization": attendee.company.strip(),
        "qr_first_name": first_name,
        "qr_last_name": last_name,
        "qr_email": email,
        "qr_linkedin_url": linkedin,
    }

import csv
import tempfile
import unittest
from pathlib import Path

from badge_setup.attendees import Attendee, HEADERS, badge_values, find_attendees, load_attendees


class AttendeeTests(unittest.TestCase):
    def test_load_and_match_names_without_modifying_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "attendees.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(HEADERS)
                writer.writerow(["Ada", "Example", "ada@example.org", "Org", "Engineer", "Yes", "", "RS-000123"])
                writer.writerow(["ADA", "EXAMPLE", "other@example.org", "Other", "", "No", "", "RS-000124"])
            original = path.read_bytes()
            attendees = load_attendees(path)
            self.assertEqual(len(find_attendees(attendees, "  ada   example  ")), 2)
            self.assertEqual(attendees[0].confirmation_number, "RS-000123")
            self.assertEqual(find_attendees(attendees, "rs-000123", scanned=True), [attendees[0]])
            self.assertEqual(find_attendees(attendees, "not registered"), [])
            self.assertEqual(path.read_bytes(), original)

    def test_scanned_lookup_uses_confirmation_number_not_name(self):
        attendees = [Attendee("Mary Ann", "Example", confirmation_number="RS-000123")]
        self.assertEqual(find_attendees(attendees, "RS-000123", scanned=True), attendees)
        for text in ("", "Mary Ann, Example", "Mary Ann Example", "RS-000124"):
            with self.subTest(text=text):
                self.assertEqual(find_attendees(attendees, text, scanned=True), [])
        self.assertEqual(find_attendees(attendees, "Mary Ann Example"), attendees)

    def test_typed_search_matches_partial_names_and_confirmation_numbers(self):
        attendees = [Attendee("Mary Ann", "Example", confirmation_number="RS-000123")]
        for text in ("mar", "XAMP", "ann exa", "Mar, Exa", ", Exa", "Mary,", "rs-0001", "123"):
            with self.subTest(text=text):
                self.assertEqual(find_attendees(attendees, text), attendees)
        for text in ("", " , ", "Exa, Mar", "999"):
            with self.subTest(text=text):
                self.assertEqual(find_attendees(attendees, text), [])
        self.assertEqual(find_attendees(attendees, "000123", scanned=True), [])

    def test_reject_bad_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.csv"
            path.write_text("First Name,Last Name\nAda,Example\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing"):
                load_attendees(path)

    def test_contact_permission_and_fallback(self):
        attendee = Attendee("Ada", "Example", "ada@example.org", "Org", "Engineer", "Yes", "")
        self.assertEqual(badge_values(attendee)["qr_email"], "ada@example.org")
        attendee.contact = "https://www.linkedin.com/in/example"
        self.assertEqual(badge_values(attendee)["qr_linkedin_url"], attendee.contact)
        attendee.contact = "secondary@example.org"
        self.assertEqual(badge_values(attendee)["qr_email"], attendee.contact)
        attendee.permission = "No"
        values = badge_values(attendee)
        self.assertEqual((values["qr_email"], values["qr_linkedin_url"]), ("", ""))
        attendee.permission = ""
        with self.assertRaisesRegex(ValueError, "permission"):
            badge_values(attendee)
        attendee.permission = "Yes"
        attendee.contact = "https://linkedin.com.example.org/in/person"
        with self.assertRaisesRegex(ValueError, "LinkedIn"):
            badge_values(attendee)

    def test_qr_names_match_trimmed_names_for_both_permission_choices(self):
        for permission in ("Yes", "No"):
            with self.subTest(permission=permission):
                attendee = Attendee("  Ada  ", "  O'Brian  ", "ada@example.org", permission=permission)
                values = badge_values(attendee)
                self.assertEqual((values["first_name"], values["last_name"]), ("Ada", "O'Brian"))
                self.assertEqual((values["qr_first_name"], values["qr_last_name"]), ("Ada", "O'Brian"))


if __name__ == "__main__":
    unittest.main()

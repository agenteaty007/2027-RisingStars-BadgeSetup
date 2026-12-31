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
                writer.writerow(["Ada", "Example", "ada@example.org", "Org", "Engineer", "Yes", ""])
                writer.writerow(["ADA", "EXAMPLE", "other@example.org", "Other", "", "No", ""])
            original = path.read_bytes()
            attendees = load_attendees(path)
            self.assertEqual(len(find_attendees(attendees, "  ada   example  ")), 2)
            self.assertEqual(find_attendees(attendees, "not registered"), [])
            self.assertEqual(path.read_bytes(), original)

    def test_scanned_names_require_the_comma_format(self):
        attendees = [Attendee("Mary Ann", "Example")]
        self.assertEqual(find_attendees(attendees, "mary ann, example", scanned=True), attendees)
        for text in ("Mary Ann Example", "Mary, Ann Example", "Example, Mary Ann", "Mary Ann,"):
            with self.subTest(text=text):
                self.assertEqual(find_attendees(attendees, text, scanned=True), [])
        self.assertEqual(find_attendees(attendees, "Mary Ann Example"), attendees)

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


if __name__ == "__main__":
    unittest.main()

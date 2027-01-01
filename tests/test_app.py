import csv
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy
from PySide6.QtWidgets import QApplication, QMessageBox

from badge_setup.app import CheckInWindow
from badge_setup.attendees import Attendee
from badge_setup.badge import Badge, BadgeError
from test_badge import CODE


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.root_patch = patch("badge_setup.app.ROOT", self.root)
        self.root_patch.start()
        self.configure_source(self.root)
        # Never open the real webcam or eject a real drive from a test.
        camera_patch = patch("badge_setup.app.cv2.VideoCapture")
        self.video_capture = camera_patch.start()
        self.addCleanup(camera_patch.stop)
        eject_patch = patch("badge_setup.app.eject_badge")
        self.eject = eject_patch.start()
        self.addCleanup(eject_patch.stop)
        self.window = CheckInWindow()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.root_patch.stop)
        self.addCleanup(self.window.close)
        self.mount = self.root / "mount"
        self.mount.mkdir()
        (self.mount / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
        self.badge = Badge(self.mount, "test")
        self.device_patch = patch("badge_setup.badge.find_badges", return_value=[self.badge])
        self.device_patch.start()
        self.addCleanup(self.device_patch.stop)

    def prepare_confirmation(self):
        self.window.begin_attendee(
            Attendee("Ada", "Example", "ada@example.org", "Org", "Engineer", "Yes", ""), True
        )
        self.window.detect_badge()
        self.assertIs(self.window.pages.currentWidget(), self.window.edit_page)

    def configure_source(self, directory):
        (self.root / "setup.json").write_text(
            json.dumps({"badge_code_directory": str(directory)}), encoding="utf-8"
        )

    def test_confirm_writes_only_personalization_and_reaches_success(self):
        (self.root / "setup.json").unlink()
        (self.mount / "code.py").write_bytes(CODE)
        self.prepare_confirmation()
        self.window.update_badge()
        result = (self.mount / "code.py").read_bytes()
        self.assertIn(b"first_name = 'Ada'", result)
        self.assertIn(b"qr_first_name = 'Ada'", result)
        self.assertIn(b"qr_last_name = 'Example'", result)
        self.assertIn(b'other_logic = "do not change"', result)
        self.assertIs(self.window.pages.currentWidget(), self.window.success_page)

    def test_startup_reports_invalid_configuration_and_allows_normal_update(self):
        (self.root / "setup.json").unlink()
        (self.mount / "code.py").write_bytes(CODE)
        with patch("badge_setup.app.QMessageBox.critical") as error:
            window = CheckInWindow()
        self.addCleanup(window.close)
        error.assert_called_once()
        self.assertIn("setup.json", error.call_args.args[2])
        self.assertIn("Normal badge updates can continue", error.call_args.args[2])
        window.begin_attendee(Attendee("Ada", "Example", permission="No"), True)
        window.detect_badge()
        window.update_badge()
        self.assertIs(window.pages.currentWidget(), window.success_page)
        self.assertIn(b"first_name = 'Ada'", (self.mount / "code.py").read_bytes())

    def test_startup_checks_configured_directory(self):
        config = self.root / "setup.json"
        cases = (
            (b"{", True),
            (b'{"badge_code_directory": ""}', True),
            (b'{"badge_code_directory": "missing"}', True),
            (json.dumps({"badge_code_directory": str(self.root)}).encode(), False),
        )
        for content, invalid in cases:
            with self.subTest(content=content):
                config.write_bytes(content)
                with patch("badge_setup.app.QMessageBox.critical") as error:
                    window = CheckInWindow()
                self.addCleanup(window.close)
                self.assertEqual(error.call_count, int(invalid))
                if invalid:
                    self.assertIn("setup.json", error.call_args.args[2])

    def test_restore_cancel_preserves_files_and_confirm_restores(self):
        source = self.root / "badge-code"
        source.mkdir()
        (source / "code.py").write_bytes(CODE)
        self.configure_source("badge-code")
        (self.mount / "keep.txt").write_text("keep", encoding="utf-8")
        old_code = CODE.replace(b'qr_first_name = "old"\r\n', b"")
        (self.mount / "code.py").write_bytes(old_code)
        self.prepare_confirmation()
        with patch("badge_setup.app.QMessageBox.warning", return_value=QMessageBox.StandardButton.No) as warning:
            self.window.update_badge()
        self.assertIn(str(source), warning.call_args.args[2])
        self.assertTrue((self.mount / "keep.txt").exists())
        self.assertEqual((self.mount / "code.py").read_bytes(), old_code)
        self.assertIs(self.window.pages.currentWidget(), self.window.edit_page)
        with patch("badge_setup.app.QMessageBox.warning", return_value=QMessageBox.StandardButton.Yes):
            self.window.update_badge()
        self.assertFalse((self.mount / "keep.txt").exists())
        self.assertIn(b"first_name = 'Ada'", (self.mount / "code.py").read_bytes())
        self.assertIn(b"qr_first_name = 'Ada'", (self.mount / "code.py").read_bytes())
        self.assertIn(b"qr_last_name = 'Example'", (self.mount / "code.py").read_bytes())
        self.assertIs(self.window.pages.currentWidget(), self.window.success_page)

    def test_restore_uses_updated_absolute_source_without_restart(self):
        external = tempfile.TemporaryDirectory()
        self.addCleanup(external.cleanup)
        sources = [self.root / "first", Path(external.name) / "second"]
        for index, source in enumerate(sources):
            source.mkdir()
            (source / "code.py").write_bytes(CODE)
            (source / "version.txt").write_text(str(index), encoding="utf-8")
        for index, source in enumerate(sources):
            self.configure_source(source)
            if index:
                (self.mount / "code.py").unlink()
            self.prepare_confirmation()
            with patch("badge_setup.app.QMessageBox.warning", return_value=QMessageBox.StandardButton.Yes):
                self.window.update_badge()
            self.assertEqual((self.mount / "version.txt").read_text(encoding="utf-8"), str(index))
            self.assertIs(self.window.pages.currentWidget(), self.window.success_page)

    def test_invalid_restore_configuration_preserves_badge(self):
        keep = self.mount / "keep.txt"
        keep.write_text("keep", encoding="utf-8")
        self.prepare_confirmation()
        config = self.root / "setup.json"
        not_directory = self.root / "file"
        not_directory.write_text("not a directory", encoding="utf-8")
        cases = (
            None,
            b"{",
            b"\xff",
            b"[]",
            b'{"badge_code_directory": ""}',
            b'{"badge_code_directory": 1}',
            json.dumps({"badge_code_directory": "missing"}).encode(),
            json.dumps({"badge_code_directory": str(not_directory)}).encode(),
        )
        for content in cases:
            with self.subTest(content=content):
                if content is None:
                    config.unlink()
                else:
                    config.write_bytes(content)
                with patch("badge_setup.app.QMessageBox.critical") as error, \
                        patch("badge_setup.app.QMessageBox.warning") as warning:
                    self.window.update_badge()
                error.assert_called_once()
                warning.assert_not_called()
                self.assertEqual(keep.read_text(encoding="utf-8"), "keep")
                self.assertIs(self.window.pages.currentWidget(), self.window.edit_page)

    def test_camera_scan_looks_up_decoded_confirmation_number(self):
        class Camera:
            def read(self):
                return True, numpy.zeros((8, 8, 3), dtype=numpy.uint8)

            def release(self):
                pass

        class Detector:
            def detectAndDecode(self, frame):
                return "RS-000123", None, None

        self.window.attendees = [
            Attendee("Ada", "Example", permission="No", confirmation_number="RS-000123")
        ]
        self.window.camera = Camera()
        self.window.detector = Detector()
        self.window.read_frame()
        self.assertIs(self.window.pages.currentWidget(), self.window.badge_page)
        self.assertIn("Ada Example", self.window.found_label.text())
        self.assertIsNone(self.window.camera)

    def test_camera_failure_is_reported_and_releases_camera(self):
        class Camera:
            released = False

            def read(self):
                return False, None

            def release(self):
                self.released = True

        camera = Camera()
        self.window.camera = camera
        with patch("badge_setup.app.QMessageBox.warning") as warning:
            self.window.read_frame()
        warning.assert_called_once()
        self.assertTrue(camera.released)
        self.assertIsNone(self.window.camera)
        self.assertIs(self.window.pages.currentWidget(), self.window.scan_page)

    def test_camera_starts_automatically_for_each_check_in(self):
        self.window.csv_loaded = True
        for arrive in (lambda: None, self.window.back_to_scan):
            arrive()
            self.app.processEvents()
            self.assertIsNotNone(self.window.camera)
            self.window.stop_camera()
        self.assertEqual(self.video_capture.call_count, 2)
        self.video_capture.assert_called_with(0)

    def test_chosen_camera_number_is_opened(self):
        window = CheckInWindow(camera_index=2)
        self.addCleanup(window.close)
        window.csv_loaded = True
        window.start_camera()
        self.video_capture.assert_called_with(2)

    def test_updated_badge_is_ejected_and_failure_is_shown(self):
        (self.mount / "code.py").write_bytes(CODE)
        self.prepare_confirmation()
        self.window.update_badge()
        self.eject.side_effect = BadgeError("in use")
        self.window.eject_updated_badge()
        self.assertIn("manually", self.window.eject_label.text())
        self.eject.side_effect = None
        self.window.eject_updated_badge()
        self.eject.assert_called_with(self.badge)
        self.assertIn("unplug it now", self.window.eject_label.text())

    def test_manual_loading_opens_only_with_the_admin_password(self):
        cases = ((("", False), False, 0), (("wrong", True), False, 0), (("secret", True), True, 1))
        for entry, unlocked, opened in cases:
            with self.subTest(entry=entry), \
                    patch("badge_setup.app.QInputDialog.getText", return_value=entry), \
                    patch("badge_setup.app.is_admin_keyword", side_effect=lambda word: word == "secret"), \
                    patch("badge_setup.app.QMessageBox.warning"), \
                    patch.object(self.window, "choose_manual_entry") as choose:
                self.window.manual_loading()
                self.assertEqual((choose.called, choose.call_count), (unlocked, opened))

    def test_usage_log_records_names_but_no_other_details(self):
        (self.mount / "code.py").write_bytes(CODE)
        self.window.attendees = [Attendee("=Ada", "Example", "ada@example.org", "SecretOrg", "Engineer", "Yes", "")]
        self.window.lookup("=Ada Example")
        self.window.detect_badge()
        self.window.update_badge()
        self.window.lookup("private@example.org", scanned=True)
        path = self.root / "logs" / "usage.csv"
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(
            [row["event"] for row in rows],
            ["app_started", "registration_found", "badge_updated", "registration_not_found"],
        )
        self.assertEqual((rows[2]["first_name"], rows[2]["last_name"]), ("'=Ada", "Example"))
        self.assertTrue(all(datetime.fromisoformat(row["timestamp"]).tzinfo for row in rows))
        text = path.read_text(encoding="utf-8")
        for private in ("example.org", "SecretOrg", "Engineer"):
            self.assertNotIn(private, text)
        self.assertEqual(text.count("\ufeff"), 1)

    def test_locked_log_warns_once_without_blocking_check_in(self):
        self.window.attendees = [Attendee("Ada", "Example")]
        with patch("badge_setup.app.record", side_effect=PermissionError("open in Excel")), \
                patch("badge_setup.app.QMessageBox.warning") as warning:
            self.window.lookup("Ada Example")
            self.window.lookup("Ada Example")
        warning.assert_called_once()
        self.assertIs(self.window.pages.currentWidget(), self.window.badge_page)

    def test_permission_requires_explicit_choice(self):
        (self.mount / "code.py").write_bytes(CODE)
        self.prepare_confirmation()
        self.window.permission.setCurrentIndex(0)
        with patch("badge_setup.app.QMessageBox.critical") as error:
            self.window.update_badge()
        error.assert_called_once()
        self.assertEqual((self.mount / "code.py").read_bytes(), CODE)

    def test_restore_failure_is_not_reported_as_success(self):
        source = self.root / "badge-code"
        source.mkdir()
        (source / "code.py").write_bytes(CODE)
        self.configure_source(source)
        self.prepare_confirmation()
        with patch("badge_setup.app.QMessageBox.warning", return_value=QMessageBox.StandardButton.Yes), \
                patch("badge_setup.badge.shutil.copyfileobj", side_effect=OSError("copy failed")), \
                patch("badge_setup.app.QMessageBox.critical") as error:
            self.window.update_badge()
        error.assert_called_once()
        self.assertIn("may be incomplete", error.call_args.args[2])
        self.assertIs(self.window.pages.currentWidget(), self.window.edit_page)


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from badge_setup.badge import Badge, BadgeError, MissingBadgeCode, find_badges, personalized_code, require_badge, restore_badge, write_badge


CODE = (
    b"# Preserve the badge's other logic.\r\n"
    b'first_name = "old"  # comment\r\n'
    b'last_name = "old"\r\n'
    b'title = "old"\r\n'
    b'organization = "old"\r\n'
    b'qr_first_name = "old"\r\n'
    b'qr_last_name = "old"\r\n'
    b'qr_email = "old"\r\n'
    b'qr_linkedin_url = "old"\r\n'
    b'other_logic = "do not change"\r\n'
)
VALUES = {
    "first_name": "O'Brian\nAda",
    "last_name": "Example",
    "title": "Ingeni\u00e8re",
    "organization": "Org",
    "qr_first_name": "O'Brian\nAda",
    "qr_last_name": "Example",
    "qr_email": "",
    "qr_linkedin_url": "https://www.linkedin.com/in/example",
}


class BadgeTests(unittest.TestCase):
    def test_update_values_safely_and_preserve_code(self):
        result = personalized_code(CODE, VALUES)
        namespace = {}
        exec(compile(result, "code.py", "exec"), namespace)
        for key, value in VALUES.items():
            self.assertEqual(namespace[key], value)
        self.assertIn(b"  # comment\r\n", result)
        self.assertTrue(result.endswith(b'other_logic = "do not change"\r\n'))

    def test_missing_duplicate_and_nested_assignments_are_rejected(self):
        with self.assertRaises(MissingBadgeCode):
            personalized_code(CODE.replace(b'qr_email = "old"\r\n', b""), VALUES)
        with self.assertRaises(BadgeError):
            personalized_code(CODE + b'first_name = "duplicate"\r\n', VALUES)
        with self.assertRaises(BadgeError):
            personalized_code(CODE + b'def change():\n    first_name = "nested"\n', VALUES)
        with self.assertRaises(BadgeError):
            personalized_code(b"\n" * 100 + CODE, VALUES)

    def test_qr_name_assignments_must_be_present_and_unambiguous(self):
        for name in ("qr_first_name", "qr_last_name"):
            with self.subTest(name=name, case="missing"), self.assertRaises(MissingBadgeCode):
                personalized_code(CODE.replace(f'{name} = "old"\r\n'.encode(), b""), VALUES)
            with self.subTest(name=name, case="duplicate"), self.assertRaises(BadgeError):
                personalized_code(CODE + f'{name} = "duplicate"\r\n'.encode(), VALUES)

    def test_device_selection_requires_exactly_one_and_stable_identity(self):
        first = Badge(Path("first"), "1")
        second = Badge(Path("second"), "2")
        for devices in ([], [first, second]):
            with self.subTest(devices=devices), patch("badge_setup.badge.find_badges", return_value=devices):
                with self.assertRaises(BadgeError):
                    require_badge()
        with patch("badge_setup.badge.find_badges", return_value=[second]):
            with self.assertRaises(BadgeError):
                require_badge(first)

    def test_windows_accepts_only_the_exact_drive_name(self):
        labels = ["circuitpy", "CIRCUITPY1", "CIRCUITPY ", "MY CIRCUITPY", "CIRCUITPY"]

        def volume_information(root, label, size, serial, *unused):
            label.value = labels[ord(root[0]) - ord("A")]
            return 1

        with patch("badge_setup.badge.sys.platform", "win32"), \
                patch("badge_setup.badge.ctypes.windll", create=True) as windll:
            windll.kernel32.GetLogicalDrives.return_value = 0b11111
            windll.kernel32.GetVolumeInformationW.side_effect = volume_information
            self.assertEqual([badge.path for badge in find_badges()], [Path("E:\\")])

    def test_losing_the_drive_name_stops_all_further_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted, source = root / "badge", root / "default"
            (mounted / "lib").mkdir(parents=True)
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            source.mkdir()
            (source / "code.py").write_bytes(CODE)
            for name in ("one", "two", "three"):
                (mounted / "lib" / name).write_text(name, encoding="utf-8")
            badge = Badge(mounted, "test")

            def devices():
                # The drive stops being CIRCUITPY after the first file is deleted.
                return [badge] if len(list((mounted / "lib").iterdir())) == 3 else []

            with patch("badge_setup.badge.find_badges", side_effect=devices):
                with self.assertRaises(BadgeError):
                    restore_badge(badge, source, VALUES)
            self.assertEqual(len(list((mounted / "lib").iterdir())), 2)
            self.assertFalse((mounted / "code.py").exists())

    def test_drive_without_boot_file_is_never_changed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted, source = root / "drive", root / "default"
            mounted.mkdir()
            source.mkdir()
            (source / "code.py").write_bytes(CODE)
            (mounted / "code.py").write_bytes(CODE)
            badge = Badge(mounted, "test")
            with patch("badge_setup.badge.find_badges", return_value=[badge]):
                with self.assertRaisesRegex(BadgeError, "boot_out.txt"):
                    write_badge(badge, VALUES)
                with self.assertRaisesRegex(BadgeError, "boot_out.txt"):
                    restore_badge(badge, source, VALUES)
            self.assertEqual((mounted / "code.py").read_bytes(), CODE)

    def test_failed_write_keeps_original_code(self):
        with tempfile.TemporaryDirectory() as directory:
            mounted = Path(directory)
            (mounted / "code.py").write_bytes(CODE)
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            badge = Badge(mounted, "test")
            for step in ("fsync", "replace"):
                with self.subTest(step=step), \
                        patch("badge_setup.badge.find_badges", return_value=[badge]), \
                        patch(f"badge_setup.badge.os.{step}", side_effect=OSError("unplugged")):
                    with self.assertRaisesRegex(BadgeError, "not replaced"):
                        write_badge(badge, VALUES)
                    self.assertEqual((mounted / "code.py").read_bytes(), CODE)
                    self.assertFalse((mounted / "code.py.tmp").exists())

    def test_write_and_explicit_restore_in_temporary_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted, source = root / "badge", root / "default"
            mounted.mkdir()
            source.mkdir()
            badge = Badge(mounted, "test")
            (mounted / "code.py").write_bytes(CODE)
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            (source / "code.py").write_bytes(CODE)
            (source / ".hidden").write_text("default", encoding="utf-8")
            (mounted / "old.txt").write_text("old", encoding="utf-8")
            with patch("badge_setup.badge.find_badges", return_value=[badge]):
                write_badge(badge, VALUES)
                self.assertEqual((mounted / "code.py").read_bytes(), personalized_code(CODE, VALUES))
                self.assertTrue((mounted / "old.txt").exists())
                restore_badge(badge, source, VALUES)
            self.assertFalse((mounted / "old.txt").exists())
            self.assertTrue((mounted / "boot_out.txt").exists())
            self.assertEqual((mounted / ".hidden").read_text(encoding="utf-8"), "default")
            self.assertEqual((mounted / "code.py").read_bytes(), personalized_code(CODE, VALUES))

    def test_invalid_default_does_not_delete_badge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted, source = root / "badge", root / "default"
            mounted.mkdir()
            source.mkdir()
            badge = Badge(mounted, "test")
            (mounted / "keep.txt").write_text("keep", encoding="utf-8")
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            with patch("badge_setup.badge.find_badges", return_value=[badge]):
                for content in (b"not valid python !", CODE.replace(b'qr_last_name = "old"\r\n', b"")):
                    with self.subTest(content=content):
                        (source / "code.py").write_bytes(content)
                        with self.assertRaises(BadgeError):
                            restore_badge(badge, source, VALUES)
                        self.assertTrue((mounted / "keep.txt").exists())

    def test_restore_excludes_git_metadata_at_every_level(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted, source = root / "badge", root / "source"
            mounted.mkdir()
            source.mkdir()
            badge = Badge(mounted, "test")
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            (source / "code.py").write_bytes(CODE)
            (source / ".hidden").write_text("copy", encoding="utf-8")
            (source / ".git").mkdir()
            (source / ".git" / "config").write_text("metadata", encoding="utf-8")
            (source / "lib").mkdir()
            (source / "lib" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
            (source / "lib" / "asset").write_text("copy", encoding="utf-8")
            with patch("badge_setup.badge.find_badges", return_value=[badge]):
                restore_badge(badge, source, VALUES)
            self.assertFalse((mounted / ".git").exists())
            self.assertFalse((mounted / "lib" / ".git").exists())
            self.assertEqual((mounted / ".hidden").read_text(encoding="utf-8"), "copy")
            self.assertEqual((mounted / "lib" / "asset").read_text(encoding="utf-8"), "copy")

    def test_overlapping_restore_source_preserves_badge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mounted = root / "badge"
            nested = mounted / "nested"
            nested.mkdir(parents=True)
            (mounted / "boot_out.txt").write_text("CircuitPython", encoding="utf-8")
            (mounted / "keep.txt").write_text("keep", encoding="utf-8")
            badge = Badge(mounted, "test")
            with patch("badge_setup.badge.find_badges", return_value=[badge]):
                for source in (root, mounted, nested):
                    with self.subTest(source=source), self.assertRaises(BadgeError):
                        restore_badge(badge, source, VALUES)
                    self.assertEqual((mounted / "keep.txt").read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()

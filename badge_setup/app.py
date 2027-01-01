"""PySide6 check-in interface."""

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .activity_log import record
from .admin import is_admin_keyword
from .attendees import Attendee, badge_values, find_attendees, load_attendees
from .badge import (
    Badge, BadgeError, MissingBadgeCode, eject_badge, personalized_code, read_badge_code,
    require_badge, restore_badge, write_badge,
)


ROOT = Path(__file__).resolve().parent.parent
NO_DATABASE = "The attendee list is not loaded. Please ask a staff member for help."
STYLE = """
QWidget { font-size: 22px; }
QPushButton { font-size: 26px; font-weight: bold; min-height: 56px; padding: 6px 24px; }
QLineEdit, QComboBox { min-height: 44px; }
"""


def badge_code_directory() -> Path:
    config = ROOT / "setup.json"
    try:
        with config.open(encoding="utf-8") as stream:
            settings = json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BadgeError(f"Cannot read {config}. Copy setup.example.json to setup.json and configure it: {exc}") from exc
    if not isinstance(settings, dict):
        raise BadgeError(f"{config} must contain a JSON object with badge_code_directory.")
    directory = settings.get("badge_code_directory")
    if not isinstance(directory, str) or not directory.strip():
        raise BadgeError(f"Set badge_code_directory to a non-empty directory path in {config}.")
    try:
        source = (ROOT / directory).resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise BadgeError(f"Cannot access badge code directory {directory!r} in {config}: {exc}") from exc
    if not source.is_dir():
        raise BadgeError(f"Badge code directory is not a directory: {source}")
    return source


class CheckInWindow(QMainWindow):
    def __init__(self, camera_index: int = 0) -> None:
        super().__init__()
        self.camera_index = camera_index
        self.setWindowTitle("Conference Badge Check-in")
        self.resize(1000, 800)
        self.setStyleSheet(STYLE)
        self.attendees: list[Attendee] = []
        self.csv_loaded = False
        self.log_failed = False
        self.attendee = Attendee()
        self.badge: Badge | None = None
        self.camera = None
        self.detector = cv2.QRCodeDetector()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.read_frame)
        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        self.make_scan_page()
        self.make_not_found_page()
        self.make_badge_page()
        self.make_edit_page()
        self.make_success_page()
        self.pages.setCurrentWidget(self.scan_page)
        csv_files = list((ROOT / "database").glob("*.csv"))
        if len(csv_files) == 1:
            self.load_csv(csv_files[0])
        self.log("app_started", details="" if self.csv_loaded else "attendee list not loaded")
        try:
            badge_code_directory()
        except BadgeError as exc:
            QMessageBox.critical(
                self, "Badge code configuration",
                f"{exc}\n\nNormal badge updates can continue, but restores need a valid directory.",
            )
        self.schedule_camera()

    def log(self, event: str, attendee: Attendee | None = None, details: str = "") -> None:
        attendee = attendee or Attendee()
        try:
            record(ROOT / "logs" / "usage.csv", event, attendee.first_name, attendee.last_name, details)
        except OSError as exc:
            # Check-in carries on; warn once until logging works again.
            if not self.log_failed:
                self.log_failed = True
                QMessageBox.warning(
                    self, "Usage log not saved",
                    f"Check-in still works, but usage is not being recorded. Close usage.csv if it is open.\n\n{exc}",
                )
            return
        self.log_failed = False

    def page(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        heading = QLabel(title)
        heading.setStyleSheet("font-size: 36px; font-weight: bold;")
        layout.addWidget(heading)
        self.pages.addWidget(widget)
        return widget, layout

    @staticmethod
    def button(text: str, action) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(action)
        return button

    @staticmethod
    def text_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    def make_scan_page(self) -> None:
        self.scan_page, layout = self.page("Scan attendee registration")
        self.camera_label = QLabel("Starting camera...")
        self.camera_label.setWordWrap(True)
        self.camera_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_label.setMinimumSize(480, 300)
        layout.addWidget(self.camera_label, 1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.button("Start camera", self.start_camera))
        buttons.addWidget(self.button("Stop camera", self.stop_camera))
        buttons.addWidget(self.button("Manual Loading", self.manual_loading))
        layout.addLayout(buttons)

    def make_not_found_page(self) -> None:
        self.not_found_page, layout = self.page("REGISTRATION NOT FOUND")
        warning = self.text_label(
            "No matching registration was found. Check the name or confirmation number, or use Manual Loading."
        )
        warning.setStyleSheet("font-size: 30px; color: #b00020; font-weight: bold;")
        layout.addWidget(warning)
        layout.addStretch()
        layout.addWidget(self.button("Manual Loading", self.manual_loading))
        layout.addWidget(self.button("Back to scanning", self.back_to_scan))

    def make_badge_page(self) -> None:
        self.badge_page, layout = self.page("Connect the badge")
        self.found_label = self.text_label("")
        # Names come from the CSV, so never interpret them as rich text.
        self.found_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.found_label)
        layout.addWidget(self.text_label("Connect exactly one badge. Its drive must be named CIRCUITPY."))
        layout.addStretch()
        layout.addWidget(self.button("Detect badge and continue", self.detect_badge))
        layout.addWidget(self.button("Back to scanning", self.back_to_scan))

    def make_edit_page(self) -> None:
        self.edit_page, layout = self.page("Confirm attendee details")
        form = QFormLayout()
        self.fields: dict[str, QLineEdit] = {}
        for key, label in (
            ("first_name", "First name"), ("last_name", "Last name"),
            ("email", "Registration email"), ("company", "Company"), ("title", "Title"),
        ):
            field = QLineEdit()
            self.fields[key] = field
            form.addRow(label, field)
        self.permission = QComboBox()
        self.permission.addItems(["Select permission", "Yes", "No"])
        form.addRow("Permission to share contact", self.permission)
        self.fields["contact"] = QLineEdit()
        form.addRow("LinkedIn URL or secondary email", self.fields["contact"])
        layout.addLayout(form)
        layout.addStretch()
        layout.addWidget(self.button("Confirm and update badge", self.update_badge))
        layout.addWidget(self.button("Back", lambda: self.pages.setCurrentWidget(self.badge_page)))

    def make_success_page(self) -> None:
        self.success_page, layout = self.page("Badge updated")
        layout.addWidget(self.text_label(
            "The badge file was written and verified. Check the badge itself before handing it to the attendee."
        ))
        self.eject_label = self.text_label("")
        self.eject_label.setStyleSheet("font-size: 28px; font-weight: bold;")
        layout.addWidget(self.eject_label)
        layout.addStretch()
        layout.addWidget(self.button("Start next check-in", self.back_to_scan))

    def eject_updated_badge(self) -> None:
        if self.badge is None:
            return
        try:
            eject_badge(self.badge)
        except (BadgeError, OSError) as exc:
            self.log("eject_failed", self.attendee, str(exc))
            self.eject_label.setText(
                f"Could not eject the badge: {exc}\nEject the CIRCUITPY drive manually before unplugging."
            )
            return
        self.badge = None
        self.eject_label.setText("The badge was ejected. You can unplug it now.")

    def load_csv(self, path: Path) -> None:
        try:
            attendees = load_attendees(path)
        except (OSError, UnicodeError, ValueError, csv.Error) as exc:
            self.csv_loaded = False
            self.attendees = []
            QMessageBox.critical(self, "Cannot load attendee list", str(exc))
            return
        self.attendees = attendees
        self.csv_loaded = True

    def schedule_camera(self) -> None:
        # Let the scan page appear first, because opening a webcam can take a while.
        self.camera_label.setText("Starting camera...")
        QTimer.singleShot(0, self.start_camera)

    def start_camera(self) -> None:
        if (self.camera is not None or self.pages.currentWidget() is not self.scan_page
                or QApplication.activeModalWidget() is not None):
            return
        if not self.csv_loaded:
            self.camera_label.setText(NO_DATABASE)
            return
        try:
            self.camera = cv2.VideoCapture(self.camera_index)
        except cv2.error as exc:
            QMessageBox.warning(self, "Camera unavailable", f"Could not open the webcam: {exc}")
            return
        if not self.camera.isOpened():
            self.stop_camera()
            QMessageBox.warning(
                self, "Camera unavailable",
                f"Could not open webcam {self.camera_index}. Check permissions or use Manual Loading.",
            )
            return
        self.timer.start(50)

    def stop_camera(self) -> None:
        self.timer.stop()
        if self.camera is not None:
            self.camera.release()
            self.camera = None
        self.camera_label.clear()
        self.camera_label.setText("Camera stopped.")

    def read_frame(self) -> None:
        if self.camera is None:
            return
        try:
            ok, frame = self.camera.read()
            if ok:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        except cv2.error as exc:
            self.stop_camera()
            QMessageBox.warning(self, "Camera error", f"Could not read the webcam: {exc}")
            return
        if not ok:
            self.stop_camera()
            QMessageBox.warning(self, "Camera error", "Could not read the webcam. Retry or use Manual Loading.")
            return
        height, width, channels = rgb.shape
        image = QImage(rgb.data, width, height, channels * width, QImage.Format.Format_RGB888).copy()
        self.camera_label.setPixmap(QPixmap.fromImage(image).scaled(
            self.camera_label.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))
        try:
            value, _, _ = self.detector.detectAndDecode(frame)
        except (cv2.error, UnicodeDecodeError) as exc:
            self.stop_camera()
            QMessageBox.warning(self, "QR scanner error", f"Could not scan the image: {exc}")
            return
        if value:
            self.stop_camera()
            self.lookup(value, scanned=True)

    def ask_admin_keyword(self) -> bool:
        keyword, accepted = QInputDialog.getText(
            self, "Staff only", "Enter the admin password:", QLineEdit.EchoMode.Password
        )
        if not accepted:
            return False
        if not is_admin_keyword(keyword):
            self.log("manual_loading_wrong_password")
            QMessageBox.warning(self, "Staff only", "Incorrect password.")
            return False
        self.log("manual_loading_unlocked")
        return True

    def manual_loading(self) -> None:
        self.stop_camera()
        if self.ask_admin_keyword():
            self.choose_manual_entry()
        if self.pages.currentWidget() is self.scan_page:
            self.schedule_camera()

    def choose_manual_entry(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Manual Loading")
        layout = QVBoxLayout(dialog)
        layout.addWidget(self.text_label(
            "Look up a registered attendee by all or part of a name or confirmation number, "
            "or enter details without a registration."
        ))
        name = QLineEdit()
        name.setPlaceholderText("Name or confirmation number")
        layout.addWidget(name)
        search = self.button("Search registrations", lambda: dialog.done(1))
        manual = self.button("Enter details without registration", lambda: dialog.done(2))
        layout.addWidget(search)
        layout.addWidget(manual)
        layout.addWidget(self.button("Cancel", dialog.reject))
        result = dialog.exec()
        if result == 1:
            if not self.csv_loaded:
                QMessageBox.warning(self, "Attendee list unavailable", NO_DATABASE)
                self.back_to_scan()
            elif not name.text().strip():
                QMessageBox.warning(self, "Search text required", "Enter a name or confirmation number to search.")
            else:
                self.lookup(name.text())
        elif result == 2:
            self.log("manual_entry_started")
            self.begin_attendee(Attendee(), False)

    def lookup(self, name: str, scanned: bool = False) -> None:
        matches = find_attendees(self.attendees, name, scanned)
        method = "QR scan" if scanned else "manual search"
        if not matches:
            # The searched text is not logged: an unknown QR code could contain anything.
            self.log("registration_not_found", details=method)
            self.pages.setCurrentWidget(self.not_found_page)
            return
        if len(matches) > 1:
            dialog = QDialog(self)
            dialog.setWindowTitle("Choose matching registration")
            layout = QVBoxLayout(dialog)
            layout.addWidget(self.text_label("Multiple registrations match. Choose the correct attendee."))
            choices = QComboBox()
            for attendee in matches:
                choices.addItem(
                    f"{attendee.first_name} | {attendee.last_name} | {attendee.company}"
                    f" | {attendee.confirmation_number}"
                )
            layout.addWidget(choices)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self.back_to_scan()
                return
            attendee = matches[choices.currentIndex()]
        else:
            attendee = matches[0]
        self.log("registration_found", attendee, method)
        self.begin_attendee(attendee, True)

    def begin_attendee(self, attendee: Attendee, found: bool) -> None:
        self.attendee = attendee
        self.badge = None
        self.found_label.setText(
            f"Registration found: {attendee.first_name} {attendee.last_name}\nConnect the attendee's badge."
            if found else "Manual entry selected; no registration match was required."
        )
        self.pages.setCurrentWidget(self.badge_page)

    def detect_badge(self) -> None:
        try:
            self.badge = require_badge()
        except BadgeError as exc:
            QMessageBox.warning(self, "Badge not ready", str(exc))
            return
        for key, field in self.fields.items():
            field.setText(getattr(self.attendee, key))
        permission = self.attendee.permission.strip().casefold()
        self.permission.setCurrentIndex({"yes": 1, "no": 2}.get(permission, 0))
        self.pages.setCurrentWidget(self.edit_page)

    def update_badge(self) -> None:
        attendee = Attendee(
            **{key: field.text() for key, field in self.fields.items()},
            permission=self.permission.currentText() if self.permission.currentIndex() else "",
        )
        restored = False
        try:
            values = badge_values(attendee)
            if self.badge is None:
                raise BadgeError("No badge selected. Go back and detect the badge.")
            require_badge(self.badge)
            try:
                personalized_code(read_badge_code(self.badge), values)
            except MissingBadgeCode as exc:
                source = badge_code_directory()
                choice = QMessageBox.warning(
                    self, "Default badge code not loaded",
                    f"{exc}\n\nLoad badge code from {source}? This will ERASE ALL FILES on the badge "
                    "and replace them with the configured code. This cannot be undone.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if choice != QMessageBox.StandardButton.Yes:
                    return
                restore_badge(self.badge, source, values)
                restored = True
            else:
                write_badge(self.badge, values)
        except (ValueError, BadgeError, OSError) as exc:
            self.log("badge_update_failed", attendee, str(exc))
            QMessageBox.critical(self, "Badge update failed", str(exc))
            return
        self.attendee = attendee
        self.log("badge_updated", attendee, "default code restored" if restored else "")
        self.eject_label.setText("Ejecting the badge...")
        self.pages.setCurrentWidget(self.success_page)
        QTimer.singleShot(100, self.eject_updated_badge)

    def back_to_scan(self) -> None:
        self.stop_camera()
        self.badge = None
        self.attendee = Attendee()
        self.pages.setCurrentWidget(self.scan_page)
        self.schedule_camera()

    def closeEvent(self, event) -> None:
        self.stop_camera()
        self.log("app_closed")
        super().closeEvent(event)


def camera_number(text: str) -> int:
    number = int(text)
    if number < 0:
        raise argparse.ArgumentTypeError("the camera number cannot be negative")
    return number


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m badge_setup")
    parser.add_argument("--camera", type=camera_number, default=0, help="webcam number to use (default: 0)")
    args = parser.parse_args()
    app = QApplication(sys.argv)
    window = CheckInWindow(args.camera)
    window.show()
    return app.exec()

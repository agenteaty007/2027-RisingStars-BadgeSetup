# Conference Badge Check-in

An offline Python desktop application for finding attendees in a local CSV and
personalizing a CircuitPython badge. Windows is the primary target; macOS and
Linux are also supported.

## Setup

Install a Python version supported by both PySide6 and OpenCV, then create a
virtual environment and install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m badge_setup
```

On macOS or Linux, use `python3 -m venv .venv`, activate with
`source .venv/bin/activate`, then run the same pip and application commands.
Linux requires `lsblk` and a desktop environment supported by Qt. Grant camera
access when prompted. The badge must be mounted, writable, and labeled
`CIRCUITPY`; macOS uses `diskutil` for volume detection.

### Badge code for restores

Copy `setup.example.json` to `setup.json` in this folder and set
`badge_code_directory` to the directory containing the badge's `code.py` and
all other files to install. Its `code.py` must define `first_name`, `last_name`,
`title`, `organization`, `qr_first_name`, `qr_last_name`, `qr_email`, and
`qr_linkedin_url` exactly once as top-level string assignments within the
first 100 lines. The directory can be in a separate repository. For example:

```json
{"badge_code_directory": "C:\\Users\\you\\badge-code"}
```

On macOS or Linux, use a path such as
`{"badge_code_directory": "/home/you/badge-code"}`. Relative paths are
resolved from the directory containing `setup.json`. Use double backslashes
for Windows paths in JSON. The local `setup.json` is excluded from Git.
The app checks it at launch and shows an error if it is missing or invalid.
Normal updates can still continue. The app reads it again whenever a restore
is needed, so changing the path does not require restarting the app.

The selected directory is copied as-is, including hidden files, except `.git`
files and directories at any depth. Choose a directory containing only files
intended for the badge. The app does not clone or update the repository.

## Desktop icon

After setup, run this once with the same Python or virtual environment:

```powershell
python create_shortcut.py              # add --camera 1 to use another webcam
```

Double-click **Badge Check-in** on the desktop to start the app. Run the script
again after moving this folder, rebuilding the virtual environment, or changing
the camera number. If the icon does nothing, run `python -m badge_setup` in a
terminal to see the error. On macOS the icon also opens a Terminal window; on
Linux you may need to right-click it and choose **Allow Launching**.

## Check-in

With more than one webcam, the app uses number 0 unless you choose another at
startup, for example:

```powershell
python -m badge_setup --camera 1
```

The operating system assigns these numbers, so check the picture after
replugging a camera or restarting.

The app loads the attendee list from the single CSV in `database`. CSV files are
excluded from Git for privacy, so after cloning, copy the list into the
`database` folder. Keep exactly
one CSV there, with the supplied column names; attendees cannot choose another
from the app. The camera starts automatically on the scan page.
Scan a QR code containing the attendee's confirmation number, or use
**Manual Loading** to search or enter details without a registration. The
search accepts all or part of a name (`First Last` or `First, Last`) or of a
confirmation number; a QR code must match the whole number. **Manual Loading**
is for staff and asks for the admin password each time. It only deters casual
use: anyone who can edit the code can bypass it. If several records match,
choose the correct one. A single match is selected directly, so check the name
shown on the next page.

Connect one badge, confirm or edit the attendee information, and update it.
Edits are for that badge only and never change the CSV. Contact sharing must be
explicitly set to Yes or No. When Yes, the LinkedIn URL or secondary email is
used; when blank, the registration email is used. When No, both contact
variables are set to empty strings. At each update, the QR first and last names
are set to the confirmed attendee names, normally from the CSV, regardless of
the contact-sharing choice. Changing `first_name` or `last_name` directly in
the badge code later does not change the separate QR name variables.

**Important:** The application does not change the badge's QR rendering logic.
The previously bundled badge code displayed a hard-coded personal QR code
instead of using these contact variables. External badge code may do the same
or otherwise ignore the variables, even when permission is set to No. Review
and test that code separately before relying on this permission.

The app only changes a drive whose name is exactly `CIRCUITPY` and that contains
`boot_out.txt`, the file CircuitPython writes when a board boots. It re-checks
both before every write, delete, and copy. If `boot_out.txt` is missing, unplug
the badge and plug it back in.

If the badge code or required variables are missing, the app offers to restore
the configured badge code. **Restoring erases every file on the badge**, including hidden
files, before copying the configured code (`boot_out.txt` is overwritten rather than
erased); cancel if the badge contains anything to
keep. A disconnected device, permissions error, or other failure may leave the
badge partially restored. Keep a separate backup and retry only after checking
the badge.

The new `code.py` is written to a temporary file, checked, and then swapped in,
so a failed write does not leave a half-written file. After a successful update
the app ejects the drive; if it reports that it could not, eject it manually
before unplugging the badge. On Linux, ejecting needs `findmnt` and `udisksctl`.

The app verifies the written file, not the physical badge display. Before use,
test scanning, reconnecting, restoring, and display behavior on real hardware.
Protect attendee CSV files and use only fictional data in test fixtures.

## Usage log

Usage is recorded in `logs/usage.csv`, which opens in Excel. Each row has the
local date and time with its UTC offset, the event (app start and close,
registration found or not found, manual loading, badge updates and failures),
and the attendee's first and last name where known. Email, company, title,
contact details, and passwords are not recorded. The log still contains
personal data, so it is excluded from Git; delete it when no longer needed.
Close it in Excel while the app is running, or new events cannot be saved.

## Tests

Run `python -m unittest discover -s tests -v`. Tests use temporary directories and
mock badge detection; they do not write to a connected badge.

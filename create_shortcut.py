"""Create a desktop icon that launches the check-in app.

Run this with the same Python (or virtual environment) used to install the app.
"""

import argparse
import importlib.util
import os
import shlex
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
NAME = "Badge Check-in"
# Values are passed as environment variables so that paths never need quoting.
WINDOWS_SCRIPT = """
$ErrorActionPreference = 'Stop'
$folder = $env:BADGE_FOLDER
if (-not $folder) { $folder = [Environment]::GetFolderPath('Desktop') }
$path = Join-Path $folder ($env:BADGE_NAME + '.lnk')
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$link.TargetPath = $env:BADGE_PYTHON
$link.Arguments = $env:BADGE_ARGUMENTS
$link.WorkingDirectory = $env:BADGE_ROOT
$link.Save()
Write-Output $path
"""


def _desktop_entry_quote(value: str) -> str:
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    # The file format unescapes backslashes once before the command is parsed.
    return '"' + value.replace("\\", "\\\\").replace("%", "%%") + '"'


def launcher_text(platform: str, python: str, root: Path, camera: int) -> str:
    command = [python, "-m", "badge_setup", "--camera", str(camera)]
    if platform == "darwin":
        return f"#!/bin/sh\ncd {shlex.quote(str(root))} && exec {shlex.join(command)}\n"
    return (
        "[Desktop Entry]\nType=Application\n"
        f"Name={NAME}\n"
        f"Exec={' '.join(map(_desktop_entry_quote, command))}\n"
        f"Path={str(root)}\n"
        "Terminal=false\n"
    )


def create_shortcut(camera: int = 0, folder: Path | None = None) -> Path:
    if sys.platform == "win32":
        # pythonw starts the app without a console window.
        python = Path(sys.executable).with_name("pythonw.exe")
        if not python.is_file():
            raise FileNotFoundError(f"Could not find {python}")
        environment = dict(
            os.environ, BADGE_FOLDER=str(folder or ""), BADGE_NAME=NAME, BADGE_PYTHON=str(python),
            BADGE_ARGUMENTS=f"-m badge_setup --camera {camera}", BADGE_ROOT=str(ROOT),
        )
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + WINDOWS_SCRIPT],
            env=environment, encoding="utf-8",
        )
        return Path(output.strip())

    if folder is None:
        folder = Path.home() / "Desktop"
        if sys.platform != "darwin":
            try:
                folder = Path(subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True).strip())
            except FileNotFoundError:
                pass
    path = folder / (f"{NAME}.command" if sys.platform == "darwin" else "badge-checkin.desktop")
    path.write_text(launcher_text(sys.platform, sys.executable, ROOT, camera), encoding="utf-8")
    path.chmod(0o755)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--camera", type=int, default=0, help="webcam number to use (default: 0)")
    args = parser.parse_args()
    if args.camera < 0:
        parser.error("the camera number cannot be negative")
    if not all(importlib.util.find_spec(module) for module in ("PySide6", "cv2")):
        parser.error("this Python does not have the app's requirements installed")
    print(f"Created {create_shortcut(args.camera)}")


if __name__ == "__main__":
    main()

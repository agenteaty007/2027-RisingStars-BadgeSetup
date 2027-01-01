"""Safely personalize and restore a CircuitPython badge."""

import ast
import ctypes
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


VARIABLES = frozenset({
    "first_name", "last_name", "title", "organization",
    "qr_first_name", "qr_last_name", "qr_email", "qr_linkedin_url"
})
BOOT_FILE = "boot_out.txt"  # written by CircuitPython when the board boots


class BadgeError(Exception):
    pass


class MissingBadgeCode(BadgeError):
    pass


@dataclass(frozen=True)
class Badge:
    path: Path
    identity: str


def _run(*args: str) -> bytes:
    try:
        return subprocess.check_output(args, stderr=subprocess.PIPE)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise BadgeError(f"Could not run {args[0]}: {exc}") from exc


def find_badges() -> list[Badge]:
    badges = []
    if sys.platform == "win32":
        kernel = ctypes.windll.kernel32
        drives = kernel.GetLogicalDrives()
        if not drives:
            raise BadgeError("Could not enumerate Windows drives.")
        for index in range(26):
            if not drives & (1 << index):
                continue
            root = f"{chr(65 + index)}:\\"
            label = ctypes.create_unicode_buffer(256)
            serial = ctypes.c_uint()
            if kernel.GetVolumeInformationW(root, label, len(label), ctypes.byref(serial), None, None, None, 0):
                if label.value == "CIRCUITPY":
                    badges.append(Badge(Path(root), f"{root}:{serial.value}"))
    elif sys.platform == "darwin":
        volumes = Path("/Volumes")
        for path in volumes.iterdir():
            if path.is_symlink() or not os.path.ismount(path):
                continue
            try:
                info = plistlib.loads(_run("diskutil", "info", "-plist", str(path)))
            except (BadgeError, ValueError, plistlib.InvalidFileException) as exc:
                raise BadgeError(f"Could not inspect volume {path}: {exc}") from exc
            if info.get("VolumeName") == "CIRCUITPY":
                identity = info.get("VolumeUUID") or info.get("DeviceIdentifier")
                if not identity:
                    raise BadgeError(f"Could not identify volume {path}.")
                badges.append(Badge(path, str(identity)))
    elif sys.platform.startswith("linux"):
        try:
            devices = json.loads(_run("lsblk", "--json", "--output", "NAME,LABEL,UUID,MOUNTPOINTS"))["blockdevices"]
        except (ValueError, KeyError) as exc:
            raise BadgeError("Could not parse mounted volume information from lsblk.") from exc

        def visit(items: list) -> None:
            for item in items:
                if item.get("label") == "CIRCUITPY":
                    identity = item.get("uuid") or item.get("name")
                    if not identity:
                        raise BadgeError("Could not identify a CIRCUITPY volume.")
                    for mount in item.get("mountpoints") or []:
                        if mount:
                            badges.append(Badge(Path(mount), str(identity)))
                visit(item.get("children") or [])

        visit(devices)
    else:
        raise BadgeError(f"Unsupported operating system: {sys.platform}")
    return badges


def require_badge(expected: Badge | None = None) -> Badge:
    badges = find_badges()
    if not badges:
        raise BadgeError("No CIRCUITPY badge detected. Connect one badge and retry.")
    if len(badges) != 1:
        raise BadgeError("Multiple CIRCUITPY volumes detected. Disconnect all but one badge and retry.")
    if expected is not None and badges[0] != expected:
        raise BadgeError("The badge changed or was disconnected. Retry with one connected badge.")
    marker = badges[0].path / BOOT_FILE
    if _is_link(marker) or not marker.is_file():
        raise BadgeError(
            f"The CIRCUITPY drive has no {BOOT_FILE}, so it was not recognized as a CircuitPython badge. "
            "Unplug the badge, plug it back in, and retry."
        )
    return badges[0]


def personalized_code(content: bytes, values: dict[str, str]) -> bytes:
    if set(values) != VARIABLES or any(not isinstance(value, str) for value in values.values()):
        raise BadgeError("Invalid badge personalization values.")
    try:
        text = content.decode("utf-8")
        tree = ast.parse(text)
    except (UnicodeError, SyntaxError) as exc:
        raise BadgeError(f"Badge code.py is not valid UTF-8 Python: {exc}") from exc

    assignments: dict[str, list[ast.AST]] = {name: [] for name in VARIABLES}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for part in ast.walk(target):
                    if isinstance(part, ast.Name) and part.id in VARIABLES:
                        assignments[part.id].append(node)
    missing = sorted(name for name, nodes in assignments.items() if not nodes)
    if missing:
        raise MissingBadgeCode("Required badge variables are missing: " + ", ".join(missing))

    lines = content.splitlines(keepends=True)
    replacements = []
    for name, nodes in assignments.items():
        node = nodes[0]
        if (len(nodes) != 1 or node not in tree.body or not isinstance(node, ast.Assign)
                or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)
                or node.lineno > 100 or not isinstance(node.value, ast.Constant)
                or not isinstance(node.value.value, str) or node.value.lineno != node.value.end_lineno):
            raise BadgeError(f"Badge variable {name} has an ambiguous or unsupported assignment.")
        replacements.append((node.value.lineno - 1, node.value.col_offset, node.value.end_col_offset, ascii(values[name]).encode("ascii")))
    for line, start, end, replacement in sorted(replacements, reverse=True):
        lines[line] = lines[line][:start] + replacement + lines[line][end:]
    result = b"".join(lines)
    try:
        ast.parse(result.decode("utf-8"))
    except (SyntaxError, UnicodeError) as exc:
        raise BadgeError(f"Generated badge code is invalid: {exc}") from exc
    return result


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def read_badge_code(badge: Badge) -> bytes:
    path = badge.path / "code.py"
    if _is_link(path):
        raise BadgeError("Badge code.py must not be a link.")
    try:
        return path.read_bytes()
    except FileNotFoundError as exc:
        raise MissingBadgeCode("Badge code.py is missing.") from exc
    except OSError as exc:
        raise BadgeError(f"Could not read badge code.py: {exc}") from exc


def _sync_directory(path: Path) -> None:
    if sys.platform == "win32":  # Windows cannot open a directory to sync it.
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_badge(badge: Badge, values: dict[str, str]) -> None:
    require_badge(badge)
    original = read_badge_code(badge)
    result = personalized_code(original, values)
    path = badge.path / "code.py"
    temporary = badge.path / "code.py.tmp"
    if _is_link(path) or _is_link(temporary) or read_badge_code(badge) != original:
        raise BadgeError("Badge code.py changed before writing. Retry.")
    replaced = False
    try:
        # Write a complete copy first, so a failure cannot leave code.py half written.
        require_badge(badge)
        with temporary.open("wb") as stream:
            stream.write(result)
            stream.flush()
            os.fsync(stream.fileno())
        if temporary.read_bytes() != result:
            raise BadgeError("The new code did not verify; the original code.py was not changed.")
        require_badge(badge)
        os.replace(temporary, path)
        replaced = True
        _sync_directory(badge.path)
        require_badge(badge)
        if read_badge_code(badge) != result:
            raise BadgeError("Badge code verification failed; check the badge before use.")
    except OSError as exc:
        state = "check the badge before use" if replaced else "the original code.py was not replaced"
        raise BadgeError(f"Could not write badge code.py; {state}: {exc}") from exc
    finally:
        if not replaced:
            try:
                if temporary.exists():
                    require_badge(badge)
                    temporary.unlink()
            except (OSError, BadgeError):
                pass  # Keep the original error; the next update overwrites the leftover.


def _reject_nested_mounts(directory: Path) -> None:
    # A different drive mounted inside the badge must never be touched.
    for item in directory.iterdir():
        if _is_link(item) or not item.is_dir():
            continue
        if os.path.ismount(item):
            raise BadgeError(f"Another drive is mounted inside the badge at {item}.")
        _reject_nested_mounts(item)


def _erase(badge: Badge, directory: Path) -> None:
    for item in directory.iterdir():
        # Every later change is refused without the badge's boot file, so keep it.
        if directory == badge.path and item.name.casefold() == BOOT_FILE:
            continue
        if _is_link(item) or not item.is_dir():
            require_badge(badge)
            item.unlink()
        else:
            _erase(badge, item)
            require_badge(badge)
            item.rmdir()


def _copy(badge: Badge, source: Path, directory: Path) -> None:
    for item in source.iterdir():
        if item.name == ".git":
            continue
        target = directory / item.name
        require_badge(badge)
        if item.is_dir():
            target.mkdir()
            _copy(badge, item, target)
        else:
            with item.open("rb") as reader, target.open("wb") as writer:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                os.fsync(writer.fileno())


def _eject_windows(root: Path) -> None:
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    ]
    kernel.DeviceIoControl.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    read_write, share_read_write, open_existing = 0xC0000000, 3, 3
    handle = kernel.CreateFileW(f"\\\\.\\{root.drive}", read_write, share_read_write, None, open_existing, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise BadgeError(f"Could not open drive {root.drive} to eject it.")

    def control(code: int) -> bool:
        returned = wintypes.DWORD()
        return bool(kernel.DeviceIoControl(handle, code, None, 0, None, 0, ctypes.byref(returned), None))

    lock_volume, dismount_volume, eject_media = 0x00090018, 0x00090020, 0x002D4808
    try:
        # Locking fails while another program, such as Explorer, is still reading the drive.
        for _ in range(10):
            if control(lock_volume):
                break
            time.sleep(0.5)
        else:
            raise BadgeError(f"Drive {root.drive} is in use by another program.")
        if not control(dismount_volume) or not control(eject_media):
            raise BadgeError(f"Windows could not eject drive {root.drive}.")
    finally:
        kernel.CloseHandle(handle)


def eject_badge(badge: Badge) -> None:
    require_badge(badge)
    if sys.platform == "win32":
        _eject_windows(badge.path)
    elif sys.platform == "darwin":
        _run("diskutil", "eject", str(badge.path))
    else:
        device = _run("findmnt", "-no", "SOURCE", str(badge.path)).decode().strip()
        _run("udisksctl", "unmount", "-b", device)


def restore_badge(badge: Badge, source: Path, values: dict[str, str]) -> None:
    require_badge(badge)
    source = source.resolve(strict=True)
    destination = badge.path.resolve(strict=True)
    if not source.is_dir() or source == destination or source in destination.parents or destination in source.parents:
        raise BadgeError("Default code and badge must be separate directories.")
    def fail_walk(error: OSError) -> None:
        raise error

    for root, dirs, files in os.walk(source, followlinks=False, onerror=fail_walk):
        dirs[:] = [name for name in dirs if name != ".git"]
        for name in dirs + [name for name in files if name != ".git"]:
            if _is_link(Path(root) / name):
                raise BadgeError("Default code cannot contain links.")
    try:
        personalized_code((source / "code.py").read_bytes(), values)
    except OSError as exc:
        raise BadgeError(f"Cannot read default code.py: {exc}") from exc
    require_badge(badge)
    try:
        _reject_nested_mounts(badge.path)
        _erase(badge, badge.path)
        _copy(badge, source, badge.path)
        write_badge(badge, values)
    except (OSError, BadgeError) as exc:
        raise BadgeError(f"Restore failed; the badge may be incomplete: {exc}") from exc

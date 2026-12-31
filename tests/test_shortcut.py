import shlex
import unittest
from pathlib import Path

from create_shortcut import launcher_text


class ShortcutTests(unittest.TestCase):
    def test_launchers_keep_paths_with_spaces_together(self):
        root = Path("my apps") / "badge"
        mac = launcher_text("darwin", "/opt/my python/python3", root, 1)
        self.assertEqual(
            shlex.split(mac.splitlines()[1]),
            ["cd", str(root), "&&", "exec", "/opt/my python/python3", "-m", "badge_setup", "--camera", "1"],
        )
        linux = launcher_text("linux", "/opt/my python/100%/python3", root, 1)
        self.assertIn('Exec="/opt/my python/100%%/python3" "-m" "badge_setup" "--camera" "1"\n', linux)


if __name__ == "__main__":
    unittest.main()

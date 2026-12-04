"""Tests for packaging/third_party_notices.py."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))

from third_party_notices import Package, license_texts, npm_packages, render  # noqa: E402


class LicenseFiles(unittest.TestCase):
    def test_finds_licence_files_and_folders_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ["LICENSE-MIT", "COPYING.txt", "NOTICE", "license.rs", "README.md"]:
                (root / name).write_text(name, encoding="utf-8")
            (root / "LICENSES").mkdir()
            (root / "LICENSES" / "Apache-2.0.txt").write_text("apache\r\n", encoding="utf-8")
            found = dict(license_texts(root))
        self.assertEqual(set(found), {"LICENSE-MIT", "COPYING.txt", "NOTICE", "LICENSES/Apache-2.0.txt"})
        self.assertEqual(found["LICENSES/Apache-2.0.txt"], "apache")


class Render(unittest.TestCase):
    def test_groups_identical_texts_and_lists_packages_without_one(self):
        text = render([
            Package("b", "2", "MIT", [("LICENSE", "same")]),
            Package("a", "1", "MIT", [("LICENSE.md", "same")]),
            Package("c", "3", "Apache-2.0"),
        ])
        self.assertEqual(text.count("same"), 1)
        self.assertLess(text.index("  a 1"), text.index("  b 2"))
        self.assertIn("  c 3: Apache-2.0", text)


class Npm(unittest.TestCase):
    def test_follows_runtime_dependencies_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            lock = {"packages": {
                "": {"dependencies": {"used": "1"}, "devDependencies": {"tool": "1"}},
                "node_modules/used": {"dependencies": {"nested": "1"}},
                "node_modules/used/node_modules/nested": {},
                "node_modules/nested": {},
                "node_modules/tool": {"dev": True},
            }}
            (app / "package-lock.json").write_text(json.dumps(lock), encoding="utf-8")
            for path, name in [("node_modules/used", "used"), ("node_modules/used/node_modules/nested", "nested"),
                               ("node_modules/tool", "tool")]:
                folder = app / path
                folder.mkdir(parents=True)
                (folder / "package.json").write_text(json.dumps({"name": name, "version": "1", "license": "MIT"}))
            names = sorted(p.name for p in npm_packages(app))
        self.assertEqual(names, ["nested", "used"])


if __name__ == "__main__":
    unittest.main()

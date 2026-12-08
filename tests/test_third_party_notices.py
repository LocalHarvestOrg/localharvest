"""Tests for packaging/third_party_notices.py."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))

from third_party_notices import Package, license_texts, npm_packages, python_packages, render  # noqa: E402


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


class EmbeddedPython(unittest.TestCase):
    def test_reads_the_given_site_packages_and_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "requirements.txt").write_text("used==1\n# Build only\npyinstaller==6\n", encoding="utf-8")
            site = root / "python" / "Lib" / "site-packages"
            for name, requires in [("used", "Requires-Dist: dep\nRequires-Dist: extra-only; extra == 'x'\n"), ("dep", "")]:
                info = site / f"{name}-1.dist-info"
                info.mkdir(parents=True)
                (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1\n"
                                               f"License-Expression: MIT\n{requires}", encoding="utf-8")
                (info / "LICENSE").write_text(f"{name} licence", encoding="utf-8")
                (info / "RECORD").write_text(f"{name}-1.dist-info/METADATA,,\n{name}-1.dist-info/LICENSE,,\n",
                                             encoding="utf-8")
            (root / "python" / "LICENSE.txt").write_text("PSF", encoding="utf-8")
            packages = python_packages(root / "requirements.txt", site_packages=site,
                                       embedded_python=("3.14.10", root / "python"))
        found = {p.name: (p.version, [text for _, text in p.texts]) for p in packages}
        self.assertEqual(found, {"used": ("1", ["used licence"]), "dep": ("1", ["dep licence"]),
                                 "Python": ("3.14.10", ["PSF"])})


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

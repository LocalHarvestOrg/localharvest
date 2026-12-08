"""Writes the licence texts of everything the installers contain.

    python packaging/third_party_notices.py <output file>

MIT, BSD and similar licences ask that their text travels with the software, so
build_sidecar.sh runs this with the sidecar's Python and puts the result next to
the sidecar. It covers:

- the Python packages in the sidecar and Python itself, plus PyInstaller's
  bootloader where the sidecar is frozen (on Windows it is an embedded Python
  instead, see embed_python.py, which calls `python_packages` with its folders);
- the npm packages reachable from app/package.json's dependencies, and the
  dev packages whose content ends up in the interface (BUNDLED_DEV_PACKAGES);
- the Rust crates compiled into the app on this platform.

Packages with the same licence texts are grouped, which keeps the file readable.
"""

import argparse
import importlib.metadata
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "app"

# Compile-time icon set: its SVGs are copied into the interface's JavaScript
BUNDLED_DEV_PACKAGES = ["@iconify-json/ph"]
# Build tools: requirements_sidecar.txt lists them, but only the bootloader ships
PYTHON_BUILD_ONLY = {"pyinstaller", "pyinstaller-hooks-contrib"}

LICENSE_FILE = re.compile(r"^(un)?licen[cs]e|^copying|^copyright|^notice", re.IGNORECASE)
NOT_LICENSE_SUFFIXES = {".rs", ".js", ".mjs", ".cjs", ".ts", ".py", ".json", ".toml", ".html", ".map"}
LICENSE_DIRS = {"licenses", "licences"}


@dataclass
class Package:
    name: str
    version: str
    declared: Optional[str] = None
    texts: List[Tuple[str, str]] = field(default_factory=list)  # (file name, content)


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8", "replace").replace("\r\n", "\n").strip()


def is_license_file(path: Path) -> bool:
    return bool(LICENSE_FILE.match(path.name)) and path.suffix.lower() not in NOT_LICENSE_SUFFIXES


def license_texts(folder: Path) -> List[Tuple[str, str]]:
    """The licence files at the top of a package, and in a licenses/ folder there."""
    found: List[Path] = []
    for entry in sorted(folder.iterdir()):
        if entry.is_file() and is_license_file(entry):
            found.append(entry)
        elif entry.is_dir() and entry.name.lower() in LICENSE_DIRS:
            found.extend(sorted(p for p in entry.rglob("*") if p.is_file()))
    return [(p.relative_to(folder).as_posix(), read_text(p)) for p in found]


def render(packages: Iterable[Package]) -> str:
    """The notices file: one section per distinct set of licence texts."""
    groups: Dict[Tuple[str, ...], List[Package]] = {}
    without_text: List[Package] = []
    for package in sorted(packages, key=lambda p: (p.name.lower(), p.version)):
        if package.texts:
            key = tuple(sorted({text for _, text in package.texts}))
            groups.setdefault(key, []).append(package)
        else:
            without_text.append(package)

    rule = "=" * 78
    parts = [
        "LocalHarvest includes the third-party software listed below. Each part is\n"
        "used under the licence shown with it.",
    ]
    for texts, members in sorted(groups.items(), key=lambda item: item[1][0].name.lower()):
        names = "\n".join(f"  {p.name} {p.version}" for p in members)
        body = "\n\n".join(texts)
        parts.append(f"{rule}\n{names}\n{rule}\n\n{body}")
    if without_text:
        names = "\n".join(f"  {p.name} {p.version}: {p.declared or 'no licence declared'}" for p in without_text)
        parts.append(f"{rule}\nPackages that declare a licence but include no licence file\n{rule}\n\n{names}")
    return "\n\n\n".join(parts) + "\n"


# Python


def _declared_python_license(meta) -> Optional[str]:
    text = meta.get("License-Expression") or (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 80:
        return text
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier", []) if c.startswith("License ::")]
    return ", ".join(classifiers) or None


def _python_package(dist) -> Package:
    texts = []
    for file in dist.files or []:
        parts = file.parts
        if not parts or not parts[0].endswith(".dist-info"):
            continue
        in_license_dir = len(parts) > 2 and parts[1].lower() in LICENSE_DIRS
        if in_license_dir or (len(parts) == 2 and is_license_file(Path(parts[1]))):
            path = Path(dist.locate_file(file))
            if path.is_file():
                texts.append(("/".join(parts[1:]), read_text(path)))
    return Package(dist.metadata["Name"], dist.version, _declared_python_license(dist.metadata), texts)


def _requirement_name(line: str) -> str:
    return re.match(r"[A-Za-z0-9._-]+", line.strip()).group(0).lower().replace("_", "-")


def python_packages(requirements: Path = REPO / "packaging" / "requirements_sidecar.txt",
                    site_packages: Optional[Path] = None,
                    embedded_python: Optional[Tuple[str, Path]] = None) -> List[Package]:
    """The sidecar's packages, read from this Python's environment, or from
    `site_packages` with `embedded_python` = (its version, its folder)."""
    lines = [line.strip() for line in requirements.read_text(encoding="utf-8").splitlines()]
    pinned = [_requirement_name(line) for line in lines if line and not line.startswith("#")]
    queue = [name for name in pinned if name not in PYTHON_BUILD_ONLY]
    seen: Set[str] = set()
    packages: List[Package] = []
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        seen.add(name)
        if site_packages:
            dist = next(iter(importlib.metadata.distributions(name=name, path=[str(site_packages)])), None)
        else:
            try:
                dist = importlib.metadata.distribution(name)
            except importlib.metadata.PackageNotFoundError:
                dist = None
        if dist is None:
            continue  # a dependency for another platform
        packages.append(_python_package(dist))
        for requirement in dist.requires or []:
            requirement_name, _, marker = requirement.partition(";")
            if "extra ==" not in marker:
                queue.append(_requirement_name(requirement_name))
    if embedded_python:
        version, base = embedded_python
        candidates: Tuple[Path, ...] = (base / "LICENSE.txt",)
    else:
        try:
            packages.append(_python_package(importlib.metadata.distribution("pyinstaller")))
        except importlib.metadata.PackageNotFoundError:
            pass  # outside the build environment
        version = ".".join(str(n) for n in sys.version_info[:3])
        base = Path(sys.base_prefix)
        candidates = (base / "LICENSE.txt", base / "lib" / f"python{sys.version_info[0]}.{sys.version_info[1]}" / "LICENSE.txt")
    for candidate in candidates:
        if candidate.is_file():
            packages.append(Package("Python", version, "PSF-2.0", [("LICENSE.txt", read_text(candidate))]))
            break
    else:
        packages.append(Package("Python", version, "PSF-2.0"))
    return packages


# npm


def _resolve_npm(lock: Dict[str, dict], parent: str, name: str) -> Optional[str]:
    """Where Node would find `name` from the package at `parent`."""
    base = parent
    while True:
        candidate = f"{base}/node_modules/{name}" if base else f"node_modules/{name}"
        if candidate in lock:
            return candidate
        if not base:
            return None
        base = base.rpartition("/node_modules/")[0] if "/node_modules/" in base else ""


def npm_packages(app: Path = APP) -> List[Package]:
    lock = json.loads((app / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    queue = [p for p in (_resolve_npm(lock, "", n) for n in [*lock[""].get("dependencies", {}), *BUNDLED_DEV_PACKAGES]) if p]
    seen: Set[str] = set()
    packages: List[Package] = []
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        info = lock[path]
        optional_peers = {n for n, meta in info.get("peerDependenciesMeta", {}).items() if meta.get("optional")}
        peers = [n for n in info.get("peerDependencies", {}) if n not in optional_peers]
        for name in [*info.get("dependencies", {}), *info.get("optionalDependencies", {}), *peers]:
            resolved = _resolve_npm(lock, path, name)
            if resolved:
                queue.append(resolved)
        folder = app / path
        if not folder.is_dir():
            continue  # an optional package for another platform
        manifest = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        declared = manifest.get("license")
        if isinstance(declared, dict):
            declared = declared.get("type")
        name = manifest.get("name") or path.rpartition("node_modules/")[2]
        packages.append(Package(name, manifest.get("version", "?"), declared, license_texts(folder)))
    return packages


# Rust


def cargo_packages(app: Path = APP) -> List[Package]:
    rustc = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    host = re.search(r"^host: (.+)$", rustc, re.MULTILINE).group(1)
    output = subprocess.run(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", host,
         "--manifest-path", str(app / "src-tauri" / "Cargo.toml")],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    meta = json.loads(output)
    by_id = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}
    root = meta["resolve"]["root"]
    queue = [root]
    seen: Set[str] = set()
    packages: List[Package] = []
    while queue:
        package_id = queue.pop()
        if package_id in seen:
            continue
        seen.add(package_id)
        for dep in nodes[package_id]["deps"]:
            if any(kind["kind"] is None for kind in dep["dep_kinds"]):
                queue.append(dep["pkg"])
        if package_id == root:
            continue
        crate = by_id[package_id]
        folder = Path(crate["manifest_path"]).parent
        texts = license_texts(folder)
        if crate.get("license_file"):
            path = folder / crate["license_file"]
            if path.is_file() and crate["license_file"] not in {name for name, _ in texts}:
                texts.append((crate["license_file"], read_text(path)))
        packages.append(Package(crate["name"], crate["version"], crate.get("license"), texts))
    return packages


def write(output: Path, python: List[Package]) -> None:
    packages = [*python, *npm_packages(), *cargo_packages()]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render(packages), encoding="utf-8", newline="\n")
    missing = sorted(f"{p.name} {p.version}" for p in packages if not p.texts)
    print(f"{output}: {len(packages)} packages, {len(missing)} without a licence file")
    for name in missing:
        print(f"  no licence file: {name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write(args.output, python_packages())
    return 0


if __name__ == "__main__":
    sys.exit(main())

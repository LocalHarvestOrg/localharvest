"""Lay out the Windows sidecar: Python's official embeddable package, with the
sidecar's packages and table_extract installed next to it.

    python packaging/embed_python.py <sidecar folder>

Why not PyInstaller on Windows: its table-extract.exe is a program that exists
only in our build, unsigned, so Defender's attack surface reduction rule
"Block executable files from running unless they meet a prevalence, age, or
trusted list criterion" stops it on managed computers ("Access is denied" when
the app starts it). python.exe from python.org is signed by the Python Software
Foundation and runs on millions of computers, so the app starts
`python\\python.exe -X utf8 -m table_extract serve` instead (sidecar.rs).

The result, in <sidecar folder>:

    python\\                      the embeddable package, untouched but for its ._pth file
    python\\Lib\\site-packages\\    packaging/requirements_sidecar.txt (Windows wheels) and table_extract
    THIRD_PARTY_NOTICES.txt

Wheels are fetched for Windows whatever the OS this runs on, so the layout can
be checked on a Mac or Linux. Compiling the .pyc files and checking that
python.exe starts need Windows: build_sidecar.sh does both there.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from third_party_notices import python_packages, write

REPO = Path(__file__).resolve().parents[1]

# python.org builds Windows packages for bugfix releases only (3.12 and 3.13
# now get security fixes as source), so this pins a series that still gets them
# rather than following .python-version. Digest: python.org's download page.
PYTHON_VERSION = "3.14.10"
PYTHON_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_TAG = "".join(PYTHON_VERSION.split(".")[:2])  # 314

REQUIREMENTS = REPO / "packaging" / "requirements_sidecar.txt"
CONSTRAINTS = REPO / "requirements_extract.txt"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download_python(cache: Path) -> Path:
    archive = cache / Path(PYTHON_URL).name
    if not archive.exists() or sha256(archive) != PYTHON_SHA256:
        cache.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {PYTHON_URL}")
        with urllib.request.urlopen(PYTHON_URL, timeout=120) as response, open(archive, "wb") as f:
            shutil.copyfileobj(response, f)
    actual = sha256(archive)
    if actual != PYTHON_SHA256:
        archive.unlink()
        sys.exit(f"{archive.name}: SHA-256 {actual}, expected {PYTHON_SHA256}")
    return archive


def runtime_requirements(folder: Path) -> Path:
    """requirements_sidecar.txt without its build tools (the "# Build only" part)."""
    shipped = REQUIREMENTS.read_text(encoding="utf-8").split("# Build only")[0]
    path = folder / "requirements_runtime.txt"
    path.write_text(shipped, encoding="utf-8")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("dest", type=Path, help="the sidecar folder, replaced")
    parser.add_argument("--cache", type=Path, default=REPO / "build" / "sidecar",
                        help="where to keep the downloaded Python (default: build/sidecar)")
    args = parser.parse_args()

    archive = download_python(args.cache)
    if args.dest.exists():
        shutil.rmtree(args.dest)
    python = args.dest / "python"
    with zipfile.ZipFile(archive) as z:
        z.extractall(python)

    # The ._pth file sets sys.path. Its presence also turns on isolated mode, so
    # PYTHON* variables are ignored: UTF-8 mode is a -X option (sidecar.rs, runs.py)
    site_packages = python / "Lib" / "site-packages"
    site_packages.mkdir(parents=True)
    (python / f"python{PYTHON_TAG}._pth").write_text(
        f"python{PYTHON_TAG}.zip\n.\nLib\\site-packages\n\nimport site\n", encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([
            "uv", "pip", "install", "--quiet",
            "--target", str(site_packages),
            "--python-platform", "x86_64-pc-windows-msvc",
            "--python-version", PYTHON_VERSION,
            "--only-binary", ":all:",
            "-r", str(runtime_requirements(Path(tmp))),
            "-c", str(CONSTRAINTS),
        ], check=True)
    # Console-script launchers (uvicorn.exe...): unsigned programs, which is what
    # this layout avoids, and the sidecar never runs them
    for scripts in ("bin", "Scripts"):
        shutil.rmtree(site_packages / scripts, ignore_errors=True)

    # Our package, with its data (models.json, default_prompts/), and the commit
    # runs record in run.json (runner._git_commit): there is no checkout to ask
    shutil.copytree(REPO / "table_extract", site_packages / "table_extract",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    (site_packages / "table_extract" / "build_commit.txt").write_text(commit, encoding="utf-8")

    write(args.dest / "THIRD_PARTY_NOTICES.txt",
          python_packages(site_packages=site_packages, embedded_python=(PYTHON_VERSION, python)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

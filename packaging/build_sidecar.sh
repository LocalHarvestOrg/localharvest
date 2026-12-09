#!/usr/bin/env bash
# Build the sidecar where the Tauri bundle picks it up, app/src-tauri/sidecar/:
#
# - macOS and Linux: frozen with PyInstaller, table-extract (plus its _internal/
#   folder). Uses its own virtual environment, .venv_build, with only what the
#   sidecar needs (packaging/requirements_sidecar.txt), so the app does not ship
#   the notebook and pandas packages of .venv_extract.
# - Windows: python.org's signed embeddable Python with those packages next to
#   it (packaging/embed_python.py), as Defender blocks an unsigned program of
#   our own on managed computers.
#
# Needs uv. On Windows, run it in Git Bash (as the GitHub Actions release
# workflow does). PyInstaller cannot cross-compile: the result runs on this OS
# and CPU only.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
VENV="$REPO/.venv_build"
WORK="$REPO/build/sidecar"
DEST="$REPO/app/src-tauri/sidecar"
case "$(uname -s)" in
  MINGW* | MSYS* | CYGWIN*) BIN="$VENV/Scripts" EXE=".exe" ;;
  *) BIN="$VENV/bin" EXE="" ;;
esac

cd "$REPO"
# uv's own Python build, not pyenv or Homebrew: theirs are compiled for this
# Mac's macOS version and link Homebrew's openssl, so the app would not start
# on older macOS.
if [ ! -x "$BIN/python$EXE" ]; then
  uv venv --managed-python --python "$(tr -d '\r\n' < .python-version)" "$VENV"
fi
# What the licenses ask to travel with the app (THIRD_PARTY_NOTICES.txt) lists
# the npm packages too. Tauri bundles the whole sidecar folder.
[ -d app/node_modules ] || (cd app && npm ci)

if [ -n "$EXE" ]; then
  "$BIN/python$EXE" packaging/embed_python.py "$DEST" --cache "$WORK"
  PY="$DEST/python/python.exe"

  # The app's folder is read-only, so Python could not cache what it compiles:
  # compile now, checked by hash rather than by the files' dates
  "$PY" -X utf8 -m compileall -q --invalidation-mode unchecked-hash "$DEST/python/Lib/site-packages"

  # The point of this layout: python.exe must still be python.org's, as signed
  PY_WIN="$(cygpath -w "$PY")" powershell.exe -NoProfile -NonInteractive -Command '
    $s = Get-AuthenticodeSignature $env:PY_WIN
    Write-Output "python.exe: $($s.Status), $($s.SignerCertificate.Subject)"
    if ($s.Status -ne "Valid" -or $s.SignerCertificate.Subject -notmatch "Python Software Foundation") { exit 1 }'

  # A quick check that it starts and finds its package data, as the app starts it
  "$PY" -X utf8 -m table_extract defaults > /dev/null
else
  uv pip install --python "$BIN/python" -r packaging/requirements_sidecar.txt -c requirements_extract.txt

  "$BIN/pyinstaller" packaging/sidecar.spec --noconfirm --clean \
    --workpath "$WORK" --distpath "$WORK/dist"

  rm -rf "$DEST"
  mkdir -p "$DEST"
  cp -R "$WORK/dist/table-extract/." "$DEST/"
  "$BIN/python" packaging/third_party_notices.py "$DEST/THIRD_PARTY_NOTICES.txt"

  # A quick check that the frozen program starts and has its package data
  "$DEST/table-extract" defaults > /dev/null
fi
echo "Sidecar ready in $DEST ($(du -sh "$DEST" | cut -f1))"

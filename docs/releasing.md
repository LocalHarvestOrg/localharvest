# Releasing

A release is the app with the sidecar inside (frozen with PyInstaller on macOS and Linux, python.org's embeddable Python on Windows), so users need neither Python nor this repository. llama.cpp and the models are not inside: the app downloads them.

## Publishing a version

From `main`, up to date with GitHub, nothing uncommitted, GitHub CLI logged in (`gh auth login`), on an Apple Silicon Mac with what [development.md](development.md#setup) lists plus [uv](https://docs.astral.sh/uv/):

```bash
packaging/release.sh 0.3.0
```

`main` only changes through pull requests, so this takes two runs. The first sets the version everywhere on a `release/0.3.0` branch, opens a pull request and prints the commands to merge it and continue. Run the same command again once it is merged and pulled:

```bash
gh pr merge release/0.3.0 --squash --admin --delete-branch
git pull --ff-only
packaging/release.sh 0.3.0
```

The second run does the tests, builds the macOS `.dmg` and creates a draft release tagged `v0.3.0`. The tag starts the Release workflow, which adds the Windows and Linux installers to the draft about half an hour later. If a build fails, merge the fix into `main`, pull and run the script again with the same version.

Test the installers, write the release notes on GitHub, then publish:

```bash
gh release edit v0.3.0 --draft=false --latest
```

Versions are labelled beta in their title and notes. Do not use GitHub's "pre-release" flag for them: `releases/latest` skips pre-releases, so the README's download link would stop moving forward.

A published version never changes; a fix is a new version. The file names are the same in every version, so `releases/latest/download/<file>` always gives the newest one (the README links to it).

## Building the Mac app by hand

```bash
packaging/build_sidecar.sh      # freezes the sidecar into app/src-tauri/sidecar/ (about a minute)
cd app && npm run release       # builds the app and the .dmg
```

The results are in `app/src-tauri/target/release/bundle/` (`macos/LocalHarvest.app`, `dmg/LocalHarvest_<version>_aarch64.dmg`). Run `build_sidecar.sh` again whenever the Python code changes. Plain `npm run tauri build` makes an app without the sidecar, which does not start.

- `build_sidecar.sh` also puts `THIRD_PARTY_NOTICES.txt` in the sidecar folder, so they ship with the app. `packaging/third_party_notices.py` collects the notices from the Python, npm and Rust packages in the build.
- The sidecar is `packaging/sidecar.spec`, built in its own `.venv_build` with only `packaging/requirements_sidecar.txt` (same versions as `requirements_extract.txt`). Runs record the git commit the app was built from, written in at build time.
- It uses uv's own Python, not pyenv's or Homebrew's, which would tie the app to the build machine's macOS. numpy sets the floor: **macOS 14 or later**.
- **Apple Silicon only**: PyInstaller cannot cross-build.

## Windows and Linux

`.github/workflows/release.yml` runs the same two steps on GitHub's runners when `release.sh` pushes a tag, and uploads to the draft. Run by hand (Actions → Release → Run workflow), it keeps the installers as workflow artifacts instead.

- **Windows** (`windows-latest`): an NSIS installer for the current user, no administrator rights.
  - The sidecar is not a PyInstaller program there but python.org's embeddable Python, with the same packages in `python\Lib\site-packages` (`packaging/embed_python.py`); the app starts `python.exe -X utf8 -m table_extract serve`. Managed computers run Defender's attack surface reduction rule against programs few computers have seen, which stopped the unsigned `table-extract.exe` ("Access is denied"). `python.exe` is signed by the Python Software Foundation and runs everywhere; `build_sidecar.sh` checks that signature.
  - The embedded Python is pinned (`PYTHON_VERSION` and `PYTHON_SHA256` in `embed_python.py`), to a series python.org still builds Windows packages for (bugfix releases). Update both together.
- **Linux** (`ubuntu-22.04`, the oldest available, because the app needs the build's glibc or newer): an AppImage and a `.deb`.

A release takes about 15 minutes of runner time for Linux and 20 for Windows. The repository is public, so GitHub Actions is free.

## Signing

Not done yet, so users see a warning the first time (the README says how to get past it).

- **macOS**: the app is signed ad hoc. Developer ID signing and notarization need an Apple Developer ID and `APPLE_SIGNING_IDENTITY`, `APPLE_ID`, `APPLE_PASSWORD` (app-specific) and `APPLE_TEAM_ID` set before `npm run release`. The sidecar's binaries must also be signed with that identity and the hardened runtime, which `build_sidecar.sh` does not do yet.
- **Windows**: not signed, so SmartScreen warns. Signing should leave the embedded Python's files as they are: they carry the Python Software Foundation's signature already.

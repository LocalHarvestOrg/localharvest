# Contributing to LocalHarvest

Thank you for helping. During the beta, bug reports, tests on real machines and ideas are the most useful. Reports from Windows and Linux are especially welcome, because those builds have had little testing.

## Never share real documents

LocalHarvest is used on sensitive material. Do not put real documents, page images, extracted rows, names or file names in issues, pull requests, logs or test data. Describe the layout instead, or reproduce the problem with a document you made up.

To report a security problem, follow [SECURITY.md](SECURITY.md) and do not open a public issue.

## Code contributions

LocalHarvest's licence is still being chosen by the project partners, so we can't accept code from outside the project team yet. Please open an issue instead. Within the team, open an issue first for anything larger than a small fix, so we can agree on the approach. The privacy guarantees are not negotiable: pages stay on the computer, there is no telemetry, and nothing is loaded from the web at run time.

## Setting up

[docs/development.md](docs/development.md) explains how to run the app and its local API. You can work on most of it without a model, using the fake model server described there. The short version:

```bash
python3.12 -m venv .venv_extract
.venv_extract/bin/pip install -r requirements_extract.txt
cd app && npm install
```

## Checks

Pull requests run these automatically. To run them yourself:

```bash
uvx ruff@0.17.5 check .
.venv_extract/bin/python -m unittest discover tests
cd app && npm test && npm run build
cd app/src-tauri && cargo test --locked
```

## Changing extraction or prompts

- The default prompts are protected by hashes and golden files in `tests/`. If you change one on purpose, update them in the same pull request.
- Ask the maintainers to run the benchmark (see [docs/evaluation.md](docs/evaluation.md)) before and after, and put both scores in the pull request.

## Pull requests

- Keep each one to a single change, and add a test when you change behaviour.
- Say what you tested, including the system and the model if you used one.
- New dependencies must have an open-source licence, named in the pull request, and must not contact the network at run time.

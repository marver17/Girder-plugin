# Contributing to NeuroGirder

Thank you for helping. Bug reports, fixes, new tool manifests and guide improvements are all welcome.

## Before you start

- Look at the [known issues](https://marver17.github.io/NeuroGirder/known-issues/) and the open GitHub issues.
- Comment on the issue you want to work on, or open one, before writing code: it avoids two people fixing the same
  thing and lets us agree on the approach.
- Security problems: do not open a public issue. Use GitHub's private vulnerability reporting on this repository.

## Ground rules

- **No clinical data, ever.** Tests, screenshots, logs and examples use synthetic or public datasets only (for example
  OpenNeuro). Do not paste subject identifiers, DICOM headers or images from patients into issues or pull requests.
- **BIDS first.** Inputs and derivatives follow the BIDS specification; a change that produces non-BIDS output will
  not be merged.
- **Small pull requests.** One fix or feature per pull request, with its tests and, if users or admins see the change,
  an update of the guide in `guide/`.
- Code comments and docstrings in the existing code are in Italian; keep the language of the file you edit. Everything
  users see (interface strings, guide, README) is in English.

## Development setup

Prerequisites: Docker with Compose, Node.js with npm (to build the plugin web clients), and Python 3 with
[uv](https://docs.astral.sh/uv/) (for the worker tests and the linters). Girder, MongoDB and the workers run in
containers.

```bash
cp .env.example .env
bash build-frontend.sh             # builds the plugin web clients (not tracked in git)
docker compose up --build          # Girder on :8080 with the MRIQC and validator workers
```

`ARCHITECTURE.md` explains how Girder, the plugins and the workers fit together; read it before changing anything
that crosses the Girder ↔ worker boundary. To add a tool, see `docs/adding-a-worker.md`.

After changing a plugin, rebuild its web client if you changed JavaScript, then reinstall it in the container and
restart Girder (the container runs the installed package, not the mounted sources):

```bash
bash build-frontend.sh <plugin>    # only after JavaScript changes
docker compose exec girder pip install --no-deps --force-reinstall /workspace/<plugin>
docker compose restart girder
```

## Tests and lint

Run the tests of the parts you touched; one plugin per pytest invocation.

```bash
M="--mongo-uri=mongodb://mongodb:27017"
docker compose exec girder pytest /workspace/bids_hive/plugin_tests/ -q $M

# worker, once: cd hive-worker && uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"
cd hive-worker && .venv/bin/python -m pytest tests/ -q

# linters, once: cd tools/lint && npm ci && uv venv .venv && uv pip install --python .venv/bin/python ruff
bash lint-python.sh <files>
bash lint-frontend.sh
```

The guide must build without warnings:

```bash
cd guide && pip install -r requirements.txt && mkdocs build --strict -d /tmp/guide-site
```

## Pull requests

- Describe the problem, the fix and how you tested it.
- Link the GitHub issue (`Fixes #123`). The numbers on the known-issues page are not GitHub issue numbers.
- By contributing you agree that your contribution is licensed under the Apache License 2.0, like the rest of the
  project.

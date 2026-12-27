# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

Four Girder 5 plugins (`oauth2/`, `nifti_viewer/`, `bids_hive/`, `bids_import/`), the push worker
`hive-worker/` and the tool images built on it (`hive-worker/mriqc.Dockerfile`,
`freesurfer-worker/Dockerfile.push`, `lst-worker/Dockerfile.push`, `bids-validator-worker/`), the Python
client `girder-bids-client/`, the deployment stacks under `deploy/`, and the user and install guide
`guide/` (MkDocs Material). `trame-app/` is suspended and outside the alpha: do not touch it.

Versions (2026-12-26, alfa-2): `bids_hive`, `hive-worker` and `girder-bids` are `1.0.0b2` (beta), `bids_import`
is `1.0.0b1`, `nifti_viewer` is `1.1.0b2`, `oauth2` stays `1.0.0`. The QC review sets inside `bids_hive` are **alpha**
("QC (alpha)" in the menu). Bump `pyproject.toml`, `web_client/package.json` and the CHANGELOG together.

**Every user- or admin-visible change also updates `guide/`** (text and screenshots), through the
`guide-writer` agent, then `guide-replicator` validates it. Check with
`cd guide && .venv/bin/mkdocs build --strict -d <scratch dir>` (never build into the repository).

`ARCHITECTURE.md` is the authoritative description of how the pieces fit together
(job lifecycle, TLS, remote workers) — read it before changing anything
that crosses the Girder ↔ worker boundary. `README.md` covers the stacks.

Code comments and docstrings are written in Italian; keep that language when editing them.

## Commands

Nothing runs directly on the host — everything is containerized.

```bash
# Dev stack (Girder on :8080; MRIQC and validator workers; FreeSurfer and LST-AI behind the
# `freesurfer` / `lstai` profiles). The repository is mounted at /workspace, but Girder runs the plugins
# installed in the image: see "Reinstalling" below.
cp .env.example .env
docker compose up --build
docker compose --profile lstai up -d lstai-hive-worker   # optional tool workers

# Rebuild plugin web clients after JS changes (run on the host), then reinstall the plugin
bash build-frontend.sh                  # all plugins with a web_client
bash build-frontend.sh bids_hive        # just one
cd <plugin>/<package>/web_client && node --test test/*.test.js   # JS unit tests

# Lint (tools in tools/lint/: ESLint for the web clients, Ruff for Python)
bash lint-frontend.sh                   # also run by build-frontend.sh when installed
bash lint-python.sh <files>             # settings imports are side-effect imports: keep their `# noqa: F401`

# Worker and client tests (host, their own venv)
cd hive-worker && .venv/bin/python -m pytest tests/ -q

# Deployment stacks
cd deploy/testing && docker compose up -d --build   # production-like, MRIQC and bids-validator workers (no FreeSurfer, LST-AI)
cd deploy/full    && docker compose up -d --build   # + nginx TLS (remote workers: deploy/remote-worker/)
```

Tests use `pytest-girder`, which spins up an in-process Girder server. Run them
inside the girder container (the dev image installs the test deps via the
`INSTALL_TEST_DEPS` build arg). `--mongo-uri` is required: pytest-girder defaults to
`localhost:27017`, which does not exist inside the container. Run **one plugin per
invocation** — the `plugin_tests/` packages and their `conftest.py` collide if
collected together.

```bash
M="--mongo-uri=mongodb://mongodb:27017"
docker compose exec girder pytest /workspace/bids_hive/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/nifti_viewer/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/nifti_viewer/plugin_tests/nifti_viewer_test.py::test_name -v $M
docker compose exec girder pytest /workspace/oauth2/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/bids_import/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/deploy/testing/test_bootstrap.py -v $M   # deploy bootstrap
```

Each test module declares `pytestmark = pytest.mark.plugin("<entry point>")` (the oauth2
entry point is `oauth`), and `server.request(path=...)` paths are relative to `/api/v1`.

**Reinstalling.** The dev `girder` container serves the plugins installed in the image (`/opt/venv`), not
`/workspace`, and the install is not editable: after a change reinstall the plugin inside the container
(`docker compose exec girder pip install --no-deps --force-reinstall /workspace/<plugin>`), or tests and the
UI run stale code. Then `docker compose restart girder` in every case: Python is loaded once, and the bundle URL
carries a hash (`?h=`) computed when the plugin loads, so without a restart browsers keep the old bundle even after a
hard reload.
A restart keeps the reinstall, recreating the container goes back to the image (`docker compose up -d --build`
bakes the current code). The deploy entrypoints (`deploy/testing`, `deploy/full`) reinstall from `/workspace`
on boot. Do not reinstall or restart while someone else's pytest is running.
`web_client/dist/` is not tracked: on a fresh clone run `bash build-frontend.sh` before a manual
reinstall from `/workspace`, or the plugin installs without its bundle (the deploy entrypoints
restore the bundles built in the image).

## Girder plugin conventions (framework-specific, not generic Python)

These are Girder 5 APIs; do not replace them with hand-rolled equivalents.

- **Registration**: a plugin is a `girder.plugin.GirderPlugin` subclass exposed through the
  `girder.plugin` entry point (`pyproject.toml` / `setup.py`). The entry-point *name* is the
  plugin's internal identifier. `DISPLAY_NAME` is the user-facing name.
- **`load(self, info)`** is the only initialization hook. `info["apiRoot"]` is where REST
  resources are attached (`info["apiRoot"].bids_hive = DiademaResource()`), and
  `info["serverRoot"]` is passed to `registerPluginStaticContent`. Import submodules *inside*
  `load()`, not at module top level — importing `settings.py` there is what registers its
  validators/defaults.
- **REST**: subclass `girder.api.rest.Resource`, declare routes in `__init__` via
  `self.route(method, path_tuple, handler)`. Every handler needs an access decorator
  (`@access.public` / `@access.user(scope=TokenScope.…)` / `@access.admin`) *and*
  `@autoDescribeRoute(Description(...))`, which drives Swagger docs and coerces/validates
  parameters (a `modelParam` yields the loaded document, not an id).
- **Settings**: keys are plain strings namespaced by plugin (`"diadema.mriqc_output_dir"`),
  registered with `@setting_utilities.default(KEY)` and `@setting_utilities.validator(KEY)`.
  Validators raise `girder.exceptions.ValidationException`.
- **Events**: `events.bind(name, handler_name, fn)` / `events.trigger(name, info)`. Handler names
  must be unique per plugin. The only cross-plugin wiring left is client-side: the diadema web client
  registers its results panel in nifti_viewer's `NiftiWidgetRegistry` (JS), not through server events.
- **Exposing model fields**: custom document fields are invisible over REST until declared,
  e.g. `Item().exposeFields(level=AccessType.READ, fields={"diadema"})`.
- **Web client**: each plugin builds its own bundle (vite → `web_client/dist/`) and registers it
  with `registerPluginStaticContent(plugin=…, css=…, js=…, staticDir=…, tree=info["serverRoot"])`.
  The `dist/` output must be listed in `[tool.setuptools.package-data]` or it will not ship.

Sources: [Girder plugin development docs](https://girder.readthedocs.io/en/latest/plugin-development.html).

## Job model: two kinds of queue (decisions of 2026-12-23/24)

- **Girder's own queues (`local`, `celery`) — Celery + RabbitMQ, on the Girder node only.**
  Girder 5 core requires this: folder/collection delete and copy and assetstore import run as
  `@app.task(queue='local')` (`girder/tasks.py`), so a worker consuming `local` must exist next to
  Girder (DB + assetstore access). Never serve `local` from a remote node, and never put heavy
  compute on it. The generic worker (`girder-worker` in dev, `celery-worker` in
  testing/full) consumes `celery,local` and mounts the assetstore.
- **DIADEMA compute pipelines — workers registered by URL, push delivery (decision of
  2026-12-23, F1.g in `docs/piano-alfa.md`; supersedes the claim-based "option B").** The admin
  registers each worker in the `diadema.workers` setting as `{name, mode, url, tools, enabled, secret}`
  (Docker network, Kubernetes Service, any host). `mode: pull` workers (F1.i, remote, outbound HTTPS only,
  no open port) are not called: they ask Girder for the next job with their secret, and the rest
  (job token, lease, reaper) is the same. Jobs are ordinary `girder_jobs` documents with
  `handler="diadema_pull"`; a dispatcher thread in Girder (`pull_jobs.dispatch`) sends the oldest
  compatible QUEUED job to a free worker with `POST {url}/jobs` (shared-secret header, one job at a
  time per worker, 409 = busy), and the worker reports progress, logs and state with
  `PUT /job/:id` using the job token (always in the request body, never the query string). Lease,
  reaper and per-job tokens are unchanged. The dispatcher assumes **one** Girder process delivers:
  set `DIADEMA_DISPATCHER=0` on any other process (the plugin tests do). Plain `http` worker URLs
  are accepted only for internal hosts (Docker service name, `*.svc`, private IP). No parallel queue model, no forced Mongo status writes: transitions go through
  `Job().updateJob`/`cancelJob` and `jobs.status.validTransitions`.
  **Compute tools never use Celery (F1.f, 2026-12-24).** Do not add a tool as a Celery task. The Celery-era routes
  (`PUT processing`, forced cancel, stuck-job cleanup) were removed in alfa-2.

## Names: BIDS Hive (formerly `diadema_pipeline`)

The pipeline plugin is **BIDS Hive** (`bids_hive/`, package `girder_bids_hive`, REST `/bids_hive`), its push
worker is `hive-worker/` (`hive_worker`); DIADEMA is one configuration of it (tools, workers, titles). Renamed
on 2026-12-23, visible layer only. **Deliberately kept with the old name, do not "fix":** the job types
(`diadema_mriqc`, `diadema_freesurfer`, …), the worker entry point `bids_hive_tasks`, the `diadema` field on items
and folders, the `diadema.*` settings, the `diadema_pull` job handler, the `DIADEMA_*` env vars and the Docker
service names (they appear in registered worker URLs). The `/diadema_pipeline` alias was removed in alfa-2: workers
built before the rename must be rebuilt.

## BIDS Hive (DIADEMA tools): how a job actually flows

`bids_hive` is the only non-trivial plugin. Runs are launched on an **acquisition unit**: a BIDS session
(`ses-*`), or a subject (`sub-*`) with datatype folders and no sessions (`bids.is_unit`). A mixed subject is not a
unit: its sessions run, its direct data folders are reported by the batch and not processed. The route is
`/session/:folderId/run/:toolId` for both (it fans out over the NIfTI items of the unit); there are no item-level
run/cancel/reset routes. Status is written only by the server on the session and copied to its items by
`_propagate_session_status_to_items` in [rest.py](bids_hive/girder_bids_hive/rest.py); workers never write
status directly (they report through `PUT /job/:id` and the results routes).

A third surface, **batch** (`/batch/run/:toolId`, `/batch/:batchId/status|cancel`), is a pure
fan-out over session runs: one request dispatches N independent session runs (N Girder Jobs). There is no batch task on the worker side. The `DiademaBatch` document
([models/batch.py](bids_hive/girder_bids_hive/models/batch.py)) only records what was
launched; progress is always read from `folder.diadema.<tool>.status`. Batch and single-session
runs share `_validate_run_params`, `_build_session_task_kwargs`, `_claim_session` and
`_cancel_session_job`, so that defaults and validation are applied in one place. Don't fork that
logic into a batch-specific copy. Batches are capped at `_MAX_BATCH_TARGETS` per request because
KEDA creates one pod per queued job.

State lives on the Girder document under the `diadema` field (per-tool sub-documents). It is written in
`rest.py` (session claim/release/cancel, `postResults`, reset, the job-update
handlers `sync_diadema_from_job` / `update_folder_from_job` and `_propagate_session_status_to_items`), in
[targets.py](bids_hive/girder_bids_hive/targets.py) for dataset-level targets, and cleared on copy in
`copy_events.py`. Before changing its shape, `grep -rn 'diadema.{tool' bids_hive/girder_bids_hive` and update
every writer.

The tools run in `hive-worker/` (`run(ctx, params)` registered with `@register("<tool>")`, or a manifest
`hive_worker/manifests/<tool>.yaml` run by `runner.py`). BIDS helpers on the server side are in
[bids.py](bids_hive/girder_bids_hive/bids.py). FreeSurfer and LST-AI launch only with an approved manifest
(400 otherwise); MRIQC also runs without one.

Workers never touch MongoDB or the assetstore — all I/O goes through the Girder REST API with a
job-scoped token.

### Adding a new pipeline tool — checklist

1. **Manifest**: `hive-worker/hive_worker/manifests/<tool>.yaml`, or the image's own folder (`WORKER_MANIFEST_DIR`)
   (params as on the CLI, command, results, display widgets), validated by `girder_bids_hive/manifest.py`. `suite`
   groups the commands of a suite (one manifest per command); `{entities}`/`{suffix}` in output names come from the
   input. Write a Python `run(ctx, params)` only
   if the manifest cannot express the tool. Tool output goes through `ctx.open_tool_log()`.
2. **Image**: a `Dockerfile.push` on top of `hive-worker`, following `freesurfer-worker/` or `lst-worker/`. A new
   tool or suite is only manifests plus an image, no code. The `_run_tree` work folder carries the tool name;
   `DIADEMA_SUBJECTS_DIR` is used only with `keep_subject_dir`.
3. **Server**: nothing to add for a session tool with an approved manifest — `_tool_config` gives it the
   job type `bids_hive.<tool>`, and the session route and batch go through the shared helpers.
   `_TOOL_CONFIG` in `rest.py` keeps the historical tools (job types `diadema_*`); the cohort (`cohort.py`
   `_TOOLS`) still reads only `_TOOL_CONFIG`, so a new tool is not in the cohort yet. If status writes
   change, update `_propagate_session_status_to_items` and keep the writers listed above.
4. **Register** the worker's URL in the admin page (Workers), **Test**, **Assign** the offered tools, **Save**,
   **Approve**: any manifest change needs Test + Approve again.
5. **Tests**: `hive-worker/tests/` for the tool and a `plugin_tests/` module for the server side.
6. **Docs**: `docs/aggiungere-un-worker.md`, the lessons in `docs/lezioni-worker.md`, and the tool page in
   `guide/content/tools/`.

### worker_entry.py

[worker_entry.py](bids_hive/girder_bids_hive/worker_entry.py) only configures Girder's own generic
worker (queues `celery,local`); it has no tasks. Invariants:

- Config overrides are applied on `worker_init`, not at import time — `girder_worker` calls
  `config_from_object(..., force=True)` after instantiating the plugin and would wipe them.
- **Never set `task_ignore_result = True`** — `girder_worker` needs the Celery result state to send
  the final PUT that closes the Girder Job; without it, jobs hang in `RUNNING` forever.
- The worker runs with `--pool=solo --heartbeat-interval=0`, prefetch 1 and `acks_late`: with the solo
  pool the main thread sends no AMQP heartbeats while a task runs, RabbitMQ drops the connection and the
  message is redelivered in a loop.
- `GIRDER_WORKER_API_URL` defaults to `GIRDER_API_URL`, so the worker calls Girder at an address it can
  reach.

## Deployment specifics worth knowing

- **`deploy/full`** terminates TLS at nginx with a self-signed internal CA generated by the
  `init-certs` service. Clients trust it via `REQUESTS_CA_BUNDLE`. RabbitMQ is internal only (Girder's own
  queues).
- Plugin REST handlers that need to call back into their own Girder instance use
  `_internal_api_url()` (plain HTTP loopback), deliberately bypassing the public HTTPS URL to
  avoid a hairpin through nginx.
- **`deploy/remote-worker/`** runs a worker on another host: Compose push and pull, Kubernetes ScaledJob
  (KEDA) and Deployment. Operational guide: `docs/aggiungere-un-worker.md`.
- `.env` files, `freesurfer_license.txt` and the internal CA are git-ignored and per-environment.
  Cluster IPs and hostnames are redacted from commits.

## High-risk files (quick reference)

Changes here have caused real production incidents or touch sensitive material. Read the
relevant section above in full before editing, and prefer the smallest possible diff.

| File / area | Why it's risky |
|---|---|
| `bids_hive/girder_bids_hive/worker_entry.py` | Girder's generic worker (folder delete/copy, import): the invariants above each fix a past failure. |
| `bids_hive/girder_bids_hive/pull_jobs.py`, worker routes in `rest.py` | Dispatcher, lease, reaper and job tokens: a mistake loses jobs or lets a worker write outside its job. |
| `deploy/full/` (nginx TLS, `init-certs`) | Certificate/trust chain wiring, easy to break silently. |
| `.env`, `freesurfer_license.txt`, internal CA files | Git-ignored, per-environment secrets — never commit, never hardcode a value from one environment as a "default". |
| `rest.py` status propagation (`_propagate_session_status_to_items`) | Session status is copied to the items by hand; a writer that skips it leaves items and session out of step. |
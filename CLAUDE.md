# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

Four Girder 5 plugins (`oauth2/`, `nifti_viewer/`, `bids_hive/`, `bids_import/`) plus the Docker
worker images that execute their neuroimaging pipelines (`diadema-mriqc-worker/`,
`freesurfer-worker/`, `lst-worker/`), and the deployment stacks under `deploy/`.

`ARCHITECTURE.md` is the authoritative description of how the pieces fit together
(job lifecycle, TLS, remote Kubernetes workers) — read it before changing anything
that crosses the Girder ↔ RabbitMQ ↔ worker boundary. `README.md` covers the stacks.

Code comments and docstrings are written in Italian; keep that language when editing them.

## Commands

Nothing runs directly on the host — everything is containerized.

```bash
# Dev stack (Girder on :8080, all workers, live-mounted at /workspace)
cp .env.example .env
docker compose up --build

# Rebuild plugin web clients after JS changes (run on the host, before/while the stack is up)
bash build-frontend.sh                  # all plugins with a web_client
bash build-frontend.sh bids_hive # just one

# Deployment stacks
cd deploy/testing && docker compose up -d --build   # production-like, no LST-AI worker
cd deploy/full    && docker compose up -d --build   # + nginx TLS, WireGuard gateway, remote workers
```

Tests use `pytest-girder`, which spins up an in-process Girder server. Run them
inside the girder container (the dev image installs the test deps via the
`INSTALL_TEST_DEPS` build arg). `--mongo-uri` is required: pytest-girder defaults to
`localhost:27017`, which does not exist inside the container. Run **one plugin per
invocation** — the three `plugin_tests/` packages and their `conftest.py` collide if
collected together.

```bash
M="--mongo-uri=mongodb://mongodb:27017"
docker compose exec girder pytest /workspace/bids_hive/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/nifti_viewer/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/nifti_viewer/plugin_tests/nifti_viewer_test.py::test_name -v $M
docker compose exec girder pytest /workspace/oauth2/plugin_tests/ -v $M
docker compose exec girder pytest /workspace/bids_import/plugin_tests/ -v $M   # install it first: not in the image
```

Each test module declares `pytestmark = pytest.mark.plugin("<entry point>")` (the oauth2
entry point is `oauth`), and `server.request(path=...)` paths are relative to `/api/v1`.

Python changes to a plugin require reinstalling it (`pip install --no-deps --force-reinstall /workspace/<plugin>`:
the install is not editable, so tests otherwise run stale code) or
restarting the container — the deploy entrypoints reinstall from `/workspace` on boot.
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

## Job model: two kinds of queue (decision, Dec 2026)

- **Girder's own queues (`local`, `celery`) — Celery + RabbitMQ, on the Girder node only.**
  Girder 5 core requires this: folder/collection delete and copy and assetstore import run as
  `@app.task(queue='local')` (`girder/tasks.py`), so a worker consuming `local` must exist next to
  Girder (DB + assetstore access). Never serve `local` from a remote node, and never put heavy
  compute on it. The generic worker (`girder-worker` in dev, `celery-worker` in
  testing/full) consumes `celery,local` and mounts the assetstore.
- **DIADEMA compute pipelines — workers registered by URL, push delivery (decision of
  2026-12-23, F1.g in `docs/piano-alfa.md`; supersedes the claim-based "option B").** The admin
  registers each worker in the `diadema.workers` setting as `{name, url, tools, enabled, secret}`
  (Docker network, Kubernetes Service, any host). Jobs are ordinary `girder_jobs` documents with
  `handler="diadema_pull"`; a dispatcher thread in Girder (`pull_jobs.dispatch`) sends the oldest
  compatible QUEUED job to a free worker with `POST {url}/jobs` (shared-secret header, one job at a
  time per worker, 409 = busy), and the worker reports progress, logs and state with
  `PUT /job/:id` using the job token (always in the request body, never the query string). Lease,
  reaper and per-job tokens are unchanged. The dispatcher assumes **one** Girder process delivers:
  set `DIADEMA_DISPATCHER=0` on any other process (the plugin tests do). Plain `http` worker URLs
  are accepted only for internal hosts (Docker service name, `*.svc`, private IP). No parallel queue model, no forced Mongo status writes: transitions go through
  `Job().updateJob`/`cancelJob` and `jobs.status.validTransitions`.
  **Migration in progress:** until a tool is migrated, it still runs on its Celery queue
  (`diadema_mriqc`, `freesurfer`, `lstai`) and everything below about `worker_entry.py` applies.

## Names: BIDS Hive (formerly `diadema_pipeline`)

The pipeline plugin is **BIDS Hive** (`bids_hive/`, package `girder_bids_hive`, REST `/bids_hive`), its push
worker is `hive-worker/` (`hive_worker`); DIADEMA is one configuration of it (tools, workers, titles). Renamed
on 2026-12-23, visible layer only. **Deliberately kept with the old name, do not "fix":** the Celery task names
`girder_diadema_pipeline.tasks.*` (queued messages, remote images), the queues, the `diadema` field on items
and folders, the `diadema.*` settings, the `diadema_pull` job handler, the `DIADEMA_*` env vars and the Docker
service names (they appear in registered worker URLs). `/diadema_pipeline` is still mounted as an alias of
`/bids_hive` for workers already deployed.

## BIDS Hive (DIADEMA tools): how a job actually flows

`bids_hive` is the only non-trivial plugin. Runs are launched only at
**session level** (`/session/:folderId/run/:toolId`, which fans out over the NIfTI items of a BIDS
session); there are no item-level run/cancel/reset routes. Workers still write per-item status via
`PUT /:id/processing/:toolId`. Status is mirrored between item and session by
`_propagate_item_status_to_session` / `_propagate_session_status_to_items` in
[rest.py](bids_hive/girder_bids_hive/rest.py); a change to one path usually needs the
mirror in the other.

A third surface, **batch** (`/batch/run/:toolId`, `/batch/:batchId/status|cancel`), is a pure
fan-out over session runs: one request dispatches N independent session runs (N Girder Jobs,
N Celery tasks). There is no batch task on the worker side. The `DiademaBatch` document
([models/batch.py](bids_hive/girder_bids_hive/models/batch.py)) only records what was
launched; progress is always read from `folder.diadema.<tool>.status`. Batch and single-session
runs share `_validate_run_params`, `_build_session_task_kwargs`, `_claim_session` and
`_cancel_session_job`, so that defaults and validation are applied in one place. Don't fork that
logic into a batch-specific copy. Batches are capped at `_MAX_BATCH_TARGETS` per request because
KEDA creates one pod per queued message.

State lives on the Girder document under the `diadema` field (per-tool sub-documents), written by
`update_diadema_tool` / `update_diadema_tool_on_folder`.

Tasks live in [tasks/](bids_hive/girder_bids_hive/tasks/) — one module per tool plus
`_helpers.py` (BIDS resolution, idempotency, progress, upload). They are Celery tasks loaded into
the workers through the **second** entry point, `girder_worker_plugins` →
`worker_entry:load_worker_plugin`. Routing is by queue name only (`diadema_mriqc`, `freesurfer`,
`lstai`); which machine runs a pipeline is a deployment choice, never a code change.

Workers never touch MongoDB or the assetstore — all I/O goes through the Girder REST API with a
job-scoped token.

### Adding a new pipeline tool — checklist

Derived from the pattern the three existing tools follow. Verify against the actual code before
relying on it blindly; this is a synthesis, not a guarantee every step is complete.

1. **Task module**: add `tasks/<tool>.py` following the shape of the existing modules, using
   `_helpers.py` for BIDS resolution, idempotency checks, progress reporting, and upload — don't
   reimplement these.
2. **REST routes** in `rest.py`: add the session-level route for the tool.
   Wire `_propagate_item_status_to_session` and `_propagate_session_status_to_items` in *both*
   directions — this is the step most likely to be forgotten, since each mirror function alone
   looks sufficient. Batch support comes for free if the session route goes through the shared
   session helpers (see above).
3. **State field**: use `update_diadema_tool` / `update_diadema_tool_on_folder` to write the
   tool's sub-document under `diadema`; don't invent a parallel field.
4. **Settings** (if the tool needs configurable paths/options): register via
   `@setting_utilities.default(KEY)` / `@setting_utilities.validator(KEY)`, namespaced
   `"diadema.<tool>_<setting>"`.
5. **Queue routing**: pick or create a queue name for the tool and route the Celery task to it.
   Remember this only decides *which worker* runs it — the assignment of queues to physical/K8s
   workers happens at the deployment layer, not here.
6. **Worker image**: if the tool needs a new runtime environment, mirror the Dockerfile/entrypoint
   pattern of an existing worker (`diadema-mriqc-worker/`, `freesurfer-worker/`, or `lst-worker/`,
   whichever is closest to the new tool's dependencies) rather than designing a new layout.
7. **`worker_entry.py`**: touch it only if the new tool needs something the existing invariants
   don't already cover (see below) — most new tools shouldn't need to.
8. **Tests**: add a `plugin_tests/` module for the new tool following the pattern of the existing
   tests referenced under Commands.
9. **Deployment**: decide, as a deploy-config change, which stack and which worker(s) pick up the
   new queue — `deploy/testing`, `deploy/full`, or `deploy/k8s-remote-worker`.

For a tool on the push model (F1.g) steps 1, 5, 6, 7 and 9 become: `run(ctx, params)` registered
with `@register("<tool>")` in `hive-worker/` (tool output via `ctx.open_tool_log()`), `"pull": True`
in `_TOOL_CONFIG`, and the worker's URL and tools registered in the admin page (Workers section).
With a manifest (F1.h, MRIQC first) the tool is described by `hive_worker/manifests/<tool>.yaml`
(params, command, results, display widgets) run by `runner.py`, validated by
`girder_bids_hive/manifest.py` and active only after the admin clicks Approve (Workers → Test).

### worker_entry.py is load-bearing

[worker_entry.py](bids_hive/girder_bids_hive/worker_entry.py) monkey-patches
`girder_worker` and overrides Celery config. Each patch documents a real production failure in its
comment; read them before touching anything there. The invariants that repeatedly broke:

- Config overrides must be applied on `worker_init`, not at import time — `girder_worker` calls
  `config_from_object(..., force=True)` after instantiating the plugin and would wipe them.
- **Never set `task_ignore_result = True`** — `girder_worker` needs the Celery result state to send
  the final PUT that closes the Girder Job; without it, jobs hang in `RUNNING` forever.
- `is_revoked` is wrapped to swallow failures: remote workers have RabbitMQ permissions restricted
  to their own queue and cannot reach the pidbox exchange, and the raw exception prevented jobs
  from reaching `SUCCESS`.
- The `girder_api_url` embedded in a task by the producer is rewritten unconditionally to this
  worker's own `GIRDER_API_URL` — the producer's hostname is meaningless to a remote worker.
- Every worker command (compose stacks and the K8s `ScaledJob`s) runs with `--pool=solo
  --heartbeat-interval=0`. With the solo pool, the main thread is blocked while a task runs, so it
  sends no AMQP heartbeats. RabbitMQ then drops the connection after 60 s, the ack fails, and the
  message is redelivered in an endless loop. Keep both flags on any new worker.
- `DIADEMA_WORKER_MAX_TASKS` makes a worker self-terminate after N tasks. Set it only for
  Kubernetes `Job`-based workers (KEDA `ScaledJob`); never for the long-running compose workers.

## Deployment specifics worth knowing

- **`deploy/full`** terminates TLS at nginx with a self-signed internal CA generated by the
  `init-certs` service. Clients trust it via `REQUESTS_CA_BUNDLE`. Celery/kombu ignore that
  variable, so AMQPS is configured separately via `broker_use_ssl` in `worker_entry.py`.
- Plugin REST handlers that need to call back into their own Girder instance use
  `_internal_api_url()` (plain HTTP loopback), deliberately bypassing the public HTTPS URL to
  avoid a hairpin through nginx.
- **`deploy/k8s-remote-worker/`** offloads compute to an external cluster over WireGuard; its
  `README.md` and `CONNECTING-GIRDER-TO-CLUSTER.md` are the operational reference. Remote workers
  use `CELERY_RESULT_BACKEND=cache+memory://` since MongoDB is unreachable from there (not
  `rpc://`: it needs write rights on `amq.default`, which the restricted RabbitMQ user lacks — see
  `secret.example.yaml`).
- `.env` files, `freesurfer_license.txt` and the internal CA are git-ignored and per-environment.
  Cluster IPs and hostnames are redacted from commits.

## High-risk files (quick reference)

Changes here have caused real production incidents or touch sensitive material. Read the
relevant section above in full before editing, and prefer the smallest possible diff.

| File / area | Why it's risky |
|---|---|
| `bids_hive/girder_bids_hive/worker_entry.py` | Each patch fixes a specific past production failure (see invariants above); reverting or "simplifying" any line likely reintroduces it. |
| `deploy/full/` (nginx TLS, `init-certs`) | Certificate/trust chain wiring; Celery's AMQPS trust is configured separately from `REQUESTS_CA_BUNDLE` and easy to break silently. |
| `.env`, `freesurfer_license.txt`, internal CA files | Git-ignored, per-environment secrets — never commit, never hardcode a value from one environment as a "default". |
| `rest.py` status-propagation functions | Item-level and session-level status are mirrored manually; a fix applied to only one side reintroduces drift. |
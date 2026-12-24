# Changelog

All notable changes to the **girder-bids-hive** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Removed
- **The compute tools no longer use Celery** (F1.f): the MRIQC, FreeSurfer and LST-AI tasks, their worker images,
  compose services and queues, `deploy/k8s-remote-worker/` (replaced by `deploy/remote-worker/`), and in
  `deploy/full` the remote RabbitMQ user, the AMQPS listener and the WireGuard gateway. Celery and RabbitMQ remain
  only for Girder's own `celery` and `local` queues. The batch response no longer has `celeryTaskId`, and the run
  response no longer has `celery_task_id`.

### Upgrade notes
- **Before upgrading** register the workers and **approve the manifests** of FreeSurfer and LST-AI: without an
  approved manifest the launch is a 400. MRIQC still works without one.
- Wait for the running Celery jobs to finish, or cancel them: the old worker containers are no longer defined
  (`docker compose up -d --remove-orphans` stops them, together with their jobs). A Celery job left `queued` or
  `running` is closed immediately by *Cancel* in the panel. The status and results written by old runs stay
  readable.
- A generic Girder worker outside the provided compose files still needs `GIRDER_API_URL` (or
  `GIRDER_WORKER_API_URL`) set to an address it can reach.
- `deploy/full`: the `remote-worker` RabbitMQ user survives in the broker volume, remove it
  (`rabbitmqctl delete_user remote-worker`).
- Remote Kubernetes workers of the old `deploy/k8s-remote-worker`: delete the applied resources (namespace,
  ScaledJobs, Secret, `kubectl delete -f deploy/k8s-remote-worker/` from the previous release). Purge the
  `diadema_mriqc`, `freesurfer` and `lstai` queues: their messages have no consumer any more.
- A Celery job left `cancelling` is closed by *Cancel* too.

### Added
- Manifest parameters can declare `limit: cpus` or `limit: memory_gb`: the worker reads the container limits
  (cgroup) and uses them as default and ceiling (MRIQC `nprocs`/`mem_gb` v5, FreeSurfer `openmp` v2, LST-AI
  `threads`); both manifests need a new approval. Pull workers write `WORKER_READY_FILE` at claim, used by the
  ScaledJob readiness probe with `pendingPodConditions: ["Ready"]` so KEDA does not start extra pods.
- LST-AI on the push worker, described by a manifest (`results.files`, BIDS-Derivatives names under
  `derivatives/lstai/`): active once its manifest is approved. Not yet verified
  on the real image.
- Remote pull workers (`mode: pull` in `diadema.workers`): outbound HTTPS only, `POST /bids_hive/workers/claim` and
  `GET /bids_hive/workers/queue` (KEDA), examples in `deploy/remote-worker/`.
- Workers no longer receive a token of the job owner: they read the job's files with the job token
  (`GET /bids_hive/job/:id/file/:fileId`, `.../files`). **Update Girder and the worker images together.**
- Revoking a pull worker requeues its running jobs; `POST /bids_hive/job/:id/release` on worker shutdown.
- MRIQC derivatives as a local run: report figures in `sub-<label>/figures/`, run `config-*.toml` in `logs/`.
- BIDS sidecars and inherited metadata (JSON, bval/bvec, events, `dataset_description.json`) passed to session tools.
- MRIQC `participant` options in the manifest (v3); several modalities at once.
- `random_seed` for MRIQC; the MRIQC push worker is built from the stable 26.1.1 release (`hive-worker/mriqc.Dockerfile`),
  IQM files are `*+iqms.json` / `*+iqms.parquet` and metrics are read from the parquet file.
- `mriqc-group` dataset tool: `POST /bids_hive/dataset/:folderId/run|cancel/mriqc-group`.
- `GET /bids_hive/folder/:folderId/jobs`: job history for readers of the folder; tool version stored on the job.

### Changed
- **Existing data touched on upgrade.** `derivatives/<tool>/dataset_description.json` files already present
  (MRIQC, FreeSurfer, LST-AI) get `DatasetLinks: {"raw": "../.."}` added on the next successful run, when the
  derivatives live inside the source dataset; other fields and an existing `raw` are kept.
- LST-AI (`results.files`) now prunes like FreeSurfer: a successful run removes files that earlier runs of the
  same tool uploaded for the same session and this run did not produce (e.g. a previous `desc-annotated_dseg`).
  Hand-made files and other sessions are not touched.
- LST-AI sidecars carry `Type: "Lesion"` for the mask and `SpatialReference`/`Sources` as `bids:raw:` URIs (only
  when the input sits in a real datatype folder of the source dataset; otherwise `SpatialReference: orig`).
- LST-AI manifest: `segment_only` removed; `*_stats.tsv` added to `.bidsignore`; `tool_version` is `unknown`
  when the version command fails.
- Values lowered or filled by a container limit are written to the job log (`nprocs: 64 -> 4`).
- `--notrack` is now always passed to MRIQC; the deploy stacks run MRIQC 26.1.1 on the push worker (register it in the admin page).
- Manifests `mriqc` v4 and `mriqc-group` v2: re-approve them (Workers → Test, Approve), otherwise their jobs fail.
- The remote Kubernetes worker (`deploy/k8s-remote-worker`) no longer receives MRIQC jobs: MRIQC runs on the push worker
  next to Girder, unless the Celery fallback (`celery-mriqc` profile and `pull: False`) is used.
- Existing derivative folders: missing `.bidsignore` lines are appended, `GeneratedBy.Version` is updated when the
  plugin wrote the description, and the 25.1 IQM JSON of the same session is replaced by `*+iqms.json`.
- With a Celery worker MRIQC takes one modality only (400 otherwise).
- A forced relaunch cancels the previous job ("Superseded by job X"); the 409 body carries `extra.job_id`.
- The MRIQC and `mriqc-group` manifests need a new worker image and admin approval.

## [0.1.0] - 2026-06-30

Initial public (alpha) release.

### Added
- Pipeline orchestration plugin for Girder driving the MRIQC, FreeSurfer and
  LST-AI Celery workers.
- REST endpoints, plugin settings and the web-client launch/monitoring UI.

### Changed
- Hardened job code and security; baked the plugin into the worker images for
  the full deployment.

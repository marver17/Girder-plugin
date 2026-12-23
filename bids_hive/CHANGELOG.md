# Changelog

All notable changes to the **girder-bids-hive** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- MRIQC derivatives as a local run: report figures in `sub-<label>/figures/`, run `config-*.toml` in `logs/`.
- BIDS sidecars and inherited metadata (JSON, bval/bvec, events, `dataset_description.json`) passed to session tools.
- MRIQC `participant` options in the manifest (v3); several modalities at once.
- `random_seed` for MRIQC; the MRIQC push worker is built from the stable 26.1.1 release (`hive-worker/mriqc.Dockerfile`),
  IQM files are `*+iqms.json` / `*+iqms.parquet` and metrics are read from the parquet file.
- `mriqc-group` dataset tool: `POST /bids_hive/dataset/:folderId/run|cancel/mriqc-group`.
- `GET /bids_hive/folder/:folderId/jobs`: job history for readers of the folder; tool version stored on the job.

### Changed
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

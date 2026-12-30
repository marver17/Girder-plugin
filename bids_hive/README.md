# girder-bids-hive

Girder v5 plugin to orchestrate neuroimaging analysis tools:

- **MRIQC** – quality control of structural/functional MRI images
- **FreeSurfer recon-all** – cortical and subcortical segmentation
- **LST-AI** – white matter lesion segmentation

Each tool runs on a `hive_worker` worker registered by URL (jobs over HTTP, no broker), described by a manifest that the admin approves. The UI panel is injected into Girder in the view of each NIfTI item.

---

## Architecture

```
Girder (HTTP API)
  └── DiademaResource  (REST endpoints)
        ├── POST /session/:folderId/run|cancel|reset/:toolId  → launch, cancel and reset at session level
        ├── GET  /cohort, /cohort/datasets    → cohort search and readable datasets
        ├── GET  /settings                    → reads the plugin settings
        └── PUT  /settings                    → updates the plugin settings

Job `handler="diadema_pull"` (pull_jobs.py)
  └── delivered to the workers in `diadema.workers`, or taken by them (mode: pull)
```

Workers talk only to Girder's REST API, with the job token. Results are saved in the `item.diadema` field and the files are uploaded into the BIDS structure.

---

## Requirements

- Python ≥ 3.10
- Girder ≥ 5.0.0a1
- girder-worker ≥ 5.0.0a1
- girder-plugin-worker ≥ 5.0.0a1
- girder-client ≥ 5.0.0a1
- Node.js ≥ 18 (frontend build only)
- RabbitMQ (only for Girder's `celery` and `local` queues)
- MongoDB (used by Girder)

---

## Installation

### 1. Frontend build

```bash
cd girder_bids_hive/web_client
npm install
npm run build
```

The compiled files go into `web_client/dist/` and are included in the Python package through the `[tool.setuptools.package-data]` section of `pyproject.toml`.

### 2. Python plugin installation

```bash
pip install girder-bids-hive
# or for development:
pip install -e /path/to/bids_hive
```

### 3. Activation in Girder

Restart Girder: the plugin is loaded automatically through the entry point:

```
[project.entry-points."girder.plugin"]
bids_hive = "girder_bids_hive:DiademaPlugin"
```

Girder serves the compiled JS file at:
`/static/built/plugins/bids_hive/bids-hive.umd.cjs`

---

## Docker Compose

The worker services are defined in `docker-compose.yml` (root), `deploy/full/` and
`deploy/remote-worker/`; variables and registration in `docs/adding-a-worker.md`.

---

## Data structure: `item.diadema`

Each processed NIfTI item collects metadata in the `diadema` field:

```json
{
  "diadema": {
    "mriqc": {
      "status": "success",
      "jobId": "...",
      "startTime": "2024-01-01T00:00:00",
      "endTime": "2024-01-01T00:05:00",
      "folderId": "...",
      "participantLabel": "001"
    },
    "freesurfer": {
      "status": "running",
      "jobId": "...",
      "startTime": "2024-01-01T00:00:00",
      "participantLabel": "001"
    },
    "lstai": {
      "status": "error",
      "jobId": "...",
      "error": "..."
    }
  }
}
```

Possible values of `status`: `inactive`, `queued`, `running`, `success`, `error`, `cancelled`, `cancelling`.

---

## REST API

### `POST /api/v1/bids_hive/session/:folderId/run/:toolId`

Starts a run on a BIDS session (WRITE access on the folder). Cancel and reset: `.../session/:folderId/cancel|reset/:toolId`; with `jobId`, cancel acts only if that job is still the current one (409 otherwise).
`toolId` ∈ `{mriqc, freesurfer, lstai}`

**Response:** `{job_id, session_folder_id, tool, status, variant, folder}`. FreeSurfer and LST-AI require the approved manifest (400 otherwise).

F4 parameters: `variant` (letters and digits; empty = `derivatives/<tool>` if the parameters are the default ones,
otherwise their fingerprint; the fingerprint also for the defaults if
`derivatives/<tool>` does not belong to BIDS Hive, has other parameters, or only the fingerprint folder already
exists), `replace` (without it, a launch over existing results is a 409 with `extra.code = results_exist`),
`dryRun` (the plan only: folder, parameters, what would be replaced). In a batch: `params.variant`, `replace` and
`dryRun` in the body (the dry run counts `wouldQueue` and `wouldSkip`). `mriqc-group`: `variant=-` means
`derivatives/mriqc`.

---

## Parameters per tool

### MRIQC

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | BIDS subject label (`sub-XXX` without the prefix) |
| `nThreads` | int | `4` | Number of threads |
| `memGb` | float | `8.0` | Memory in GB |
| `noSub` | bool | `true` | Disables sending data to the MRIQC server |

### FreeSurfer

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | BIDS subject label |
| `extraFlags` | string | `""` | Extra flags for `recon-all` |
| `resumeIfExists` | bool | `false` | Resumes an incomplete run |

### LST-AI

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `participantLabel` | string | auto-detected | BIDS subject label |
| `device` | string | `"cpu"` | PyTorch device (`cpu`, `cuda`) |

---

## BIDS derivatives structure

Results are uploaded into this structure:

```
<derivatives_root>/
  <toolId>[-<variant>]/       # one derivative dataset per configuration; no suffix: default parameters
    dataset_description.json  # GeneratedBy with version and parameters of the variant
    logs/..._provenance.json  # job provenance (in .bidsignore)
    sub-<participantLabel>/
      <output files>
```

Identity of a variant: the manifest parameters, without those with `variant: false` (stages, selections, execution),
and the tool version, fixed at the first upload. Giving only the name of an existing variant reuses its
parameters; for later stages of recon-all (resume) give the same name. Each derivative item has the protected
field `diademaProvenance` (user id only, never name or email).

The derivatives root is found by walking up the folder hierarchy until a `dataset_description.json` item is found, then looking for the `derivatives` subfolder. If not found, it is created in the parent folder of the item.

MRIQC (push worker) follows the layout of the local command: HTML reports in the pipeline root, figures in
`sub-<label>/figures/` (only if the derivatives are inside the session's dataset), `config-*.toml` and logs in
`logs/`, group tables `group_*` in the root (`POST /bids_hive/dataset/:folderId/run/mriqc-group`, a worker with the
`mriqc-group` tool and an approved manifest). Job history: `GET /bids_hive/folder/:folderId/jobs` (READ required).

---

## Frontend

The UI panel is injected automatically into the view of each NIfTI item (`.nii`, `.nii.gz`).

### Features

- **Run** – starts the selected tool with the form parameters
- **Cancel** – cancels the running job (visible in the `queued`/`running` states)
- **Force Reset** – restores a job stuck in `cancelling` (orange button)
- **Participant label preview** – green banner that shows the automatically detected label with its source, updated in real time
- **Pre-fill** – the `Participant Label` field is pre-filled with the detected value when the form opens
- **Results** – link to the results after the run

### NIfTI item filter

The panel is visible only on NIfTI items. Three levels of check:
1. The file name ends with `.nii` or `.nii.gz`
2. The item document contains the `diadema` field
3. Asynchronous check through `GET /item/:id/files`

---

## Implementation notes

The server writes the session and item status of jobs from the job events; lease and reaper put the jobs of a
worker that does not respond back in the queue.

---

## Development

Stack, plugin reinstallation, web client build and tests: see the [root README](../README.md).

### Adding a new tool

Manifest in `hive-worker/hive_worker/manifests/`, worker image, registration and approval in the admin
page: see `docs/adding-a-worker.md`.

---

## License

Apache-2.0 — see [LICENSE](../LICENSE)

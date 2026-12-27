# BIDS Hive – Girder Plugins for Neuroimaging Data Management

This repository contains a collection of plugins and processing workers for
[Girder 5](https://girder.readthedocs.io/), an open-source platform for the
management and analysis of scientific data. DIADEMA is one configuration of this suite.

## Plugins

| Plugin | Directory | Version | Description |
|--------|-----------|---------|-------------|
| 🧠 **NIfTI Viewer** | `nifti_viewer/` | **1.1.0b2** | Interactive 2D viewer for NIfTI files with BIDS-aware browsing, automatic metadata extraction and advanced metadata search. |
| 🔐 **OAuth2** | `oauth2/` | **1.0.0** | OAuth2 authentication supporting multiple identity providers (Google, GitHub, Microsoft, Keycloak, Globus, CILogon, LinkedIn, Box, Bitbucket). |
| ⚙️ **BIDS Hive** | `bids_hive/` | **1.0.0b2** | Orchestrates the neuroimaging processing pipeline (MRIQC, FreeSurfer, LST-AI) on workers registered by URL, with REST endpoints and a launch/monitoring UI. The QC review sets are alpha. |
| 📥 **BIDS Import** | `bids_import/` | **1.0.0b1** | Upload of BIDS datasets through a staging folder, with validation before promotion. |

Each plugin follows [Semantic Versioning](https://semver.org/); see the
`CHANGELOG.md` inside each plugin directory.

The Python client `girder-bids-client/` (`girder-bids` **1.0.0b2**) scripts uploads and launches.
`trame-app/` is suspended and not part of the stacks.

## Processing workers

BIDS Hive runs each tool on a `hive_worker` container (`hive-worker/`, **1.0.0b2**) registered by URL in the admin page:
jobs are delivered over HTTP(S) (push), or claimed by the worker (pull), without a message broker: no tool runs
on Celery. Each tool is described by a manifest
(`hive-worker/hive_worker/manifests/`) that an administrator approves. See
[`docs/aggiungere-un-worker.md`](docs/aggiungere-un-worker.md).

| Tool | Image | Base image |
|------|-------|------------|
| MRIQC | `hive-worker/mriqc.Dockerfile` | `nipreps/mriqc:26.1.1` (pinned digest) |
| FreeSurfer | `freesurfer-worker/Dockerfile.push` | `freesurfer/freesurfer:8.1.0` |
| LST-AI (verified on synthetic data only) | `lst-worker/Dockerfile.push` | `jqmcginnis/lst-ai:v1.2.0` |
| bids-validator | `bids-validator-worker/Dockerfile` | `python:3.12-slim` |

Results go to `derivatives/<tool>-<variant>/` (BIDS-Derivatives, one dataset per parameter configuration and tool
version, with per-item provenance); existing results are overwritten only with an explicit `replace`.

Celery and RabbitMQ serve only Girder's own queues (`celery`, `local`), on the Girder node.

## Requirements

- Girder 5.0+
- Python 3.10+
- Docker and Docker Compose (for the containerized deployments)

## Quick start (development)

The root `docker-compose.yml` brings up Girder, MongoDB, Redis, RabbitMQ, the generic
Girder worker and the MRIQC and validator workers for local development (FreeSurfer and LST-AI are in the
`freesurfer` and `lstai` compose profiles). This stack is for **development only** (default credentials,
port 8080 open on the network); to install a server use `deploy/`:

```bash
cp .env.example .env        # adjust credentials
docker compose up --build
```

Girder is then available at <http://localhost:8080>. The server is served as an
ASGI app via `uvicorn girder.asgi:app`, following the
[Girder 5 deployment guide](https://girder.readthedocs.io/en/latest/deployment.html).

## Deployment

Two compose stacks are provided under `deploy/`:

- **`deploy/testing/`** – production-like stack (Girder + infrastructure +
  MRIQC and bids-validator workers).
- **`deploy/full/`** – complete stack fronted by an **nginx** reverse proxy that
  terminates TLS, raises timeouts and disables buffering for large NIfTI
  transfers, as recommended by the Girder deployment guide.

For each stack:

```bash
cd deploy/full          # or deploy/testing
cp .env.example .env     # set GIRDER_ADMIN_PASSWORD (required), RabbitMQ password, etc.
docker compose up -d --build
```

Secrets (`.env`, FreeSurfer license) are git-ignored and must be provided per
environment. An idempotent bootstrap step creates the admin user, the
filesystem assetstore and core settings on first start.

## Repository layout

```
.
├── oauth2/                  # OAuth2 plugin
├── nifti_viewer/            # NIfTI viewer plugin
├── bids_hive/               # Pipeline orchestration plugin
├── bids_import/             # BIDS upload plugin
├── girder-bids-client/      # Python client
├── hive-worker/             # Tool worker (runner, manifests, MRIQC image)
├── freesurfer-worker/       # FreeSurfer worker image
├── lst-worker/              # LST-AI worker image
├── bids-validator-worker/   # bids-validator worker image
├── deploy/                  # testing and full deployment stacks
├── Dockerfile               # Girder 5 server image (ASGI / uvicorn)
└── docker-compose.yml       # development stack
```

## License

Apache License 2.0 — see [LICENSE](LICENSE). Third-party components and their licenses: [NOTICE](NOTICE).

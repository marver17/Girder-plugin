# BIDS Hive – System architecture

This document describes how the components of the BIDS Hive stack interact with one another, from container boot up to the execution of an analysis job.

---

## 1. Component overview

```
╔══════════════════════════════════════════════════════════════════════╗
║                         HOST (docker network)                        ║
║                                                                      ║
║  ┌──────────────┐   ┌──────────────┐   ┌──────────────────────────┐  ║
║  │   MongoDB    │   │    Redis     │   │        RabbitMQ          │  ║
║  │              │   │              │   │                          │  ║
║  │  Girder data │   │ Real-time    │   │  Celery message broker   │  ║
║  │  persistence │   │ notifications│   │  (job queues)            │  ║
║  └──────┬───────┘   └──────┬───────┘   └────────────┬─────────────┘  ║
║         │                  │                        │                ║
║         └──────────────────┼────────────────────────┘                ║
║                            │                                         ║
║  ┌─────────────────────────▼──────────────────────────────────────┐  ║
║  │                    Girder Server                               │  ║
║  │            (diadema-test-girder :8080)                         │  ║
║  └────────────────────────────────────────────────────────────────┘  ║
║         │ Celery (AMQP)                      │ HTTP(S) jobs              ║
║  ┌──────▼────────────┐              ┌────────▼─────────────────────┐ ║
║  │  celery-worker    │              │  hive_worker containers      │ ║
║  │  queues:          │              │  (MRIQC, FreeSurfer, LST-AI, │ ║
║  │  celery, local    │              │   bids-validator), by URL    │ ║
║  └───────────────────┘              └──────────────────────────────┘ ║
╚══════════════════════════════════════════════════════════════════════╝
```

---

## 2. Supporting infrastructure

### MongoDB
The main database where Girder stores everything: users, folders, files (metadata), jobs, plugin settings, analysis results. Binary files (NIfTI images, output) are **not** in the database but in the assetstore.

### Redis
Used exclusively by Girder for **real-time notifications** to the browser. When a job changes state (running, completed, error), Girder publishes the event on Redis and the browser receives it via Server-Sent Events without having to poll.

### RabbitMQ
The broker of **Girder's own queues only**. Girder 5 core publishes folder/collection delete and copy and
assetstore import as Celery tasks on `local` (`girder/tasks.py`); `nifti_viewer` adds `nifti_ingest` there.
A generic worker next to Girder consumes `celery,local` (database and assetstore access). The compute tools
do **not** use RabbitMQ: they are `girder_jobs` documents with `handler="diadema_pull"`, delivered over HTTP(S)
to workers registered by URL (or claimed by them, §13).

---

## 3. Startup sequence

When the stack starts, the containers come up in an order guaranteed by their dependencies:

```
  [1] MongoDB, Redis, RabbitMQ
        │  (healthcheck: ready to accept connections)
        ▼
  [2] init-permissions
        │  (ensures the assetstore volume is writable by the
        │   girder user before the server starts)
        ▼
  [3] Girder Server
        │  ┌─ installs the plugins (oauth2, nifti_viewer, bids_hive, bids_import)
        │  ├─ runs bootstrap_girder.py
        │  │     ├── creates the assetstore if it does not exist
        │  │     ├── applies settings (brand, registration policy, ...)
        │  │     └── creates the admin user if it does not exist
        │  └─ starts uvicorn girder.asgi:app (ASGI)
        │  (healthcheck: responds on /api/v1/system/version)
        ▼
  [4] All workers
        │  (wait for Girder to be healthy)
        ├─ celery-worker connects to RabbitMQ (queues celery, local)
        └─ tool workers listen for jobs over HTTP (or poll Girder)
```

---

## 4. The role of the Girder Server

Girder is the heart of the system. It is responsible for:

```
  Browser / Client
       │
       │  HTTP / REST API (:8080)
       ▼
  ┌──────────────────────────────────────────────┐
  │               Girder Server                  │
  │                                              │
  │  ┌────────────┐    ┌─────────────────────┐   │
  │  │    Auth    │    │    File Storage     │   │
  │  │            │    │                     │   │
  │  │ - login    │    │ - upload NIfTI file │   │
  │  │ - token    │    │ - download file     │   │
  │  │ - perms    │    │ - assetstore on     │   │
  │  └────────────┘    │   filesystem        │   │
  │                    └─────────────────────┘   │
  │  ┌──────────────────────────────────────┐    │
  │  │           Job tracking               │    │
  │  │                                      │    │
  │  │ - creates job with state QUEUED      │    │
  │  │ - delivers it to a tool worker       │    │
  │  │ - updates state (RUNNING/SUCCESS/    │    │
  │  │   ERROR) when the worker responds    │    │
  │  └──────────────────────────────────────┘    │
  │  ┌──────────────────────────────────────┐    │
  │  │              Plugins                 │    │
  │  │                                      │    │
  │  │ - add their own REST routes          │    │
  │  │ - define Girder's local-queue tasks  │    │
  │  │ - extend the web interface           │    │
  │  └──────────────────────────────────────┘    │
  └──────────────────────────────────────────────┘
```

### The assetstore
Binary files (NIfTI images, report PDFs, analysis output) are not stored in MongoDB but in a filesystem directory called the **assetstore**. Only the metadata (name, size, checksum, path) remain in MongoDB. This lets Girder handle even very large files without burdening the database.

```
  Upload of a NIfTI file
  ┌──────────┐           ┌──────────────┐         ┌────────────────┐
  │  Client  │──────────►│    Girder    │────────►│   Assetstore   │
  │          │  HTTP PUT │              │  write  │  (filesystem   │
  │          │           │  - validate  │  binary │   /data/       │
  │          │           │  - generate  │         │   assetstore/) │
  │          │           │    an ID     │         └────────────────┘
  │          │◄──────────│  - save      │
  │          │  file ID  │    metadata  │────────►┌────────────────┐
  └──────────┘           │  on MongoDB  │  save   │    MongoDB     │
                         └──────────────┘  metad. │  { _id, name,  │
                                                  │    size, path }│
                                                  └────────────────┘
```

---

## 5. Plugins: how they extend Girder

The plugins are **Python packages** installed in the same process as Girder. At startup Girder loads them automatically and each one can:

- add its own **REST endpoints** (e.g. `/api/v1/bids_hive/session/{folderId}/run/{toolId}`)
- define **Celery tasks** for Girder's `local` queue (file operations only)
- add **widgets** to the web interface

```
  Plugins installed in the girder container:

  girder_oauth2
  └── adds login via an external OAuth2 provider

  girder_nifti_viewer
  └── adds a UI widget for 3D visualization of NIfTI files

  girder_bids_hive
  ├── adds REST endpoints to launch the pipelines
  └── creates the "diadema_pull" jobs delivered to the tool workers

  girder_bids_import
  └── BIDS dataset upload: staging, validation, promotion
```

---

## 6. The workers

**Generic Girder worker** (`girder-worker` in dev, `celery-worker` in testing/full): same image and volumes as
Girder, consumes `celery,local` with `--pool=solo --heartbeat-interval=0`. It runs only Girder's own file
operations. `girder_bids_hive/worker_entry.py` gives it two things: the broker settings needed with the solo pool
(no AMQP heartbeats, one message at a time, late ack) and the binding that keeps copied folders from inheriting
job state. It never moves to a remote node and never runs compute.

**Tool workers** (`hive-worker/`, one image per tool): no broker, no database, no assetstore. The admin registers
each one in `diadema.workers`; see `docs/aggiungere-un-worker.md`.

---

## 7. Lifecycle of a job

```
  POST /api/v1/bids_hive/session/{folderId}/run/{tool}   (user token)
    │  Girder checks permissions and manifest, resolves the inputs
    │  creates the Job (handler diadema_pull) → QUEUED
    ▼
  dispatcher ── POST {worker url}/jobs (worker secret) ──▶ free worker     (or the worker claims it, §13)
    │
  worker: PUT /job/:id (RUNNING, progress, log; job token in the body)
          GET /bids_hive/job/:id/file/:fileId        downloads the inputs
          runs the tool
          POST /bids_hive/job/:id/derivative         uploads the derivatives
          POST /bids_hive/job/:id/results            records the results
          PUT /job/:id (SUCCESS or ERROR)
    ▼
  Girder writes the session and item status from the job events; the browser is notified via Redis/SSE
```

A lease with a reaper requeues the jobs of a worker that stops answering.

**Memory.** A worker declares its cgroup memory limit (`memory_gib` in the claim body and in `/health`); Girder does
not give it, nor count for KEDA, jobs whose approved manifest asks for more (`resources.memory_gb`, the peak). A tool
killed for memory (`oom_kill` in `memory.events`) ends the job in `ERROR`, with no new attempt. While a job runs, the
worker keeps a marker file (0600, **holds the job token**) in the job directory: if the whole container is killed, the
restarted process finds it and reports the `ERROR` (or releases the job if the node was rebooted).

### Job state diagram

```
  QUEUED ──────► RUNNING ──────► SUCCESS
     ▲              │ └────────► ERROR / CANCELED
     └─ lease expired
```

---

## 8. How the workers communicate with Girder

The tool workers **have no direct access to MongoDB or the assetstore**. Everything goes through Girder's REST API
with a token scoped to the single job (§13 lists what it allows).

> In the full deployment (`deploy/full`) this worker↔Girder communication does **not** travel in clear text: the
> workers call `https://nginx/api/v1`, verifying the certificate against an internal CA. See
> [section 12 – Communication security (TLS/HTTPS)](#12-communication-security-tlshttps).

---

## 9. Specialized workers vs. generic worker

| Container | Delivery | What it runs |
|---|---|---|
| `celery-worker` | Celery, queues `celery,local` | Girder's own file operations, NIfTI parsing |
| `diadema-pull-worker` | HTTP job | MRIQC (participant and group) |
| `freesurfer-hive-worker`, `lstai-hive-worker` | HTTP job | FreeSurfer, LST-AI |
| `bids-validator-worker` | HTTP job | bids-validator |

The tool images are heavy (tens of GB) and do not belong in Girder's base image. MRIQC and bids-validator are
defined in every stack, FreeSurfer and LST-AI in the dev stack only; elsewhere see `docs/aggiungere-un-worker.md`.

---

## 10. The Docker volumes

```
  ┌──────────────────────────────────────────────────────────────────┐
  │                        Persistent volumes                        │
  │                                                                  │
  │  mongodb_data          → MongoDB database                        │
  │  rabbitmq_data         → RabbitMQ queues and messages            │
  │  girder_data           → pip cache, girder user local data       │
  │  girder_assetstore     → binary files uploaded by users          │
  │  freesurfer_hive_subjects → subject folders kept by FreeSurfer   │
  └──────────────────────────────────────────────────────────────────┘

  Note: girder_assetstore is shared by Girder and the generic worker.
  The tool workers ALWAYS access files through Girder's API,
  never by mounting the assetstore volume.
```

---

## 11. Ports exposed on the host

The externally visible ports depend on the stack.

**Dev stack (root `docker-compose.yml`)** – HTTP, convenient for development:

```
  HOST
  ├── :8080  →  Girder HTTP (UI + REST API)
  └── 127.0.0.1 only: MongoDB :27017, Redis :6379, RabbitMQ :5672 and :15672
```

**Testing stack (`deploy/testing`)** – HTTP:

```
  HOST
  ├── :8080            →  Girder HTTP (GIRDER_PORT)
  └── 127.0.0.1:15672  →  RabbitMQ Management UI
```

**Full stack (`deploy/full`)** – the only public entry point is nginx, over HTTPS:

```
  HOST
  ├── :80    →  nginx  → 301 redirect to :443
  ├── :443   →  nginx  → TLS terminated here, internal proxy to girder:8080
  ├── 127.0.0.1:8081  →  Girder direct, plain HTTP (debug; bypasses nginx)
  └── 127.0.0.1:15672 →  RabbitMQ Management UI (diagnostics)
```

See [section 12 – Communication security (TLS/HTTPS)](#12-communication-security-tlshttps)
for the TLS details.

---

## 12. Communication security (TLS/HTTPS)

In the **full stack (`deploy/full`)** all application traffic is encrypted: both the
browser traffic to the interface and — crucially — the **job** traffic
(worker → Girder). TLS is terminated at **nginx**; behind the proxy, on the isolated
internal Docker network, traffic stays in HTTP towards `girder:8080`.

```
  browser ──HTTPS──▶ nginx:443 ──HTTP (internal network)──▶ girder:8080
  worker  ──HTTPS──▶ nginx:443 ──HTTP (internal network)──▶ girder:8080
                       ▲
                       └─ server certificate, SAN: nginx, localhost,
                          ${DIADEMA_PUBLIC_HOST}, 127.0.0.1,
                          ${DIADEMA_EXTRA_SAN}
```

### Internal CA and certificate generation (`init-certs`)

A dedicated init service, **`init-certs`**, generates an **internal self-signed CA** and a
server certificate at first startup, stored in a shared volume (`certs`):

```
  [1] MongoDB, Redis, RabbitMQ  (healthy)
  [2] init-permissions          (assetstore volume writable)
  [2] init-certs                (generates ca.crt/ca.key + server.crt/server.key)
        │  - idempotent: if server.crt already exists, it regenerates nothing
        │  - SAN: DNS:nginx, DNS:localhost, DNS:${DIADEMA_PUBLIC_HOST}, IP:127.0.0.1,
        │         plus the names in ${DIADEMA_EXTRA_SAN}
        ▼
  [3] Girder Server  →  [4] nginx + workers  (mount the `certs` volume read-only)
```

The CA is never committed: it lives only in the Docker volume. The browser will show a
warning about the self-signed certificate until `ca.crt` is imported into the local trust
store (extractable with `docker compose cp nginx:/etc/nginx/certs/ca.crt ./ca.crt`).

### Certificate verification in the jobs

The workers call Girder over `https://nginx/api/v1` (`GIRDER_API_URL`). Certificate verification is **not disabled**: each
client container (girder + workers) mounts the CA and points to it via the standard
**`REQUESTS_CA_BUNDLE`** variable (tool workers: `/etc/nginx/certs/ca.crt`; Girder and the generic worker:
`bundle.crt`, system CAs plus the internal one), so `GirderClient`/`requests`
validate the chain against the internal CA. An invalid certificate makes the call fail.

```
  worker
    │  GirderClient(apiUrl="https://nginx/api/v1")
    │  requests verifies the cert with REQUESTS_CA_BUNDLE → ca.crt
    ▼
  nginx (TLS) ──▶ girder:8080
```

### HTTP→HTTPS redirect

nginx accepts port 80 only to redirect (`301`) to `https://`. No application content
travels in clear text. The `X-Forwarded-Proto: https` header is propagated to Girder so
that the public URLs it generates are consistent.

### Server internal loopback

Some of the plugin's REST routes instantiate a `GirderClient` that calls back into the
**same** Girder instance during a browser request. With `X-Forwarded-Proto: https` the URL
derived from the request would become the public HTTPS address, causing the call to
needlessly leave through the network (hairpin via nginx). For this reason those calls use
an **internal loopback** over HTTP (`_internal_api_url()` → `http://localhost:8080/api/v1`)
that never leaves the container.

### Current limits (out of scope)

- The **dev stack** at the root stays pure HTTP (development convenience).
- The **RabbitMQ** broker (AMQP), **MongoDB** and **Redis** communicate in clear text but
  **only** on the internal Docker network, not exposed to the host.
- A public certificate (e.g. Let's Encrypt) is not provided: trust is based on the internal
  CA, suitable for container-to-container communication.

## 13. Remote workers

### 13.1 Pull workers (tools on the HTTPS job model)

The push workers of BIDS Hive are called by Girder, so they must be reachable from it. A worker elsewhere
(another machine or cluster, behind NAT) is registered in `diadema.workers` with `mode: pull`: no URL, no
inbound port, no VPN. It only makes HTTPS calls to Girder's public URL.

```
  pull worker ──POST /bids_hive/workers/claim──▶ Girder   (worker secret header; version, tools, manifests)
              ◀── {job, jobToken} ──────────────          (same rules as push delivery, or {"job": null})
              ──GET /bids_hive/job/:id/file(s), PUT /job/:id, POST /bids_hive/job/:id/{derivative,results,release}──▶
  KEDA        ──GET /bids_hive/workers/queue──▶ {"queued": n}
```

The dispatcher skips pull workers. Replicas share one registration; each process runs one job at a time, so a
KEDA `ScaledJob` can scale from zero (`WORKER_MAX_JOBS=1`). Lease, reaper and per-job tokens are the same as
for push. Examples in `deploy/remote-worker/`, guide in `docs/aggiungere-un-worker.md`.

**What a worker can reach** (push and pull alike). It gets one token per job, scoped to that job, and no token
of the job owner. With it, while the job is RUNNING, it can read the files the server chose for the job (inputs,
BIDS sidecars and inherited metadata; for a dataset tool, the target folder tree), with the owner's READ checked
again at each request, write the job's progress, logs and results, and nothing else. A compromised worker machine
still sees the patient images of the jobs it runs, and its secret lets it claim further jobs of its tools: trust
it accordingly and revoke it from the admin page (running jobs are requeued and their tokens removed at once).

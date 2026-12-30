# Remote workers

**You need:** a Docker host that can reach Girder (or reach it over HTTPS), an admin account in Girder, and the
worker's secret from the admin page. Read [Workers](../admin/workers.md) first: it explains the two modes.

A worker runs a tool image built from `hive-worker/`. It never touches the database or the assetstore. It reads and
writes through the Girder REST API, with a token that is valid for one job.

## Choose a mode

| Mode | Who calls whom | Use when | Needs |
|---|---|---|---|
| **Girder delivers** (push) | Girder calls the worker | Same Docker network or cluster as Girder | A URL that Girder can reach, the secret |
| **Worker asks** (pull) | The worker calls Girder | Another machine, another cluster, behind NAT | Outbound HTTPS to Girder, the secret |

Pull needs no open inbound port and no VPN. The worker checks Girder's certificate and sends the secret in the
`X-Diadema-Worker-Secret` header.

## Variables

| Variable | Meaning |
|---|---|
| `GIRDER_API_URL` | URL with `/api/v1`. Must be `https` in pull mode. Plain `http` only for internal hosts |
| `WORKER_SECRET` | Secret from the admin page |
| `WORKER_TOOLS` | Tools to offer, comma separated (default in the compose files: `mriqc,mriqc-group`) |
| `WORKER_MODE` | `push` (default in the image) or `pull`. The pull compose file sets it |
| `WORKER_MAX_JOBS` | Pull only: exit after N jobs (0 = never, the default). The pull compose file passes it on |
| `WORKER_MAX_IDLE` | Pull only: exit after N seconds without work (0 = never, the default). The pull compose file passes it on |
| `REQUESTS_CA_BUNDLE` | Path to the internal CA, to verify Girder (see the full stack) |
| `WORKER_SECRET_FILE` | Instead of `WORKER_SECRET`: a file with the secret. The worker reads it and **deletes** it before any tool runs, so the file must be a writable copy |
| `WORKER_MEMORY_GB` | Memory the worker declares to Girder, used only when the container has no memory limit |
| `WORKER_IMAGE` | Image reference with its digest, recorded as `Container` in the derivatives (the registry host is removed). Set it in the container environment. In `compose.push.yml` the same name also selects the image |
| `WORKER_TOOL_VERSION` | Tool version used if the tool does not answer in time. The tool images already set it |

## Memory

Each manifest states the peak memory of its tool: MRIQC 12 GiB, FreeSurfer 30 GiB, LST-AI 16 GiB. A worker declares
its container memory limit (or `WORKER_MEMORY_GB`) and gets only the jobs that fit. A worker that declares nothing
gets all jobs of its tools. Each job log records the memory peak.

## Push: Docker on the same network

1. In the admin page ([Workers](../admin/workers.md)), add the worker in *Girder delivers* mode, enter its URL and
   tools, tick **Enabled**, and click **Save configuration**. Copy the secret that appears.
2. Find the Docker network of Girder:

    ```bash
    docker network ls
    ```

    Use the network that the Girder containers are attached to (for example the `*-network` of your stack).
3. Create `deploy/remote-worker/.env` with the values. Keep the secret out of the command line and of the shell
   history. The file is git-ignored, and the command makes it readable by you only (`600`). It creates the file only
   if it does not exist, so run it once:

    ```bash
    [ -e deploy/remote-worker/.env ] || install -m 600 /dev/null deploy/remote-worker/.env
    ```

    Edit the file in your editor and set:

    ```
    GIRDER_NETWORK=<girder-network-name>
    WORKER_SECRET=<secret from the admin page>
    ```

4. Start the worker from the repository root:

    ```bash
    docker compose -f deploy/remote-worker/compose.push.yml up -d --build
    ```

    The service is `hive-mriqc-push`, so the URL to register is `http://hive-mriqc-push:8000`.
5. In the admin page, click **Test**, then **Approve** each manifest.

!!! warning "To verify"
    This procedure was not run on a new worker for this pass. The steps come from the compose file and the admin page.

## Pull: Docker on another machine

1. In the admin page, add the worker in *Worker asks* mode, tick **Enabled**, and click **Save configuration**.
   Copy the secret.
2. Create `deploy/remote-worker/.env` as in the push steps (`600`, only the first time), and set:

    ```
    GIRDER_API_URL=https://<your-girder-host>/api/v1
    WORKER_SECRET=<secret from the admin page>
    ```

    Optional, `0` means no limit: `WORKER_MAX_JOBS=<n>` and `WORKER_MAX_IDLE=<seconds>`. The worker exits after that
    and Docker starts it again (`restart: unless-stopped`).

3. Start the worker from the repository root:

    ```bash
    docker compose -f deploy/remote-worker/compose.pull.yml up -d --build
    ```

4. Check that the worker appears in the admin table with a recent *Last contact*.

Notes:

- The container filesystem is read-only. Only `/tmp` and the MRIQC cache are writable.
- The compose file limits the container to 4 CPUs and 12 GB of memory by default (`WORKER_CPUS`, `WORKER_MEMORY`).
  Set them in `.env` too.
- The pull compose file restarts the worker after it exits (`restart: unless-stopped`). Compose refuses to start the
  file when `WORKER_SECRET` or `GIRDER_API_URL` is empty, and says which variable is missing.
- For the internal CA of the full stack, copy `ca.crt` next to the compose file, mount it, and set `REQUESTS_CA_BUNDLE`.
  The lines are commented in `deploy/remote-worker/compose.pull.yml`. The host name in `GIRDER_API_URL` must be in
  the server certificate.

## FreeSurfer and LST-AI

The compose files in `deploy/remote-worker/` start the MRIQC worker only. Start FreeSurfer or LST-AI as a separate
container, on the Girder host or on another machine. Both images are very large. FreeSurfer also needs your own
license file.

1. Build the image from the repository root:

    ```bash
    docker build -f freesurfer-worker/Dockerfile.push -t hive-freesurfer-worker:8.1.0 .
    docker build -f lst-worker/Dockerfile.push -t hive-lstai-worker:1.2.0 .
    ```

2. In the admin page, add the worker in *Girder delivers* mode (same Docker network as Girder) with the URL
   `http://hive-freesurfer:8000` or `http://hive-lstai:8000`, and the tool `freesurfer` or `lstai`; tick **Enabled** and
   click **Save configuration**. Copy the secret that appears.
3. For each worker, write a file outside the repository, readable by you only (`~/hive-freesurfer` or `~/hive-lstai`):

    ```
    GIRDER_API_URL=http://girder:8080/api/v1
    WORKER_SECRET=<secret from the admin page>
    ```

4. Start the container. `<girder-network>` is the Docker network of Girder (`docker network ls`).

    ```bash
    docker run -d --name hive-freesurfer --network <girder-network> --env-file ~/hive-freesurfer \
        --restart on-failure:5 --stop-timeout 60 --security-opt no-new-privileges \
        --log-opt max-size=10m --log-opt max-file=3 \
        -v /path/to/license.txt:/license/license.txt:ro -v hive-freesurfer-subjects:/data/subjects \
        hive-freesurfer-worker:8.1.0
    ```

    ```bash
    docker run -d --name hive-lstai --network <girder-network> --env-file ~/hive-lstai \
        --restart on-failure:5 --stop-timeout 60 --shm-size 2g --security-opt no-new-privileges \
        --log-opt max-size=10m --log-opt max-file=3 \
        hive-lstai-worker:1.2.0
    ```

5. In the admin page, click **Test**, then **Approve** the manifest.

On another machine, use *Worker asks* mode: leave out `--network`, set `GIRDER_API_URL` to the `https` URL of Girder,
and add `WORKER_MODE=pull` to the file. For the internal CA, also mount `ca.crt` and set `REQUESTS_CA_BUNDLE`.

!!! warning "To verify"
    The licence file must be readable by the container's non-root user (not mode 600).
    These `docker run` commands were written from the Dockerfiles and the compose files, and were not run.

## Stopping a worker

- When you stop a worker (`docker compose stop`, a pod deleted), it stops the running tool, gives the job back to the
  queue and deletes the job folder with the downloaded images. The compose files give it 60 seconds (`stop_grace_period`); keep at least
  that if you write your own.
- FreeSurfer subject folders kept on purpose (keep option, resume) are not deleted.
- At start, push and pull, the worker deletes the `diadema-*` folders left in `/tmp` by an earlier run. Give every
  worker its own `/tmp`: the containers and pods in this guide already do. Two workers on the same host without
  containers would delete each other's files.
- A file transfer that stays silent for more than 10 minutes fails the job instead of keeping the worker busy;
  status updates give up after 1 minute.

## Kubernetes

To install the whole suite on a cluster, see [Kubernetes](kubernetes.md). The steps below add a remote worker only.

**You need:** `kubectl` access to the cluster, a registry, and the secret of a pull worker. `scaledjob.yaml` also needs
[KEDA](https://keda.sh) installed first.

1. Build the image with `hive-worker/mriqc.Dockerfile` and push it to your registry.
2. Before `kubectl apply`, replace these placeholders in `deploy/remote-worker/k8s/`:

    | Placeholder | Where |
    |---|---|
    | `registry.example.org/hive-mriqc-worker:26.1.1` (the image) | `deployment.yaml`; in `scaledjob.yaml` the worker **and** the init container |
    | `https://girder.example.org/api/v1` (`GIRDER_API_URL`) | `deployment.yaml`, `scaledjob.yaml` |
    | `https://girder.example.org/api/v1/bids_hive/workers/queue` (queue URL) | `scaledjob.yaml` |
    | `203.0.113.10/32` | `networkpolicy.yaml`: put Girder's address, or the worker cannot reach Girder. The policy allows port 443 only |

3. Apply the manifests:

```bash
cd deploy/remote-worker/k8s
kubectl apply -f namespace.yaml -f networkpolicy.yaml
cp secret.example.yaml secret.yaml     # put the secret in it; the file is git-ignored
kubectl apply -f secret.yaml
kubectl apply -f deployment.yaml       # always-on replicas; start with this one
```

**Internal CA.** If Girder's certificate comes from an internal CA (the full stack), the manifests do not include it.
Create a ConfigMap with `ca.crt`, mount it in the worker container, and set `REQUESTS_CA_BUNDLE` to the file path.
With `scaledjob.yaml`, KEDA must trust the same CA too (see *MRIQC with KEDA* in `deploy/k8s/README.md`).

`scaledjob.yaml` scales from zero with KEDA. Use it only after `deployment.yaml` works. It restarts the container after
a failure (`restartPolicy: OnFailure`), so that an out-of-memory job is reported. It uses `imagePullPolicy: IfNotPresent`,
so pin the image by digest and change the digest after every rebuild. An init container hands the secret to the worker
as a file (`WORKER_SECRET_FILE`). Set the image of the init container too.

!!! warning "To verify"
    The Kubernetes path and KEDA were not run for this guide. The first pod of a new worker must start once so the admin
    can Approve its manifests.

## You should now see

- The worker in the admin table, with a successful **Test** (push) or a recent *Last contact* (pull).

## Next

- [Workers](../admin/workers.md): Test and Approve
- [Developer: add a tool](../developer/add-a-tool.md)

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
- The compose file limits the container to 4 CPUs and 10 GB of memory by default (`WORKER_CPUS`, `WORKER_MEMORY`).
  Set them in `.env` too.
- The pull compose file restarts the worker after it exits (`restart: unless-stopped`). Compose refuses to start the
  file when `WORKER_SECRET` or `GIRDER_API_URL` is empty, and says which variable is missing.
- For the internal CA of the full stack, copy `ca.crt` next to the compose file, mount it, and set `REQUESTS_CA_BUNDLE`.
  The lines are commented in `deploy/remote-worker/compose.pull.yml`. The host name in `GIRDER_API_URL` must be in
  the server certificate.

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

Build and push the image, replace the placeholders in `deploy/remote-worker/k8s/`, then apply the manifests:

```bash
cd deploy/remote-worker/k8s
kubectl apply -f namespace.yaml -f networkpolicy.yaml
cp secret.example.yaml secret.yaml     # put the secret in it; the file is git-ignored
kubectl apply -f secret.yaml
kubectl apply -f deployment.yaml       # always-on replicas; start with this one
```

`scaledjob.yaml` scales from zero with KEDA. Use it only after `deployment.yaml` works.

!!! warning "To verify"
    The Kubernetes path and KEDA were not run for this guide. The first pod of a new worker must start once so the admin
    can Approve its manifests.

## You should now see

- The worker in the admin table, with a successful **Test** (push) or a recent *Last contact* (pull).

## Next

- [Workers](../admin/workers.md): Test and Approve
- [Developer: add a tool](../developer/add-a-tool.md)

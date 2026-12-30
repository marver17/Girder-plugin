# Building the images inside the cluster

With a slow upload, `docker push` from home is not practical. Here a BuildKit pod in the cluster builds the images:
only the files copied by the Dockerfiles (a few MB) leave the developer's machine, the datacentre downloads the
base images and the push to Harbor stays inside the cluster network, with no Traefik or load balancer for the blobs.

Two ways, in the same namespace and with the same NetworkPolicies:

- **Standalone Jobs** (`components/build/job.sh`, recommended for long builds): one Job per image; once the Job is
  started, the PC can disconnect. See [Standalone Jobs](#standalone-jobs).
- **Interactive builder** (`build.sh --cluster`): the `kubectl exec` stream from the PC stays open for the whole
  build and drops (websocket 1006) if a kube-apiserver restarts.

> **Status (2026-12-26).** Interactive: build and push succeeded for validator (28 s), MRIQC (3 min) and LST-AI
> (25 min). Job: build and push succeeded for dnsmasq, mongo, redis, rabbitmq, postgres, keycloak and
> freesurfer-worker; girder was extremely slow because of the final `chown -R` of the Dockerfile (more than 40 min
> stuck at that step), removed from the Dockerfile: the full build with the new Dockerfile takes 7 min.

## How it works

| Piece | Where |
|---|---|
| Pod `buildkitd-0` (rootless BuildKit), cache on a 60Gi volume | namespace `neurogirder-build`, `deploy/k8s/components/build/buildkit.yaml` |
| buildx builder `neurogirder` (`remote` driver, `kube-pod://`: goes through `kubectl exec`) | developer's machine |
| Push credentials | interactive: the client's Docker configuration, passed with the buildx session. Job: `harbor-push` Secret |
| `harbor.neurogirder.internal` inside the pod | `hostAliases` → ClusterIP of `harbor-core`, over HTTP |
| Harbor token | the client asks `https://harbor.neurogirder.internal/service/token` for it (a few hundred bytes) |

Image names do not change: the nodes pull them from `harbor.neurogirder.internal/neurogirder/...` as before.
Traffic between the builder and `harbor-core` is in clear on the pod network, like that between Traefik and
`harbor-core`.

## Prerequisites

- `docker` with the `buildx` plugin, `kubectl`, the cluster kubeconfig.
- The machine resolves `harbor.neurogirder.internal` and reaches Harbor on 443 (login and token needed).
- Docker trusts the internal CA for `docker login`: the overlay's `ca.crt` copied to
  `/etc/docker/certs.d/harbor.neurogirder.internal/ca.crt`.
- Harbor installed, private project `neurogirder`, overlay with `certs/ca.crt`.
- Cluster with a working kube-controller-manager and a StorageClass for the volume (here `csi-cinder-sc-delete`).
- Volume quota: another 60Gi.
- The nodes can create user namespaces without privileges (see [Known problems](#known-problems)).

## Commands

From the repository root, with `export KUBECONFIG=<cluster kubeconfig>`.

Once only:

```bash
# 1. the builder may enter harbor-core (touches the harbor namespace: the cluster administrator applies it)
kubectl apply -f deploy/k8s/components/build/harbor-netpol.yaml
# 2. robot with push, valid 30 days, and docker login (uses the Harbor admin password)
deploy/k8s/components/build/harbor-robot-push.sh <overlay>
```

At each build:

```bash
deploy/k8s/components/build/builder.sh up
REGISTRY=harbor.neurogirder.internal/neurogirder OVERLAY=<overlay> deploy/k8s/build.sh --cluster
# tool images, only when needed
REGISTRY=harbor.neurogirder.internal/neurogirder OVERLAY=<overlay> deploy/k8s/build.sh --cluster mriqc-worker
deploy/k8s/components/build/builder.sh down    # frees CPU and memory, the cache stays
```

`build.sh --cluster` without arguments builds girder (through `girder-base`, also pushed to Harbor),
the web app, the validator and dnsmasq, and copies the infrastructure images (mongo, redis, rabbitmq, postgres,
keycloak): source pinned by digest, same name and tag as in the overlays, `linux/amd64` only. The index digest in
Harbor is not that of the public registry.

To try the builder without Harbor or credentials:

```bash
docker buildx build --builder neurogirder --output type=cacheonly -f bids-validator-worker/Dockerfile .
```

## Verification

```bash
kubectl -n neurogirder-build get pod,pvc          # buildkitd-0 Running 1/1, volume Bound
docker buildx inspect neurogirder                 # Status: running
docker buildx imagetools inspect harbor.neurogirder.internal/neurogirder/girder:<tag>   # manifest only
```

(`imagetools` must be run with `SSL_CERT_FILE=deploy/k8s/overlays/<overlay>/certs/ca.crt`.) The build log is shown
in the terminal; the pod log with `kubectl -n neurogirder-build logs -f buildkitd-0`.

## Standalone Jobs

The PC creates two objects and leaves: the ConfigMap `build-ctx-<commit>` (compressed `git archive` without
`guide/`, `docs/`, `trame-app/`, `web/`, a little under 1 MiB; over 1 MiB the script stops; for `web` a separate
ConfigMap `build-ctx-web-<commit>` with `web/`, `components/web/` and the plugin web clients) and a Job
`build-<name>-<commit>` that uses the same rootless image as `buildkitd-0` with `buildctl-daemonless.sh`. The
context comes from the commit (`COMMIT=`, default `HEAD`): uncommitted changes are not included.

The Job pushes to `harbor-core:80/neurogirder/...`. With that name (the internal `CORE_URL`) Harbor gives an http
token realm (`http://harbor-core:80/service/token`), so the login also stays inside the cluster; with the public
name the realm would be `https` on 443, which does not exist from the pod. The repositories are the same ones the
nodes pull from.

Once (and at every expiry, 7 days; to redo it, first delete the `push-job` robot in Harbor), after
`builder.sh up` and `harbor-netpol.yaml`:

```bash
deploy/k8s/components/build/harbor-robot-push.sh <overlay> --secret   # admin password from .harbor-admin
```

Build (one Job per name, in parallel on the nodes; `girder` does `girder-base` and then `girder`):

```bash
deploy/k8s/components/build/job.sh <overlay> girder web bids-validator-worker dnsmasq \
    mongo redis rabbitmq postgres keycloak
deploy/k8s/components/build/job.sh <overlay> freesurfer-worker      # also mriqc-worker, lstai-worker
kubectl -n neurogirder-build get job                                # Complete 1/1
kubectl -n neurogirder-build logs -f job/build-girder-<commit>      # interrupting it does not stop the build
```

- `NOPUSH=1` builds without pushing and without the secret (for `girder` it stops at the base).
- `backoffLimit: 2`, 6 hour limit. No shared cache: each attempt starts from zero.
- MRIQC, FreeSurfer and LST-AI use an ephemeral Cinder volume (60, 80, 60 GiB, quota needed), deleted with the
  pod: after a finished Job they stay until the Job is deleted. The other images use the node disk.
- Running a finished name again replaces the Job; a running one is not touched.
- `job.sh` does not touch the overlay tags: when the Jobs of girder, web, validator and dnsmasq of the same commit
  are `Complete` (`--tag-only` puts the same tag on all four),
  `TAG=<commit> OVERLAY=<overlay> REGISTRY=<harbor>/neurogirder deploy/k8s/build.sh --tag-only`.
- A failed attempt leaves its pod and ephemeral volume until the Job is deleted: FreeSurfer can reach
  3 x 80 GiB of quota.
- Cleanup: `kubectl -n neurogirder-build delete job --all` and `delete configmap build-ctx-<commit>`.

### Security

- The `RUN` steps of the Dockerfiles are **not isolated** from BuildKit (`--oci-worker-no-process-sandbox`, same
  user): a malicious dependency can read the push secret and, having internet egress, take it out.
- The `harbor-push` Secret (only in `neurogirder-build`) can overwrite any tag of the `neurogirder` project,
  including those the nodes run; whoever can read Secrets or create pods in the namespace can read it too.
  When the builds are done: `kubectl -n neurogirder-build delete secret harbor-push` and delete the robot in Harbor.
- Seccomp and AppArmor `Unconfined` (required by rootless BuildKit), no ServiceAccount token, egress limited
  as for the builder (no private networks, except `harbor-core:8080`).

## Updates

1. Commit the changes: the tag is the short commit, and with a dirty tree `--cluster` stops (or use `TAG=<tag>`).
2. `builder.sh up`, `build.sh --cluster`, `builder.sh down`. The cache makes later builds fast.
3. `kubectl -n neurogirder delete job girder-bootstrap` and `kubectl apply -k deploy/k8s/overlays/<overlay>`
   (`build.sh` writes the overlay's `tag/` file).

Expired robot: delete the `push` robot in Harbor and run `harbor-robot-push.sh` again; `docker logout
harbor.neurogirder.internal` removes the credentials from the client. To change the BuildKit version, update the
digest in `buildkit.yaml`. `builder.sh delete` removes namespace, cache, builder and the NetworkPolicy in `harbor`.

## Known problems

| Symptom | Cause and fix |
|---|---|
| The StatefulSet does not create `buildkitd-0`, no events | kube-controller-manager not running: a control plane problem, not a builder one |
| The pod goes into `CrashLoopBackOff` with `operation not permitted` / `newuidmap` | Ubuntu 24.04 restricts user namespaces (`kernel.apparmor_restrict_unprivileged_userns=1`). The node administrator decides: sysctl to 0 on the workers. Not needed on RKE2 with Ubuntu 24.04 (2026-12-26) |
| Push: `i/o timeout` or `connection refused` towards `harbor-core` | `harbor-netpol.yaml` is missing, or the Service was recreated: run `builder.sh up` again |
| Push: error towards `harbor.neurogirder.internal:443` from the pod | Harbor answered with an `https` URL: with the interactive builder the client asks for the token (tested); the Jobs push to `harbor-core:80` |
| `401 Unauthorized` on the token | `docker login` is missing or the robot expired |
| `x509: certificate signed by unknown authority` on the token | the overlay's `certs/ca.crt` is not Harbor's CA |
| `no space left on device` | cache volume full: `docker buildx prune --builder neurogirder`, or enlarge the PVC (FreeSurfer and LST-AI: layers of many GB, succeeded with 60 and 80 GiB) |
| Docker Hub `429 Too Many Requests` | anonymous access limit: try again later |

## Other clusters

The only cluster-specific things are: the StorageClass in `buildkit.yaml`, the `harbor-core` Service in the `harbor`
namespace (official chart, `expose.type=ingress`), the labels used by the NetworkPolicies, the Harbor name. Private
networks are excluded from the builder egress: if the apt, pip or npm mirrors are internal, add a rule.

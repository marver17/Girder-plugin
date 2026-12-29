# Kubernetes deployment (alpha)

Plain manifests for `kubectl apply -k`, mirroring `deploy/testing` and `deploy/full`. Choices and checks for the
real test cluster are in [`docs/deploy-test.md`](../../docs/deploy-test.md).

```
base/                  MongoDB, Redis, RabbitMQ, Girder, bootstrap Job, celery-worker, bids-validator, Ingress, NetworkPolicy
components/            optional: keycloak, web (the new app on /app), traefik, dnsmasq, local-storage, harbor (Helm), mriqc, mriqc-keda, freesurfer, freesurfer-keda, lstai, lstai-keda
overlays/minikube      local trial
overlays/example       copy it for a real cluster (registry, sizes, allowed IP)
build.sh               build (and push) the project images
gen-secrets.sh         passwords, internal CA and server certificate, registry credentials (git-ignored)
prepare-node.sh        data folders for components/local-storage
coredns-forward.sh     CoreDNS forwards neurogirder.internal to dnsmasq (cluster admin)
minikube/setup.sh      trial Harbor and images on minikube
smoke-test.py          registers the validator worker and checks a deployment with synthetic data
```

## Names and TLS

The services are `girder.neurogirder.internal`, `keycloak.neurogirder.internal` and
`harbor.neurogirder.internal`. TLS ends at the Ingress with a certificate signed by the internal CA created by
`gen-secrets.sh` (SANs: the three names and the Ingress IP). Girder, the workers and the Python client verify it
(`REQUESTS_CA_BUNDLE=<ca.crt>` on client machines). Never use `verify=False` or plain HTTP.

| Where | What it needs |
|---|---|
| Researcher machines | the three names → Ingress IP (split DNS to dnsmasq, or `/etc/hosts`), `ca.crt` in the system and browser, `REQUESTS_CA_BUNDLE` |
| Remote pull workers | the Girder name → Ingress IP (`extra_hosts`/`hostAliases` or split DNS), `ca.crt`, `REQUESTS_CA_BUNDLE` |
| Cluster nodes | `harbor.neurogirder.internal` in `/etc/hosts` (pulls happen before dnsmasq exists) and the CA in `/etc/containerd/certs.d/harbor.neurogirder.internal/` |
| Pods | CoreDNS forwards the zone to dnsmasq (`coredns-forward.sh`) |

The Ingress rule without a host is the fallback for access by IP; it needs the controller flag
`--default-ssl-certificate=neurogirder/tls`.

The only clear-text hop is Girder → push worker (`http://bids-validator-worker:8000`, inside the cluster,
restricted by NetworkPolicy), as in `deploy/full`: the worker server has no TLS.

## Access restriction (security requirement)

Every Ingress in `base/` and `components/` ships **closed** (`whitelist-source-range: 192.0.2.1/32`); the overlay
opens it. On a real cluster the whitelist means something only if all of this holds:

1. **`externalTrafficPolicy: Local` on the ingress controller Service is mandatory.** With `Cluster`, kube-proxy
   rewrites the source address to a node or pod-network address: every outside client then matches the pod CIDR
   and gets in.
2. **Mandatory check before loading any data:** from an address that is not allowed (e.g. a phone on 4G),
   `curl -k -o /dev/null -w '%{http_code}' https://<Ingress IP>/api/v1/system/version -H 'Host: girder.neurogirder.internal'`
   must give `403` (or no connection, `000`). **Any other code, `404` included, means the request got through:**
   close the firewall. Repeat for Keycloak and Harbor (their hosts answer `404` on that path when open), and after every change to the controller. (`-k` only for this negative test.)
3. **Allow as little of the pod network as possible.** Girder (for Keycloak), celery-worker and the push workers
   come in through the Ingress, and pod addresses are dynamic, so the entry is a CIDR, never a single pod. Use the
   real pod CIDR of the cluster; where the CNI offers separate address pools (e.g. Calico IPPool), give this
   namespace its own pool and allow only that. Never allow the node network or `0.0.0.0/0`. A second, internal-only
   entry point for in-cluster clients would remove the pod CIDR altogether: not implemented.
4. The firewall in front of the cluster stays the first barrier (`docs/deploy-test.md` §3).

## minikube

Needs docker, minikube, kubectl, helm, openssl, python3. Run from the repository root.

```bash
minikube start -p neurogirder --driver=docker --cpus=6 --memory=15g --addons=ingress
REGISTRY=harbor.neurogirder.internal/neurogirder deploy/k8s/build.sh   # also writes overlays/minikube/tag/
deploy/k8s/minikube/setup.sh          # secrets, data folders, Harbor, images; rerun after `minikube start`
kubectl --context neurogirder apply -k deploy/k8s/overlays/minikube
deploy/k8s/coredns-forward.sh neurogirder
deploy/k8s/smoke-test.py --ip "$(minikube -p neurogirder ip)"
```

The minikube overlay enables MRIQC, whose image neither `build.sh` nor `setup.sh` pushes: push it first as in
[MRIQC on minikube](#mriqc-on-minikube), or comment out `components/mriqc` in the overlay (the pod stays in
`ImagePullBackOff` otherwise). 15 GB of node memory are for MRIQC (pod limit 12Gi); 10 GB are enough without it.

Image tags are the short commit SHA, with `-dirty` when the tree has any change. `build.sh` writes them to
`overlays/<OVERLAY>/tag/` (git-ignored), so it must run before `apply -k`. Two different builds of a dirty tree
share a tag: `setup.sh` compares image digests and pushes again, but running pods keep the old image until they are
recreated on a node that does not have it. Use a clean commit for anything that matters. The infrastructure images
are pulled by digest (`build.sh`); the bases of the Girder and validator Dockerfiles are not pinned.

The admin password is `GIRDER_ADMIN_PASSWORD` in `overlays/minikube/.env`. To open the web UI, add the names to
your own `/etc/hosts` with `minikube ip` and import `overlays/minikube/certs/ca.crt`.

### Data on another disk

With `components/local-storage` (on in the minikube overlay) application data and the trial Harbor live under
`/mnt/neurogirder` on the node. Keep that component last in the list: it patches the volumes of the other ones.
To put them on another disk, mount a host folder there:

```bash
minikube start -p neurogirder --driver=docker --cpus=6 --memory=15g --addons=ingress \
    --mount --mount-string=/run/media/<user>/<label>:/mnt/neurogirder
```

Do **not** use `:/data` as the target: the minikube node mounts its own volume over `/data`, hiding yours.
The folder must be on a Linux file system (ext4): MongoDB and PostgreSQL do not work reliably on NTFS or on 9p
shares. On an NTFS partition, create an ext4 image file there (label it) and loop-mount it, without sudo:

```bash
udisksctl loop-setup -f <file.img>          # prints the device, e.g. /dev/loop31
udisksctl mount -b /dev/loopN               # mounts it under /run/media/<user>/<label>
```

The loop device does not survive a host reboot: run these two commands again **before** `minikube start`, then
`setup.sh`. The container images of the node stay in the minikube Docker volume on the system disk.

- The first time, on a new empty disk, run `NEUROGIRDER_NEW_DISK=1 deploy/k8s/minikube/setup.sh`: it writes the marker
  `.neurogirder-disk`. Later runs stop if the marker is missing (disk not remounted on the host: the node would see
  an empty folder on the system disk and MongoDB would start empty there).
- `--mount-string` is applied when the profile is created; to change it, delete and recreate the profile.
- A PV `hostPath` cannot change: a cluster installed with the old `/data/neurogirder` path needs its PVs (or the
  profile) recreated; the data is not moved.

## Real cluster

Harbor is assumed to exist. Otherwise install the optional one **after steps 1 and 4** below (it takes its TLS
certificate from `overlays/<name>/certs/`; run step 4 first without the `REGISTRY_*` variables, then again with the
robot account). With local storage, run `prepare-node.sh` on the node before it:

```bash
HARBOR_ALLOW=<node CIDR>,<pushing machine>/32 deploy/k8s/components/harbor/install.sh <context> <overlay> [--local-storage]
```

It generates the chart secrets (`overlays/<overlay>/.harbor-secrets.yaml`, keep it: the database keeps the first
password), applies a NetworkPolicy to the `harbor` namespace and closes the Ingress to `HARBOR_ALLOW`.

1. Copy `overlays/example` to `overlays/<name>` and set the registry, the storage and `<IP_RICERCATORE>/32`
   (Ingress whitelist and dnsmasq `loadBalancerSourceRanges`; read "Access restriction"). With local storage the
   assetstore PV and PVC sizes are patched together. The placeholder `192.0.2.1/32` keeps everything
   closed. **Keep the pod network in the Ingress whitelist** (`10.244.0.0/16` is minikube's): workers and Girder
   (to reach Keycloak) also go through the Ingress.
2. In Harbor create the project `neurogirder` and a pull robot account.
3. `OVERLAY=<name> REGISTRY=<harbor>/neurogirder deploy/k8s/build.sh --push` (from a clean commit). The pushing
   machine must resolve and trust Harbor (with the internal CA: `ca.crt` in `/etc/docker/certs.d/<harbor>/`) and be
   logged in with an account that can push (`docker login <harbor>`; the pull robot of step 2 cannot; on the trial
   Harbor, `admin` with the password in `overlays/<name>/.harbor-admin`). With the images already in Harbor,
   `TAG=<tag> OVERLAY=<name> REGISTRY=<harbor>/neurogirder deploy/k8s/build.sh --tag-only` only writes
   `overlays/<name>/tag/` (without `OVERLAY` it writes the tag of `minikube`). `overlays/<name>/` is git-ignored: on
   another machine copy it whole (`.env`, `certs/`, `registry.json`) from the one that installed the cluster, and never
   rerun `gen-secrets.sh` on an existing deployment (new passwords and CA: Girder no longer reaches MongoDB).
4. `REGISTRY_HOST=<harbor> REGISTRY_USER='<robot>' REGISTRY_PASSWORD=<secret> deploy/k8s/gen-secrets.sh <name> <Ingress IP>`
5. With local storage: run `prepare-node.sh` as root on the node.
6. `kubectl --context <ctx> apply -k deploy/k8s/overlays/<name>`, then `coredns-forward.sh <ctx>`.
7. `smoke-test.py --overlay <name> --register-only` (add `--ip <Ingress IP>` if the names do not resolve; the
   machine must be in the whitelist; the `admin` password is `GIRDER_ADMIN_PASSWORD` in `.env`), then *Admin → Plugins → BIDS Hive → Workers*: **Test** and
   **Approve**.

The cluster administrator provides: an ingress-nginx controller (namespace `ingress-nginx`,
`externalTrafficPolicy: Local` on its Service or the whitelist sees node IPs, the default-certificate flag), a CNI
that enforces NetworkPolicy, a LoadBalancer for dnsmasq, and the firewall in front of the cluster. ingress-nginx
is no longer maintained upstream: the annotations here are specific to it.

`components/local-storage` is for a **single node** (the `hostPath` volumes have no node affinity).
`coredns-forward.sh` expects the ConfigMap and Deployment `coredns` (kubeadm); RKE2 and k3s name or manage CoreDNS
differently: add the same forward block the way the distribution provides. The trial Harbor has a 20Gi registry
volume, small for the FreeSurfer or LST-AI images: set the size in `components/harbor/values.yaml` (and `pv.yaml`)
and commit it **before installing** Harbor (a static PV is not resized in place).

The bootstrap Job cannot be updated in place: after changing the image or its variables,
`kubectl -n neurogirder delete job girder-bootstrap` and apply again.

**Changing the Ingress IP:** the CA is constrained to the names under `neurogirder.internal` and to that IP, so
delete `overlays/<name>/certs/`, fix `INGRESS_IP` in `.env`, rerun `gen-secrets.sh`, apply, reinstall the Harbor
certificate and give the new `ca.crt` to clients and nodes. **Do not delete `.env` while data exists:** MongoDB,
RabbitMQ and PostgreSQL volumes (`Retain`) keep the passwords they were created with.

## Web app (optional)

`components/web` serves the new front end (`web/`) with a non-root nginx on `/app/`, on the Girder host; the
classic UI stays on `/`. List it in the overlay **before** `traefik`, open its Ingress like the others, and build the
`web` image (`build.sh` or `components/build/job.sh <overlay> web`). The full Content-Security-Policy is still
Report-Only. The OAuth return carries the session token in the query: the web nginx and its ingress-nginx Ingress
log no requests, and Traefik must keep its access log off (the RKE2 default).

## RKE2 (e.g. OpenStack)

RKE2 (new installations from 1.36; older ones may still run ingress-nginx) ships Traefik instead of ingress-nginx and its own CoreDNS. Start from the steps in
[Real cluster](#real-cluster) with these differences. Applied on an RKE2 cluster on
2026-12-26 (base, Keycloak, Traefik; KEDA ScaledJob paused; no job run, refusal of a non-allowed address not checked).

**Overlay.** Add `../../components/traefik` after `keycloak`: Ingresses get class `traefik`, answer on `websecure`
only (no redirect: port 80 returns 404 for these hosts), and are closed by the `Middleware` `allowlist`, which the
overlay patches (`/spec/ipAllowList/sourceRange`, including the pod CIDR, RKE2 default `10.42.0.0/16`). Drop
`dnsmasq` and `local-storage`, and remove the two patches copied from `overlays/example` (nginx
`whitelist-source-range` and `dnsmasq`): Traefik ignores the annotation, and an IP set there opens nothing. Set a StorageClass on the assetstore PVC and on every `volumeClaimTemplates` (there
may be no default one; with Cinder use a `Retain` class). The assetstore is `ReadWriteOnce`: enough, because
celery-worker and the bootstrap Job stay on Girder's node.

**Order.** First `allowed_cidrs` on the load balancer listeners (point 1 of the Octavia list below): it is the only
barrier until PROXY protocol works, so it comes before `install.sh` and `apply -k`. Then KEDA before `apply -k` if
`mriqc-keda` is enabled (its CRDs must exist), then Harbor:

```bash
HARBOR_ALLOW=<node CIDR>,<pushing machine>/32,<ADMIN_IP>/32 deploy/k8s/components/harbor/install.sh <context> <overlay> --traefik
```

Here the node CIDR in `HARBOR_ALLOW` is a deliberate exception to rule 3 of
[Access restriction](#access-restriction-security-requirement): the kubelet pulls through the load balancer. Without
PROXY protocol and `externalTrafficPolicy: Local` Traefik sees an internal address for every client, so that entry
lets everyone through: only `allowed_cidrs` protects Harbor (admin login included). Pulls may also arrive from a
pod-network address after Cilium SNAT (not measured): complete PROXY protocol before relying on Harbor, or add the pod
CIDR temporarily, only with `allowed_cidrs` already active.

**Building in the cluster** (slow upload from your machine): `build.sh --cluster` runs the build on a BuildKit pod
and pushes to Harbor from inside the cluster, see [`docs/build-nel-cluster.md`](../../docs/build-nel-cluster.md)
(in Italian). Long builds go as Kubernetes Jobs (`components/build/job.sh`), which keep running if the connection
from your machine drops. Tried on an RKE2 cluster on 2026-12-26.

`overlays/<name>/harbor-values.yaml`, if present, is added to the chart values (StorageClass, registry size,
`updateStrategy: {type: Recreate}` for RWO volumes).

**Traefik settings (cluster-wide, not part of the kustomization).**
`components/traefik/helmchartconfig.example.yaml`: read timeout (60 s by default, too short for long uploads),
PROXY protocol and `externalTrafficPolicy: Local`. There can be only one `HelmChartConfig` named `rke2-traefik`:
merge into the existing one, at its source. `components/traefik/tlsstore.example.yaml`, applied by hand, makes the
`neurogirder` certificate the default (access by IP). Traefik has no body size limit and does not buffer.

**Names.** Without dnsmasq, `coredns-forward.sh` is not used.

| Where | What |
|---|---|
| Researcher machines, remote workers | the names → public address, in the institute DNS or `/etc/hosts` |
| Pods | `hostAliases` in the overlay: `girder` and `keycloak` names → ClusterIP of `kube-system/rke2-traefik`. Kept inside the namespace and keeps the pod as source address, without touching CoreDNS or going out through the load balancer. Redo it if that Service is recreated |
| KEDA operator | same `hostAliases`, as the chart value `hostAliases` in your KEDA values file (kept across `helm upgrade`). A CoreDNS `rewrite` to `rke2-traefik.kube-system.svc.cluster.local`, set in the `rke2-coredns` `HelmChartConfig`, replaces both |
| Nodes (kubelet pulling from Harbor) | `/etc/hosts`: `<private address of the load balancer> harbor.neurogirder.internal`, and the node CIDR in `HARBOR_ALLOW` |

**Harbor CA on the nodes** (RKE2 manages containerd: do not edit `certs.d`). On every node that pulls, copy `ca.crt`
and write `/etc/rancher/rke2/registries.yaml`, then restart `rke2-agent` (`rke2-server` on control planes), one node
at a time:

```yaml
configs:
  harbor.neurogirder.internal:
    tls:
      ca_file: /etc/rancher/rke2/neurogirder-ca.crt
```

**OpenStack load balancer (Octavia): ask whoever manages the project.** A TCP listener opens a new connection, so
Traefik does not see the client address and the `Middleware` alone does not protect anything.

1. `allowed_cidrs` on listeners 80 and 443: allowed clients, remote workers, the pushing machine **and the node
   CIDR**. This is the first barrier and is required before installing anything.
2. PROXY protocol v2 on the 80/443 pools, together with the Traefik values above (all at once, or the site stops
   answering). `externalTrafficPolicy: Local` alone does not restore the client address. Until both are in place an
   outside client may arrive with a pod-network address and pass the whitelist.
3. `timeout_client_data` and `timeout_member_data` on 80/443 (Octavia default 50 s), for example 900000 ms, and a
   health monitor on the pools.
4. `allowed_cidrs` on 6443 (Kubernetes API) and 22 (SSH): VPN or admin addresses only.
5. Volume quota (GB and count), encrypted volume type, where to keep backups.

Then run the check of [Access restriction](#access-restriction-security-requirement) from an address that is not
allowed: it must give `403` or no connection, on Girder, Keycloak and Harbor.

## Keycloak (optional)

Keycloak runs with its own PostgreSQL; the admin password is `KEYCLOAK_ADMIN_PASSWORD` in `.env`. Girder and the
browser reach it under the same name (`https://keycloak.neurogirder.internal`), so the issuer matches; Girder
verifies it with the internal CA through `REQUESTS_CA_BUNDLE` (no verification is ever disabled).

1. Realm and confidential client, inside the pod (`KC_CLI_PASSWORD` keeps the password off the command line):

```bash
K="kubectl --context <ctx> -n neurogirder exec -it deploy/keycloak -c keycloak --"
$K bash
export KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kc.cfg; }
kc config credentials --server http://localhost:8080 --realm master --user admin
kc create realms -s realm=neurogirder -s enabled=true
kc create clients -r neurogirder -s clientId=girder -s enabled=true -s protocol=openid-connect \
   -s publicClient=false -s standardFlowEnabled=true -s directAccessGrantsEnabled=false \
   -s 'redirectUris=["https://girder.neurogirder.internal/api/v1/oauth/keycloak/callback"]'
kc get clients -r neurogirder -q clientId=girder --fields id     # then:
kc get clients/<id>/client-secret -r neurogirder
rm /tmp/kc.cfg; exit                                              # the file holds master admin tokens
```

2. Users: create them in the Keycloak console (or `kc create users -r neurogirder -f -` with a JSON on stdin) with a
   **verified** e-mail; Girder refuses unverified ones. Set the password in the console, or with
   `kc set-password -r neurogirder --username <user>` without `--new-password` (it prompts), never on the command
   line. Keep test-user passwords in `overlays/<name>/users.env` (git-ignored), not in `.env`: `.env` feeds the
   Secret, and every change to it restarts the pods.
3. Girder registration is `closed`, so create the Girder account first (*Admin → Users*, or `POST /api/v1/user` as
   admin) with the **same e-mail**: the first Keycloak login links to it. Accounts are linked by e-mail, so whoever
   administers the realm controls the Girder accounts in practice: create them **not** admin, and never give a
   Keycloak user the e-mail of a Girder admin.
4. *Admin → Plugins → OAuth2 Login* (or `PUT /api/v1/system/setting`, values in the request body, not the URL):
   `oauth.keycloak_server_url=https://keycloak.neurogirder.internal`, `oauth.keycloak_realm=neurogirder`,
   `oauth.keycloak_client_id=girder`, `oauth.keycloak_client_secret`, then `oauth.providers_enabled=["keycloak"]`.
   Leave `oauth.keycloak_provider_url` empty.
5. In the browser (with `ca.crt` imported): *Log In* → the Keycloak button.

Realm, client and users live in the Keycloak database volume and survive restarts. They are not created by the
manifests.

## Hardening

The namespace enforces Pod Security `restricted`: no pod needs root, capabilities or node volumes, and every
container runs with the image's own non-root user. MongoDB has a `root` user for administration and `girder` with
`readWrite` on its database only (created on an empty data folder). `readOnlyRootFilesystem` is set on Redis,
dnsmasq, the validator and FreeSurfer (not tried); MRIQC keeps a writable root; not on LST-AI (`HOME=/root` holds the
models and nnU-Net writes outside mounted paths).

## Tool workers

`bids-validator` is in the base. `components/mriqc`, `freesurfer` and `lstai` are push workers with large images
(not built by `build.sh`; their tags are the tool versions in the overlay). MRIQC is enabled in the minikube
overlay (one T1w job run); FreeSurfer and LST-AI are not tried on Kubernetes. From the
repository root, with `R=<harbor>/neurogirder` (on minikube the host Docker cannot push: see below):

```bash
docker build -t $R/mriqc-worker:26.1.1 -f hive-worker/mriqc.Dockerfile . && docker push $R/mriqc-worker:26.1.1
docker build -t $R/freesurfer-worker:8.1.0 -f freesurfer-worker/Dockerfile.push . && docker push $R/freesurfer-worker:8.1.0
docker build -t $R/lstai-worker:1.2.0 -f lst-worker/Dockerfile.push . && docker push $R/lstai-worker:1.2.0
```

### MRIQC on minikube

Base image 1.45 GB to download, 4.4 GB unpacked; the node keeps one unpacked copy (about 4.4 GB of the system
disk) and the trial Harbor about 4 GB of the data disk. Have 20 GB free before starting; a slow link takes more
than 10 minutes (do not put a short timeout on `docker build`).

The host Docker does not trust the trial Harbor, so the image goes through the node (no temporary archive):

```bash
I=harbor.neurogirder.internal/neurogirder/mriqc-worker:26.1.1
docker build -t $I -f hive-worker/mriqc.Dockerfile .
docker save $I | docker exec -i neurogirder ctr -n k8s.io images import --no-unpack -
docker rmi $I
PW=$(cat deploy/k8s/overlays/minikube/.harbor-admin)
minikube -p neurogirder ssh -- "sudo ctr -n k8s.io images push --platform linux/amd64 --hosts-dir /etc/containerd/certs.d -u 'admin:$PW' $I && sudo ctr -n k8s.io images rm --sync $I"
```

The push of the 3.9 GB layer can fail with `timeout awaiting response headers`: containerd stops waiting while
the registry is still committing the blob (slow data disk). `ctr` has no option for it: upload that blob once with
`curl` from the node (`POST /v2/<repo>/blobs/uploads/`, then `PUT <Location>&digest=<digest>` with the file from
`/var/lib/containerd/io.containerd.content.v1.content/blobs/sha256/`), then run `ctr images push` again. The
Harbor Ingress needs `proxy-read-timeout` above 60 s (set in `components/harbor/values.yaml`).

The minikube overlay lowers the MRIQC memory limit to 12Gi (what the manifest asks for), and the node needs 15 GB for it: start the profile with
`--memory=15g`, or raise a running node with `docker update --memory 15g neurogirder`. A T1w run of ds004199 was
OOM-killed at 7Gi and at 8Gi (`synthstrip` alone passed 7 GB) and succeeded at 11Gi with `nprocs=1` (cgroup peak
9.7 GiB). With an approved manifest and a worker image built before the fix (the image `26.1.1` pushed on 2026-12-25), **every
launch without an integer `mem_gb` fails**: the automatic value (9.9 at 11Gi) has a decimal and MRIQC rejects it. The
worker now rounds it down to whole GB: rebuild and push the image (see `docs/lezioni-worker.md`). Without an approved manifest the
worker passes no `--nprocs`/`--mem-gb`, and MRIQC sizes itself on the host (all CPUs, all RAM), not on the pod
limits: **approve the `mriqc` manifest** before real runs. With `--driver=docker` the kubelet also reports the
host CPUs and memory as allocatable, whatever `--cpus`/`--memory` say (only the memory limit of the node
container is enforced).

Then enable the component, register the Service URL in the admin page with the secret from `.env`.
FreeSurfer also needs the licence Secret (see the manifest). Pull workers outside the cluster:
`deploy/remote-worker/`.

### MRIQC with KEDA (pull)

`components/mriqc-keda` replaces the push worker on a real cluster: a KEDA `ScaledJob` starts one pod per queued
MRIQC job (up to 4; burstable, 2 CPU and 12Gi requested, 4 CPU and 16Gi limit: 4 pods request 48Gi), zero pods when the queue is empty. It is enabled in no
overlay and **has not been run on any cluster** (render only).

**Approve the `mriqc` and `mriqc-group` manifests (one pod by hand, Test, Approve) BEFORE activating the ScaledJob.** A tool without
an approved manifest is counted in the queue, and its pods run MRIQC without `--nprocs`/`--mem-gb`, sized on the
host (OOM). For this reason the component ships paused.

1. **Images in Harbor**: `mriqc-worker` (above; rebuild it, older images reject the automatic `mem_gb`) and the three
   KEDA images, copied from `ghcr.io/kedacore/` (`keda`, `keda-metrics-apiserver`, `keda-admission-webhooks`, tag
   `2.21.2`) into a Harbor project `kedacore`.
2. **KEDA**, chart `kedacore/keda` pinned. `2.21.x` is tested on Kubernetes 1.34-1.36; for another cluster version
   pick the release from <https://keda.sh/docs/latest/operate/cluster/> and change the image tags too. The operator
   must trust the internal CA (`caDirs` below). By default the chart lets the operator read Secrets in every namespace,
   `neurogirder` included: restrict it if the cluster is shared.

   ```bash
   kubectl --context <ctx> create namespace keda
   kubectl --context <ctx> -n keda create configmap internal-ca --from-file=ca.crt=deploy/k8s/overlays/<name>/certs/ca.crt
   # pull secret "registry" in namespace keda, for a robot account with pull on kedacore: create it from a
   # dockerconfigjson file (as registry.json of the overlay), not with the password on the command line
   kubectl --context <ctx> -n keda create secret generic registry --type=kubernetes.io/dockerconfigjson \
       --from-file=.dockerconfigjson=<file.json>
   cat > keda-values.yaml <<'EOF'
   global: {image: {registry: harbor.neurogirder.internal}}
   imagePullSecrets: [{name: registry}]
   volumes:
     keda:
       extraVolumes: [{name: internal-ca, configMap: {name: internal-ca}}]
       extraVolumeMounts: [{name: internal-ca, mountPath: /custom/ca/internal, readOnly: true}]
   certificates: {operator: {caDirs: [/custom/ca/internal]}}   # KEDA salta le sottocartelle di /custom/ca
   # RKE2 (no dnsmasq): hostAliases: [{ip: <ClusterIP of rke2-traefik>, hostnames: [girder.neurogirder.internal]}]
   EOF
   helm repo add kedacore https://kedacore.github.io/charts
   helm --kube-context <ctx> install keda kedacore/keda --version 2.21.2 -n keda -f keda-values.yaml
   ```

3. **Ingress**: KEDA calls `https://girder.neurogirder.internal` from its own pod, so its address must be in the
   whitelist (the pod CIDR already there covers it unless namespaces have separate pools) and CoreDNS must resolve
   the name (`coredns-forward.sh`).
4. **Remove the push worker**: drop `components/mriqc` from the overlay, then
   `kubectl -n neurogirder delete deploy/diadema-pull-worker svc/diadema-pull-worker` (apply does not prune), and
   remove or disable its registration. Two workers for `mriqc` compete for the jobs.
5. **Register the pull worker** (*Admin → Plugins → BIDS Hive → Workers*: mode pull, tools `mriqc`, `mriqc-group`).
   Put the secret generated there in `overlays/<name>/.env` as `MRIQC_PULL_SECRET=<secret>` (never on a command
   line). This changes the Secret, so see the first point of [Pitfalls](#pitfalls).
6. **Enable** `../../components/mriqc-keda` in the overlay (before `tag`) and apply: the ScaledJob is paused.
7. **First pod by hand**, with no MRIQC job queued. Create one Job from the template, wait for *Last contact*, then
   **Test** and **Approve** `mriqc` and `mriqc-group`:

   ```bash
   kubectl --context <ctx> -n neurogirder get scaledjob mriqc-pull -o json | python3 -c '
   import json, sys
   print(json.dumps({"apiVersion": "batch/v1", "kind": "Job", "metadata": {"name": "mriqc-pull-first"},
                     "spec": json.load(sys.stdin)["spec"]["jobTargetRef"]}))' \
     | kubectl --context <ctx> -n neurogirder create -f -
   kubectl --context <ctx> -n neurogirder delete job mriqc-pull-first   # after about 2 minutes (idle exit)
   ```

8. **Activate**: add this patch to the overlay and apply.

   ```yaml
   - target: {kind: ScaledJob, name: mriqc-pull}
     patch: |
       - {op: replace, path: /metadata/annotations/autoscaling.keda.sh~1paused, value: "false"}
   ```

With a 4 CPU limit the default is `nprocs=4` and `mem_gb=14`: a T1w of ds004199 at 0.8 mm was OOM-killed at 11Gi even with `nprocs=1` (`synthstrip` 10.8 GiB), hence 16Gi, so watch the
peak in the first run or launch with `nprocs=1`. After an image update that changes the manifest, pause again (remove the patch) and repeat 7 and 8. The trigger uses
the worker secret, which also allows claiming jobs. Measurements to run:
[`docs/valutazione-keda.md`](../../docs/valutazione-keda.md).

### Memory and peaks

`resources.memory_gb` in a tool manifest is the **peak**, not the average: a worker whose memory limit is lower
does not receive the job (the job stays `QUEUED` with "Waiting for a worker with at least N GiB of memory").
MRIQC asks for 12 GiB (measured 3.2-11.6, median about 5), FreeSurfer for 30 GiB (about 26 for a few minutes in
`mri_synthseg`, below 10-18 otherwise). The KEDA components are *burstable*: MRIQC 12Gi requested, 16Gi limit;
FreeSurfer 24Gi requested, 45Gi limit. When a tool is killed for memory the job ends in `ERROR` with "Out of
memory" and is **not** run again with the same resources. Each job log and provenance file records the container
memory peak (page cache included). Options for the cluster administrator:

- **Node swap** (`LimitedSwap`, encrypted: it can hold patient data) absorbs short peaks of burstable pods.
- **`singleProcessOOMKill: true`** in the kubelet: only the offending process is killed, the worker survives and
  reports at once. Without it the whole container is killed; `restartPolicy: OnFailure` restarts it and the new
  process reports the failure.
- **FreeSurfer nodes**: the image takes about 41 GB in containerd. Use `discard_unpacked_layers = true` or an image
  disk larger than 75 GB.

Set `WORKER_IMAGE` (the image reference with its digest) on a worker to record it in `GeneratedBy.Container` of the
derivatives (the registry host is removed there: derivatives leave the institution).

**Pin the worker images by digest.** The KEDA components use `imagePullPolicy: IfNotPresent`, so that pods start
while the registry is down. With a fixed tag (`26.1.1`, `8.1.0`) a node that already has the image keeps running
the old one after a rebuild. After **every** rebuild write the new digest in the `images` of the overlay (see
`overlays/example`) and apply:

```bash
docker inspect --format '{{index .RepoDigests 0}}' harbor.example.internal/neurogirder/mriqc-worker:26.1.1
```

```yaml
images:
  - {name: mriqc-worker, newName: harbor.example.internal/neurogirder/mriqc-worker, digest: "sha256:<digest>"}
```

### Worker secret

The tools run with the same user as the worker. The worker makes itself non-dumpable at start, so a tool cannot read
its environment or memory (`/proc/<pid>/environ`, `mem`), whatever the node's `ptrace_scope`. In addition, the KEDA
`ScaledJob`s hand the secret over as a file (`WORKER_SECRET_FILE`): an init container copies it into an in-memory
`emptyDir`, the worker reads and deletes it before running anything, and the Secret is not mounted in the worker
container. The long-running push Deployments keep `WORKER_SECRET` in the environment: an init container does not run
again when only the container restarts (for example after an OOM), so a deleted file would leave them unable to start.
Do not start a worker through a shell or `--init` wrapper that holds the same environment.

### FreeSurfer and LST-AI with KEDA (pull)

`components/freesurfer-keda` and `components/lstai-keda` are the pull, scale-to-zero versions of the two push
components, on the model of `mriqc-keda`: one pod per queued job, at most 2 each, paused until activated. **Render
only, never run on a cluster.**

| | pod | node ephemeral storage | secrets |
|---|---|---|---|
| `freesurfer-keda` | 4 CPU, 24Gi requested, 45Gi limit (the manifest asks for 30 GiB) | 5Gi requested, 15Gi limit | `FREESURFER_PULL_SECRET` in `.env`, Secret `freesurfer-license` |
| `lstai-keda` | 8 CPU, 16Gi (as the manifest) | 5Gi requested, 15Gi limit | `LSTAI_PULL_SECRET` in `.env` |

**Dedicated nodes.** The images (26.5 GB and 19.3 GB) do not fit together on a node with about 45 GB of allocatable
ephemeral storage, so each pod requires the node label `neurogirder.io/tool`. Without labelled nodes the pods stay
`Pending`. Proposed: two workers each (run by the cluster administrator):

```bash
kubectl --context <ctx> label node <worker-1> <worker-2> neurogirder.io/tool=freesurfer
kubectl --context <ctx> label node <worker-3> <worker-4> neurogirder.io/tool=lstai
```

The label attracts these pods but does not keep others off: an MRIQC pod or an image build on the same node also
uses its disk. Watch for evictions. Add a taint (`kubectl taint node <node> neurogirder.io/tool=freesurfer:NoSchedule`,
tolerated by these pods) to keep other pods away, and **move by hand what already runs there** before pulling the
image: a taint does not evict running pods. Tried on 2026-12-26: on a node with a ~51 GB disk the FreeSurfer
image (26.5 GB unpacked, plus its compressed layers) filled the disk, and the kubelet evicted MongoDB, still on
that node from an earlier rollout (Girder answered 500 for about a minute, no job lost). Give these nodes a larger
disk (about 100 GB) and check `kubectl get --raw /api/v1/nodes/<node>/proxy/stats/summary` before the pull.

**FreeSurfer subjects** live in an `emptyDir` (10Gi limit; a recon-all subject is below the 2 GB upload cap): no
Cinder quota used, patient data gone with the pod. Consequence: **`keep_subject_dir` and the later stages
(`-autorecon2`, `-autorecon3`, ...) do not work here**, a later stage fails with "needs the outputs of a previous run".

To enable one of them, follow the steps of [MRIQC with KEDA](#mriqc-with-keda-pull) (KEDA, CoreDNS or
`hostAliases` on the new ScaledJob), with these differences:

1. Image in Harbor (`freesurfer-worker:8.1.0`, `lstai-worker:1.2.0`) and its entry in the overlay `images`.
2. FreeSurfer only, the licence Secret (never in the repository):

   ```bash
   kubectl --context <ctx> -n neurogirder create secret generic freesurfer-license --from-file=license.txt=<file>
   ```

3. Do not run the push component for the same tool: remove it from the overlay, delete its Deployment and Service
   (and the PVC `freesurfer-subjects`: with a `Retain` StorageClass also delete its PV and the Cinder volume, which hold patient data and quota), disable its registration.
4. Register a **pull** worker with tool `freesurfer` (or `lstai`), put its secret in `.env` under the key above, add
   the component before `tag` and apply.
5. First pod by hand (same command as for MRIQC, with `scaledjob freesurfer-pull` or `lstai-pull`), **Test**,
   **Approve**, then set the annotation `autoscaling.keda.sh/paused` to `"false"` with a patch in the overlay. The
   first pull of these images takes long: the pod exits 2 minutes after it starts polling an empty queue.

**If the first pod disables the tool** (wrong licence, startup check over 60 s on a cold node), the worker reports
itself with no tools and the queue metric drops to 0: KEDA starts no more pods, even after the fix, and jobs stay
`QUEUED` with no error. After every fix (licence, image) start a pod by hand again and check **Test**.
The pods run as the image's `worker` user: uid 997/gid 995 for FreeSurfer, 999/999 for LST-AI (checked 2026-12-26).

## Tried on minikube

Apply on empty volumes under Pod Security `restricted`, bootstrap, admin login, worker registration and manifest
approval, a bids-validator job on a synthetic dataset, folder copy on the `local` queue, data kept after deleting
the Girder and MongoDB pods, NetworkPolicy blocking, dnsmasq refusing other zones, Keycloak issuer seen from
Girder, `https` redirect URI behind the Ingress, TLS verified by curl and `requests` against the constrained CA,
access by IP, Ingress whitelist (403/200), trial Harbor on local storage with its own secrets and NetworkPolicy,
`setup.sh`, data on a mounted ext4 disk kept after deleting every pod, Keycloak login of a local test user (scripted,
whole redirect flow).

**Not tried:** `loadBalancerSourceRanges` and the LoadBalancer (minikube has none), the whitelist behind a real
LoadBalancer, DNS from an outside machine, the Keycloak button clicked in a real browser, MRIQC on T2w/BOLD/DWI, group MRIQC, FreeSurfer, LST-AI, pull workers,
`build.sh --push`.
MRIQC: image in Harbor, pod ready, registration and **Test**, worker → Girder and NetworkPolicy blocking, one T1w job
on a subject without sessions.

## Pitfalls

- Any change to `.env` changes the Secret name, so every pod that reads the Secret restarts on `apply -k` (first
  `kubectl -n neurogirder delete job girder-bootstrap`, or apply fails with `field is immutable`): Girder (one
  replica) answers `503` for one or two minutes. Warn users first.
  The old Secret is not deleted (kustomize does not prune): remove it by hand, or the old values stay in the cluster.
- The assetstore PVC is bound to a static PV: it cannot be resized in place. Scale Girder and celery-worker to 0,
  delete the bootstrap Job, the PVC and the PV (`Retain`: files stay), change both sizes and apply.
- The Mongo user `girder` is created only on an empty data volume (`mongo-init.js`). If the first start failed, or a
  volume from an earlier test is reused with a new `.env`, Girder never authenticates: empty the volume or create the
  user by hand.
- Keep `enableServiceLinks: false`: the Service `girder` would inject `GIRDER_PORT=tcp://…` and Girder crashes.
- If the `dnsmasq` Service is recreated, run `coredns-forward.sh` again (it rewrites the block).

## Differences from Compose

- Plugins come from the image; nothing is mounted from the repository and nothing is reinstalled at start.
- MongoDB has authentication; NetworkPolicy denies everything that is not listed.
- The bootstrap is a Job (`DIADEMA_DISPATCHER=0`, like celery-worker); init containers replace
  `depends_on` and `init-permissions`.
- TLS at the Ingress instead of the `nginx` service; certificates from `gen-secrets.sh` instead of `init-certs`.
- **No outbound internet** from the application pods (NetworkPolicy): external OAuth providers (Google, GitHub,
  CILogon, a Keycloak outside the cluster), e-mail and remote downloads do not work without an explicit egress rule.
- With NodeLocal DNSCache the DNS egress rule must also allow its address (`ipBlock`); with a `hostNetwork`
  ingress controller the `namespaceSelector` rules towards and from `ingress-nginx` do not match: use `ipBlock`.
- The dnsmasq Service has no NodePorts: the LoadBalancer must route without them.
- No RabbitMQ management port published: `kubectl -n neurogirder port-forward sts/rabbitmq 15672`.

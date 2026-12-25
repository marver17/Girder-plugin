# Kubernetes deployment (alpha)

Plain manifests for `kubectl apply -k`, mirroring `deploy/testing` and `deploy/full`. Choices and checks for the
real test cluster are in [`docs/deploy-test.md`](../../docs/deploy-test.md).

```
base/                  MongoDB, Redis, RabbitMQ, Girder, bootstrap Job, celery-worker, bids-validator, Ingress, NetworkPolicy
components/            optional: keycloak, dnsmasq, local-storage, harbor (Helm), mriqc, mriqc-keda, freesurfer, lstai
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
   must give `403` (or no connection). `200` means the restriction does not work: close the firewall. Repeat for
   Keycloak and Harbor, and after every change to the controller. (`-k` only for this negative test.)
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
`ImagePullBackOff` otherwise). 15 GB of node memory are for MRIQC (pod limit 11Gi); 10 GB are enough without it.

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

The minikube overlay lowers the MRIQC memory limit to 11Gi, and the node needs 15 GB for it: start the profile with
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
MRIQC job (up to 4; 2 CPU and 16Gi each, request = limit: 4 pods need 64Gi free, so two nodes of 64 GiB or a lower `maxReplicaCount`), zero pods when the queue is empty. It is enabled in no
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

With 2 CPU the default is `nprocs=2`: a T1w of ds004199 at 0.8 mm was OOM-killed at 11Gi even with `nprocs=1` (`synthstrip` 10.8 GiB), hence 16Gi, so watch the
peak in the first run or launch with `nprocs=1`. After an image update that changes the manifest, pause again (remove the patch) and repeat 7 and 8. The trigger uses
the worker secret, which also allows claiming jobs. Measurements to run:
[`docs/valutazione-keda.md`](../../docs/valutazione-keda.md).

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

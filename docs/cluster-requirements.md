# Kubernetes cluster requirements for NeuroGirder (alpha)

Updated on 2026-12-25. A document to hand to the Kubernetes administrator; the operational details are in
`deploy/k8s/README.md`.

## What gets installed

The cluster hosts NeuroGirder: Girder 5 with the BIDS Hive, nifti_viewer, bids_import and oauth2 plugins, plus the compute workers for neuroimaging. The manifests are in `deploy/k8s/` (kustomize: a base, optional components, one overlay per installation). Everything runs in one namespace, `neurogirder`; KEDA and ingress-nginx are in their own.

| Component | Type | Required | Role |
| --- | --- | --- | --- |
| Girder | Deployment, 1 replica | yes | Web, REST, job dispatcher (only one process delivers jobs) |
| MongoDB 7 | StatefulSet | yes | Girder's database |
| RabbitMQ + celery-worker | StatefulSet + Deployment | yes | Girder's internal queues (folder copy/delete, import); same node as Girder, mounts the assetstore |
| Redis | Deployment | yes | Girder's notifications |
| bids-validator worker | Deployment | yes | BIDS validation |
| Keycloak + Postgres | component | recommended | OIDC login for researchers |
| dnsmasq | component | optional | Internal DNS for `*.neurogirder.internal` |
| Harbor | Helm chart 1.20.0 | yes, internal or external | Registry for all images |
| MRIQC worker | push component or `mriqc-keda` (ScaledJob) | for the alpha | T1w/BOLD quality control |
| FreeSurfer, LST-AI workers | components | later | recon-all and lesions; never tested on Kubernetes |

Workers touch neither MongoDB nor the assetstore: they talk only to Girder's REST API, with a per-job token.

## Kubernetes, distribution and nodes

Kubernetes 1.34–1.36 is needed if KEDA 2.21.2 is used; the manifests were tested only on 1.37 (minikube).

**State of testing**: on minikube Girder, Keycloak, Harbor and the MRIQC push worker run (one job at a time). Never run on a cluster: `mriqc-keda`, pull workers on Kubernetes, FreeSurfer, LST-AI and `build.sh --push`.

- **Distribution**: kubeadm is the tested case. On RKE2 or k3s the `coredns-forward.sh` script must not be used as is: DNS forwarding must be done the way the distribution expects.
- **CPU**: amd64 with AVX, required by MongoDB 7. On virtual machines the AVX flag must be exposed to the guest.
- **Pod Security**: the namespace uses the `restricted` profile; pods run as non-root, without privileges.
- **Runtime**: containerd, with Harbor's internal CA installed on every node (see Registry).
- **Access for installation**: `kubectl` with cluster-admin rights for CRDs (KEDA), namespaces, NetworkPolicy and PV; `helm` for Harbor and KEDA; `docker` on the machine that builds and pushes the images.

## Node sizing

The bottleneck is the RAM of the compute nodes: each MRIQC pod asks for 16 GiB, because a 0.8 mm T1w of ds004199 ran out of memory at 11 GiB.

| Workload | CPU | Memory request / limit | Notes |
| --- | --- | --- | --- |
| Girder | — | 384Mi / 2Gi | Same node as celery-worker (shared assetstore volume) |
| MongoDB | — | 384Mi / 1.5Gi | |
| Keycloak + Postgres | — | 640Mi / 2Gi | |
| bids-validator | — | 128Mi / 3Gi | |
| RabbitMQ | — | 256Mi / 1Gi | |
| celery-worker | — | 256Mi / 1Gi | Same node as Girder |
| Redis | — | 32Mi / 256Mi | |
| MRIQC (push, 1 pod) | 2 (limit 4) | 6Gi / 16Gi | One job at a time |
| MRIQC with KEDA (per pod) | 2 (request = limit) | 16Gi / 16Gi | Up to 4 pods: 8 CPUs, 64Gi |
| FreeSurfer, LST-AI (per pod) | 2–4 | 8Gi / 16Gi | Never tested on Kubernetes |

Proposal for the alpha:

The split between the platform node and the compute nodes is not enforced by the manifests (no nodeSelector or taint): add it if needed. The count does not include Harbor and KEDA.

- **Platform**: one node with at least 4 CPUs and 16 GiB for Girder, MongoDB, RabbitMQ, Redis, Keycloak and validator, with room for peaks.
- **Compute**: two nodes with 16 CPUs and 64 GiB. One node holds 3 MRIQC pods (allocatable is below 64 GiB); two nodes hold the 4 pods. Optimistic estimate, to be measured: about 22 subjects per hour and 9 hours for 190 T1w, derived from 11 minutes per job measured on a 4-CPU pod (with 2 CPUs it will be slower).
- **Ephemeral disk** (limits): MRIQC 15Gi, validator 20Gi, FreeSurfer 30Gi, LST-AI 20Gi plus 2Gi of `/dev/shm`.

## Network

> **RKE2 (for example on OpenStack).** Instead of ingress-nginx the `traefik` component is used (Ingress on
> `rke2-traefik`, allow list with `ipAllowList`); dnsmasq and its LoadBalancer are not needed (names through the
> institution's DNS or `/etc/hosts`, `hostAliases` in the pods); the StorageClass is set in the overlay (Cinder
> `Retain`) even without a default one. Behind a TCP load balancer without PROXY protocol, Traefik does not see the
> client IP: the real barrier is `allowed_cidrs` on the load balancer, to configure before installing Harbor.
> Details in `deploy/k8s/README.md`, section "RKE2 (e.g. OpenStack)", and in the guide (Install → Kubernetes).

Traffic enters only through the Ingress over HTTPS, filtered by source IP; inside the namespace NetworkPolicy is deny-by-default.

- **Ingress controller**: ingress-nginx in the `ingress-nginx` namespace, with `externalTrafficPolicy: Local` (the real client IP is needed for the allow list) and `--default-ssl-certificate=neurogirder/tls`. ingress-nginx is no longer maintained upstream: check compatibility with the cluster version, or agree on a replacement.
- **Ingress IP**: it must be known before installation, because it goes into the certificates and into dnsmasq.
- **CNI**: it must enforce NetworkPolicies (Calico, Cilium or equivalent; flannel alone does not).
- **LoadBalancer**: dnsmasq (port 53) needs a LoadBalancer Service, for example MetalLB; NodePort is not suitable.
- **Pod network**: the real CIDR (in the example manifests `10.244.0.0/16`) goes into the access rules.
- **Allow list**: the researchers' IPs instead of the placeholder `192.0.2.1/32`. Before loading data, test a 403 from a disallowed IP.
- **Firewall** in front of the cluster: 443 to the Ingress and 53 to dnsmasq, open only to allowed IPs (researchers, nodes, build machine, remote workers), not to everyone.
- **Harbor allow list** (`HARBOR_ALLOW`): the node CIDR and the IP of the machine that pushes images; without them, pulls get 403.
- **Outbound traffic**: pull workers outside the cluster must reach Girder over HTTPS; the cluster needs no Internet egress, except to download the images once.

## Storage

A default StorageClass with ReadWriteOnce volumes is needed; the assetstore must be on the same node as Girder and celery-worker, which both mount it.

| Volume | Size | Notes |
| --- | --- | --- |
| Girder assetstore | 500Gi (example overlay; base 50Gi) | Girder refuses uploads with less than 10 GB free; derivatives grow with the tools (estimate for MRIQC: 2–5 GB for about 190 images) |
| MongoDB | 5Gi | |
| Keycloak (Postgres) | 2Gi | |
| RabbitMQ | 1Gi | |
| FreeSurfer (scratch) | 20Gi | Only with the FreeSurfer component |
| Harbor registry | to be set before installation | The test default (20Gi) is far too small: LST-AI alone is about 19 GB |
| Harbor database, redis, jobservice | 2Gi, 1Gi, 1Gi | |

- The `local-storage` component (`hostPath` PV) is fine only for a single-node cluster: it sets no node affinity.
- A static PV cannot be resized in place: decide the sizes beforehand.
- Backup: MongoDB and the assetstore must be saved together (assetstore files cannot be rebuilt without the database).

## Registry and images

The application images are pulled from Harbor, in the `neurogirder` project. The exceptions are the Helm charts and their images: Harbor (`helm.goharbor.io`) and KEDA come from public registries, unless copied first.

- **Harbor**: external (needs the `neurogirder` project and a read-only robot for pulls) or the component's one, chart 1.20.0.
- **Nodes**: they must resolve `harbor.neurogirder.internal` and trust the internal CA in containerd (`/etc/containerd/certs.d/<harbor>/ca.crt`). The name goes in `/etc/hosts` and not in the cluster DNS, because the first pulls happen before dnsmasq exists. This is an administrator step: `prepare-node.sh` only prepares the `local-storage` folders.
- **Pushing**: from the build machine with a Harbor account that can write; `build.sh --push` pushes the project images and the base dependencies, the rest is pushed by hand.

| Image | Size | Pushed by |
| --- | --- | --- |
| lstai-worker | about 19 GB | by hand (only with LST-AI) |
| mriqc-worker | about 4.4 GB | by hand |
| girder | about 2.3 GB | `build.sh --push` |
| mongo 7.0 | 875 MB | `build.sh --push` |
| bids-validator-worker | 267 MB | `build.sh --push` |
| rabbitmq | 176 MB | `build.sh --push` |
| redis | 40 MB | `build.sh --push` |
| dnsmasq | 9 MB | `build.sh --push` |
| postgres, keycloak | not measured | `build.sh --push` |
| freesurfer-worker | not measured (several GB) | by hand (only with FreeSurfer) |
| KEDA (3 images, project `kedacore`) | not measured | by hand (only with KEDA) |

## TLS, names and login

From outside everything is HTTPS with an internal CA generated by `gen-secrets.sh`; TLS ends at the Ingress. Internal traffic (for example Girder to the push workers) is plain HTTP, limited by NetworkPolicies.

| Name | Points to | Used by |
| --- | --- | --- |
| `girder.neurogirder.internal` | Ingress IP | researchers, remote workers |
| `keycloak.neurogirder.internal` | Ingress IP | browser and Girder (same name, so the issuer matches) |
| `harbor.neurogirder.internal` | Ingress IP | nodes, build machine |

- **Who must trust the CA**: the nodes (containerd), the build machine (`/etc/docker/certs.d/<harbor>/`), the researchers' browsers and systems, the remote workers (`REQUESTS_CA_BUNDLE`), the KEDA operator.
- **Name resolution**: for researchers, split DNS towards dnsmasq or `/etc/hosts`; in the cluster CoreDNS forwards the zone to dnsmasq.
- **Changing the Ingress IP**: it needs new certificates and redistribution of `ca.crt`; avoid it.
- **Keycloak**: realm, OIDC client, users, Girder accounts and oauth settings are created by hand after installation (`kcadm`, steps in the README); the manifests do not create them. If the institution already has an OIDC IdP, the oauth2 plugin can point to it: to be agreed.
- **Alternative**: if the institution has its own PKI or cert-manager, the certificates can come from there; today the manifests read the `tls` secret generated by `gen-secrets.sh`.

## KEDA (scaling of the MRIQC workers)

KEDA is needed only with the `mriqc-keda` component: it creates an MRIQC pod for each queued job, up to 4, and zero pods with an empty queue.

- **Version**: chart 2.21.2, compatible with Kubernetes 1.34–1.36. With another cluster version, choose the matching KEDA release.
- **Images**: the three KEDA images copied into Harbor, project `kedacore`.
- **CA**: the operator must trust the internal CA, because it queries Girder over HTTPS (`certificates.operator.caDirs: [/custom/ca/internal]` in the chart values).
- **Permissions**: the KEDA operator reads Secrets across the cluster; if the institution's policy does not allow it, restrict it with its RBAC or with `watchNamespace` (to be checked).
- **Queue**: the ScaledJob reads `GET /bids_hive/workers/queue` with a dedicated secret (`MRIQC_PULL_SECRET`).
- **Start**: the ScaledJob starts paused. Unpause it only after approving the `mriqc` and `mriqc-group` manifests in Girder, otherwise the queued jobs create useless pods.
- **Alternative without KEDA**: a single MRIQC push worker, one job at a time.

## Security and clinical data

For the alpha the cluster hosts only synthetic or public data (ds004199), no clinical data from the institution. The requirements below apply anyway, because moving to real data will be a later decision.

- **Network**: no service exposed outside the Ingress; RabbitMQ, MongoDB, Redis and Postgres internal only.
- **Secrets**: generated by `gen-secrets.sh` in `overlays/<name>/` (git-ignored) and loaded as Secrets. Keep that folder safe and copy it whole. The script regenerates only what is missing: run without the complete folder (for example from another machine) it creates new passwords and CA and disconnects Girder from MongoDB.
- **Encryption at rest**: to be agreed for the assetstore and MongoDB volumes (encrypted disk or encrypted StorageClass).
- **Backup** of MongoDB and assetstore, within the same perimeter as the data.
- **Logs**: the goal is that processes record only Girder IDs and that `sub-`/`ses-` labels appear only in the job log and in derivatives; to be checked on the cluster (exception texts, access logs). Cluster logs must not be sent to external services.
- **Audit**: the API server audit log is useful to see who accesses the namespace Secrets.

## Checklist before installation

- [ ] Kubernetes 1.34–1.36 (with KEDA 2.21.2), amd64 nodes with AVX
- [ ] One platform node (4 CPUs, 16 GiB) and two compute nodes (16 CPUs, 64 GiB)
- [ ] ingress-nginx with `externalTrafficPolicy: Local`, Ingress IP assigned (on RKE2: Traefik, `allowed_cidrs` and PROXY protocol on the load balancer)
- [ ] CNI that enforces NetworkPolicies
- [ ] LoadBalancer for dnsmasq (port 53), if dnsmasq is used
- [ ] Default StorageClass (or set in the overlay); 500Gi assetstore on the Girder node
- [ ] Harbor (external or internal) with the `neurogirder` project, registry sized for more than 30 GB of images
- [ ] `/etc/hosts` and internal CA in containerd on every node
- [ ] Forwarding of `neurogirder.internal` from CoreDNS to dnsmasq
- [ ] Allow list of the researchers' IPs and real pod CIDR
- [ ] Firewall: 443 and 53 open only to allowed IPs; `HARBOR_ALLOW` with nodes and build machine
- [ ] Cluster-admin access, `helm`, `docker` on the build machine

## Questions for the expert

- Which Kubernetes distribution and version, and which CNI?
- Is ingress-nginx acceptable, or does the institution have a standard controller?
- Which StorageClass is there, is it encrypted, and who does the backups?
- Does Harbor already exist in the institution, or do we install it?
- Is there a PKI or cert-manager to use instead of the internal CA?
- Is there an institutional OIDC IdP to connect instead of Keycloak?
- Do the policies allow an operator (KEDA) that reads Secrets across the cluster?

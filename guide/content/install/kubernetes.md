# Kubernetes (including RKE2)

This page installs the suite on a real cluster with the manifests in `deploy/k8s/` (`kubectl apply -k`). The
deployment is **alpha**. The full reference is `deploy/k8s/README.md` in the repository. For a trial on minikube,
follow that file.

!!! warning "Using RKE2? Read [RKE2](#rke2-for-example-on-openstack) first"
    RKE2 changes the overlay, the order of the steps and the load balancer setup. On OpenStack, the load balancer
    must restrict access **before** you install anything.

## You need

- A cluster and `kubectl` access with cluster-admin rights. `<context>` below is its kubectl context.
- On your admin machine: `git`, `kubectl`, `helm`, `docker`, `openssl`, `python3` and a clone of the repository.
  All commands run from the repository root.
- The fixed address of the entry point (ingress or load balancer), `<INGRESS_IP>`. It goes into the certificates.
- The addresses that may enter: `<RESEARCHER_IP>/32`, your own admin machine `<ADMIN_IP>/32`, the machine that pushes
  images, and the pod and node CIDRs.
- Synthetic or public data only, unless your institute has approved the cluster for more.

## Cluster requirements (summary)

The details are in `docs/requisiti-cluster-k8s.md` (in Italian).

| Item | Requirement |
|---|---|
| Kubernetes | 1.34 to 1.36 with KEDA 2.21.2. The manifests were tried on 1.37 (minikube) and on RKE2 1.36 (see [RKE2](#rke2-for-example-on-openstack)) |
| Nodes | amd64 with AVX (MongoDB 7). The namespace uses Pod Security `restricted` |
| Sizing (proposal) | One platform node with 4 CPU and 16 GiB. Two compute nodes with 16 CPU and 64 GiB for MRIQC |
| Ingress | ingress-nginx with `externalTrafficPolicy: Local` and `--default-ssl-certificate=neurogirder/tls`. RKE2: Traefik |
| Network | A CNI that enforces NetworkPolicy. A firewall in front of the cluster |
| LoadBalancer | For dnsmasq, port 53. Not needed on RKE2, where dnsmasq is not used |
| Storage | `ReadWriteOnce` volumes. A default StorageClass, or set the class in the overlay |
| Registry | Harbor, existing or the optional one. More than 30 GB for images if you use all the tools |

!!! warning "Choose the volume sizes before you install"
    A static volume cannot be resized in place. The example overlay asks for 500Gi for the assetstore. Girder refuses
    uploads with less than 10 GB free. The trial Harbor registry has 20Gi, too small for the FreeSurfer or LST-AI
    images.

## Install

The service names are fixed: `girder.neurogirder.internal`, `keycloak.neurogirder.internal` and
`harbor.neurogirder.internal`. TLS ends at the ingress, with a certificate from an internal CA. Never turn off
certificate checks.

`<name>` is a name you choose for your installation. `<harbor>` is the registry host name
(`harbor.neurogirder.internal` for the optional Harbor).

### 1. Make your overlay

1. Copy the example. The folder `deploy/k8s/overlays/<name>` is ignored by git.

    ```bash
    cp -r deploy/k8s/overlays/example deploy/k8s/overlays/<name>
    ```

2. Edit `deploy/k8s/overlays/<name>/kustomization.yaml`. Replace `harbor.example.internal` with `<harbor>`.
3. Replace `192.0.2.1/32` with `<RESEARCHER_IP>/32,<ADMIN_IP>/32` in the Ingress patch, and with
   `<RESEARCHER_IP>/32, <ADMIN_IP>/32` in the dnsmasq list. Until you do, everything stays closed.
4. In the Ingress patch, replace `10.244.0.0/16` with the pod CIDR of your cluster. Girder and the workers also come
   in through the ingress.
5. Set the assetstore size in both patches (PersistentVolume and PersistentVolumeClaim).
6. [Choose what to install](#choose-what-to-install).

#### Choose what to install

The base is always installed: MongoDB, Redis, RabbitMQ, Girder, Girder's own worker, the BIDS validator and the
Ingress. Everything else is a component. The `components:` list of your overlay names each one with a short comment:
remove the `#` to install it, add it to leave it out. Keep the order of the lines.

| Component | What it adds | In the example overlay |
|---|---|---|
| `keycloak` | OAuth login with Keycloak and its database | on |
| `web` | the new web app on `/app` | off |
| `traefik` | Traefik instead of ingress-nginx ([RKE2](#rke2-for-example-on-openstack)) | off |
| `dnsmasq` | DNS for the `neurogirder.internal` names (needs a LoadBalancer) | on |
| `mriqc`, `freesurfer`, `lstai` | a tool worker that is always running (large images) | off |
| `mriqc-keda`, `freesurfer-keda`, `lstai-keda` | instead of the three above: one pod per job, needs KEDA | not listed |
| `local-storage` | data in folders of the node, single node only; keep it last | off |

Harbor and KEDA are not components: you install them with Helm (step 3 for Harbor, `deploy/k8s/README.md` for KEDA).

On RKE2, do [these overlay changes](#overlay-changes) instead of steps 3 and 4.

### 2. Create passwords and certificates

```bash
deploy/k8s/gen-secrets.sh <name> <INGRESS_IP>
```

You should now see `.env` and `certs/` in `deploy/k8s/overlays/<name>/`.

!!! warning "Keep this folder. Never run the script again without it"
    The script creates only what is missing. Run on an existing installation without the **complete** overlay folder
    (for example from another machine), it creates new passwords and a new CA, and Girder no longer reaches MongoDB.
    Copy the whole folder (`.env`, `certs/`, `registry.json`) to keep it safe. Do not delete `.env` while data exists.

### 3. Set up Harbor

Skip the install if you already have a Harbor. On RKE2, first do [RKE2 preparation](#rke2-preparation).

1. If your cluster has no default StorageClass, or you use large images, write
   `deploy/k8s/overlays/<name>/harbor-values.yaml` **before** you install. The install script adds it to the chart
   values. `<registry size>` must hold all your images (more than 30 GB with all the tools).

    ```yaml
    persistence:
      persistentVolumeClaim:
        registry: {storageClass: <class>, size: <registry size>}
        jobservice: {jobLog: {storageClass: <class>, size: 1Gi}}
        database: {storageClass: <class>, size: 2Gi}
        redis: {storageClass: <class>, size: 1Gi}
    updateStrategy: {type: Recreate}
    ```

    !!! warning "To verify"
        This file has not been tried with `helm`.

2. Install the optional Harbor. `HARBOR_ALLOW` lists who may reach it: the node CIDR, the pushing machine and your admin machine.

    ```bash
    HARBOR_ALLOW=<node CIDR>,<pushing machine>/32,<ADMIN_IP>/32 deploy/k8s/components/harbor/install.sh <context> <name>
    ```

    Add `--traefik` on RKE2. Add `--local-storage` only on a single node, after you run
    `deploy/k8s/prepare-node.sh` on it as root.

3. Open Harbor in a browser (`<harbor>` must resolve on your machine). Create the project `neurogirder` and a robot
   account that can only pull. The `admin` password of the
   optional Harbor is in `deploy/k8s/overlays/<name>/.harbor-admin`.

### 4. Let the nodes and the build machine trust Harbor

1. On every node, add the line `<address of the ingress> harbor.neurogirder.internal` to `/etc/hosts`. On RKE2 behind a
   load balancer, use its [private address](#overlay-changes).
2. On every node, install `deploy/k8s/overlays/<name>/certs/ca.crt` for containerd, in
   `/etc/containerd/certs.d/<harbor>/ca.crt`. On RKE2, [do this instead](#harbor-ca-on-rke2-nodes).
3. On the build machine, make `<harbor>` resolve, and copy `ca.crt` to `/etc/docker/certs.d/<harbor>/`.
4. Log in with an account that can push (the pull robot cannot). On the optional Harbor, use `admin` with the password
   in `deploy/k8s/overlays/<name>/.harbor-admin`:

    ```bash
    docker login <harbor>
    ```

### 5. Build and push the images

Commit your changes first: the script refuses to push from a modified tree.

```bash
OVERLAY=<name> REGISTRY=<harbor>/neurogirder deploy/k8s/build.sh --push
```

You should now see the images in the Harbor project, and the folder `deploy/k8s/overlays/<name>/tag/`.

**Build inside the cluster (optional).** If the upload from your machine is slow, the images can be built by Jobs in the
cluster. First read `docs/build-nel-cluster.md` (in Italian) for the setup. Then:

```bash
deploy/k8s/components/build/job.sh <name> <image>...   # for example: girder mriqc-worker
```

`BUILD_CPU` sets the CPU limit of the build pod (default 14), `BUILD_CPU_REQUEST` the guaranteed CPU (default 4, or
`BUILD_CPU` if lower). Set `KUBECONFIG` for your cluster. The build uses the committed code only.

!!! warning "To verify"
    These commands were read from `job.sh`, not run for this guide.

### Worker images, memory and secrets

These points matter when you use the worker components (`mriqc-keda`, `freesurfer-keda`, `lstai-keda`).

- **Pin images by digest.** The KEDA components use `imagePullPolicy: IfNotPresent`: a node keeps the old image if the
  tag does not change. After every rebuild, read the digest and write it under `images` in your overlay (see
  `overlays/example`):

    ```bash
    docker inspect --format '{{index .RepoDigests 0}}' <harbor>/neurogirder/mriqc-worker:26.1.1
    ```

    ```yaml
    images:
      - {name: mriqc-worker, newName: <harbor>/neurogirder/mriqc-worker, digest: "sha256:<digest>"}
    ```

- **Memory is burstable.** MRIQC requests 12 GiB with a 16 GiB limit, FreeSurfer 24 GiB with a 45 GiB limit.
- **Restart policy.** The ScaledJobs use `restartPolicy: OnFailure`. The restarted container reports an out-of-memory
  job.
- **Secret.** An init container copies the worker secret into a memory volume. The worker reads the file
  (`WORKER_SECRET_FILE`) and deletes it. The worker container does not mount the Secret.
- **FreeSurfer.** `freesurfer-keda` needs two things. Put `FREESURFER_PULL_SECRET=<secret of the pull worker>` in the
  `.env` of your overlay. Create the Secret with the license file (never in the repository):

    ```bash
    kubectl --context <ctx> -n neurogirder create secret generic freesurfer-license --from-file=license.txt=<file>
    ```

    The full procedure is in `deploy/k8s/README.md`, section *FreeSurfer and LST-AI with KEDA (pull)*.
- Set `WORKER_IMAGE` (image with digest) to record it in the derivatives.

### 6. Add the pull credentials

Run the generator again, with the robot account. It keeps the existing passwords and only creates `registry.json`.
The commands keep the secret out of the shell history.

1. Run these lines one at a time. At the first `read`, type the robot name. At the second, type its secret (nothing is
   shown).

    ```bash
    read -r REGISTRY_USER
    read -rs REGISTRY_PASSWORD
    export REGISTRY_HOST=<harbor> REGISTRY_USER REGISTRY_PASSWORD
    deploy/k8s/gen-secrets.sh <name> <INGRESS_IP>
    unset REGISTRY_USER REGISTRY_PASSWORD
    ```

You should now see `registry.json` in `deploy/k8s/overlays/<name>/`. To change the robot credentials, delete only
`registry.json` and run the lines again.

### 7. Apply

If you enable `components/mriqc-keda`, install KEDA **before** this step, because its resource types must exist. Follow
"MRIQC with KEDA (pull)" in `deploy/k8s/README.md`. The component starts paused.

1. Apply the overlay:

    ```bash
    kubectl --context <context> apply -k deploy/k8s/overlays/<name>
    ```

2. Only with ingress-nginx and dnsmasq on a kubeadm cluster, forward the internal zone in CoreDNS:

    ```bash
    deploy/k8s/coredns-forward.sh <context>
    ```

3. Check the pods:

    ```bash
    kubectl --context <context> -n neurogirder get pods
    ```

    You should now see the pods `Running` and the job `girder-bootstrap` `Completed`.

4. On researcher machines, make the three names resolve to `<INGRESS_IP>` and import `ca.crt`. See
   [Docker deployment](deployments.md) for what the Python client needs (`REQUESTS_CA_BUNDLE`).

!!! note "Applying again"
    After you change `.env` or the image, delete the bootstrap job first, or apply fails with `field is immutable`:
    `kubectl --context <context> -n neurogirder delete job girder-bootstrap`. Girder answers `503` for one or two
    minutes. Warn your users.

### 8. Set up Keycloak (by hand)

The manifests do not create the realm, the client or the users.

1. Open a shell in the Keycloak pod:

    ```bash
    kubectl --context <context> -n neurogirder exec -it deploy/keycloak -c keycloak -- bash
    ```

2. In that shell, create the realm and the client. Then read the client secret:

    ```bash
    export KC_CLI_PASSWORD="$KC_BOOTSTRAP_ADMIN_PASSWORD"
    kc() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kc.cfg; }
    kc config credentials --server http://localhost:8080 --realm master --user admin
    kc create realms -s realm=neurogirder -s enabled=true
    kc create clients -r neurogirder -s clientId=girder -s enabled=true -s protocol=openid-connect \
       -s publicClient=false -s standardFlowEnabled=true -s directAccessGrantsEnabled=false \
       -s 'redirectUris=["https://girder.neurogirder.internal/api/v1/oauth/keycloak/callback"]'
    kc get clients -r neurogirder -q clientId=girder --fields id
    kc get clients/<id>/client-secret -r neurogirder
    ```

3. Remove the token file and leave the shell. The file holds master admin tokens:

    ```bash
    rm /tmp/kc.cfg; exit
    ```

4. Open the Keycloak console at `https://keycloak.neurogirder.internal`. Log in as `admin` with
   `KEYCLOAK_ADMIN_PASSWORD` from `.env`. In the realm `neurogirder`, create each user with a **verified** e-mail.
   Set the user's password in the console, on the **Credentials** tab. Never set it on the command line.
5. In Girder, log in as `admin` (password `GIRDER_ADMIN_PASSWORD` in `.env`). Create each user with the **same
   e-mail**, not admin. Never give a Keycloak user the e-mail of a Girder admin: accounts are linked by e-mail.
6. In *Admin → Plugins → OAuth2 Login*, set the server URL `https://keycloak.neurogirder.internal`, realm
   `neurogirder`, client ID `girder` and the client secret. Leave the provider URL empty. Click **Save** in the Keycloak panel. See
   [Users and access](../admin/users-access.md).
7. Open Girder, click *Log In*, then the Keycloak button. You should now be logged in as that user.

### 9. Smoke test and workers

1. From your admin machine (it must be in the whitelist), register the validator worker. Run it from the clone that
   holds `.env` and `certs/` of the overlay. Do not copy the secrets elsewhere just for this.

    ```bash
    deploy/k8s/smoke-test.py --overlay <name> --register-only
    ```

    Add `--ip <INGRESS_IP>` if the names do not resolve on that machine.

2. In *Admin → Plugins → BIDS Hive → Workers*, click **Test**, then **Approve**. See [Workers](../admin/workers.md).

You should now see the validator worker with a successful test.

### 10. Check that others are refused (mandatory)

Do this **before loading any data**, and again after every change to the ingress or load balancer.

1. From an address that is **not** allowed (for example a phone on a mobile network), run:

    ```bash
    curl -k -o /dev/null -w '%{http_code}\n' https://<INGRESS_IP>/api/v1/system/version -H 'Host: girder.neurogirder.internal'
    ```

2. Run it again with `Host: keycloak.neurogirder.internal`, and with `Host: harbor.neurogirder.internal`.
3. You should see `403`, or `000` (no connection), each time. Any other code, including `404`, means the request got
   through: close the firewall.

`-k` is only for this negative test.

## Upgrading

!!! warning "No tested upgrade procedure yet"
    `deploy/k8s/README.md` has no upgrade procedure for Kubernetes. The steps below only join what it says about the
    build and the bootstrap job. They have not been run.

1. Back up your data (see [Backup](#backup)).
2. Get the new code with `git pull`.
3. Build and push the images ([step 5](#5-build-and-push-the-images)).
4. Delete the bootstrap job if the image or its variables changed:

    ```bash
    kubectl --context <context> -n neurogirder delete job girder-bootstrap
    ```

5. Apply the overlay again (`kubectl --context <context> apply -k deploy/k8s/overlays/<name>`). Never run
   `gen-secrets.sh` without the complete overlay folder.
6. If a tool manifest changed, click **Test**, then **Approve** again in the Workers page. With `mriqc-keda`, pause the
   ScaledJob first, as `deploy/k8s/README.md` says.

## Backup

!!! warning "No Kubernetes backup procedure yet: do not load data you cannot lose"
    A backup would need to include:

    - MongoDB and the assetstore, together;
    - the Keycloak database;
    - Harbor;
    - the overlay folder `deploy/k8s/overlays/<name>`, including the CA key in `certs/`.

## RKE2 (for example on OpenStack)

!!! warning "Tried on an RKE2 cluster on OpenStack (2026-12-26): what is proven and what is not"
    Proven: the base manifests, Keycloak and Traefik are applied. Harbor and KEDA are installed in the cluster.
    Girder, the Celery worker and the bids-validator worker are running, and the bootstrap job completed. Keycloak is
    configured, and a login through OAuth reached Girder.

    Not tried yet: the refusal from an address that is not allowed (step 10), jobs of MRIQC, FreeSurfer or LST-AI on
    the cluster, and the `freesurfer-keda` and `lstai-keda` components. They exist and stay paused; they were only
    rendered.

!!! warning "Two practical limits on RKE2"
    The OpenStack project has a volume quota. Size the assetstore to what is left: if its claim stays `Pending` with
    `exceeded quota`, delete the claim and the pods waiting for it while the assetstore is still empty, then apply again
    with a smaller size. Pulls of large images from Harbor are slow on the nodes (Girder, 718 MB compressed, took
    9 min 30 s; the tool images are larger), so pull them on the nodes before you launch jobs.

RKE2 (new installations from 1.36; older ones may still run ingress-nginx) ships Traefik instead of ingress-nginx, and manages its own CoreDNS and containerd. Follow [Install](#install)
with the changes below.

### Overlay changes

Edit `deploy/k8s/overlays/<name>/kustomization.yaml`:

1. In `components`, remove the `#` in front of `- ../../components/traefik`.
2. Remove `dnsmasq` from `components`. Keep `local-storage` off.
3. **Remove the two patches copied from the example**: the Ingress patch (nginx `whitelist-source-range`) and the
   dnsmasq patch. Traefik ignores the nginx annotation, so an address written there opens nothing.
4. Under `patches`, add the allow list, the StorageClass and the host aliases. With Cinder, use a `Retain` class.
   `<pod CIDR>` is `10.42.0.0/16` by default on RKE2. `<traefik ClusterIP>` comes from
   `kubectl --context <context> -n kube-system get svc rke2-traefik -o jsonpath='{.spec.clusterIP}'`.

    ```yaml
      - target: {kind: Middleware, name: allowlist}
        patch: |
          - {op: replace, path: /spec/ipAllowList/sourceRange, value: ["<RESEARCHER_IP>/32", "<ADMIN_IP>/32", "<pod CIDR>"]}
      - target: {kind: StatefulSet}
        patch: |
          - {op: add, path: /spec/volumeClaimTemplates/0/spec/storageClassName, value: <class>}
      - target: {kind: Deployment, name: "girder|celery-worker|bids-validator-worker"}
        patch: |
          - op: add
            path: /spec/template/spec/hostAliases
            value: [{ip: "<traefik ClusterIP>", hostnames: [girder.neurogirder.internal, keycloak.neurogirder.internal]}]
      - target: {kind: Job, name: girder-bootstrap}
        patch: |
          - op: add
            path: /spec/template/spec/hostAliases
            value: [{ip: "<traefik ClusterIP>", hostnames: [girder.neurogirder.internal, keycloak.neurogirder.internal]}]
    ```

5. In the assetstore PVC patch, add `- {op: add, path: /spec/storageClassName, value: <class>}`.

`ReadWriteOnce` is enough for the assetstore: `celery-worker` and the bootstrap job have a pod affinity that keeps
them on Girder's node.

The host aliases replace dnsmasq and `coredns-forward.sh`: the pods reach Traefik inside the cluster, with their own
address. Redo them if the `rke2-traefik` Service is recreated. If you enable more workers, add their Deployments to
the patch (for the ScaledJob the path is `/spec/jobTargetRef/template/spec/hostAliases`). The KEDA operator needs the
same aliases in its own namespace: see `deploy/k8s/README.md`.

Researcher machines and remote workers resolve the names to the public address, in the institute DNS or
`/etc/hosts`. On the nodes, `/etc/hosts` maps `harbor.neurogirder.internal` to the **private** address of the load
balancer.

### RKE2 preparation

Do this **before** you install Harbor or apply the overlay (step 3). On OpenStack (Octavia), ask whoever manages the
project.

!!! warning "The Traefik allow list alone protects nothing behind a TCP load balancer"
    A TCP listener opens a new connection, so Traefik does not see the client address. An outside client may arrive
    with an internal address and pass the allow list. `allowed_cidrs` on the load balancer is the **only barrier**
    until PROXY protocol works.

1. **First**, set `allowed_cidrs` on listeners 80 and 443: allowed clients, remote workers, the pushing machine,
   your admin machine and the node CIDR.
2. Set `allowed_cidrs` on 6443 (Kubernetes API) and 22 (SSH) to VPN or admin addresses only.
3. Set `timeout_client_data` and `timeout_member_data` on 80 and 443, for example to 900000 ms (the Octavia default
   is 50 s). Add a health monitor on the pools.
4. Prepare the Traefik values from `deploy/k8s/components/traefik/helmchartconfig.example.yaml`: read timeout 900s,
   PROXY protocol from `<load balancer CIDR>` only, and `externalTrafficPolicy: Local`.

    RKE2 allows one `HelmChartConfig` named `rke2-traefik`, often written by the provisioning. **Merge the values into
    it, at its source.** Do not apply the example over it: you would lose the existing settings.

5. Apply those values and enable PROXY protocol v2 on the 80 and 443 pools **at the same time**, or the site stops
   answering. `externalTrafficPolicy: Local` alone does not restore the client address.
6. Ask for the volume quota, an encrypted volume type and a place for backups.

!!! warning "Harbor and the node CIDR"
    `HARBOR_ALLOW` contains the node CIDR on purpose: the nodes pull through the load balancer. Without PROXY protocol
    and `externalTrafficPolicy: Local`, that entry lets **everyone** through, including the admin login. Then only
    `allowed_cidrs` protects Harbor. Finish PROXY protocol before you rely on Harbor. If image pulls are refused, they
    may arrive with a pod address (source NAT by the network plugin, not measured): add the pod CIDR for a while, only
    with `allowed_cidrs` already active.

To make the `neurogirder` certificate the default for access by IP (optional, after step 7), first check that no
`TLSStore` exists (`kubectl --context <context> get tlsstore -A`), then run
`kubectl --context <context> -n neurogirder apply -f deploy/k8s/components/traefik/tlsstore.example.yaml`.

### Harbor CA on RKE2 nodes

RKE2 manages containerd: do not edit `certs.d`. On every node that pulls images, one node at a time:

1. Copy `ca.crt` to `/etc/rancher/rke2/neurogirder-ca.crt`.
2. Write `/etc/rancher/rke2/registries.yaml` (merge it if the file exists):

    ```yaml
    configs:
      harbor.neurogirder.internal:
        tls:
          ca_file: /etc/rancher/rke2/neurogirder-ca.crt
    ```

3. Restart `rke2-agent` (`rke2-server` on control plane nodes).

## Next

- [Remote workers](remote-workers.md)
- [Upgrade and backup](upgrade-backup.md): the Compose stacks

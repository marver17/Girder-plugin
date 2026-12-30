# Infrastructure: TLS, images, NetworkPolicy (I2, I4, I5)

- I4 (`images.py`): images of pods and ScaledJobs, registry, digest, `latest`, sizes on the nodes (CSV only).
- I2 and I5 (`probe.py`): from a pod with a worker's policy, Girder answers over HTTPS only with the internal CA,
  and MongoDB, RabbitMQ, Redis, the Keycloak DB and Girder's port 8080 are not reachable.

**Prerequisites**: `get nodes` permission (a cluster resource) besides those on the namespace; KEDA installed.
No credentials.

```bash
deploy/k8s/jobs/infra-checks/run.sh <ctx>      # --dry-run for the server-side check only
```

**Result**: the script exits 1 if an I2/I5 check fails; for I4 read the final summary line (no
threshold). Locally: `python3 images.py --selftest`.

**Creates and deletes**: ConfigMap and pod `infra-probe`, removed at the end.

Record the images and digests listed
(results: see the paper, Table 1 and supplementary material).

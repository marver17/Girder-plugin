# Client scripts run in the cluster (tests C1, C5, C2, C3)

`run.sh` runs a `girder_bids` script in a Job inside the cluster, as the researcher whose API key is in the
Secret `openneuro-uploader` (key `api-key`, the same as [`openneuro-import`](../openneuro-import/README.md)). The
key is read by the pod and sent in the request body; it never passes through the operator's shell. The pod reaches
Girder through Traefik with the image, CA and `hostAliases` of the `girder` Deployment, and its NetworkPolicy allows
egress to Traefik only. The `girder_bids` package comes from the working tree (`girder-bids-client/girder_bids`), as
a ConfigMap.

```bash
export KUBECONFIG=~/.kube/<cluster>.yml
deploy/k8s/jobs/client-run/run.sh <ctx> c2_mriqc_batch.py --dry-run   # server-side check, nothing created
DEADLINE=14400 deploy/k8s/jobs/client-run/run.sh <ctx> c2_mriqc_batch.py
kubectl --context <ctx> -n neurogirder logs -f job/client-c2-mriqc-batch
```

The Job is named after the script (`c2_mriqc_batch.py` -> `client-c2-mriqc-batch`). `DEADLINE` (seconds, default
7200) is the Job's `activeDeadlineSeconds`: give a batch the time it needs, or the client is killed while the batch
goes on in Girder. A Job template cannot be changed: before running the same script again, delete the old Job
(`kubectl -n neurogirder delete job/<name> configmap/<name>`).

| Script | Test | What |
|---|---|---|
| `c1_mriqc.py` | C1 | MRIQC on one T1w, `nprocs=1`, waits for the end |
| `c1b_mriqc.py` | C1b | same subject with 4 CPUs and `force`: refused (409), the derivatives exist |
| `c2_mriqc_batch.py` | C5-A | MRIQC batch on the first 20 subjects (label order), variant `c2` |
| `c5b_mriqc_batch.py` | C5-B | same 20 subjects, variant `c5b` (pods sized differently, see the study) |
| `c2all_mriqc_batch.py` | C2 | every subject, variant `c2all` |
| `c3_freesurfer_batch.py` | C3 | recon-all `-all` on the first 4 subjects, variant `c3` |
| `batch_status.py` | | counts per state of one batch (`BATCH` at the top) |
| `batch_wait.py` | | follows a batch already launched until it ends, retrying on Girder errors |

The batch scripts differ only in the constants at the top (`TOOL`, `PARAMS`, `VARIANT`, `SUBJECTS`). Each test
writes its own variant, so it never touches another test's derivatives. The pod sizes are not in the scripts: they
are in the ScaledJob (overlay), and each test records them in `docs/registro-test-alfa.md`; the design and the
results are in `docs/studio-ottimizzazione-worker.md`.

`Batch.wait()` of the client stops at the first 5xx from Girder (for example while MongoDB restarts), while the
batch goes on: follow it again with `batch_wait.py`. The verbose output of the client prints `sub-` labels: use
these scripts on public or synthetic data only.

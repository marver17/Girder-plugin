# Client scripts in the cluster (tests C1, C2, C3, C5)

`run.sh` runs a `girder_bids` script in a cluster Job, as the researcher whose API key is in the
`openneuro-uploader` Secret (key `api-key`, the same as [`openneuro-import`](../openneuro-import/README.md)). The pod
reads the key and sends it in the request body: it does not pass through the operator's shell. The pod reaches
Girder through the Ingress with the image, CA and `hostAliases` of the `girder` Deployment; the NetworkPolicy leaves
it only that way out. The `girder_bids` package comes from the working copy, as a ConfigMap.

**Prerequisite**: D1 on the second copy, `DATASET_NAME=ds004199-a2 deploy/k8s/jobs/openneuro-import/run.sh <ctx>`:
all scripts use `OpenNeuro/ds004199-a2`.

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/client-run/c2_mriqc_batch.py --dry-run    # server-side check, creates nothing
DEADLINE=14400 $J/client-run/run.sh <ctx> $J/client-run/c2_mriqc_batch.py
ARGS="n=20 variant=x" $J/client-run/run.sh <ctx> $J/batch/batch_run.py
kubectl --context <ctx> -n neurogirder logs -f job/client-c2-mriqc-batch
kubectl --context <ctx> -n neurogirder delete job/<name> configmap/<name>    # before running the same script again
```

| Variable | Value |
|---|---|
| `ARGS` | `key=value ...`, passed to the script in `SCRIPT_ARGS` (for [`batch_run.py`](../batch/README.md)) |
| `DEADLINE` | seconds the Job may live, default 7200: a longer batch goes on in Girder but the client is killed |

| Script | Test | What it does |
|---|---|---|
| `c1_mriqc.py` | C1 | MRIQC on one T1w, `nprocs=1`, waits for the end |
| `c1b_mriqc.py` | C1b | same subject with 4 CPUs and `force`: refused (409), the derivatives exist |
| `c2_mriqc_batch.py` | C5-A | MRIQC batch on the first 20 subjects, variant `c2` |
| `c5b_mriqc_batch.py` | C5-B | the same 20, variant `c5b` (pods sized differently) |
| `c2all_mriqc_batch.py` | C2 | all subjects, variant `c2all` |
| `c3_freesurfer_batch.py` | C3 | recon-all `-all` on the first 4 subjects, variant `c3` |
| `batch_status.py` | | counts per status of a batch (`BATCH` at the top) |
| `batch_wait.py` | | follows a batch already launched to the end, retrying on Girder errors |

**Result**: the Job log. Criteria (results: see the paper, Table 1 and supplementary material):

- C1: success, complete log, results in the viewer; time, peak RAM and CPU, and GB produced are measured.
- C2: at least 98% success, every failure with a readable cause, no job left RUNNING/QUEUED.
- C3: recon-all completed and results in the viewer; hours, peak RAM and disk are measured.
- C5: throughput with 4 pods at least 3 times that with 1; with an empty queue it goes back to 0 pods.

Each test writes its own variant
and leaves jobs and derivatives on Girder. The client's `Batch.wait()` stops at the first 5xx: resume with
`batch_wait.py`. The output prints `sub-` labels: public or synthetic data only.

Record the digests of the images used and the pod
size (ScaledJob of the overlay)
(results: see the paper, Table 1 and supplementary material).

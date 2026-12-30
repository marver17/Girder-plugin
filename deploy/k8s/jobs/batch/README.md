# Batch and failures (C2, C3, C5-C9)

- `batch_run.py`: batch of a tool on the units of `ds004199-a2`, followed to the end with the job times (C2,
  C3, C5, and the load of C6-C8).
- `batch_cancel.py` (C9): MRIQC batch on 6 subjects, cancels one running job and then the batch.
- `fault.sh`: a failure while `batch_run.py` is running. `c6` kills a busy MRIQC pod, `c7` cuts its network for
  `OFFLINE` seconds (default 480, longer than the lease), `c8` restarts Girder.

**Prerequisites**: D1 on `a2`, approved manifest, `openneuro-uploader` Secret, no other job; KEDA for the pods.

```bash
J=deploy/k8s/jobs
ARGS="n=4" $J/client-run/run.sh <ctx> $J/batch/batch_run.py
$J/batch/fault.sh <ctx> c6
$J/client-run/run.sh <ctx> $J/batch/batch_cancel.py
```

| `ARGS` of `batch_run.py` | Default |
|---|---|
| `tool` (`mriqc`, `freesurfer`, `lstai`) | `mriqc` |
| `n` subjects (0 = all) | 0 |
| `variant` | `t<timestamp>` |
| `batch` | only follows a batch already launched |
| `min` minimum share of completed targets | 0.98 (C2 threshold) |

**Result**: `batch_run.py` prints one `CSV,` line per job and a JSON; it exits 1 below `min` (targets refused at
launch count as failed). `batch_cancel.py` exits 1 if a cancellation takes 60 s or more, if a job is not reported
as cancelled or if there are derivatives under `sub-*` of the variant. In C6-C9 also look for lost or duplicate
jobs. Locally: `--selftest`.

**Creates**: jobs and derivatives in the variant, which stay. `fault.sh c7` creates the `fault-c7` NetworkPolicy and
removes it on exit; `c8` interrupts the interface for 1-2 minutes.

Record the digests of the images used
(results: see the paper, Table 1 and supplementary material).

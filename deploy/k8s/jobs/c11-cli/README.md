# C11: MRIQC equivalence between platform and command line

First 10 subjects of `OpenNeuro/ds004199-a2`, T1w. `run.sh` launches the `c11-cli` Job: 30 pods (3 independent runs
per subject, up to 20 in parallel) with the `mriqc-worker` image by digest, the command of the `mriqc` manifest and
the C2 parameters. Each pod prints the IQMs of its run and those of the platform (`derivatives/mriqc-c2all`).

**Prerequisites**: C2 completed (variant `c2all`); `openneuro-uploader` Secret (read only by the initContainer).

**Criterion used for the paper** (thresholds approved on 2026-12-30): two independent CLI runs per subject
(`RUNS=2`, 10 subjects, 68 IQMs) against the platform. For each subject × IQM pair the relative difference is
computed. The platform is equivalent if (1) the median of the platform/CLI differences is at most twice the
CLI-1/CLI-2 median and (2) the share of pairs over 1% exceeds the share between CLI-1 and CLI-2 by at most 5
percentage points. IQMs that are constant across the three runs are reported separately; no IQM is excluded after
the comparison.

**Three-run variant** (`RUNS=3`, `compare_n.py`, not used for the paper): a value is "out" if its distance from the
median of the other runs is larger than their distance from each other (tolerance 1%, `FLOOR`); the platform passes
if it is out no more often than the worst CLI run plus 5 points (`MARGIN`); an IQM out in at least 5 subjects for
the platform only must be explained (`REPEAT`).

| Variable | Value |
|---|---|
| `NODES` | required: names of the nodes to run on (`kubernetes.io/hostname` label), comma separated |
| `MRIQC_IMAGE` | image by digest; default: that of an `mriqc-pull` pod still present |
| `VARIANT` | platform derivatives folder to compare, default `mriqc-c2all` |
| `RUNS` | runs per subject: 2 for the paper criterion (`compare.py`), 3 for the variant (`compare_n.py`) |

```bash
NODES=<node-a>,<node-b> deploy/k8s/jobs/c11-cli/run.sh <ctx>    # --dry-run for the server-side check only
kubectl --context <ctx> -n neurogirder get pods -l c11=cli
mkdir -p "$OUT" && for p in $(kubectl --context <ctx> -n neurogirder get pods -l c11=cli -o name); do
  kubectl --context <ctx> -n neurogirder logs "$p" -c mriqc > "$OUT/${p#pod/}.log"; done
python3 deploy/k8s/jobs/c11-cli/compare_n.py "$OUT"      # second argument: expected subjects (10)
kubectl --context <ctx> -n neurogirder delete job/c11-cli configmap/c11-cli
```

**Result**: `compare_n.py` prints PASS or FAIL and exits 1 on FAIL or if subjects or runs are missing
(`--selftest` without a folder).

**Creates**: ConfigMap `c11-cli` (and `client-run-girder-bids` if missing) and the Job; nothing on Girder. The pods
use `emptyDir` and up to 15 GiB of ephemeral disk each.

`c11_girder.py` without `SUBJECT`, launched with `../client-run/run.sh <ctx> c11_girder.py`, downloads
configuration, logs, provenance and times of the platform jobs (Job `client-c11-girder`).

Record the `mriqc-worker` digest printed by `run.sh`
(results: see the paper, Table 1 and supplementary material).

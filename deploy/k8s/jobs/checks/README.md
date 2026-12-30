# Checks on the results (B3, B4, C4, V1, P1, Q2)

Run them with [`client-run`](../client-run/README.md) (`openneuro-uploader` Secret, `ds004199-a2` dataset), except
`q2_auc.py`. They exit 1 if the criterion is not met; each one (except `count_t1_flair.py`) has `--selftest`.

| Script | Test | Prerequisites | Passes if | What it creates |
|---|---|---|---|---|
| `b3_provenance.py` | B3: from the derivative to job, version, parameters and input | C2 (`ARGS="variant=... n=..."`, default `c2all`, 20) | n files out of n | nothing |
| `b4_refused.py` | B4: launch on `derivatives/` refused | C2 | HTTP 400 (dryRun) | nothing |
| `c4_rerun.py` | C4: rerun skipped, new parameters kept apart, same name refused | C2 | the three expected results | variant `c4x<timestamp>` on 3 subjects |
| `v1_cohort.py` | V1: the cohort counts the images of the dataset | C2 | counts per suffix and export rows match, known subjects (MRIQC status and IQMs only reported) | nothing |
| `p1_notebook.py` | P1: launch, wait and download from the client | D1 | job `completed` and files downloaded | variant `p1x<timestamp>` |
| `count_t1_flair.py` | inputs available for LST-AI | D1 | counts only | nothing |
| `q2_auc.py` | Q2: AUC of the IQMs against the neuroradiologists' scores | see below | prints the AUCs (no threshold) | nothing |

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/checks/v1_cohort.py
kubectl --context <ctx> -n neurogirder logs -f job/client-v1-cohort
```

## Q2: `cohort.csv` and `scores.tsv`

1. `DATASET=ds004173 SUBJECTS=30 deploy/k8s/jobs/openneuro-import/run.sh <ctx>` (it becomes `ds004173-30`), then
   MRIQC on the T1w images.
2. `cohort.csv`: the CSV export of the cohort search on the dataset, suffix filter `T1w` (API:
   `GET bids_hive/cohort/export?rootId=<dataset id>&suffix=T1w`).
3. `scores.tsv`: the `derivatives/scores.tsv` file of the dataset, downloaded from Girder.
4. `python3 deploy/k8s/jobs/checks/q2_auc.py cohort.csv scores.tsv`

Record the digests of the images used
(results: see the paper, Table 1 and supplementary material).

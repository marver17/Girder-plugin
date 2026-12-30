# Upload and validation (D2-D5)

| Script | Test | Passes if | What it creates and deletes |
|---|---|---|---|
| `d3_index.py` | D2, D3: validation and index against `participants.tsv` | validation `completed` and index matching | rebuilds the dataset index |
| `d4_resume.py` | D4: upload of 5 subjects interrupted and resumed | interrupted halfway, no duplicates, identical files | private folder `test-d4` and staging, deleted at the end |
| `d5_defects.py` | D5: 4 defects seeded into 5 subjects | 4 out of 4 found | folder `test-d5` and a staging that is never published, deleted at the end |

`d4_resume.py` and `d5_defects.py` **refuse to start** if `test-d4` (or the `d4-resume` staging) or `test-d5`
already exist in the researcher's space: check them and delete them by hand.

**Prerequisites**: D1 on the `a2` copy (`DATASET_NAME=ds004199-a2 deploy/k8s/jobs/openneuro-import/run.sh <ctx>`);
`bids_import` plugin installed; bids-validator worker registered and approved; `openneuro-uploader` Secret.

```bash
J=deploy/k8s/jobs
$J/client-run/run.sh <ctx> $J/d-upload/d4_resume.py
kubectl --context <ctx> -n neurogirder logs -f job/client-d4-resume
```

**Result**: one JSON line per test; the Job fails if the criterion is not met. `sub-` labels are
masked. Locally: `python3 <script> --selftest`.

Record the digests of the images used (validator included).

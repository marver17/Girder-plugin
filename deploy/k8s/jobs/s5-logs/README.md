# S5: secrets and identifiers in pod logs

Counts, in the logs of all pods present in the namespace (and of the previous run of restarted containers), tokens,
known secrets, `sub-`/`ses-` labels, paths and DICOM tag names. It prints only pod/container names and counts,
never lines or values.

**Prerequisites**: `neurogirder-sectest` Secret ([S1-S6](../s-common/README.md)); permission to create
ServiceAccounts, Roles and RoleBindings in the namespace. Run it after the tests, while the pods still exist.

```bash
deploy/k8s/jobs/s5-logs/run.sh <ctx>              # --dry-run for the server-side check only
kubectl --context <ctx> -n neurogirder logs -f job/sectest-s5
deploy/k8s/jobs/s5-logs/run.sh <ctx> --cleanup    # always, when the test is over
```

**What it creates**: ConfigMap, Job and ServiceAccount `sectest-s5`; a Role that reads `pods` (get, list) and
`pods/log` (get) of the namespace, with its RoleBinding; a NetworkPolicy that opens egress on ports 443, 6443 and
8443 (without a destination: needed for the API server). `--cleanup` deletes everything.

**Secrets read**: to search for them in the logs, the pod receives the API keys and `probe-secret` of
`neurogirder-sectest` and, from the `neurogirder` Secret, `BIDS_VALIDATOR_WORKER_SECRET`, `DIADEMA_WORKER_SECRET`,
`FREESURFER_WORKER_SECRET` and `LSTAI_WORKER_SECRET`. The secrets of workers registered by hand are not searched.

**Result**: the Job fails if it finds tokens or secrets (`FAIL`) or if it reads no log. The `review` lines
(labels, paths, tags) must be attributed by hand. `python3 s5.py --selftest` locally.

Record the digests of the images used (results: see the paper, Table 1 and supplementary material).

# BIDS compliance of the MRIQC derivatives (tests B1 and B2)

The `b1-validate` Job uses the API key from the `openneuro-uploader` Secret (like [`client-run`](../client-run/README.md)):

1. `download` (Girder image + `girder_bids`): prints the `dataset_description.json` files (B2) and the size, and
   downloads `derivatives/mriqc-c2all` and `derivatives/mriqc-c5b` of ds004199-a2 into an `emptyDir` (16 GiB; it
   stops over 14 GB);
2. `validate` (`bids-validator-worker` image): `bids-validator` v2 in JSON on each folder and a summary per code
   (B1); `toolVersion` from the provenance files is also printed (in `download`).

Logs contain only ids; `sub-`/`ses-` labels are masked. The pod does not run on the MongoDB node.

```bash
export KUBECONFIG=<cluster kubeconfig>
deploy/k8s/jobs/b1-validate/run.sh <ctx>          # --dry-run for the server-side check only
kubectl --context <ctx> -n neurogirder logs -f job/b1-validate -c download
kubectl --context <ctx> -n neurogirder logs -f job/b1-validate -c validate
kubectl --context <ctx> -n neurogirder delete job/b1-validate configmap/b1-validate
```

For other variants: `VARIANTS="c5b" run.sh <ctx>`; other tools: `VARIANTS="lstai:a3lst fs-synthseg:a3syn"`. `JOB=<name>` gives the Job another name (a finished Job cannot be changed): use that name in the `logs`
and `delete` commands above. The `b1-validate` ConfigMap is shared: run one test at a time. `validate` runs each folder again without `.bidsignore`, to also
see the names that the file hides from the validator.

**Prerequisites**: C2 (and C5-B for `c5b`), `bids-validator-worker` Deployment, `openneuro-uploader` Secret, disk on
the node for the download. **Result**: the `validate` log lists errors and warnings per code; the Job fails if it does
not produce a report, and the errors found are read in the log (no automatic threshold). Locally:
`python3 download.py --selftest`, `python3 validate.py --selftest`. Record the
digests of the images used (results: see the paper, Table 1 and supplementary material).

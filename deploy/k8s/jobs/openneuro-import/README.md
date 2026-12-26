# OpenNeuro import Job

Downloads an OpenNeuro dataset (default: the whole of ds004199, 773 objects, 4.15 GB) from the public S3 bucket
and uploads it with `girder_bids` (private staging, publication as a BIDS dataset, bids-validator). Hidden files
(`.git*`, `.datalad`) are skipped, `.bidsignore` is kept. No PVC: a 6Gi `emptyDir`; a selection over 6 GB is
refused.

## Before the first run

1. A **researcher** user (not an admin) with write access to the destination. The default destination is the
   collection `OpenNeuro`: an admin creates it and grants the researcher *can edit*.
2. Logged in as that researcher: *My account → API keys → Create new key*.
3. Store the key as a Secret (typed at the prompt, so it stays out of the shell history):

```bash
read -rs -p 'API key: ' KEY; echo
printf %s "$KEY" | kubectl --context <ctx> -n neurogirder create secret generic openneuro-uploader \
    --from-file=api-key=/dev/stdin
unset KEY
```

The bids-validator worker must be registered and approved for the validation to start; without it the dataset is
still published.

## Run

```bash
deploy/k8s/jobs/openneuro-import/run.sh <ctx> --dry-run      # server-side check, creates nothing
deploy/k8s/jobs/openneuro-import/run.sh <ctx>                # all of ds004199 -> OpenNeuro/ds004199
SUBJECTS=3 DATATYPES=anat deploy/k8s/jobs/openneuro-import/run.sh <ctx>   # -> OpenNeuro/ds004199-3
kubectl --context <ctx> -n neurogirder logs -f job/openneuro-import
```

Optional parameters: `DATASET` (default `ds004199`), `SUBJECTS` (first N subjects, `participants.tsv` filtered to
them; default all), `DATATYPES` (e.g. `anat,dwi`; default all), `DATASET_NAME` (`<DATASET>` or `<DATASET>-<N>`),
`DESTINATION` (`/collection/OpenNeuro`). `run.sh` takes image, pull secret, CA and `hostAliases` from the `girder`
Deployment, so it follows whatever overlay is installed.

A Job cannot be changed: before another run, `kubectl --context <ctx> -n neurogirder delete job openneuro-import`.
An interrupted upload resumes from the staging folder on the next run with the same name. A name already published
at the destination fails: choose another `DATASET_NAME`.

Logs show only counts and Girder ids. Remove the Secret (and revoke the key) when you are done.

## Check without a cluster

```bash
python3 deploy/k8s/jobs/openneuro-import/openneuro_import.py --selftest
```

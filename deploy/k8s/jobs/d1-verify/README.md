# Upload integrity check (test D1)

Read-only Job that compares a dataset uploaded by [`openneuro-import`](../openneuro-import/README.md) with the
public OpenNeuro bucket: relative path and size of every file (missing, extra, different size), then 20 files
chosen with a fixed seed are downloaded again from Girder and their MD5 is compared with the S3 ETag. An ETag of a
multipart object (it contains `-`) is not an MD5: for those files only the size is compared, and the log says how
many they were.

It uses the same `openneuro-uploader` Secret, image, CA and `hostAliases` as the import.

Run it before any tool writes into the dataset: the Girder tree also holds the `derivatives/` folders the tools
write, and they show up as `extra` (the check then reports `INTEGRITY FAILED`).

```bash
deploy/k8s/jobs/d1-verify/run.sh <ctx>                              # OpenNeuro/ds004199
DATASET_NAME=ds004199-r2 deploy/k8s/jobs/d1-verify/run.sh <ctx>     # another upload of the same dataset
kubectl --context <ctx> -n neurogirder logs -f job/d1-verify
kubectl --context <ctx> -n neurogirder delete job d1-verify         # before the next run
```

The Job fails (`INTEGRITY FAILED`) on any difference. Logs show only counts and Girder ids.

Check without a cluster:

```bash
PYTHONPATH=deploy/k8s/jobs/openneuro-import python3 -B deploy/k8s/jobs/d1-verify/d1_verify.py --selftest
```

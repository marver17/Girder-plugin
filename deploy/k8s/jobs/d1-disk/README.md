# Disk write test (test D1)

Measures the write throughput of the storage used by the assetstore, on a temporary 5Gi volume (generic
ephemeral volume, deleted with the pod) scheduled on the node of Girder. Image: the `girder` one already in the
registry; no network.

Three runs each of:

- `dd_direct`: 4 GiB sequential, `bs=1M`, `oflag=direct`, final fsync;
- `dd_buffered`: the same through the page cache;
- `girder_chunks`: the write pattern of Girder's filesystem assetstore with 819 files of 5 MiB (temporary file,
  append in 64 KiB blocks with SHA-512, rename to the content-addressed path). Girder does not fsync, so the time
  is given both before and after a final `sync`.

The StorageClass must use the same volume type as the one of the `assetstore` PVC (compare `parameters`) and have
`reclaimPolicy: Delete`.

```bash
kubectl --context <ctx> get storageclass -o yaml                    # compare parameters
deploy/k8s/jobs/d1-disk/run.sh <ctx> <storageclass>
kubectl --context <ctx> -n neurogirder logs -f job/d1-disk
kubectl --context <ctx> -n neurogirder delete job d1-disk           # removes pod and volume
kubectl --context <ctx> -n neurogirder get pvc                      # no d1-disk claim must remain
```

Limits: a volume of 5Gi can have different performance limits than the assetstore one if the storage applies them
per GiB; after the first run the filesystem may reuse the same blocks.

Check without a cluster: `cd deploy/k8s/jobs/d1-disk && python3 -B d1_disk.py --selftest`.

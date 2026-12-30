# S6: images in use

For the Harbor images used by Deployments, StatefulSets, pods and ScaledJobs: (1) queries Harbor read-only
(Trivy scan if already present, critical CVEs, variables with a secret-like name in ENV and in the build history);
(2) with one Job per image, looks inside the container for files that look like secrets (`scan.sh`, without network
or credentials).

**Prerequisites**: `harbor-user`/`harbor-token` keys (read-only robot) in the `neurogirder-sectest` Secret
([S1-S6](../s-common/README.md)); KEDA installed. The scan Jobs pull onto the nodes the large images that the nodes
do not have yet: `SCAN=0` runs the Harbor part only.

```bash
deploy/k8s/jobs/s6-images/run.sh <ctx>                  # --dry-run; SCAN=0 for the Harbor part only
kubectl --context <ctx> -n neurogirder logs job/sectest-s6
kubectl --context <ctx> -n neurogirder get jobs | grep sectest-s6    # wait for the scans to end
kubectl --context <ctx> -n neurogirder logs job/sectest-s6-scan-1    # one per image
# cleanup
kubectl --context <ctx> -n neurogirder delete configmap/sectest-s6 \
  $(kubectl --context <ctx> -n neurogirder get jobs -o name | grep sectest-s6)
```

**Result**: the `sectest-s6` Job fails without credentials, without images or if Harbor does not answer for one of
them; `review` must be checked by hand. A `sectest-s6-scan-*` Job fails if the scan did not succeed (the only
tolerated errors are "Permission denied": non-root, files readable only by root are not examined; an image
without `sh` fails). The files found do not change the result: read them in the log. Locally:
`python3 s6.py --selftest`, `sh scan.sh --selftest`.

**Creates**: ConfigMap `sectest-s6`, the client NetworkPolicy, Jobs `sectest-s6` and `sectest-s6-scan-<n>` (in the
order printed by `run.sh`).

Record the digests of the images examined
(results: see the paper, Table 1 and supplementary material).

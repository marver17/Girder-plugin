# Security tests S1-S6

**Use a test instance.** S1-S4 temporarily change `diadema.workers` (they add the fake worker
`s-probe`) and approve the manifest of the fake tool `secprobe`; at the end they remove them. Do not change the
Workers from the admin page while they run; if a Job is killed halfway, check *Admin → Workers* and
delete the `SecTest-*` collection.

| Folder | What it tests |
|---|---|
| `s1-permissions/` | user x operation matrix over REST (and the mount filesystem): the outsider sees nothing |
| `s2-revoke/` | revocation with an open session and a queued job: denied at the next request |
| `s3-job-token/` | the job token is not valid on other jobs or folders, nor after end, cancellation or requeue |
| `s4-worker/` | wrong secret, public http URL, names with `../` in the upload |
| [`s5-logs/`](../s5-logs/README.md) | tokens, secrets, labels and paths in pod logs |
| [`s6-images/`](../s6-images/README.md) | Harbor Trivy scan and secret files or variables in the images |

## Users and Secret

Four **different** users, of which **only `admin`** is a site administrator: `admin`, `owner` (launches), `reader`,
`stranger`. Each one creates an API key (*My account → API keys*). If `diadema.launch_users` is set, it must
contain `owner`.

Secret `neurogirder-sectest` in the `neurogirder` namespace:

| Key | Value | Used by |
|---|---|---|
| `admin-api-key`, `owner-api-key`, `reader-api-key`, `stranger-api-key` | API keys of the four users | S1-S5 |
| `probe-secret` | random string of at least 32 characters (secret of the fake worker) | S1-S5 |
| `harbor-user`, `harbor-token` | read-only Harbor robot account on the project | S6 |

The values are typed at the prompt: they do not end up in files or in the shell history (`printf` is a bash builtin).

```bash
read -rsp 'admin: ' A; echo; read -rsp 'owner: ' O; echo; read -rsp 'reader: ' R; echo
read -rsp 'stranger: ' S; echo; read -rp 'harbor user: ' HU; read -rsp 'harbor token: ' HT; echo
printf '%s=%s\n' admin-api-key "$A" owner-api-key "$O" reader-api-key "$R" stranger-api-key "$S" \
    probe-secret "$(openssl rand -hex 32)" harbor-user "$HU" harbor-token "$HT" |
  kubectl --context <ctx> -n neurogirder create secret generic neurogirder-sectest --from-env-file=/dev/stdin
unset A O R S HU HT
```

A Harbor robot account has a `$` in its name: type it as it is at the prompt. When the tests are over, delete
the Secret and revoke the keys.

## Command (S1-S4)

Prerequisites: `girder` Deployment installed; BIDS Hive loaded. Image, CA and `hostAliases` come from the
Deployment.

```bash
deploy/k8s/jobs/s1-permissions/run.sh <ctx> --dry-run    # server-side check, creates nothing
deploy/k8s/jobs/s1-permissions/run.sh <ctx>              # same for s2-revoke, s3-job-token, s4-worker
kubectl --context <ctx> -n neurogirder logs -f job/sectest-s1
kubectl --context <ctx> -n neurogirder delete job/sectest-s1 configmap/sectest-s1    # before running it again
```

One JSON line per case (`pass`, `FAIL`, `skipped`) and a summary. The Job **fails** if a case fails, if one is
skipped (a key is missing) or if it runs none. The output has only case names, codes and counts.

Creates: ConfigMaps `sectest-s<n>` and `client-run-girder-bids`, the client NetworkPolicy, the Job; on Girder a
private collection of synthetic data, a QC set, `secprobe` jobs and the test worker and manifest. At the end it
deletes the collection, QC set, worker and manifest (cancelled jobs stay in the history).
`python3 sec.py --selftest` checks the exit code (requires `girder_client` installed).

Record the digests of the images used (results: see the paper, Table 1 and supplementary material).

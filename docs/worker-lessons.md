# Bringing a tool to a manifest worker: lessons learned

Record of the lessons gathered while bringing MRIQC, bids-validator, FreeSurfer and LST-AI to the push/pull worker
described by the manifest (F1.h, F1.i). It is used to write the skill and the agent that build new workers: each
port adds here what was needed, what was hard and what required code outside the manifest.
LST-AI is the test case "I want to add a worker to my set": it measures how easy that is.

## Lessons

| # | Lesson | From | Rule for the skill |
|---|---|---|---|
| 1 | The flags written from the documentation were wrong: three recon-all options do not exist in 8.1.0; the LST-AI Celery task called a CLI and a `report.json` that did not exist | FreeSurfer, LST-AI | Before the manifest: `--help` (and, if needed, the source) **inside the image** with the pinned version |
| 2 | The tool sends telemetry over the network (MRIQC → migas) | MRIQC | Look for telemetry and runtime downloads; disable them with fixed flags (`--notrack`); test with `--network none` |
| 3 | Without a random seed the results cannot be compared with a local run | MRIQC | Expose the seed (`random_seed`) and compare with an identical local run |
| 4 | The worker environment variables (secrets) ended up in output files (`recon-all.env`) | FreeSurfer | `clean_env` for the tool process; exclude from the upload the files that copy the environment |
| 5 | The automatic choice of inputs must be written as a rule (T1w not `ce-`, T2w if present, FLAIR never automatic, T2+FLAIR together refused) | FreeSurfer, LST-AI | `inputs.mode: roles` with `min`/`max`/`auto`; required roles checked in the worker too |
| 6 | A rerun leaves files of previous runs | FreeSurfer, LST-AI | Mark the results (tree or single files) and prune them; do not expose options whose outputs are unknown (`segment_only` was added only after reading them in the source) |
| 7 | The results schema did not cover all cases (single files with BIDS names) | LST-AI | Every new kind of result goes into the schema (`results.files`), not into ad hoc code |
| 8 | Non-BIDS names in derivatives (`*_stats.tsv`) | LST-AI | `.bidsignore` and `GeneratedBy` in `dataset_description.json`; check the BIDS-Derivatives layout |
| 9 | Licences and models | FreeSurfer, LST-AI | Licence mounted at runtime, never in the image; models inside the image, readable by the non-root user |
| 10 | Container security | MRIQC pull | Non-root user, read-only filesystem, `emptyDir`/volumes only for cache and temporaries, base digest pinned after the first pull |
| 11 | Girder and worker images must be updated together (the data token was removed: old workers refuse jobs) | F1.i | Note in the CHANGELOG every change of the worker ↔ Girder contract |
| 12 | A changed manifest must be approved again (approval by digest) | MRIQC, FreeSurfer | After every manifest change: Workers → Test → Approve |
| 13 | In a pod the tool sees CPU and memory of the **node**, not the pod limits: MRIQC on minikube (limit 4 CPUs, 10 GiB) chose `nprocs = 16` and saw 30 GB | MRIQC on Kubernetes | The worker reads the container limits (cgroup) and uses them as default and cap of the parallelism and memory parameters |
| 14 | The worker image was older than the code (it started in push, without pull) | KEDA test | Rebuild the images at every worker change; check the version declared at first contact |
| 15 | KEDA can create extra pods in the "pod started, claim not yet made" window (the queue goes down only at claim) | KEDA test | Readiness probe after the claim + `pendingPodConditions: ["Ready"]`; short `WORKER_MAX_IDLE` |
| 16 | recon-all (tcsh) exited at once with "/root: Permission denied.": the subprocess inherited `PWD=/root` (WORKDIR of the FreeSurfer base, unreadable to the non-root user) | FreeSurfer push | `clean_env` removes `PWD`/`OLDPWD`; in the Dockerfile `WORKDIR` in the home of the worker user. Try the tool in the image as a non-root user before the first job |
| 17 | Girder refuses every upload ("Assetstore is unavailable or has insufficient free space") below 10 GB free (reserve of `GIRDER_FILESYSTEMASSETSTORE_RESERVED_MBYTES`): the job ends in error and the tool log is lost too | FreeSurfer on dev (26 GB image) | Check the free space of the assetstore disk before tests with large images; the message reaches the worker only as HttpError 400 |
| 18 | With FreeSurfer 8.1.0 `mris_volmask` (ribbon) declares the licence invalid and segfaults, while the other binaries and the same `mris_volmask` without `--parallel` accept it. Hypothesis: race between the two `--parallel` threads (message printed twice; recon-all cites the upstream fix ad53c019). Worked around with a wrapper in `PATH` that removes `--parallel`: full recon-all `-all` succeeded on 2026-12-24 | FreeSurfer push on dev | Before blaming the input, look for the step in the tool source and reproduce it in isolation (same binary, same arguments) |
| 19 | An empty file (`stats/synthseg.tiv.dat` of recon-all) stopped the upload: requests, with an open file of length 0, adds `Transfer-Encoding: chunked` next to `Content-Length: 0` and uvicorn refuses the request | FreeSurfer `-autorecon1` | In worker tests also upload an empty file; never pass an empty open file to requests |
| 20 | `recon-all -version` does not check the licence; `mris_volmask` (without `--parallel`) on a non-existent subject does ("Invalid FreeSurfer license key" with a fake licence) in a few milliseconds | Startup check | For every licensed tool: find the cheapest command that really verifies it, testing with a fake and a real licence; the worker does not offer the tool if it fails |
| 21 | The flags of a manifest are valid for the version they were checked on | `min_version` | Declare `min_version` (quoted string) with `version_command`; the worker does not offer the tool below that version or if it cannot recognise it |
| 22 | A variable read by the worker but not listed in the compose `environment` has no effect, even if exported (`WORKER_MAX_JOBS`, `WORKER_MAX_IDLE`) | Remote worker guide | For every new worker variable update the compose files that use it; check with `docker compose config` |
| 23 | A secret written on the command line stays in the shell history | Remote worker README | In documented commands secrets live in `.env` (600), never inline |
| 24 | In Kubernetes, Services inject `<NAME>_PORT=tcp://…` variables into pods: the `girder` Service broke Girder (`GIRDER_PORT`) | `deploy/k8s` manifests | `enableServiceLinks: false` in every pod; a new worker gets the labels `role: push-worker`, otherwise the NetworkPolicy isolates it |
| 25 | The worker is PID 1 and the tool's grandchildren stay zombies after a cancellation. `tini` would reap them, but would keep the secret in its environment (same uid as the tool, readable from `/proc/1/environ`: `protect_process` covers only the worker) | #84 | No init in the tool images: the worker reaps them (`reap_orphans`, only with no tool running) |

## Ease: what needed code outside the manifest

To be reduced: each entry is a point where "adding a worker" is not just writing a manifest and a Dockerfile.

| Tool | Outside the manifest | Notes |
|---|---|---|
| FreeSurfer | Fixed list of tools in `rest.py` (`tool_id == "freesurfer"`), mapping of the old parameters, statistics parser in the worker | The fixed list is a redundancy to remove |
| LST-AI | Same fixed list in `_tool_config`, `threshold` allowed only for `lstai` in `manifest.py`, results parser `lstai_results.py` (with unit checks), BIDS path of the inputs, `*_stats.tsv` in `.bidsignore` and pruning in `rest.py`, widget in `ResultsWidget.js`, FLAIR mandatory in `DiademaPanel.js` | The fixed list and `threshold` should be derived from the manifest; pruning and input path apply to every `results.files` |

## Command suites: manifest only (2026-12-27)

Test with two fake commands (`hive-worker/tests/fixtures/suite/`, the tool is `sh`): from YAML to derivative it
takes two files of about 25 lines, `WORKER_MANIFEST_DIR` and, in the admin page, Test, Assign, Save, Approve. No
line of code per tool. Getting there needed generic code (names from the input entities, `suite`, `cli`,
tools offered at Test, threads from the cgroup). The test found a hidden assumption: `results.files` read
`manifest["params"]` and failed with `KeyError` for a tool without parameters (all real tools have some).
Not tested: a real suite image, nor the full run with Girder and worker running together.

## To measure in the LST-AI port

- Time and steps from the image pull to the first successful job.
- How many manifest corrections after `lst --help` and after the first real run. After `lst --help` and the source
  (2026-12-25): flags, output names and CSV columns were right; four parameters added; the probability
  maps are in `--temp` with the fixed prefix `sub-X_ses-Y` (`--temp` moved into the subject folder).
  A two-value flag (`--clipping`) is expressed with two parameters as placeholders in `command`.
- First real run (2026-12-25, synthetic data, CPU): failed in 20 s because the base HD-BET models are 0600 root
  and the worker is not root (`chmod a+r` in the Dockerfile); then succeeded in 100-140 s, probability maps and
  `segment_only` included. No change to Girder code; in the worker only the log of missing optional outputs.
- How many changes to Girder or worker code (goal: zero).

## MRIQC on the cluster: `--mem-gb` does not accept decimals (2026-12-25)

With the `mriqc` v6 manifest approved and no `mem_gb` at launch, the runner passes `--mem-gb` = 90% of the
container memory limit with one decimal (7 GiB pod: `6.3`). MRIQC 26.1.1 refuses it at once (`cli/parser.py`,
`_to_gb`: keeps only the digits and reads the rest as the unit, `KeyError: '3'`, exit 1). It happens for every
limit whose 90% is not an integer, so not only on Kubernetes. Workaround used: launch with an integer `mem_gb` (6),
which the runner writes as `6`. Fixed on 2026-12-25 in `runner._within_limits`: for `limit: memory_gb` the automatic
value is in whole GB, rounded down (no manifest re-approval; the image must be rebuilt). A fractional `mem_gb`
chosen by the user still fails in MRIQC.

## MRIQC on the cluster: memory of a T1w (2026-12-25)

`synthstrip` (skull stripping of MRIQC 26) alone takes more than 7 GB on a ds004199 T1w (`acq-iso08`): pod
killed (OOMKilled) with limits 7Gi and 8Gi, succeeded with 11Gi and `nprocs=1` (cgroup peak 9.7 GiB, anon 8.4 GiB).
`mem_gb` does not limit it. The manifest's `resources.memory_gb: 8` is therefore low for this case. After the OOM
the lease expires and the job goes back to the queue by itself (about 4 minutes), but it would repeat the same OOM
for up to 3 attempts.

Test of step 7 (same day, 11Gi pod, `nprocs=1`, `mem_gb=6`): of two subjects with identical volumes
(208x320x320, 0.8 mm), `sub-00002` succeeded (sampled maximum anon 8.5 GiB), `sub-00003` was killed twice in
`synthstrip` (anon-rss 10.8 GiB). 11Gi has no margin: a batch needs a higher limit.

## OOM: the kernel can kill the worker too (alpha 2, 2026-12-26)

With cgroup v2 Kubernetes sets `memory.oom.group=1`: the OOM of a tool kills the whole container, PID 1
included. In Compose only the biggest process dies. The worker covers both cases: the `oom_kill` counter of
`memory.events` around the tool, and a `job.json` marker in the job folder, read when the container restarts
(needs `restartPolicy: OnFailure`; the folder must survive the restart, like an `emptyDir` or the `/tmp` volume).
The exit code is not enough: in recon-all `mri_synthseg`, a grandchild, dies and the script exits with a code of
its own. A manifest's `resources.memory_gb` is the peak: a worker with less memory does not receive the job.

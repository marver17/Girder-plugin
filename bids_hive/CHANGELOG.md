# Changelog

All notable changes to the **girder-bids-hive** plugin are documented here.
The format is based on [Keep a Changelog](https://keepachangelog.com/) and this
project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

- **Changed:** several images for one input are never picked by name order. Where more images fit than the server
  would take by itself, a session launch is refused (400, `code: ambiguous`, file names) and a batch skips the session
  with the same code, until a rule is given with `selection` (`all`, `highest-run`, `acq:<label>`) or the files are
  chosen. Sessions with one candidate are unchanged. Only images the user can read are candidates; a later stage of
  `recon-all` reuses the images of the previous job. The session file lists no longer preselect among several images.
- **Added:** the dry-run says why the destination is not `derivatives/<tool>` (`destinationReason`), lists the input
  files of every role (`selected`), and in a batch gives the path of each session; the confirmation window lists the
  sessions that will run. Input files the user cannot read are no longer used by any tool.
- **Added:** site admins see `userId` on jobs (who launched it); nobody else.
- **Changed:** `advanced` is not part of the manifest digest; technical parameters of MRIQC and FreeSurfer are marked
  `advanced`. For an already approved manifest the Test button offers **Update**, which the app needs to show them.
  The ten `fs-*` commands already declared `advanced`, so their digest changed: **Test + Approve dei comandi fs-\***.
- **Fixed:** a batch is no longer `done` while one of its jobs is still running (#98).
- **Fixed:** empty `derivatives/<tool>-<fingerprint>/` folders left by earlier versions are removed when a job of the
  dataset fails or is cancelled.
- **Added:** the dataset matrix gives, for each unit, `ce`: the number of `ce-` images by suffix.
- **Added:** `<role>FileId=none` leaves an optional input empty; `<role>FileId` of any manifest role is checked against
  the session.
- **Added:** `GET /bids_hive/tools` returns `outputs` (names of the produced files) and `min_version`.
- **Added:** ten FreeSurfer commands as manifests only (`freesurfer-worker/manifests/`); Test + Approve each.
  The derivative `.bidsignore` of a suite command also lists `*.lta`, `*.stats`, `*_volumes.tsv`, `*_qc.tsv`. `selection` is a reserved
  manifest parameter name.
- **Requires Test + Approve:** the FreeSurfer manifest declares `suite: freesurfer`, so its digest changed.
- **Added:** a new tool or suite needs only manifests and an image. Manifest fields `suite: {id, title, group}` and
  `advanced: true`; `cli` accepts upper case, digits, `.`, `_`, `-` and a leading `@`; `results.files` names accept
  `{entities}` and `{suffix}` from the input image, the datatype of the input, and `.h5 .mat .json .bval .bvec .txt .mgz .stats .annot .label .lta .csv`.
  Existing manifests keep their digest: no new approval.
- **Added:** the worker **Test** also lists the tools the worker offers but that are not assigned, with **Assign**, and
  shows command, parameters, inputs, outputs and resources before approval.
- **Changed:** a file chosen by hand for an input role is refused (400) when its name shows a modality that the role
  does not take. The "not usable" error
  names the files instead of their ids.
- **Fixed:** removing the empty derivative folder of a cancelled or failed job also removes an empty `derivatives/`
  created by BIDS Hive (folders created before this version are left as they are).
- **Changed:** a run with default parameters and no variant name writes to `derivatives/<tool>/`, as the command line
  does; only real variants get a `-<name or fingerprint>` suffix (#96). Existing `<tool>-<fingerprint>` folders are not
  moved. A default run stays on the fingerprint folder when `derivatives/<tool>/` was not created by BIDS Hive or holds
  other parameters, or when the fingerprint folder already exists and `derivatives/<tool>/` does not.
- **Added:** `GET /bids_hive/batch/:id/status` returns the resolved `variant` (null: `derivatives/<tool>`) and the
  `code` of skipped targets.
- **Fixed:** a job cancelled or failed before any result no longer leaves an empty derivative folder behind.
- **Security:** `GET system/setting` (core, admin) returns the workers without secrets, only `hasSecret`.
- **Security:** after READ is revoked, the job log and progress message are hidden together with the labels in the title.
- **Fixed:** the FreeSurfer form offers FLAIR and several T1w images (#86).
- **Removed:** `bids.ancestor_unit`, unused.
- **Security, changed API:** `GET /bids_hive/settings` no longer returns the worker secrets, only `hasSecret` (#94).
  `PUT` keeps the saved secret of a worker with the same name, mode and URL when `secret` is missing or empty; a new
  worker, a changed mode or URL, or `"regenerate": true` gets a new one, returned in clear only in that response.
- **Fixed:** "Cancel batch" cancels only the jobs launched by that batch: a session run again afterwards (also by another
  user) is left alone and reported as "not part of this batch" (#93). The batch status follows the batch's own job for
  those sessions, so an old batch is shown as done.
- **Security:** credentials in URLs (`girderToken`, `token`, `code`, `state`, API keys, …) are redacted in every log
  record of the Girder process, access logs included (#89). The nginx of `deploy/full` logs paths without query string
  or Referer.
- **Added:** `GET /bids_hive/dataset/:id/matrix` (logged-in users): the sessions, or subjects without sessions, of a raw
  BIDS dataset with data counts, size and per-tool status, in one response. Only folders the user can read appear.
- **Added:** setting `diadema.instance` (maintenance banner with optional end date, landing collection), written by the
  admin with `PUT system/setting` and read by anyone with `GET /bids_hive/instance`.

## [1.0.0b2] - 2026-12-26 (beta): memory, lost workers, derivative metadata

Also covers `hive-worker` 1.0.0b2. **Rebuild the worker images and Test + Approve the `mriqc` (v7) and
`freesurfer` (v5) manifests again.**
- **Fixed:** the session panel shows why a job is still queued, under the "Queued..." button (#80).
- **Fixed:** the progress notice ("MRIQC running") closes when a job is cancelled or fails, without reloading the page
  (#81).
- **Fixed:** the provenance file records in `effective` the `nprocs`, `mem_gb` and thread values that the worker derived
  from its container limits. Needs `hive-worker` with the same fix (#83).
- **Fixed:** a tool killed for lack of memory ends the job in `ERROR` ("Out of memory: limit X GiB, peak Y GiB") with
  no new attempt. If the whole worker is killed, the restarted container reports "Out of memory (worker killed, probably for lack of memory)"
  (the KEDA `ScaledJob`s now use `restartPolicy: OnFailure`).
- **Fixed:** an expired lease says "Worker lost, attempt N of 3"; the session shows the cause instead of "Error while
  running the job." when it is known.
- A worker declares its memory limit (or `WORKER_MEMORY_GB`); jobs whose manifest asks for more
  (`resources.memory_gb`, now 12 GiB for MRIQC and 30 GiB for FreeSurfer) are not given to it and are not counted for
  KEDA; the job says it is waiting. Workers that declare nothing behave as before. For the KEDA queue a declaration
  older than one hour no longer filters, so that a raised limit is noticed.
- Each job log and provenance file records the container memory peak.
- **Fixed:** tool version `unknown` on a busy node (longer timeout, one retry, `WORKER_TOOL_VERSION` of the image);
  `unknown` in `dataset_description.json` is replaced when the real version arrives.
- Derivative datasets get a `README` and `GeneratedBy.Container` (`WORKER_IMAGE`, without the registry host). No `Authors`: who launched
  what stays inside Girder (job owner, item creator) and is not exported with the dataset.
- **Fixed:** MRIQC without an approved manifest is limited to the CPUs and memory of the worker container.
- **Security:** the tools can no longer read the worker's environment or memory; the secret can be given as a file
  (`WORKER_SECRET_FILE`, used by the KEDA `ScaledJob`s), read and deleted before any tool runs.
- **Fixed:** job log lines are no longer lost when a log update fails for a network or server error (#68).
- **Deployment:** `imagePullPolicy: IfNotPresent` in the KEDA components; burstable MRIQC (12Gi/16Gi) and FreeSurfer
  (24Gi/45Gi); `deploy/remote-worker/compose.pull.yml` default memory 12g.

### Changed (Workers page)
- The Workers page tests saved, enabled workers on load and highlights a manifest that differs from the approved one;
  a queued job says when it waits for a manifest approval.

### Security
- **Fixed:** the creator of a job who lost READ on its folder no longer sees subject, session or folder name in the job
  title (`GET job`, `GET job/:id`).
- **Fixed:** a variant name differing only in case is reported only to users who can write that variant (403 otherwise).

### Removed
- **Breaking:** the routes left for jobs run with Celery, which no public release ever used: `PUT /:itemId/processing/:toolId`,
  `PUT session/:folderId/processing/:toolId`, `POST job/:jobId/force_cancelled` and `POST cleanup_stuck_jobs`. Job
  state is written only by the server.
- **Breaking:** the `/diadema_pipeline` alias of `/bids_hive`: workers built before the rename must be rebuilt.

### Read-only API keys
- **Fixed:** `GET bids_hive/tools` and `GET bids_hive/widget_settings` accept a token limited to
  `core.data.read` (with `core.user_info.read`): with these two scopes an API key reads the plugin (tools, history,
  results, batch status, cohort, QC) and cannot launch, cancel or administer. Job logs and re-attaching a job by id
  (`girder-bids job <id>`, `Run.log()`) go through Girder's own `GET job/:id`, which also needs the core scope
  `jobs.rest.list_job` ("List and read jobs").

### BIDS datasets without sessions (groundwork)
- **Breaking:** folders named `sub_...` or `ses_...` are no longer recognised as subjects and sessions: only the
  hyphen, as in BIDS (`sub-...`, `ses-...`).
- **Changed:** NIfTI files under `derivatives/`, `sourcedata/` and `code/` inside a session are no longer tool inputs.
- **Added:** tools run on a subject without sessions (`sub-<label>/<datatype>/`): single launch, batch from the
  dataset root or the subject, cancel, reset and status on images and subject folder; derivatives, logs and file names
  have no `ses-`. `GET session/:id/files` returns `unit`.
- **Added:** in the web UI the subject page of a subject without sessions shows the launch panel (instead of the batch
  panel); job logs appear on its images; the participant label preview flags a value that differs from the subject
  folder; tables show "—" in the Session column.
- **Added:** cohort search and export include subjects without sessions (`ses` empty, `sessionFolderId` is the subject
  folder, status read from it); review sets from a batch cover them.
- **Added:** a subject that mixes `ses-*` and data folders gets a warning in the batch panel and batch dialog naming
  the folders that are not processed; its sessions still run. `GET batch/targets` returns `warnings`.
- **Changed:** launching on a subject folder that mixes `ses-*` and data folders, has sessions or has no data is a 400
  that says which case it is; `participantLabel` different from the subject folder is a 400.
- **Breaking:** on a session inside a `sub-XX` folder, a `participantLabel` different from `XX` is now a 400 (it used
  to win and wrote the derivatives into the other subject).

### Participant label, permissions and batch
- **Breaking:** a session with no `sub-XX` folder above it no longer defaults to participant `001`: without
  `participantLabel` the launch is a 400 "No sub-XX folder above the session: launch this session alone with
  participantLabel, or put it inside a sub-XX folder" (in a batch the session is skipped with that message). The
  label preview returns `null` and the panel does not prefill the field.
- **Fixed:** you can cancel your own session job with only READ on the session (reset still needs WRITE).
- **Security:** derivative uploads need WRITE on the actual destination folder, not only on `derivatives/<pipeline>`;
  dataset level tools need WRITE on `derivatives/<pipeline>` at launch and at upload; `dataset_description.json` and
  provenance files are not written where the job owner has no WRITE.
- **Fixed:** the batch no longer lists sessions under `sourcedata/`, `derivatives/` and `code/`.
- **Changed:** the job history does not search below the pipeline folders of `derivatives/`.

### Researcher test: logs and dataset root
- **Added:** "Logs" at the top of the session panel, of the item panel and of the viewer results widget: for the last
  run of each tool its date, state, short job id, the log file in `derivatives/<tool>[-<variant>]/logs/` (item page)
  and the job log (owner and administrators only). When the results shown come from an earlier run, a "Results shown
  here: run of ..." line lists that one too. Read with the user's own permissions; no manifest change, no new route.
- **Changed:** the cohort page says that "Quick search" searches all of Girder; the batch summary counts failed
  sessions apart from "to do".

### Derivatives only in `<BIDS dataset>/derivatives/`
- **Added:** a new `dataset_description.json` of a derivative also has `SourceDatasets: [{"URL": "../.."}]`
  (existing files are not rewritten).
- **Breaking:** derivatives are written only in the nearest BIDS dataset above the session (the first folder, from
  the session up, with `dataset_description.json`).
  - A session that is not inside a BIDS dataset can no longer be launched: 400 "This session is not inside a BIDS
    dataset: ..." (in a batch the session is skipped with that message). Nothing is written under the collection any
    more, and the `warnings` field of the launch responses is gone.
  - The "Dataset root" field is removed from the launch form. The API still accepts `derivativesRootId`, only if it
    is that same folder; anything else (another folder, an outer dataset) is a 400.
  - **Drain the queue before deploying:** jobs queued before the update with another root fail at upload.
  - **Session tools cannot run on a derivative dataset:** a session inside `derivatives/<pipeline>/` (a
    `derivatives` folder between the session and its dataset, or right above the dataset: parent or grandparent),
    or whose dataset has `DatasetType: "derivative"`, is a 400 at launch (skipped in a batch), at upload and when
    posting results. Dataset-level tools are still allowed. This will reopen for session tools that declare it in
    their manifest.
  - QC review no longer finds old results written under `<collection>/derivatives`: move them into the dataset.
  - A dataset imported directly into a collection (`sub-*` right below it) must be moved into a dataset folder with
    `dataset_description.json`.
- **Fixed:** a queued job whose tool no enabled worker offers says so in its progress ("No enabled worker offers
  'mriqc': ask an admin (Workers page)"); the message goes away when a worker is enabled again (#70).
- **Fixed:** the dataset page counts queued jobs apart from running ones, and the session button reads "Queued…"
  until the job starts (#71).
- **Fixed:** the derivative `README` no longer mentions the container when `dataset_description.json` has none
  (README files already written are not rewritten).

## [1.0.0b1] - 2026-12-25 (beta)

- **Changed:** the plugin moves to beta (`1.0.0b1`, Development Status 4 - Beta): launch, workers, manifests, batch,
  variants, cohort and logs. The QC review sets stay **alpha**: marked "QC (alpha)" in the menu and "Alpha" on the
  QC page; they may still change without notice.

### Deployment stacks
- **Breaking:** the testing and full stacks no longer default `GIRDER_ADMIN_PASSWORD` to `changeme_admin`. If the
  admin has to be created or reset and the password is empty or `changeme_admin`, Girder does not start. Existing
  accounts are untouched: change an old default password by hand.
- **Changed:** RabbitMQ management (testing, full) and Girder's plain-HTTP port 8081 (full) listen on `127.0.0.1`
  only.
- **Added:** bids-validator worker in the testing and full stacks (`BIDS_VALIDATOR_WORKER_SECRET`).
- **Fixed:** `deploy/remote-worker/compose.pull.yml` passes `WORKER_MAX_JOBS` and `WORKER_MAX_IDLE` to the worker.

### QC review sets (v1)
- **Added:** review sets from a batch (`POST qc` with `source=batch`, `batchId`, and "From a batch" in the QC page):
  one case per session, or per image with `unit: image`, with the layers and reasons of the `qc` block of the approved
  manifest. Only the batch creator or a site admin; sessions they cannot read are only counted (`hidden`);
  targets not run or not completed, and missing or ambiguous required layers, are listed, never guessed.
- **Added:** export of a set as CSV (`GET qc/:id/export`, one row per current outcome: participant_id, session_id,
  case number, rater id and login, outcome, reasons, stale, date; never the note; own outcomes only while the set is
  open, all for the creator) and, for the creator of a closed set, a BIDS derivative in `derivatives/qc/`
  (`qc-<key>_outcomes.tsv` with its JSON sidecar, `dataset_description.json` created if missing, `.bidsignore`).
  Nothing is written if the creator cannot read every case; tables of another set are never overwritten.
- **Added:** optional `qc` block in tool manifests (`qc_manifest.py`, closed schema): unit, layers (base, overlay,
  labels, surface; from outputs or inputs), report pattern, extra reasons. FreeSurfer, LST-AI and MRIQC declare it and
  their manifest versions are raised (4, 3, 6): **Test and Approve them again**, after updating Girder first.
- **Added:** generic human quality control. A review set is a list of cases (a base image plus overlays for one
  subject and session), created from a BIDS rule on a dataset (base suffix, overlays by suffix, pipeline, entities):
  missing or ambiguous overlays are listed, never guessed. Routes under `/bids_hive/qc` (create with `dryRun`, list,
  cases, case, outcome, raters, close, delete); READ on every file is checked again on each read, unreadable cases
  disappear (only their number is returned). Outcomes are pass/fail/review with reasons and a note, appended to a
  history and tied to the files seen (`revision`: 409 if they changed). Blind review: a rater sees only their own
  outcomes while the set is open; the creator sees all of them. A closed set cannot be reopened.
- **Added:** "QC" page in the navigation: list of the sets, creation with a mandatory preview, raters and closing for
  the creator. It registers the review source used by the nifti_viewer review mode.

### LST-AI: all CLI options
- **Added:** LST-AI manifest v3, checked against `lst --help` and the source of the image (v1.2.0):
  `lesion_threshold` (minimum lesion size, mm³), `segment_only`, `probability_map` (four `*_probseg.nii.gz` in
  FLAIR space) and intensity `clipping` (lower and upper percentile). `--temp` now sits in the subject folder of
  the worker, removed after the run. `--existing_seg`/`--annotate_only` are not offered: they need a lesion mask
  as input. CSV columns and region names verified. **Test and Approve the manifest again.**

### Access rights and research disclaimer
- **Changed:** session runs and batches need READ on the session and WRITE on the derivatives (the deepest existing
  folder of `<root>/derivatives/<tool>-<variant>/`), no longer WRITE on the raw session. The `diadema.<tool>` status
  on the session and its images is written by the server, so it changes also for a user who cannot write there. Without
  WRITE on the session: `force` and a different `derivativesRootId` are a 403, and the session cancel/reset routes are
  not available (the owner can cancel from the Girder Jobs page, or with the batch cancel, which also cancels the
  caller's own jobs).
- **Note:** a run by a user with WRITE only on the derivatives replaces the status and results shown on the session
  and on its images, even if they belonged to another variant. The files of the other variants are kept.
- **Fixed:** the batch status no longer returns sessions the user cannot read any more (only their number,
  `notAccessible`), nor the root folder name (also in the batch list), nor the file override parameters when some
  session is hidden; `done` still waits for the jobs of the hidden sessions.
- Manifest: `display.metrics.disclaimer`, always shown in the results panel; LST-AI declares it (its digest changes:
  Test and Approve again).

### Launch safety (after browser testing of F4 step 1)
- **Fixed:** a request body the route would not read (e.g. a JSON body on a session run, or sent as
  `application/octet-stream`) is a 400 and nothing is done; before, `dryRun` and `variant` were silently ignored and a
  real job started. Session, dataset, cancel and the other form routes take query string or
  `application/x-www-form-urlencoded` parameters only.
- **Changed for API scripts:** routes with a JSON body (batch run, processing, settings, job results) require
  `Content-Type: application/json`; the same data sent as a form field (`data=...`), which Girder used to accept,
  is now a 400.
- **Known limit:** a misspelt parameter in the query string (e.g. `dry_run=true`) is still ignored like any unknown
  parameter, and the job starts.
- **Note:** a batch with non-default parameters, or with `skipCompleted=false`, still queues sessions completed before
  variants without `replace` (into the variant folder: old results are not overwritten); the web dialog warns,
  `girder_bids` does not.
- **Changed:** a session run without a variant name on a session completed before variants is a 409 `results_exist`
  (`extra.legacy`) unless `replace=true`; the dry run reports `legacy` and `effective` parameters.
- Web client: every launch asks for confirmation, with destination, variant, effective parameters, what is replaced
  and, in a batch, how many sessions run or are skipped and why.

### Derivative variants, provenance and replacement (F4, step 1)
- **Changed:** session runs write to `derivatives/<tool>-<variant>/`, one BIDS derivative dataset per configuration
  (`variant` parameter of the session route, `params.variant` in a batch; empty = fingerprint of the parameters).
  A variant is identified by the parameters that change the command, without those marked `variant: false`, plus the
  tool version: reusing a name with other parameters is a 400 that lists them and says who created it; with the name
  alone the variant parameters are reused; another tool version is refused (409 at the first upload) and needs a new
  name. Existing `derivatives/<tool>/` folders are left as they are.
- **Changed:** a run over existing results is a 409 (`extra.code = results_exist`, with jobs, dates and number of
  files changed by hand) unless `replace=true`; in a batch the session is skipped. `force` only cancels an active job.
  `skipCompleted` skips a completed session only if that variant already has its results. Exception: with no
  variant name and default parameters, sessions completed before variants (`derivatives/<tool>/`) count as done
  (`code = legacy_results`, in `wouldSkip` on a dry run).
- `dryRun=true` (session and batch): target folder, variant, parameters and what would be replaced; nothing is
  written. A batch dry run also reports `wouldSkip` (existing results without `replace`, active job, already
  completed); sessions skipped for existing results have `code = results_exist`.
- **Older clients:** `force` is no longer enough to run again over results, `replace=true` is needed.
- The variant identity depends on the manifest: a new parameter with a default value (other than a false flag or an
  empty list) gives a new variant for the same request.
- Variant names differing only in case collide.
- Provenance: protected item field `diademaProvenance` (readable with READ) and, per job,
  `logs/..._provenance.json` in the derivative dataset (ignored through `.bidsignore`): user id only, worker, times,
  tool and manifest version, parameters, source files with sha512, `replaces`.
- **Fixed:** `GeneratedBy.Version` of an existing session derivative is no longer rewritten by a later run with another
  version.
- `mriqc-group` reads one variant (`variant` parameter, `-` = `derivatives/mriqc` from before variants; required
  only if the dataset has more than one of these).
- Cohort: columns `variant_<tool>`, after the existing ones.
- Manifests: new keys `variant: false` (parameter) and `variant_false` (flags). **MRIQC, FreeSurfer and LST-AI
  manifests change digest: Test + Approve again**, after updating Girder first (an older Girder rejects the keys) and
  rebuilding the worker images. FreeSurfer subjects kept on a worker before the upgrade cannot be resumed.

### Cleanup and cohort search (2026-12-24)
- **Removed:** the `diadema.mriqc_output_dir`, `diadema.subjects_dir` and `diadema.lstai_output_dir` settings and
  their admin section (stored values are ignored, no migration; `PUT /bids_hive/settings` with them is a 400);
  the launch parameters `outputBaseDir`, `keepWorkDir`, `subjectsDir` and `useGpu` (now ignored, also for
  FreeSurfer, which used to reject the two folders); the item routes `GET /:id/derivatives_root` and
  `/:id/participant_label`.
- `threshold` is no longer a route parameter with default 0.5: it reaches the tool only if its manifest declares it,
  and an empty value takes the manifest default.
- `participantLabel` in `POST /batch/run` is a 400: it gave every session the same subject label.
- FreeSurfer and LST-AI are shown in the panels only with an approved manifest (or if the session already has a
  state for them); `diadema.widget_enabled` accepts the tools with an approved manifest.
- Jobs on a whole dataset (validation, group analysis) end in error after their timeout plus one hour.
- Optional `jobId` on session and dataset cancel (and on `bids_import` validation cancel): 409 if it is not the
  current job.
- Workers, Test: a missing tool shows the reason the worker gives in `/health` (`disabled`). Push workers only:
  a pull worker does not send it with the claim, the reason is in its log.
- Cohort: columns `participant_id`, `path` (inside the dataset, BIDS names only), `run`, `acq`, `task`, `echo`, with
  filters; text filters ignore case; `sub=1` finds `sub-001` when it is the only match; an unknown tool or status in
  `status=` is a 400 listing the allowed values; `GET /bids_hive/cohort/datasets` (paged, with the name of the
  containing collection, folder or user).

### Removed
- **The compute tools no longer use Celery** (F1.f): the MRIQC, FreeSurfer and LST-AI tasks, their worker images,
  compose services and queues, `deploy/k8s-remote-worker/` (replaced by `deploy/remote-worker/`), and in
  `deploy/full` the remote RabbitMQ user, the AMQPS listener and the WireGuard gateway. Celery and RabbitMQ remain
  only for Girder's own `celery` and `local` queues. The batch response no longer has `celeryTaskId`, and the run
  response no longer has `celery_task_id`.

### Upgrade notes
- **Manifest changes, Test + Approve again**: FreeSurfer v3 and MRIQC group report v3 add `min_version`. Update
  Girder before the workers (an older Girder rejects a manifest with `min_version`) and rebuild the worker images.
- **Before upgrading** register the workers and **approve the manifests** of FreeSurfer and LST-AI: without an
  approved manifest the launch is a 400. MRIQC still works without one.
- Wait for the running Celery jobs to finish, or cancel them: the old worker containers are no longer defined
  (`docker compose up -d --remove-orphans` stops them, together with their jobs). A Celery job left `queued` or
  `running` is closed immediately by *Cancel* in the panel. The status and results written by old runs stay
  readable.
- A generic Girder worker outside the provided compose files still needs `GIRDER_API_URL` (or
  `GIRDER_WORKER_API_URL`) set to an address it can reach.
- `deploy/full`: the `remote-worker` RabbitMQ user survives in the broker volume, remove it
  (`rabbitmqctl delete_user remote-worker`).
- Remote Kubernetes workers of the old `deploy/k8s-remote-worker`: delete the applied resources (namespace,
  ScaledJobs, Secret, `kubectl delete -f deploy/k8s-remote-worker/` from the previous release). Purge the
  `diadema_mriqc`, `freesurfer` and `lstai` queues: their messages have no consumer any more.
- A Celery job left `cancelling` is closed by *Cancel* too.

### Added
- Worker start-up checks: FreeSurfer is offered only if its license is present, well formed and accepted by
  `mris_volmask`; a manifest may declare `min_version` and the worker does not offer a tool whose detected version
  is older or unknown. The reason is in the worker log and in `GET /health` (`disabled`). After replacing the
  license, restart the worker.
- The job log says how many output files were not uploaded and why (link, name, size, other). MRIQC run
  configurations are uploaded as `logs/sub-<label>_ses-<label>_config-*.toml`.
- Manifest parameters can declare `limit: cpus` or `limit: memory_gb`: the worker reads the container limits
  (cgroup) and uses them as default and ceiling (MRIQC `nprocs`/`mem_gb` v5, FreeSurfer `openmp` v2, LST-AI
  `threads`); both manifests need a new approval. Pull workers write `WORKER_READY_FILE` at claim, used by the
  ScaledJob readiness probe with `pendingPodConditions: ["Ready"]` so KEDA does not start extra pods.
- LST-AI on the push worker, described by a manifest (`results.files`, BIDS-Derivatives names under
  `derivatives/lstai/`): active once its manifest is approved. Flags, outputs and CSV
  checked on the real image (v3); no real run yet.
- Remote pull workers (`mode: pull` in `diadema.workers`): outbound HTTPS only, `POST /bids_hive/workers/claim` and
  `GET /bids_hive/workers/queue` (KEDA), examples in `deploy/remote-worker/`.
- Workers no longer receive a token of the job owner: they read the job's files with the job token
  (`GET /bids_hive/job/:id/file/:fileId`, `.../files`). **Update Girder and the worker images together.**
- Revoking a pull worker requeues its running jobs; `POST /bids_hive/job/:id/release` on worker shutdown.
- MRIQC derivatives as a local run: report figures in `sub-<label>/figures/`, run `config-*.toml` in `logs/`.
- BIDS sidecars and inherited metadata (JSON, bval/bvec, events, `dataset_description.json`) passed to session tools.
- MRIQC `participant` options in the manifest (v3); several modalities at once.
- `random_seed` for MRIQC; the MRIQC push worker is built from the stable 26.1.1 release (`hive-worker/mriqc.Dockerfile`),
  IQM files are `*+iqms.json` / `*+iqms.parquet` and metrics are read from the parquet file.
- `mriqc-group` dataset tool: `POST /bids_hive/dataset/:folderId/run|cancel/mriqc-group`.
- `GET /bids_hive/folder/:folderId/jobs`: job history for readers of the folder; tool version stored on the job.

### Changed
- **Existing data touched on upgrade.** `derivatives/<tool>/dataset_description.json` files already present
  (MRIQC, FreeSurfer, LST-AI) get `DatasetLinks: {"raw": "../.."}` added on the next successful run, when the
  derivatives live inside the source dataset; other fields and an existing `raw` are kept.
- LST-AI (`results.files`) now prunes like FreeSurfer: a successful run removes files that earlier runs of the
  same tool uploaded for the same session and this run did not produce (e.g. a previous `desc-annotated_dseg`).
  Hand-made files and other sessions are not touched.
- LST-AI sidecars carry `Type: "Lesion"` for the mask and `SpatialReference`/`Sources` as `bids:raw:` URIs (only
  when the input sits in a real datatype folder of the source dataset; otherwise `SpatialReference: orig`).
- LST-AI manifest: `segment_only` removed; `*_stats.tsv` added to `.bidsignore`; `tool_version` is `unknown`
  when the version command fails.
- Values lowered or filled by a container limit are written to the job log (`nprocs: 64 -> 4`).
- `--notrack` is now always passed to MRIQC; the deploy stacks run MRIQC 26.1.1 on the push worker (register it in the admin page).
- Manifests `mriqc` v4 and `mriqc-group` v2: re-approve them (Workers → Test, Approve), otherwise their jobs fail.
- The remote Kubernetes worker (`deploy/k8s-remote-worker`) no longer receives MRIQC jobs: MRIQC runs on the push worker
  next to Girder, unless the Celery fallback (`celery-mriqc` profile and `pull: False`) is used.
- Existing derivative folders: missing `.bidsignore` lines are appended, `GeneratedBy.Version` is updated when the
  plugin wrote the description, and the 25.1 IQM JSON of the same session is replaced by `*+iqms.json`.
- With a Celery worker MRIQC takes one modality only (400 otherwise).
- A forced relaunch cancels the previous job ("Superseded by job X"); the 409 body carries `extra.job_id`.
- The MRIQC and `mriqc-group` manifests need a new worker image and admin approval.

## [0.1.0] - 2026-06-30

Initial public (alpha) release.

### Added
- Pipeline orchestration plugin for Girder driving the MRIQC, FreeSurfer and
  LST-AI Celery workers.
- REST endpoints, plugin settings and the web-client launch/monitoring UI.

### Changed
- Hardened job code and security; baked the plugin into the worker images for
  the full deployment.

# Coverage: what was run and when

Excluded from navigation (`exclude_docs`). Update it with every change.

Legend: **Run** = executed on the development stack for this pass (read-only, or on synthetic data in a scratch folder);
**Read** = taken from code, compose files or docs, not run; **Pending** = to check on screen or on the stack;
**No screenshot** = the browser could not capture screenshots.

| Feature | Page | Status | Date | Note |
|---|---|---|---|---|
| First account is admin (no bootstrap on the dev stack) | install/dev-stack.md | Read | 2026-12-25 | Girder source `models/user.py`; not run on a fresh database |
| Assetstore on dev stack (`/data/assetstore`) | install/dev-stack.md | Read | 2026-12-25 | compose volume; Assetstores page labels pending |
| Dev stack ports and optional workers (profiles) | install/dev-stack.md | Read | 2026-12-25 | root `docker-compose.yml` |
| Rebuild after code change | install/dev-stack.md | Read | 2026-12-25 | Dockerfile bakes plugins; `CLAUDE.md` flow to verify |
| Testing stack bootstrap (admin, assetstore, settings) | install/deployments.md | Read | 2026-12-25 | `deploy/testing/bootstrap_girder.py`; not started |
| Admin password required (empty or `changeme_admin` refused) | install/deployments.md, install/requirements.md, troubleshooting.md | Read | 2026-12-25 | `bootstrap_girder.py` and `deploy/testing/test_bootstrap.py` (pytest needs the dev container, not run); no stack started |
| Testing and full compose render (ports, workers, variables) | install/deployments.md | Run | 2026-12-25 | `docker compose config` on both files with a synthetic `.env` in the scratchpad; nothing started or pulled |
| Testing port 8080 on all interfaces; RabbitMQ on 127.0.0.1 | install/deployments.md | Run | 2026-12-25 | rendered compose: no `host_ip` for 8080, `127.0.0.1` for 15672 |
| Full stack certificates, CA export, ports 8081 and 15672 | install/deployments.md | Read | 2026-12-25 | `deploy/full` compose and `init-certs`; not started. 8081 and 15672 on `127.0.0.1` checked in the rendered compose |
| CA 10 years, server certificate 825 days, `DIADEMA_PUBLIC_HOST`, `DIADEMA_EXTRA_SAN`, no regeneration | install/deployments.md | Read | 2026-12-25 | `init-certs` in `deploy/full/docker-compose.yml`; not run |
| Certificate rotation (remove `server.crt`, new CA) | install/deployments.md | Read | 2026-12-25 | from `deploy/full/README.md`; not run (To verify) |
| Worker registration: MRIQC and bids-validator in testing and full | install/deployments.md | Read | 2026-12-25 | URLs, tools and variables from the compose files; not registered on a stack |
| Assetstore reserve (10 GiB default) | install/deployments.md | Read | 2026-12-25 | Girder `filesystem_assetstore_adapter.py`; change not run |
| Remote workers, push and pull, variables | install/remote-workers.md | Read | 2026-12-25 | compose files and `hive_worker/__init__.py`; not started |
| Worker secret in `deploy/remote-worker/.env` (600, created once), `WORKER_MAX_JOBS` and `WORKER_MAX_IDLE` in pull mode | install/remote-workers.md | Read | 2026-12-25 | `compose.pull.yml`, `docs/aggiungere-un-worker.md`; not started |
| Kubernetes and KEDA | install/remote-workers.md | Read | 2026-12-25 | not run |
| Kubernetes install (ingress-nginx path, Harbor, Keycloak, smoke test, 403 check) | install/kubernetes.md | Read | 2026-12-25 | from `deploy/k8s/README.md`, scripts and `docs/requisiti-cluster-k8s.md`; the ingress-nginx path is not run on a cluster (the RKE2 path is, see the rows below) |
| RKE2 install on OpenStack: base, Keycloak, Traefik applied; Harbor and KEDA installed; Girder, Celery and bids-validator running; bootstrap completed | install/kubernetes.md | Run | 2026-12-26 | applied on an RKE2 cluster (synthetic data, no job); Keycloak configured and OAuth login reached Girder; from `deploy/k8s/README.md` RKE2 section and `docs/registro-deploy-k8s.md` H7 |
| RKE2 not yet run: refusal from a non-allowed address, MRIQC, FreeSurfer and LST-AI jobs, `freesurfer-keda` and `lstai-keda` | install/kubernetes.md | Read | 2026-12-26 | render only for the KEDA components (paused); step 10 not run on RKE2 |
| Cinder volume quota (Pending, `exceeded quota`) and slow image pulls on the nodes | install/kubernetes.md | Run | 2026-12-26 | observed on the RKE2 deploy (assetstore PVC resized while empty) |
| Upgrade (order, `--remove-orphans`) | install/upgrade-backup.md | Read | 2026-12-25 | not run |
| Rollback | install/upgrade-backup.md | Read | 2026-12-25 | no procedure exists; none run |
| Backup | install/upgrade-backup.md | Read | 2026-12-25 | written as a procedure to try (`!!! warning`); not run |
| Users, create user, Who can run tools, Panels and launch | admin/users-access.md | Read | 2026-12-25 | labels from the web client; not captured |
| OAuth2 configuration | admin/users-access.md | Read | 2026-12-25 | labels from `oauth2` web client; To verify |
| Keycloak login (settings, redirect URI, verified email, account linking by email, CA) | admin/users-access.md | Read | 2026-12-25 | from `oauth2/girder_oauth/providers/keycloak.py`, `base.py`, `configView.pug`, `deploy/k8s/README.md`; not run (no Keycloak on the dev stack); no screenshot |
| Workers table, Add worker, Save configuration | admin/workers.md | Read | 2026-12-25 | labels from `ConfigView.js` and `html.js`; No screenshot |
| Test result, Approve | admin/workers.md | Read | 2026-12-25 | No screenshot; Approve not clicked |
| Worker table with a live worker | admin/workers.md | Pending | - | browser screenshot timed out twice |
| Girder client, read-only (connect, datasets, subjects, sessions, runs, history, tools, usage) | python/client.md | Run | 2026-12-25 | client `.venv`, `GIRDER_TOKEN` from a session token; no job |
| `connect()` ignores GIRDER_TOKEN | python/client.md | Run | 2026-12-25 | error observed |
| `h.dataset(name)` returns NotFound | python/client.md, troubleshooting.md | Run | 2026-12-25 | paths or ids work |
| CLI `datasets`, `tools`, `job` (exit codes without and with `--wait`) | python/client.md | Run | 2026-12-25 | a cancelled job of the dev stack |
| Girder client, run / wait / download | python/client.md | Read | 2026-12-25 | not run (would start a job) |
| Synthetic dataset generator (BIDS, NIfTI) | user/upload-validate.md | Run | 2026-12-25 | generated in a scratch folder; structure check in container; nibabel reads it |
| Manifest validation command | developer/add-a-tool.md | Run | 2026-12-25 | MRIQC manifest, `validate_manifest` in the girder container |
| Upload and publish (web and CLI) | user/upload-validate.md | Read | 2026-12-25 | not run; no dataset written to the stack; note on dataset folders added from the code |
| Dialog labels of upload (Choose the dataset folder, Publish dataset) | user/upload-validate.md | Read | 2026-12-25 | from `UploadDialog.js`; No screenshot |
| Launch form without Dataset root; Output derivatives BIDS line (auto-detected) | user/launch-tool.md | Run | 2026-12-25 | on synthetic `sub-mni` `ses-01` with Advanced open; Run not clicked; screenshot `user-launch-form.jpg` |
| Nearest BIDS dataset rule, 400 for a session outside a dataset, refusal inside a derivative dataset | user/launch-tool.md, jobs-errors.md, results.md | Read | 2026-12-25 | from `rest.py` (`_write_root`, `_in_derivative_dataset`); not triggered on the stack (a launch would start a job): To verify |
| Launch tool, batch summary ("1 failed (of 4)") | user/launch-tool.md | Run | 2026-12-25 | read on the BIDS Hive batch panel of `synthetic-bids`; no batch launched |
| Batch skip reason for a session outside a dataset | user/launch-tool.md | Read | 2026-12-25 | from `rest.py`; To verify |
| Sessionless subject (`sub-*` with data folders, no `ses-*`): unit in batch targets (session null), mixed-subject warning | user/launch-tool.md, user/jobs-errors.md | Run | 2026-12-25 | `GET bids_hive/batch/targets` on a synthetic private dataset `synthetic-nosess` (created and deleted for this pass) |
| BIDS subject panel on a sessionless subject (title, tool radios, Logs, Run, Advanced) | user/launch-tool.md, user/results.md | Run | 2026-12-25 | synthetic private collection `guide-sessionless` (created and deleted); no job launched; screenshot `user-subject-panel.jpg` |
| Batch dialog step 1: mixed subject (yellow warning, only `ses-01` listed, "—" is the Status) and dataset without sessions (Session "—") | user/launch-tool.md, user/jobs-errors.md | Run | 2026-12-25 | dialogs opened and closed, no batch launched; screenshot `user-batch-mixed-warning.jpg`; the sessionless dialog was read as text only |
| participantLabel preview in Advanced (`01` manual, `02` invalid; Run stays enabled) | user/launch-tool.md | Run | 2026-12-25 | page text and accessibility tree; Run not clicked |
| 400 messages for a sessionless subject (mixed, has sessions, inside derivatives/sourcedata/code, no data), participantLabel mismatch | user/jobs-errors.md, user/launch-tool.md | Read | 2026-12-25 | from `bids.py` `unit_error` and `rest.py`; not triggered (a launch starts a job): To verify |
| Derivative paths and names without `ses-` for a sessionless unit | user/results.md, tools/*.md | Read | 2026-12-25 | from `rest.py` `_session_parts` and the derivative name check; not run: To verify |
| Client `units()` and download of a sessionless unit | python/client.md | Read | 2026-12-25 | from `girder-bids-client` code and CHANGELOG; not run (download and run start jobs or transfers) |
| Cohort page filters, count, dataset without sessions (ses "—", "sessions or subjects"), Quick search note | user/cohort.md | Run | 2026-12-25 | from the dataset's **Cohort view** link; no cohort saved; screenshot `user-cohort-sessionless.jpg` |
| Quick search (global Girder search) | user/cohort.md | Read | 2026-12-25 | note text read on the cohort page; search not run |
| Logs command at the top of the BIDS Hive panel (session) | user/results.md, user/jobs-errors.md | Run | 2026-12-25 | button seen on `ses-01`; log content not opened; item and results rows read from `logs.js` (To verify) |
| Logs: date, state, job id, "Results shown here" line | user/results.md | Read | 2026-12-25 | from `logsHtml.js`; not opened |
| Variants (names, ResultsExist) | user/variants.md | Read | 2026-12-25 | `variants.py` and client; not run |
| Results, derivatives, mount | user/results.md | Read | 2026-12-25 | mount not run |
| Job statuses and common errors | user/jobs-errors.md | Read | 2026-12-25 | messages from code; the assetstore message from Girder source |
| My jobs: user menu path, Type and Status filters (Success, Error, Canceled), job detail page | user/jobs-errors.md, user/launch-tool.md | Run | 2026-12-25 | read on the stack, read-only; Queued and Running labels not seen (To verify) |
| Batch dialog: "Run in batch…", step 1 (Sessions, Shift-click, Next), step 2 (Parameters, Back, Run (N)), Cancel | user/launch-tool.md | Run | 2026-12-25 | `synthetic-bids`, one session selected, step 2 read, dialog cancelled; no batch launched; Run (N) and the confirm window not used |
| Batch: "Review launch…" (Cohort), `girder-bids run` on a dataset | user/launch-tool.md | Read | 2026-12-25 | from `CohortView.js` and the CLI; not run (starts jobs) |
| Logs opens the list at once (no tool or run to choose) | user/results.md, user/jobs-errors.md | Read | 2026-12-25 | from `logs.js`; list read by the replicator on the stack; To verify on screen |
| FreeSurfer inputs: one T1w and one T2w picked by the server, FLAIR only with `flair=` | tools/freesurfer.md | Read | 2026-12-25 | from `freesurfer.yaml` (`auto`, `auto: 0` for FLAIR) and `_role_files` in the client; no job run (To verify) |
| Python split: `usage()` prints, `run()` starts a job; `download_derivatives(variant=)`, mount with `mkdir -p` | user/launch-tool.md, user/results.md | Read | 2026-12-25 | from client signatures; `usage()` not run in this pass; mount not run |
| 409 on a second upload with the same name | user/upload-validate.md | Read | 2026-12-25 | from `createStaging` (`_check_free_name`); not triggered on the stack (To verify) |
| Viewer item in the left menu (screenshot) | user/launch-tool.md, user/viewer.md | Pending | - | left menu read on the stack (Viewer between Admin console and Cohort); two screenshot timeouts, no new image |
| Viewer: Open image dialog (name — type — folder), New panel, Overlay on this view, Overlay on panel N | user/viewer.md | Run | 2026-12-25 | on `sub-mni` `ses-01`: one and two panels added; screenshot `user-viewer-three-panels.jpg` |
| Viewer: 3 panels switch to Axial with notice; "4 views" restores and the notice goes away | user/viewer.md | Run | 2026-12-25 | three panels, notice text read, `4 views` clicked and the notice gone |
| Viewer: research notice only with a label or derivative | user/viewer.md | Run | 2026-12-25 | seen with `aseg.mgz` added, absent with the T1w alone |
| Viewer: Labels (FreeSurfer LUT) type, Show legend | user/viewer.md | Run | 2026-12-25 | right column on `aseg.mgz` |
| Viewer: 3D disabled with two or more panels | user/viewer.md | Run | 2026-12-25 | button greyed in the screenshot; tooltip not read |
| Viewer: different subjects, relative cursor warning | user/viewer.md | Read | 2026-12-25 | from `utils/panels.js`; not run (needs a second subject in a panel): To verify |
| Viewer: oblique base note | user/viewer.md | Read | 2026-12-25 | from `LayerView.js`; not seen on an oblique image (To verify) |
| Viewer: Side by side and Single view removed | user/viewer.md | Run | 2026-12-25 | toolbar seen with no such buttons; old `items=` link opened the viewer |
| QC review (alpha) | user/qc.md | Read | 2026-12-25 | alpha label; menu label to check on the stack |
| Tool pages (parameters, derivative folders) | tools/*.md | Read | 2026-12-25 | parameters from approved manifests (`usage`) |
| Validator (`h.validate`) | tools/validator.md | Read | 2026-12-25 | not run |
| Add a tool | developer/add-a-tool.md | Read | 2026-12-25 | summary of `docs/aggiungere-un-worker.md` |
| Versions (suite beta 1.0.0b1, Viewer 1.1.0b1, OAuth2 1.0.0) | index.md, changelog.md | Read | 2026-12-25 | from `pyproject.toml` and `oauth2/setup.py` (`nifti_viewer` 1.1.0b1, the others 1.0.0b1, OAuth2 1.0.0) |

Screenshots (2026-12-25, own Chrome tab, 1568x775 captured): `user/launch-tool.md` (`img/user-launch-form.jpg`), `user/viewer.md`
(`img/user-viewer-three-panels.jpg`), reused in `user/results.md`. Sessionless pass (1440x757): `user-subject-panel.jpg`,
`user-batch-mixed-warning.jpg`, `user-cohort-sessionless.jpg`. Admin and other pages still have no screenshot: the
browser tool was slow for them, and the admin pages are still to be taken.

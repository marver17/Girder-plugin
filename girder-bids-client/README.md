# girder_bids

Python client for Girder's BIDS plugins (`bids_hive`, `bids_import`), built on top of `girder_client`.
You run it from your own computer; the computation runs on the workers registered in Girder.

```bash
pip install ./girder-bids-client
export GIRDER_API_URL=http://localhost:8080/api/v1
export GIRDER_API_KEY=...          # API key created in Girder, never in the code
```

```python
import girder_bids

h = girder_bids.connect()                      # or connect(url, api_key=...) / connect(url, token=...)
ds = h.dataset("/collection/X/ds001")          # Girder path or id
ses = ds.subject("01").session("01")           # with or without the sub-/ses- prefix

run = h.mriqc.run(ses, modality="T1w")         # one job
run.wait()                                     # JobFailed if error/cancelled; wait(timeout=3600)
run.results()["modalities"]["T1w"]             # metrics
run.download("./out")                          # sub-01/ses-01/... and the reports in the root

batch = h.mriqc.run(ds)                        # subject or dataset: one job per session (or subject without sessions)
batch.wait(); batch.runs; batch.skipped

for u in ds.units():                           # sessions, and subjects without ses- (u.label is None)
    h.mriqc.run(u)                             # one job (Run) per unit

h.datasets(name="study")                       # indexed datasets
v = h.validate(ds).wait()                      # bids-validator
v.results()["valid"]

h.gc                                           # the underlying GirderClient, for everything else
```

The waits (`wait`) and `status()` retry by themselves on transient Girder errors (5xx, connection, timeout):
increasing delays up to 60 s, for 15 minutes (`wait(..., retry_for=SECONDS)`, `0` to not retry). 4xx errors are
raised at once; launch, cancel and download are not retried. Meanwhile the job goes on on the server.

## Command line

`pip install` also installs the `girder-bids` command, on top of the same Python API.

```bash
export GIRDER_API_URL=https://girder.example.org/api/v1        # or --api-url
export GIRDER_API_KEY=...                                      # or GIRDER_TOKEN; without them, it asks at the terminal

girder-bids upload ./ds001 /collection/X [--name ds001] [--no-validate] [--prune] [--quiet]
girder-bids validate /collection/X/ds001 --wait                # summary and where the report is
girder-bids datasets [--name study]
girder-bids tools                                              # approved tools
girder-bids tools mriqc                                        # parameters, like a --help
girder-bids run mriqc /collection/X/ds001/sub-01/ses-01 --modality T1w --modality T2w --wait
girder-bids run mriqc /collection/X/ds001 --despike --nprocs 4           # subject or dataset: batch
girder-bids run mriqc-group /collection/X/ds001 --wait                   # tool on the whole dataset
girder-bids run freesurfer SESSION_ID --directive=-all --flags=-qcache --t1w FILE_ID
girder-bids job JOB_ID [--wait] [--log [--tail 50]]           # also with a batch id
girder-bids cancel JOB_ID | BATCH_ID
girder-bids download-derivatives /collection/X/ds001 mriqc ./out
```

The `run` parameters go **after** the target and follow the manifest: `--name value` (also works with `-` instead
of `_`), `--flag`/`--no-flag` for booleans, a repeated option for lists; values that start with
`-` are written `--name=-value`. `--wait-timeout` is the limit of the client's wait, `--timeout` that of the
tool. `--json` writes a single JSON document to stdout, `--debug` shows the traceback.

| Code | Meaning |
|---|---|
| 0 | all good (also: dataset published with no validator available, with "validation not run") |
| 1 | error: permissions, network, job failed or cancelled, wait expired, resuming an upload that requires `--prune` |
| 2 | wrong usage: invalid option, parameter, name or tool, credential on the command line |
| 3 | validation not passed (`validate`/`run bids-validator` with `--wait`); for `upload` the dataset **is published** but has errors or the validation did not finish |
| 130 | interrupted with Ctrl-C (the launched jobs go on) |

Never pass credentials as arguments (they would end up in `ps` and in the history): options whose name
contains `key`, `token`, `pass`, `secret`, `auth` or `cred` are refused. A tool parameter with one of
these names, or with the name of a `girder-bids` option (`force`, `wait`, `json`...), can only be passed from
Python. The HTTPS certificate is always verified; with an internal CA set
`REQUESTS_CA_BUNDLE`. Error messages hide the sub-/ses- labels; `job --log`, the `upload` structure
warnings and the file list in `--json` do not.

## Mount a folder (read-only)

To open the data with ITK-SNAP or other programs as if they were on disk, without downloading everything.

```bash
pip install './girder-bids-client[mount]'          # adds mfusepy
mkdir ~/ds001
girder-bids mount /collection/X/ds001 ~/ds001      # returns at once; --foreground to stay (Ctrl-C unmounts)
itksnap -g ~/ds001/sub-01/ses-01/anat/sub-01_ses-01_T1w.nii.gz
girder-bids umount ~/ds001                         # or fusermount3 -u ~/ds001
```

```python
with h.mount("/collection/X/ds001", "./ds001") as m:    # also h.mount(ses, ...); m.close() without `with`
    ...                                                 # unmounted even if Python exits or is killed
```

Options: `--cache-dir DIR`, `--cache-size 2G`, `--keep-cache` (in Python `cache_dir=`, `cache_size=`,
`keep_cache=`), `--debug`.

**What you see.** The root is the folder you give (you cannot go up to its parents, no symbolic links), with only
the contents the user can read. Folders stay folders; the files of each item are directly in the folder, with the
file name (the item name does not matter): NIfTI and sidecars grouped in one item appear side by side, as in BIDS.
With two entries of the same name, the folder wins over files; among files, the one whose item has the same name
wins, then the oldest; the others become `name~<file id>.extension`. Not shown, with the same rules on every
system: unsafe names (`..`, `/ \\ : < > " | ? *`, control characters, trailing dot or space, Windows reserved names
such as `CON`, more than 255 bytes), Girder link files and files of unknown size (in these cases a warning with
the id).

**Reads.** 4 MiB blocks with HTTP Range on `GET file/:id/download`; by default they stay in memory (at most
32 MiB), with `--cache-dir` on disk up to `--cache-size` (the least used are dropped; the limit is per mount,
even if several mounts share the same `--keep-cache`). The cache folder must not be writable by other users
(not `/tmp`). Every open asks the server for the file document: permission checked again and new version if the
file changed. A folder listing is valid for 30 seconds. Every write gives `EROFS`; an expired token or a removed
permission give `EACCES` (with a warning); network, server or no answer for 60 seconds give `EIO`. A file changed
on the server while it is listed gives `EIO` once: open it again.

**Unmounting.** On Linux `girder-bids umount` unmounts only `girder-bids` mounts (it checks this in
`/proc/self/mountinfo`); on macOS there is no check and it unmounts whatever is at that point. A mount made from
Python closes even if the process dies (Jupyter kernel killed, `kill -9`); a background mount from the CLI stays
until you unmount it.

**Requirements.** Tested only on Linux, and there only without a real mount (see below).

| System | Needs | Unmount | Status |
|---|---|---|---|
| Linux | `/dev/fuse`, libfuse, `fusermount3` (`fuse3` package) | `girder-bids umount` | logic and reads tested |
| macOS | macFUSE or FUSE-T | `girder-bids umount` (`umount`) | not tested |
| Windows | WinFsp; the mountpoint must **not** exist | stop the process (`--foreground` and Ctrl-C) | not tested |

On recent Ubuntu, AppArmor allows mounting only under your home, `/tmp`, `/mnt`, `/media` and
`/run/user`, and may block it if you run it from the terminal of a snap application (e.g. VS Code): use a
normal terminal. Without a FUSE driver (managed PC, no rights) the fallback is to download only what you need:
`ds.download_derivatives(tool, dest)` or `h.gc.downloadFolderRecursive(folder_id, dest, sync=True)` (which,
however, puts the files of an item with several files in a folder with the item name).

**Limits.** A single thread: a slow request blocks the others (at most 60 seconds without an answer); the
first opening of a folder costs one request per item; the token is the one used at launch (expired: unmount and
mount again). In the background, messages go to the terminal you launched from, if it was one; otherwise they are
lost (use `--foreground`). If the mount process itself is killed with `kill -9`, the dead mountpoint
(`girder-bids umount`) and the cache on disk remain; the cache is removed by the next mount with the same
`--cache-dir` (the `--keep-cache` one stays).

**Clinical data.** What you read from the mount is patient data: only the user who mounted sees it
(no `allow_other`), but the programs that open the files may make copies (recent files, thumbnails,
indexers). By default the client writes nothing to disk; with `--cache-dir` it uses a private subfolder
(0700, files 0600; on Windows the profile permissions apply), deleted on unmount unless `--keep-cache`.
On Windows, stopping a background mount does not delete the cache (the next mount does). The mount logs contain
only ids, never names, even with `--debug` (which adds file ids and the byte ranges read).

`run` on a subject or a dataset prints, for each job, `sub-XX/ses-YY`, folder and job id (`--mask`
hides the labels, also in `job BATCH_ID`). `download-derivatives` exits with 1 if there are no results.
`h.job(batch_id)` / `h.batch(batch_id)` reattach to a batch. `h.datasets()` does not list derivatives
(`datasetType="derivative"` to get them).

## Changes in 0.4.0

- `girder-bids mount` / `umount` and `h.mount(...)`: Girder folder mounted read-only (`[mount]` extra).

## Changes in 0.3.0

- **fixed a bug that lost files when resuming an upload** (0.2.0): a file changed locally and already
  in staging was deleted instead of replaced. A dataset published with 0.2.0 after resuming an upload with
  modified files must be checked (missing files);
- resuming an upload no longer deletes from staging the files that are missing locally without `prune=True` / `--prune`;
- `girder-bids` command (see above);
- `history()` uses `GET bids_hive/folder/:id/jobs`: it lists the jobs of **all** users on the readable
  folders, with their login in `user`; `params` is available also without being admin; new fields
  `updated`, `superseded_by`, `batch_id`; `limit` argument (default 50, maximum 500). Jobs launched before
  the server recorded the target do not appear;
- `JobAlreadyActive.job_id` comes from the server answer; the skipped entries of a batch have `activeJobId`;
  exceptions have `.extra`;
- dataset-level tools: `h.mriqc_group.run(ds)` (returns a `DatasetRun`), `h.bids_validator.run(ds)`
  is the same as `h.validate(ds)` (before it gave `ToolNotAvailable`). `run.download()` of mriqc-group downloads the
  `group_*` files and the job log; all of `derivatives/mriqc/` with `ds.download_derivatives("mriqc", dest)`;
- `modality` accepts a list if the manifest has `multiple: true` (`h.mriqc.run(ses, modality=["T1w", "T2w"])`);
  without `multiple` only one is accepted (`ParameterError`);
- MRIQC 26 derivatives: the download of a session also takes `sub-X/figures/` and `logs/config-*.toml` (these
  do not say which session they belong to: all are downloaded, also those of other subjects, until the worker
  names them with session or job). `+iqms.json` no longer contains the values: read them from
  `run.results()["modalities"]` (or from the `.parquet`).

## Changes in 0.2.0

Compared with 0.1.0, check your existing scripts:

- `Tool.params` is a method: `h.mriqc.params()`;
- the target of `run` is positional only: `h.mriqc.run(ses)`, not `run(target=ses)`;
- a batch on a read-only dataset raises `PermissionDenied` (before: `NotFound`);
- `JobFailed` no longer puts the log in the message: `e.log_tail`;
- the `repr`s show names and labels instead of only ids.

## Upload a dataset

```python
ds = h.upload("./ds001", "/collection/X")      # collection or folder; name="..." to change the name
ds.warnings                                    # structure warnings (printed, they do not block)
ds.validation.wait().results()["valid"]        # bids-validator, launched after publication
```

Files go through a private staging area and appear in the destination only on publication. If it is
interrupted, the same command resumes: files already received are skipped (the interrupted file starts over).
If staging contains files that are not present locally, it stops with `Conflict` without touching anything (they
could be the only copy, or the local folder could be the wrong one): with `prune=True` (`--prune`) they are deleted
from staging. Without a sha512 from the server, a file counts as already received if it has the same size and was
modified at least 5 minutes before the upload. If the interruption happened during publication, with the folder
already moved, the command only repeats the publication: the staging is published as it was, without later local
changes (`ds.repeated_promotion` is `True` and there is a warning in the log). An interrupted publication of
another user with the same name gives `Conflict`. Hidden folders and system files are not uploaded; two links to
the same folder are an error. `validate=False` skips validation, `verbose=False` prints nothing.

## Resume, check, download

```python
run = h.job("6b2b...")                         # reattach by id (also after closing Python)
ses.runs(); ses.run_of("recon_all")            # last job of each tool on the session
try:
    h.mriqc.run(ses)
except girder_bids.JobAlreadyActive as e:
    run = h.job(e.job_id)

run.wait(verbose=True)                         # prints progress and new log lines
print(run.log(tail=50))                        # job log (only whoever launched it and admins)

try:
    batch.wait()
except girder_bids.BatchFailed as e:
    for t in e.failed:
        print(t["session"], t["status"], t["message"])   # "sub-01/ses-02" ...

ds.history()                                   # also ses.history("mriqc"): list of dictionaries
ds.download_derivatives("freesurfer", "./out") # the whole derivatives/freesurfer/ of the dataset
```

`JobFailed.log_tail` has the last 20 log lines (sub-/ses- labels hidden), outside the exception message.
Careful: `wait(verbose=True)`, `run.log()`, object `repr`s and `history` show subject labels and logs
**not hidden**: check them before pasting them into a ticket. `batch.results()` and
`batch.download()` also include the sessions skipped because already completed, with a warning: they may
come from launches with different parameters (`batch.skipped` says which).

`history` requires READ on the folder and shows the jobs of whoever launched them; `version` is there for jobs
that recorded it. The history of a dataset also includes the jobs on the whole dataset (validation,
mriqc-group), with `session` = dataset path; that of a subject or a session does not.

## Variants and replacement

Each configuration writes into its own derivative dataset: `derivatives/<tool>/` with the default parameters,
`derivatives/<tool>-<variant>/` otherwise (without `variant` the name is the fingerprint of the parameters):

```python
run = h.freesurfer.recon_all(ses, variant="t3", three_t=True)   # without variant: derivatives/<tool> with defaults
h.freesurfer.recon_all(ses, variant="t3", replace=True)          # name only: same parameters
ds.download_derivatives("freesurfer", "./out", variant="t3")     # variant required if there is more than one
```

If the variant already has results for the session, the launch raises `ResultsExist` (`e.extra["existing"]`: job,
date, files changed by hand); `replace=True` overwrites them. From the command line: `--variant`, `--replace`.
The same for a session with results from before variants (`derivatives/<tool>/`) if `variant` is missing:
`e.extra["existing"]` is `None` and the details are in `e.extra["legacy"]` (`jobId`, `finished`, `folder`).
This also applies to `h.mriqc_group.run(ds, variant=...)`; `variant="-"` is the `derivatives/mriqc` from before
variants.

## Use a tool as from the command line

If the manifest declares the command name (`cli`), the tool has a method with that name (`-` and `.` become
`_`), equivalent to `run`. The parameters depend on the manifest approved on the server:

```python
h.freesurfer.usage()                           # like --help: Python name, CLI flag, type, default, values
help(h.freesurfer.recon_all)                   # the same text
h.freesurfer.params()                          # the specifications as a dictionary

run = h.freesurfer.recon_all(ses, directive="-all", openmp=8, three_t=True, flags=["-qcache"])
run.command()
# 'recon-all -s <subject> -i <T1w> [-T2 <T2w> -T2pial] [-FLAIR <FLAIR> -FLAIRpial] -all -openmp 8 -3T
#  -no-isrunning -qcache'
run.wait(); run.download("./out")              # out/sub-01_ses-01/{mri,surf,stats,...} and out/logs/
```

`out/` is used like a `SUBJECTS_DIR`: `out/sub-01_ses-01/` is the subject folder with FreeSurfer's original
names. If the output exceeds the manifest limit, only stats and log arrive (the client warns you).

The server chooses the input files by modality; to choose them yourself, give file or item ids (on a session only):

```python
h.freesurfer.recon_all(ses, t1w=file_id, t2w=item_id)
h.freesurfer.recon_all(ses, t1w=[id1, id2])    # with several files only the given ones are used, in every role
```

The tools of a suite (`suite` field of the manifest) can also be called by suite; `h.<tool>` stays valid:

```python
h.ants                                            # lists the commands
h.ants.N4BiasFieldCorrection.run(ses).wait()
getattr(h.afni, "3dSkullStrip").run(ses)          # names that are not Python identifiers
```

`girder-bids tools` groups them by suite.

Parameters are passed with the Python name (`openmp`), not the flag (`-openmp`): `usage()` shows them side by side
and a wrong name suggests the right one. `command()` is indicative (placeholders for subject and files, flags in
the manifest order, no paths; `[...]` = only if the session has that file): the worker builds the real command.
Values are checked before the launch, but the server decides.

The `h.<tool>` commands are the manifests approved by the admin (`h.tools()`; `-` becomes `_`). `h.mriqc` in a
notebook shows the parameters. `force=True` launches again even with an active job; in a batch, the sessions
already completed that already have the results of that variant are skipped (`skip_completed=False` and
`replace=True` to redo them). Without `variant` and with default parameters, those completed before variants are
skipped too.

With a non-local `http://` URL the API key and token travel in clear: outside your own computer use `https`.

Limits:

- jobs of old Celery runs that do not record the session cannot be reattached
  with `h.job` (use `ses.run_of`);
- session tools run on `ses-XX` folders and on `sub-XX` subjects without sessions (with `anat/`, `func/`,
  ...): `ds.units()` and `subject.units()` list them (`sessions()` lists only the `ses-`). `h.<tool>.run(subject)`
  is always a `Batch`, even of one element. A subject with both `ses-` and data folders launches only the `ses-`;
- dataset-level tools accept only `timeout`; `h.validate` accepts no parameters (the `bids_import`
  route uses the manifest timeout);
- `run.cancel()` uses a route that cancels the *current* job of the session, which may have been relaunched
  by someone else between the check and the request. `batch.cancel()` cancels only the jobs launched by the batch;
- `download` looks for the derivatives in the BIDS dataset closest to the session: jobs of earlier server
  versions launched with another root are not recognisable. READ is needed on the folders up to the dataset root.

## Tests

```bash
uv run --extra dev pytest -q                                    # unit tests; integration skipped
GIRDER_TEST_TOKEN=... uv run --extra dev pytest -q -rs          # also against the dev stack (:8080), admin token
```

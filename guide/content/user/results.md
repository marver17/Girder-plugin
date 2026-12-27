# Results and derivatives

**You need:** a finished job (status *completed*) and read access to the dataset.

Results go to `derivatives/<tool>-<variant>/` in the nearest BIDS dataset above the session (the folder with
`dataset_description.json`). New derivatives have `SourceDatasets` in their `dataset_description.json`. Without a variant name, the folder is
`derivatives/<tool>/` for default parameters, or `derivatives/<tool>-<fingerprint>/` ([Variants](variants.md)). Each derivative keeps its provenance: which job and which
parameters made it.

A subject without sessions (`sub-01/anat/...`, no `ses-*` folder) has no session level. Its derivatives follow the
subject folder, and their names have no `_ses-`, for example the MRIQC report `derivatives/mriqc-<variant>/sub-01_T1w.html` and its metrics in `sub-01/anat/`.

## What a derivative folder contains

| File | Content |
|---|---|
| `dataset_description.json` | `GeneratedBy` with the tool name, a numeric `Version` (for example `26.1.1`; `unknown` until the real version arrives) and, when the worker knows it, `Container` (image name without the registry host). No `Authors` |
| `README` | Name of the derivative, tool used, where to find version and provenance, "Research results, not a diagnosis" |
| `logs/` | Tool logs and one provenance file for each job: job id, worker, manifest, variant, requested and effective parameters, input files, times, tool version, outputs, `memoryPeakGiB` |

The provenance file has no user id. Who launched a job stays inside Girder. In `effective`, the values that the worker
took from its container limits (`nprocs`, `mem_gb`, `openmp`, `threads`) are recorded too, when the worker reports
them. This needs worker images rebuilt for alpha 2.

!!! warning "To verify"
    This table was written from the server code; no new job was run.

## See the log in the web client

Open the session folder or the item. The **Logs** command is at the top of the **BIDS Hive** panel, under its title (open
the panel by clicking its title if it is closed). Click **Logs**. The list opens at once with the last run of each tool,
with its date, state, short job id, its `.log` file in
`derivatives/<tool>-<variant>/logs/` and a **Job log** link. When the results shown come from an earlier run, a
"Results shown here: run of ..." line lists that run too. The job log and the link are shown to the owner of the job and
to admins.

On a subject without sessions, open the `sub-XX` folder. **Logs** is in the same place:

![The Logs command at the top of the BIDS Hive panel](../img/user-subject-panel.jpg)

## Download (Python)

```python
import girder_bids

h = girder_bids.connect()                                       # GIRDER_API_KEY from the environment
ds = h.dataset("/collection/<your-collection>/synthetic-bids")  # the dataset folder (synthetic data only)
run = h.job("<job-id>")                                         # a finished job, id from My jobs
```

Then, on the objects above:

```python
run.download("./out")                       # one session: sub-01/ses-01/..., the reports and the README at the root
ds.download_derivatives("mriqc", "./out")   # the whole derivative folder of the dataset
run.results()["modalities"]["T1w"]          # metrics, for MRIQC
```

`run.download` and the batch download include the `README` of the derivative.

`download_derivatives` takes `variant=` when the dataset has more than one MRIQC variant. Without it, the call works
only if there is one variant.

The download of one session needs a `sub-XX` folder above the session (the subject label comes from it). Without
it the client raises an error: download the derivatives of the whole dataset instead. A subject without sessions
downloads the same way with `run.download`: its files have no `ses-` in their names.

## Download (command line)

```bash
girder-bids download-derivatives /collection/<your-collection>/synthetic-bids mriqc ./out
```

## Mount read-only

To open the data as if it were on disk (for example in ITK-SNAP), mount the dataset read-only. This needs the `mount` extra.
Run the first command from the root of the repository, in an environment where you can install packages.

```bash
pip install './girder-bids-client[mount]'
mkdir -p ~/synthetic-bids
girder-bids mount /collection/<your-collection>/synthetic-bids ~/synthetic-bids
girder-bids umount ~/synthetic-bids
```

The mount is read-only. The mount point must be an empty folder that already exists, so create it first with `mkdir -p`. Mounted data are patient data in real projects: keep the
mount private.

!!! warning "To verify"
    The mount was not run for this pass. The commands come from `girder-bids mount --help`.

!!! warning "Derivatives are never written outside the dataset"
    Old results written under `<collection>/derivatives` are not found by QC review any more. Move them into the dataset
    folder (the one with `dataset_description.json`) by hand.

## You should now see

- The downloaded folder with the derivative tree, and the reports at its root.

# Launch a tool

**You need:** write access to the session (or to the sessions of a batch), a worker that offers the tool, and the tool's
manifest approved by an admin. Check the tools with `girder-bids tools`, or in the BIDS Hive panel.

Tools run on **sessions**. A session launch fans out over the NIfTI files of the session.

!!! danger "Do not launch on real data by accident"
    A launch starts a job that uses worker CPU and writes results to the dataset. Read the confirmation window before you
    confirm. Cancel if the parameters are wrong. Use synthetic data for practice.

## Steps (web)

1. Open the session folder (`ses-XX`). The **BIDS Hive** panel is at the top. Click its title to open it if it is
   collapsed.
2. Select the tool with its radio button (**MRI QC**, **FreeSurfer**, **LST-AI**).
3. Click **Advanced** to show the parameters. Each parameter comes from the approved manifest, so the names and limits
   are the ones of the command line ([Tools](../tools/mriqc.md)). The **Variant name** field is optional
   ([Variants](variants.md)).
4. Check the **Files in the session** list. Uncheck any file you do not want to process.
5. Click **Run**. Read the confirmation window: tool, session, parameters, variant. Confirm to start the job, or cancel.
6. The job appears under **Jobs**.

![The MRI QC parameters on a session, with the files list and the Run button](../img/user-launch-form.jpg)

*MRI QC parameters for a session of the synthetic dataset `synthetic-bids`. The **Run** button is above the form.*

!!! info "Where the results go"
    Results are written to the **nearest BIDS dataset** above the session: the first folder up from the session that
    has a `dataset_description.json`, in its `derivatives/<tool>-<variant>/` folder. The launch form has no
    **Dataset root** field any more. The form shows **Output derivatives BIDS** (auto-detected) instead.

!!! warning "A session outside a BIDS dataset is refused"
    If no folder above the session has a `dataset_description.json`, the launch fails with HTTP 400 and this message:
    *This session is not inside a BIDS dataset: dataset_description.json not found above it (put the subjects in a
    dataset folder with dataset_description.json)*. A batch skips that session and shows the same reason.
    Subjects imported directly into a collection (`sub-*` right below it) must be moved into a folder that is a dataset,
    with its `dataset_description.json`.

!!! warning "Tools do not run on a derivative dataset"
    A session inside `derivatives/<pipeline>/`, or inside a dataset whose `DatasetType` is `derivative`, is refused with
    HTTP 400 (skipped in a batch). Launch session tools on the raw BIDS dataset. Dataset-level tools are not affected.

!!! warning "To verify"
    The refusals above come from the server code and were not triggered on the stack, because a launch on a real session
    starts a job. Check them on the development stack with a synthetic session outside a dataset, before the dataset
    is used for a launch. The confirmation window text was not captured.

## Steps (Python)

```python
import girder_bids

h = girder_bids.connect()                                      # GIRDER_API_KEY from the environment
ses = h.session("/collection/<your-collection>/synthetic-bids/sub-mni/ses-01")   # synthetic data only
h.mriqc.usage()                                          # parameters, as --help does; no job is started
run = h.mriqc.run(ses, modality="T1w")                          # starts a real job
run.wait()
```

`usage()` only prints. `run(...)` starts a job.

## Steps (command line)

```bash
girder-bids tools mriqc
girder-bids run mriqc /collection/<your-collection>/synthetic-bids/sub-mni/ses-01 --modality T1w --wait
```

Use `--force` only to start a job while another job of the same tool is active on the same target.

## Batch

A batch runs one session job per session. Choose a subject or a whole dataset as the target. Sessions that already
completed with the same parameters are skipped, unless you ask to redo them (`--no-skip-completed` on the command line).
The batch panel counts the sessions by state, for example *1 completed · 0 running · 2 to do · 1 failed (of 4)*. A
session outside a BIDS dataset is counted as skipped with its reason.

!!! warning "To verify"
    Batch launches were not run for this pass. The batch summary line was read on the stack; the skip reason was not.

## You should now see

- A job in **Jobs** with the status *queued*, then *running*, then *completed* or *error*.
- For a finished job, the results under [Results and derivatives](results.md).

# Launch a tool

**You need:** read access to the session (or to the sessions of a batch) and write access to the dataset's
`derivatives/` folder, where the results go, a worker that offers the tool, and the tool's
manifest approved by an admin. Check the tools with `girder-bids tools`, or in the BIDS Hive panel.

Tools run on **sessions**. A session launch fans out over the NIfTI files of the session.

!!! note "Datasets without sessions"
    In a dataset without `ses-XX` folders (for example `sub-01/anat/...`), the subject folder plays the role of the
    session: launch on the `sub-XX` folder, and a batch from the dataset makes one job per subject. A subject that
    mixes `ses-XX` folders and data folders (`anat/`, `func/`, ...) is refused with HTTP 400: move its data folders
    into a `ses-XX` folder. A subject that has sessions is launched session by session. For such a mixed subject, the
    batch panel and the batch window show a yellow warning that names the folders left out; its `ses-XX` folders still
    run. On the page of a subject
    without sessions the panel says *BIDS subject (sub-XX)* and works as on a session; the **Cohort view** link is on
    the dataset page.

    ![The BIDS Hive panel on a subject without sessions, with the Logs command and the Run button](../img/user-subject-panel.jpg)

    *The panel on `sub-01` of a synthetic dataset without sessions. Its title line reads *BIDS subject (sub-01)*.*

!!! danger "Do not launch on real data by accident"
    A launch starts a job that uses worker CPU and writes results to the dataset. Read the confirmation window before you
    confirm. Cancel if the parameters are wrong. Use synthetic data for practice.

## Steps (web)

1. Open the session folder (`ses-XX`). The **BIDS Hive** panel is at the top. Click its title to open it if it is
   collapsed.

    Folder names follow BIDS: `sub-<label>` and `ses-<label>` with a hyphen. Folders named `sub_01` or `ses_01` are
    not recognised as subjects or sessions, so they get no panel and a batch skips them. NIfTI files inside
    `sourcedata/`, `derivatives/` and `code/` are never tool inputs.

2. Select the tool with its radio button (**MRI QC**, **FreeSurfer**, **LST-AI**).
3. Click **Advanced** to show the parameters. Each parameter comes from the approved manifest, so the names and limits
   are the ones of the command line ([Tools](../tools/mriqc.md)). The **Variant name** field is optional
   ([Variants](variants.md)). In the new app (not released yet) the technical parameters are in a collapsed section,
   **Advanced parameters (N)**, shown once an admin has approved or updated the manifest
   ([Test and Approve](../admin/workers.md#test-and-approve)).
4. Check the **Files to process** box. For MRI QC, uncheck any file you do not want. For FreeSurfer and LST-AI,
   choose one file in each list. When several images fit a list, nothing is preselected: see
   [Several images for one input](#several-images-for-one-input).
5. Click **Run**. Read the confirmation window: tool, session, parameters, variant. Confirm to start the job, or cancel.
6. The job appears under **My jobs** (user menu, top right). The button reads **Queued…** until a worker takes the
   job, then **Running…**. See [Follow a job](jobs-errors.md).

![The MRI QC parameters on a session, with the files list and the Run button](../img/user-launch-form.jpg)

*MRI QC parameters for a session of the synthetic dataset `synthetic-bids`. The **Run** button is above the form.*

!!! info "Where the results go"
    Results are written to the **nearest BIDS dataset** above the session: the first folder up from the session that
    has a `dataset_description.json`, in its `derivatives/<tool>-<variant>/` folder. You do not choose it. For MRI QC
    only, the form shows the detected path under **Output derivatives BIDS**.

!!! warning "A session outside a BIDS dataset is refused"
    If no folder above the session has a `dataset_description.json`, the launch fails with HTTP 400 and this message:
    *This session is not inside a BIDS dataset: dataset_description.json not found above it (put the subjects in a
    dataset folder with dataset_description.json)*. A batch skips that session and shows the same reason.
    Subjects imported directly into a collection (`sub-*` right below it) must be moved into a folder that is a dataset,
    with its `dataset_description.json`.

!!! warning "Tools do not run on a derivative dataset"
    A session inside `derivatives/<pipeline>/`, or inside a dataset whose `DatasetType` is `derivative`, is refused with
    HTTP 400 (skipped in a batch). Launch session tools on the raw BIDS dataset. Dataset-level tools are not affected.

!!! warning "A session without a sub-XX folder above it needs a participant label"
    The server never invents a subject label. If no `sub-XX` folder is above the session, set **Participant Label** in
    the advanced options of the panel, or the launch fails with HTTP 400: *No sub-XX folder above the session: launch
    this session alone with participantLabel, or put it inside a sub-XX folder*. A batch cannot set it, so it skips
    those sessions with the same message. The detected label appears below the fields, under **Detected participant
    label**, followed by *(from folder)* when it comes from the `sub-XX` folder or *(manual)* when you typed it.
    If the label you type does not match the subject folder, the line under **Detected participant label** reads
    *Invalid participant label: it does not match the subject folder sub-XX*. The **Run** button stays enabled, so
    correct or clear the field before you click it.
    Inside a `sub-XX` folder the label must be that subject's: a different one is refused with HTTP 400
    (*participantLabel does not match the subject folder sub-XX*), so results never go to another subject.

!!! warning "To verify"
    The refusals above come from the server code and were not triggered on the stack, because a launch on a real session
    starts a job. Check them on the development stack with a synthetic session outside a dataset, before the dataset
    is used for a launch. The confirmation window text was not captured.

## Several images for one input

Some tools take one image per input (one T1w, one FLAIR). MRI QC processes every image, so this does not apply to it.
When a session has more images of a type than the tool would take, BIDS Hive **never picks one for you**: a single
launch is refused (HTTP 400) with the list of file names, and a batch skips that session with the code `ambiguous`,
shown with its reason in the confirmation window and in the batch monitor. Sessions with one candidate run as usual.
Images with contrast (`ce-` in the name) are never counted: choose them by hand.

The image type is the BIDS suffix, the last part of the name before the extension: `sub-01_FLAIR.nii.gz` is a
FLAIR, while a mask such as `sub-01_FLAIR_roi.nii.gz` or a non-BIDS name such as `sub-01_T1w_brain.nii.gz` is not
an input. FreeSurfer and LST-AI accept such a file if you choose it by hand; MRI QC never uses it, even when it is
selected.

Some inputs accept several image types (for example SynthStrip takes T1w, T2w or FLAIR): a session with one T1w and
one FLAIR is then ambiguous too.

Say how to choose with the field **Several images per input** (parameter `selection`):

| Rule | Meaning |
|---|---|
| `modality:<suffix>` | Only the images of that type (`modality:T1w`). It is ignored by inputs that do not take that type |
| `highest-run` | The highest `run-` number. Only when the candidates differ in nothing but `run-` |
| `acq:<label>` | Only the images whose name has `acq-<label>` |
| `all` | Every remaining candidate, when the input takes more than one (FreeSurfer T1w, up to 10) |

You can give several rules separated by commas; they are applied in order, for example `modality:T1w,highest-run`.
The rules apply to every ambiguous input of the session. If they do not leave a valid choice, the session stays
ambiguous: pick the files (single session only).

In a batch with **Skip sessions already completed**, a completed session is reported as already completed, not as
ambiguous. When you run a later stage of `recon-all` (for example `-autorecon3`), the images of the previous job are
used again.
An optional input (for example the T2w of FreeSurfer) can be left empty on purpose: choose **none**.

```python
run = h.freesurfer.recon_all(ses, selection="highest-run")   # starts a real job
run = h.freesurfer.recon_all(ses, t2w="none")                # without the T2w
```

```bash
girder-bids run freesurfer /collection/<your-collection>/synthetic-bids --selection highest-run
```

!!! warning "To verify"
    These messages and the web field were not seen on a running stack.

## Steps (Python)

Step 1 only prints the parameters. It starts no job, so you can run it to look at the options.

```python
import girder_bids

h = girder_bids.connect()                                      # GIRDER_API_KEY from the environment
ses = h.session("/collection/<your-collection>/synthetic-bids/sub-mni/ses-01")   # synthetic data only
h.mriqc.usage()                                                # prints the parameters, as --help does; no job
```

Step 2 starts a **real job** on the session. Run it only when you mean to launch the tool.

!!! danger "This block starts a real job"
    `h.mriqc.run(...)` queues a job on the worker and writes results to the dataset. Run it on synthetic data only, and
    only when you want the launch.

```python
run = h.mriqc.run(ses, modality="T1w")      # starts a real job
run.wait()                                  # waits for the job to finish
```

## Steps (command line)

```bash
girder-bids tools mriqc
girder-bids run mriqc /collection/<your-collection>/synthetic-bids/sub-mni/ses-01 --modality T1w --wait
```

Use `--force` only to start a job while another job of the same tool is active on the same target.

## Batch

A batch runs one session job per session. Choose a dataset or a subject as the target. It does not look inside
`sourcedata/`, `derivatives/` or `code/`.

!!! danger "A batch starts one real job per session"
    Read the list of sessions and the parameters before you click **Run**. Cancel if they are wrong.

**Web, from the dataset or subject folder:**

1. Open the dataset folder (or the subject folder). The **BIDS Hive – batch analysis** panel lists each tool with its
   counts, for example *MRI QC 1 completed · 0 running · 2 to do · 1 failed (of 4)*. Jobs that wait for a worker are
   counted apart (*N queued*).
2. Click **Run in batch…** on the row of the tool. The dialog title is *Run MRI QC in batch*.
3. Step **1. Sessions or subjects**: tick the sessions (or subjects without sessions). Shift-click selects a range. Use the filter *Filter by subject or session…*
   or tick *hide completed*. The footer shows *N sessions or subjects selected*. Click **Next ›**.
4. Step **2. Parameters**: set the parameters. They apply to every selected session or subject. Click **‹ Back** to change the
   sessions.
   For a batch of more than one target, two boxes are under the parameters: **Skip sessions already completed** (ticked
   by default) and **Force a re-run (ignore existing jobs)**.
5. Click **Run (N)**, where N is the number of selected sessions or subjects. The browser shows a confirmation window with the plan.
   It lists the sessions that will run and, with the reason, those that are skipped. The number can be lower than the
   selection, for example when completed sessions are skipped.
   Read it. Click **OK** to start the jobs, or **Cancel** to stop.

In a dataset without sessions the **Session** column shows *—* and there is one row per subject.

When a subject mixes `ses-*` folders and data folders, step 1 shows a yellow warning. Only the sessions are listed:

![Step 1 of the batch dialog with the yellow warning about sub-01](../img/user-batch-mixed-warning.jpg)

*Step 1 for a synthetic dataset where `sub-01` has both `ses-01/` and `anat/`. Only `ses-01` can be selected.*

**Web, from Cohort:** open **Cohort**, select the sessions and click **Review launch…**. It opens the same dialog.

**Command line:** a subject or dataset target starts a batch.

```bash
girder-bids run mriqc /collection/<your-collection>/synthetic-bids
```

!!! danger "This command starts real jobs"
    It has no confirmation step. Use `girder-bids tools mriqc` first, and run it on synthetic data only.

Sessions that already completed with the same parameters are skipped, unless you ask to redo them (`--no-skip-completed`
on the command line). A session outside a BIDS dataset is counted as skipped with its reason.

!!! warning "To verify"
    The dialog steps and labels were read on the stack. Step 1 was checked with one session selected, then the dialog
    was cancelled. No batch was launched. **Review launch…** (Cohort), the `--no-skip-completed` behaviour and the skip
    reason were read from the code, not run.

## You should now see

- A job in **My jobs** with the status *Success*, *Error* or *Canceled* once it ends. A running job shows in the list
  while it runs.
- For a finished job, the results under [Results and derivatives](results.md).
